"""Tenants router - Multi-tenant management using database"""

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import Permission, Role, User, get_current_user, require_permission
from ..auth.rbac import decide_tenant_access
from ..database import get_db
from ..models.tenant import Tenant, TenantProvisioningStatus, TenantStatus
from ..repositories.tenant import TenantRepository
from ..schemas.tenant import (
    TenantCreate,
    TenantProvisioningStatusResponse,
    TenantResponse,
    TenantUpdate,
    TenantUsageResponse,
)
from ..schemas.tenant_dr import ImportResult, TenantExportResponse, TenantImportRequest
from ..services.cache_service import tenant_cache
from ..services.git_provider import GitProvider, get_git_provider, git_provider_factory
from ..services.kafka_service import Topics, kafka_service
from ..services.keycloak_service import is_personal_service_account, keycloak_service
from ..services.tenant_dr_service import TenantExportService, TenantImportService
from ..services.tenant_provisioning_service import deprovision_tenant, provision_tenant
from ..tenant_id import is_valid_new_tenant_id

logger = logging.getLogger(__name__)

# Backward-compat shim for test patching (see conftest.py _git_di_bridge)
git_service = git_provider_factory()

DEFAULT_MAX_APIS = 10
DEFAULT_MAX_APPLICATIONS = 20

router = APIRouter(prefix="/v1/tenants", tags=["Tenants"])


def _tenant_to_response(tenant: Tenant, api_count: int = 0, app_count: int = 0) -> TenantResponse:
    """Convert database Tenant model to API response."""
    settings = tenant.settings or {}
    return TenantResponse(
        id=tenant.id,
        name=tenant.name,
        display_name=tenant.name,
        description=tenant.description or "",
        owner_email=settings.get("owner_email", ""),
        status=tenant.status,
        provisioning_status=tenant.provisioning_status or "pending",
        api_count=api_count,
        application_count=app_count,
        created_at=tenant.created_at.isoformat() if tenant.created_at else None,
        updated_at=tenant.updated_at.isoformat() if tenant.updated_at else None,
    )


def get_tenant_limits(tenant: Tenant) -> tuple[int, int]:
    """Return (max_apis, max_applications) from tenant settings or defaults."""
    settings = tenant.settings or {}
    return (
        settings.get("max_apis", DEFAULT_MAX_APIS),
        settings.get("max_applications", DEFAULT_MAX_APPLICATIONS),
    )


