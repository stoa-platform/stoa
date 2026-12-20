"""Catalog Admin API Router - Admin endpoints for catalog sync operations (CAB-682).

Provides endpoints for managing the catalog cache synchronization.
These endpoints require admin role (cpi-admin or tenant-admin).
"""

import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth.dependencies import User, get_current_user
from ..auth.rbac import resolve_effective_tenant
from ..database import get_db as get_async_db
from ..models.catalog import APICatalog
from ..repositories.catalog import CatalogRepository
from ..schemas.catalog import (
    CatalogStatsResponse,
    SyncHistoryResponse,
    SyncStatusResponse,
    SyncTriggerResponse,
)
from ..services.api_lifecycle.portal_tags import strip_legacy_portal_publication_tags
from ..services.api_runtime_summary import load_api_runtime_deployment_summaries
from ..services.catalog_sync_service import CatalogSyncService, metadata_update_preserving_lifecycle
from ..services.git_provider import GitProvider, get_git_provider

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/admin/catalog", tags=["Catalog Admin"])


def _require_admin(user: User) -> None:
    """Require admin role for access."""
    if "cpi-admin" not in user.roles and "tenant-admin" not in user.roles:
        raise HTTPException(status_code=403, detail="Admin access required")


# ============================================================================
# Sync Operations
# ============================================================================


@router.post("/sync", response_model=SyncTriggerResponse)
async def trigger_catalog_sync(
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
    git: GitProvider = Depends(get_git_provider),
):
    """
    Trigger a full catalog synchronization from GitLab.

    This operation runs in the background and syncs all APIs from all tenants.
    Use GET /sync/status to check progress.

    Requires: cpi-admin or tenant-admin role
    """
    _require_admin(user)

    try:
        sync_service = CatalogSyncService(db, git)

        # Check if a sync is already running
        last_sync = await sync_service.get_last_sync_status()
        if last_sync and last_sync.status == "running":
            return SyncTriggerResponse(
                status="sync_already_running",
                message="A sync operation is already in progress",
                sync_id=last_sync.id,
            )

        # Launch sync in background
        async def run_sync():
            async for session in get_async_db():
                service = CatalogSyncService(session, git)
                await service.sync_all()

        background_tasks.add_task(run_sync)

        logger.info(f"Catalog sync triggered by user {user.id}")
        return SyncTriggerResponse(
            status="sync_started",
            message="Catalog sync triggered successfully",
        )

    except Exception as e:
        logger.error(f"Failed to trigger catalog sync: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to trigger sync: {e!s}")