@router.get("/{tenant_id}/usage", response_model=TenantUsageResponse)
async def get_tenant_usage(
    tenant_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    git: GitProvider = Depends(get_git_provider),
):
    """Get tenant resource usage and limits."""
    decide_tenant_access(user, tenant_id, mode="resource")

    repo = TenantRepository(db)
    tenant = await repo.get_by_id(tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    max_apis, max_apps = get_tenant_limits(tenant)

    api_count = 0
    app_count = 0
    try:
        apis = await git.list_apis(tenant_id)
        api_count = len(apis)
    except Exception:
        logger.warning("Failed to count APIs for tenant %s", tenant_id)
    try:
        apps = await keycloak_service.get_clients(tenant_id)
        app_count = sum(not is_personal_service_account(app) for app in apps)
    except Exception:
        logger.warning("Failed to count applications for tenant %s", tenant_id)

    return TenantUsageResponse(
        tenant_id=tenant_id,
        api_count=api_count,
        max_apis=max_apis,
        application_count=app_count,
        max_applications=max_apps,
    )


@router.get("", response_model=list[TenantResponse])
async def list_tenants(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """
    List tenants from database.

    - CPI Admin: See all tenants
    - Others: See only their own tenant
    """
    is_admin = Role.CPI_ADMIN in user.roles
    tenant_id = (
        decide_tenant_access(user, mode="global")
        if is_admin
        else decide_tenant_access(user, user.tenant_id, mode="resource")
    )
    try:
        repo = TenantRepository(db)
        tenants = await repo.list_for_user(tenant_id=tenant_id, is_admin=is_admin)

        return [_tenant_to_response(t) for t in tenants]

    except Exception as e:
        logger.error(f"Failed to list tenants: {e}")
        return []


@router.get("/{tenant_id}", response_model=TenantResponse)
async def get_tenant(tenant_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Get tenant by ID from database (cached, TTL 30s)."""
    # Check access
    decide_tenant_access(user, tenant_id, mode="resource")

    # Check cache first
    cache_key = f"tenant:{tenant_id}"
    cached = await tenant_cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        repo = TenantRepository(db)
        tenant = await repo.get_by_id(tenant_id)

        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found")

        response = _tenant_to_response(tenant)
        await tenant_cache.set(cache_key, response)
        return response

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get tenant {tenant_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve tenant")


@router.get("/{tenant_id}/provisioning-status", response_model=TenantProvisioningStatusResponse)
async def get_provisioning_status(
    tenant_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get tenant provisioning status."""
    decide_tenant_access(user, tenant_id, mode="resource")

    repo = TenantRepository(db)
    tenant = await repo.get_by_id(tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    return TenantProvisioningStatusResponse(
        tenant_id=tenant.id,
        provisioning_status=tenant.provisioning_status or "pending",
        provisioning_error=tenant.provisioning_error,
        provisioning_started_at=(
            tenant.provisioning_started_at.isoformat() if tenant.provisioning_started_at else None
        ),
        kc_group_id=tenant.kc_group_id,
        provisioning_attempts=tenant.provisioning_attempts or 0,
    )


@router.get("/{tenant_id}/export", response_model=TenantExportResponse)
async def export_tenant(
    tenant_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Export tenant configuration as a portable JSON archive (CAB-1474).

    Returns all tenant resources (APIs, contracts, consumers, plans,
    subscriptions, policies, skills, webhooks, MCP servers).
    Sensitive data (API keys, secrets) is excluded.

    Requires: tenant-admin (own tenant) or cpi-admin (any tenant).
    """
    # Access control: own tenant or admin
    decide_tenant_access(user, tenant_id, mode="resource")

    try:
        export_service = TenantExportService(db)
        archive = await export_service.export_tenant(tenant_id)

        # Emit audit event
        await kafka_service.emit_audit_event(
            tenant_id=tenant_id,
            action="export",
            resource_type="tenant",
            resource_id=tenant_id,
            user_id=user.id,
            details={"resource_counts": archive.metadata.resource_counts},
        )

        return archive

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to export tenant {tenant_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to export tenant configuration")


@router.post("/{tenant_id}/import", response_model=ImportResult)
async def import_tenant(
    tenant_id: str,
    request: TenantImportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Import tenant configuration from an export archive (CAB-1474).

    Restores APIs, contracts, consumers, plans, policies, skills,
    webhooks, and MCP servers. Subscriptions are skipped (API keys
    excluded from export for security).

    Conflict resolution modes:
    - skip (default): ignore existing resources
    - overwrite: replace existing resources
    - fail: abort on first conflict

    Set dry_run=true to validate without applying changes.
    Requires: cpi-admin only.
    """
    # CPI Admin only for import
    if Role.CPI_ADMIN not in user.roles:
        raise HTTPException(status_code=403, detail="Import requires cpi-admin role")
    decide_tenant_access(user, tenant_id, mode="resource")

    try:
        import_service = TenantImportService(db)
        result = await import_service.import_tenant(tenant_id, request)

        # Emit audit event
        await kafka_service.emit_audit_event(
            tenant_id=tenant_id,
            action="import",
            resource_type="tenant",
            resource_id=tenant_id,
            user_id=user.id,
            details={
                "dry_run": request.mode.dry_run,
                "conflict_resolution": request.mode.conflict_resolution,
                "created": result.created,
                "skipped": result.skipped,
                "errors": result.errors,
            },
        )

        if not result.success:
            raise HTTPException(
                status_code=409, detail={"message": "Import failed with conflicts", "result": result.model_dump()}
            )

        return result

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to import tenant {tenant_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to import tenant configuration")


@router.post("", response_model=TenantResponse)
@require_permission(Permission.TENANTS_CREATE)
async def create_tenant(
    tenant_data: TenantCreate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """
    Create a new tenant (CPI Admin only).

    This will:
    1. Create tenant in database with provisioning_status=PENDING
    2. Fire async provisioning saga (KC group + admin user + policy seed + Kafka events)
    3. Return immediately — poll provisioning-status for progress
    """
    tenant_id = tenant_data.name.lower().replace(" ", "-")
    # Reject non-ASCII input even if lowercasing maps it to an ASCII identifier.
    if not tenant_data.name.isascii() or not is_valid_new_tenant_id(tenant_id):
        raise HTTPException(status_code=422, detail="Invalid tenant identifier")
    decide_tenant_access(user, tenant_id, mode="resource")

    try:
        repo = TenantRepository(db)

        # Check if tenant already exists
        existing = await repo.get_by_id(tenant_id)
        if existing:
            # CAB-2196: an archived row with no kc_group_id is a failed-bootstrap
            # tombstone (DELETE archived a tenant that never finished provisioning).
            # Recreate is safe: hard-purge the old row then create fresh. Archived
            # rows that DID provision (kc_group_id set) stay 409 — those are real
            # decommissioned tenants and re-using the ID is a compliance concern.
            if existing.status == TenantStatus.ARCHIVED.value and existing.kc_group_id is None:
                await repo.delete(existing)
                await kafka_service.emit_audit_event(
                    tenant_id=tenant_id,
                    action="recreate-from-failed-bootstrap",
                    resource_type="tenant",
                    resource_id=tenant_id,
                    user_id=user.id,
                    details={"prev_provisioning_status": existing.provisioning_status},
                )
            else:
                raise HTTPException(status_code=409, detail=f"Tenant '{tenant_id}' already exists")

        # Create tenant in database with PENDING provisioning status
        tenant = Tenant(
            id=tenant_id,
            name=tenant_data.display_name,
            description=tenant_data.description,
            status=TenantStatus.ACTIVE.value,
            provisioning_status=TenantProvisioningStatus.PENDING.value,
            settings={"owner_email": tenant_data.owner_email},
        )

        tenant = await repo.create(tenant)

        # Emit Kafka event
        await kafka_service.publish(
            topic=Topics.TENANT_EVENTS,
            event_type="tenant-created",
            tenant_id=tenant_id,
            payload={
                "id": tenant_id,
                "name": tenant_data.name,
                "display_name": tenant_data.display_name,
                "owner_email": tenant_data.owner_email,
            },
            user_id=user.id,
        )

        # Emit audit event
        await kafka_service.emit_audit_event(
            tenant_id=tenant_id,
            action="create",
            resource_type="tenant",
            resource_id=tenant_id,
            user_id=user.id,
            details={"name": tenant_data.name},
        )

        logger.info(f"Created tenant {tenant_id} by {user.username}")

        # Fire async provisioning saga
        correlation_id = str(uuid.uuid4())
        asyncio.create_task(
            provision_tenant(
                tenant_id=tenant_id,
                owner_email=tenant_data.owner_email,
                display_name=tenant_data.display_name,
                correlation_id=correlation_id,
            )
        )

        return _tenant_to_response(tenant)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create tenant {tenant_data.name}: {e}")
        raise HTTPException(status_code=500, detail="Failed to create tenant")


@router.put("/{tenant_id}", response_model=TenantResponse)
@require_permission(Permission.TENANTS_UPDATE)
async def update_tenant(
    tenant_id: str,
    tenant_data: TenantUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update tenant in database"""
    decide_tenant_access(user, tenant_id, mode="resource")
    try:
        repo = TenantRepository(db)

        # Verify tenant exists
        tenant = await repo.get_by_id(tenant_id)
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found")

        # Build update dict
        updates = {k: v for k, v in tenant_data.model_dump().items() if v is not None}

        if not updates:
            return _tenant_to_response(tenant)

        # Apply updates
        if "display_name" in updates:
            tenant.name = updates["display_name"]
        if "description" in updates:
            tenant.description = updates["description"]

        settings_keys = {"owner_email", "max_apis", "max_applications"}
        settings_updates = {k: updates[k] for k in settings_keys if k in updates}
        if settings_updates:
            # A copy: SQLAlchemy does not see a change made in place on a JSON column.
            settings = dict(tenant.settings or {})
            settings.update(settings_updates)
            tenant.settings = settings

        tenant = await repo.update(tenant)

        # Invalidate cache
        await tenant_cache.delete(f"tenant:{tenant_id}")

        # Emit audit event
        await kafka_service.emit_audit_event(
            tenant_id=tenant_id,
            action="update",
            resource_type="tenant",
            resource_id=tenant_id,
            user_id=user.id,
            details=updates,
        )

        logger.info(f"Updated tenant {tenant_id} by {user.username}")

        return _tenant_to_response(tenant)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update tenant {tenant_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to update tenant")


@router.delete("/{tenant_id}")
@require_permission(Permission.TENANTS_DELETE)
async def delete_tenant(tenant_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """
    Delete tenant (CPI Admin only).

    Triggers async deprovisioning saga: disables policies, deletes KC group,
    emits namespace cleanup event, archives tenant.
    """
    decide_tenant_access(user, tenant_id, mode="resource")
    try:
        repo = TenantRepository(db)

        # Verify tenant exists
        tenant = await repo.get_by_id(tenant_id)
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found")

        # Emit audit event before deprovision
        await kafka_service.emit_audit_event(
            tenant_id=tenant_id,
            action="delete",
            resource_type="tenant",
            resource_id=tenant_id,
            user_id=user.id,
            details={"name": tenant.name},
        )

        logger.info(f"Triggering deprovisioning for tenant {tenant_id} by {user.username}")

        # Fire async deprovisioning saga
        correlation_id = str(uuid.uuid4())
        asyncio.create_task(
            deprovision_tenant(
                tenant_id=tenant_id,
                user_id=user.id,
                correlation_id=correlation_id,
            )
        )

        # Invalidate cache
        await tenant_cache.delete(f"tenant:{tenant_id}")

        return {"message": "Tenant deprovisioning started", "id": tenant_id}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete tenant {tenant_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete tenant")