@router.post("/sync/mcp-servers", response_model=SyncTriggerResponse)
async def trigger_mcp_servers_sync(
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
    tenant_id: str | None = Query(None, description="Sync specific tenant only"),
    git: GitProvider = Depends(get_git_provider),
):
    """
    Trigger MCP servers synchronization from GitLab.

    CAB-689: Syncs server.yaml files from Git to the mcp_servers table.
    Runs in the background.

    Requires: cpi-admin or tenant-admin role
    """
    _require_admin(user)
    if "cpi-admin" not in user.roles and (not user.tenant_id or tenant_id != user.tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    try:

        async def run_sync():
            async for session in get_async_db():
                service = CatalogSyncService(session, git)
                await service.sync_mcp_servers(tenant_id)

        background_tasks.add_task(run_sync)

        logger.info(f"MCP servers sync triggered by user {user.id}")
        return SyncTriggerResponse(
            status="sync_started",
            message=f"MCP servers sync triggered{f' for tenant {tenant_id}' if tenant_id else ''}",
        )

    except Exception as e:
        logger.error(f"Failed to trigger MCP servers sync: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to trigger sync: {e!s}")


@router.post(
    "/sync/tenant/{tenant_id}", response_model=SyncTriggerResponse, operation_id="admin_catalog_trigger_tenant_sync"
)
async def trigger_tenant_sync(
    tenant_id: str,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
    git: GitProvider = Depends(get_git_provider),
):
    """
    Trigger catalog synchronization for a specific tenant.

    Requires: cpi-admin or tenant-admin role
    """
    _require_admin(user)

    # Tenant-admins can only sync their own tenant
    if "cpi-admin" not in user.roles and user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    try:

        async def run_sync():
            async for session in get_async_db():
                service = CatalogSyncService(session, git)
                await service.sync_tenant(tenant_id)

        background_tasks.add_task(run_sync)

        logger.info(f"Tenant sync triggered for {tenant_id} by user {user.id}")
        return SyncTriggerResponse(
            status="sync_started",
            message=f"Catalog sync triggered for tenant {tenant_id}",
        )

    except Exception as e:
        logger.error(f"Failed to trigger tenant sync: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to trigger sync: {e!s}")


@router.get("/sync/status", response_model=SyncStatusResponse, operation_id="admin_catalog_get_sync_status")
async def get_sync_status(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
    git: GitProvider = Depends(get_git_provider),
):
    """
    Get the status of the last catalog sync operation.

    Returns information about the most recent sync including:
    - Sync type (full/tenant/api)
    - Status (running/success/failed)
    - Items synced count
    - Duration
    - Any errors encountered

    Requires: cpi-admin or tenant-admin role
    """
    _require_admin(user)

    try:
        sync_service = CatalogSyncService(db, git)
        last_sync = await sync_service.get_last_sync_status()

        if not last_sync:
            raise HTTPException(status_code=404, detail="No sync operations found")

        return SyncStatusResponse.from_db_model(last_sync)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get sync status: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get sync status: {e!s}")


@router.get("/sync/history", response_model=SyncHistoryResponse)
async def get_sync_history(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
    limit: int = Query(10, ge=1, le=100),
    git: GitProvider = Depends(get_git_provider),
):
    """
    Get the history of catalog sync operations.

    Returns the most recent sync operations ordered by start time.

    Requires: cpi-admin or tenant-admin role
    """
    _require_admin(user)

    try:
        sync_service = CatalogSyncService(db, git)
        syncs = await sync_service.get_sync_history(limit=limit)

        return SyncHistoryResponse(
            syncs=[SyncStatusResponse.from_db_model(s) for s in syncs],
            total=len(syncs),
        )

    except Exception as e:
        logger.error(f"Failed to get sync history: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get sync history: {e!s}")


# ============================================================================
# Catalog Stats
# ============================================================================


@router.get("/stats", response_model=CatalogStatsResponse)
async def get_catalog_stats(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
    git: GitProvider = Depends(get_git_provider),
):
    """
    Get statistics about the catalog cache.

    Returns counts of:
    - Total APIs
    - Published/unpublished APIs
    - APIs by tenant
    - APIs by category
    - Last sync information

    Requires: cpi-admin or tenant-admin role
    """
    _require_admin(user)

    try:
        repo = CatalogRepository(db)
        stats = await repo.get_stats()

        # Get last sync info
        sync_service = CatalogSyncService(db, git)
        last_sync = await sync_service.get_last_sync_status()

        return CatalogStatsResponse(
            total_apis=stats["total_apis"],
            published_apis=stats["published_apis"],
            unpublished_apis=stats["unpublished_apis"],
            by_tenant=stats["by_tenant"],
            by_category=stats["by_category"],
            last_sync=SyncStatusResponse.from_db_model(last_sync) if last_sync else None,
        )

    except Exception as e:
        logger.error(f"Failed to get catalog stats: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get catalog stats: {e!s}")


# ============================================================================
# Cache Invalidation (for manual refresh)
# ============================================================================


@router.delete("/cache")
async def invalidate_cache(
    user: User = Depends(get_current_user),
):
    """
    Invalidate the in-memory API cache (if any).

    Note: This endpoint is maintained for backwards compatibility.
    With the new PostgreSQL-based cache, the sync endpoints should be used instead.

    Requires: cpi-admin role
    """
    if "cpi-admin" not in user.roles:
        raise HTTPException(status_code=403, detail="Platform admin access required")

    logger.info(f"Cache invalidation requested by user {user.id}")
    return {"status": "ok", "message": "Cache invalidated. Use POST /sync to refresh data from GitLab."}


# ============================================================================
# Direct Catalog Seed (offline mode — bypasses GitLab)
# ============================================================================


class CatalogSeedAPIEntry(BaseModel):
    """Single API entry for direct catalog seeding."""

    name: str
    display_name: str
    version: str = "1.0.0"
    description: str = ""
    backend_url: str = ""
    tags: list[str] = []
    category: str | None = None
    openapi_spec: str | None = None  # JSON string


class CatalogSeedRequest(BaseModel):
    """Request to seed APIs directly into catalog (bypasses GitLab)."""

    tenant_id: str
    apis: list[CatalogSeedAPIEntry]


class CatalogSeedResponse(BaseModel):
    """Response from catalog seed operation."""

    seeded: int
    failed: int
    results: dict


@router.post("/seed")
async def seed_catalog_directly(
    data: CatalogSeedRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """
    Seed APIs directly into the catalog cache (bypasses GitLab).

    Use this when GitLab is not connected (e.g., demo environments,
    local development). Inserts or updates entries in the api_catalog table.

    Requires: cpi-admin role
    """
    if "cpi-admin" not in user.roles:
        raise HTTPException(status_code=403, detail="Platform admin access required")

    seeded = 0
    failed = 0
    results = {}

    from .apis import _slugify

    for api_entry in data.apis:
        api_id = _slugify(api_entry.name)
        tags, ignored_portal_tags = strip_legacy_portal_publication_tags(api_entry.tags)
        if ignored_portal_tags:
            logger.warning(
                "catalog_admin.portal_publication_tags_ignored",
                extra={
                    "tenant_id": data.tenant_id,
                    "api_id": api_id,
                    "ignored_tags": ignored_portal_tags,
                },
            )

        # Build metadata dict (same shape as GitLab api.yaml)
        api_metadata = {
            "name": api_entry.name,
            "display_name": api_entry.display_name,
            "version": api_entry.version,
            "description": api_entry.description,
            "backend_url": api_entry.backend_url,
            "tags": tags,
            "status": "active",
            "deployments": {"dev": True, "staging": False},
        }

        # Parse openapi_spec from JSON string if provided
        openapi_spec = None
        if api_entry.openapi_spec:
            try:
                openapi_spec = json.loads(api_entry.openapi_spec)
            except (json.JSONDecodeError, TypeError):
                openapi_spec = None

        try:
            stmt = (
                insert(APICatalog)
                .values(
                    tenant_id=data.tenant_id,
                    api_id=api_id,
                    api_name=api_entry.display_name,
                    version=api_entry.version,
                    status="active",
                    category=api_entry.category,
                    tags=tags,
                    portal_published=False,
                    api_metadata=api_metadata,
                    openapi_spec=openapi_spec,
                    git_path=None,
                    git_commit_sha=None,
                    synced_at=datetime.now(UTC),
                    deleted_at=None,
                )
                .on_conflict_do_update(
                    index_elements=["tenant_id", "api_id"],
                    index_where=APICatalog.deleted_at.is_(None),
                    set_={
                        "api_name": api_entry.display_name,
                        "version": api_entry.version,
                        "status": "active",
                        "category": api_entry.category,
                        "tags": tags,
                        APICatalog.api_metadata: metadata_update_preserving_lifecycle(api_metadata),
                        "openapi_spec": openapi_spec,
                        "synced_at": datetime.now(UTC),
                        "deleted_at": None,
                    },
                )
            )
            await db.execute(stmt)
            seeded += 1
            results[api_id] = "seeded"
        except Exception as e:
            logger.error(f"Failed to seed API {api_id}: {e}")
            failed += 1
            results[api_id] = f"failed: {str(e)[:100]}"

    await db.commit()

    logger.info(f"Catalog seed by {user.username}: {seeded} seeded, {failed} failed (tenant: {data.tenant_id})")

    return CatalogSeedResponse(seeded=seeded, failed=failed, results=results)


# ============================================================================
# Audience Governance (CAB-1323 Phase 3)
# ============================================================================


class AudienceUpdateRequest(BaseModel):
    """Request to update an API's audience visibility level."""

    audience: str  # "public" | "internal" | "partner"


class AudienceUpdateResponse(BaseModel):
    """Response after updating an API's audience."""

    api_id: str
    tenant_id: str
    audience: str
    updated_by: str


@router.patch("/{tenant_id}/{api_id}/audience", response_model=AudienceUpdateResponse)
async def update_api_audience(
    tenant_id: str,
    api_id: str,
    payload: AudienceUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """
    Update the audience visibility level for an API.

    Valid audiences: public, internal, partner.
    Requires: cpi-admin (any tenant) or tenant-admin (own tenant only).
    """
    _require_admin(user)

    # Tenant-admin scoped to own tenant
    if "cpi-admin" not in user.roles and user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    valid_audiences = {"public", "internal", "partner"}
    if payload.audience not in valid_audiences:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid audience '{payload.audience}'. Must be one of: {', '.join(sorted(valid_audiences))}",
        )

    repo = CatalogRepository(db)
    api = await repo.get_api_by_id(tenant_id, api_id)
    if not api:
        raise HTTPException(status_code=404, detail=f"API '{api_id}' not found in tenant '{tenant_id}'")

    api.audience = payload.audience
    await db.commit()

    logger.info(f"Audience updated for {tenant_id}/{api_id} to '{payload.audience}' by {user.username}")

    return AudienceUpdateResponse(
        api_id=api_id,
        tenant_id=tenant_id,
        audience=payload.audience,
        updated_by=user.username,
    )


# ============================================================================
# Cross-Tenant API Listing (Admin)
# ============================================================================


class AdminAPIRuntimeDeploymentSummary(BaseModel):
    environment: str
    status: str
    gateway_count: int = 0
    synced_count: int = 0
    error_count: int = 0
    pending_count: int = 0
    drifted_count: int = 0
    latest_error: str | None = None
    last_sync_success: datetime | None = None
    gateway_names: list[str] = Field(default_factory=list)


class AdminAPIResponse(BaseModel):
    """API response for cross-tenant admin listing."""

    id: str
    tenant_id: str
    name: str
    display_name: str
    version: str
    description: str
    status: str = "draft"
    tags: list[str] = []
    runtime_deployments: list[AdminAPIRuntimeDeploymentSummary] = Field(default_factory=list)


class AdminAPIPaginatedResponse(BaseModel):
    items: list[AdminAPIResponse]
    total: int
    page: int
    page_size: int


@router.get("/apis", response_model=AdminAPIPaginatedResponse)
async def list_all_apis(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    tenant_id: str | None = Query(default=None, description="Filter by tenant (omit for all)"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """List APIs across all tenants (admin only).

    Pass tenant_id to filter by a specific tenant, or omit for cross-tenant view.
    """
    _require_admin(user)
    tenant_id = resolve_effective_tenant(user, tenant_id)

    repo = CatalogRepository(db)
    apis, total = await repo.get_portal_apis(
        tenant_id=tenant_id,
        include_unpublished=True,
        page=page,
        page_size=page_size,
    )
    runtime_summaries = await load_api_runtime_deployment_summaries(db, [api.id for api in apis])
    items = [
        AdminAPIResponse(
            id=api.api_id,
            tenant_id=api.tenant_id,
            name=api.api_id,
            display_name=(api.api_metadata or {}).get("display_name") or api.api_name or api.api_id,
            version=api.version or "1.0.0",
            description=(api.api_metadata or {}).get("description", ""),
            status=api.status or "draft",
            tags=api.tags or [],
            runtime_deployments=runtime_summaries.get(api.id, []),
        )
        for api in apis
    ]
    return AdminAPIPaginatedResponse(items=items, total=total, page=page, page_size=page_size)
