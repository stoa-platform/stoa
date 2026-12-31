"""Applications router - Consumer applications management via Keycloak"""

import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import Permission, User, get_current_user, require_permission, require_tenant_access
from ..config import settings
from ..database import get_db
from ..models.subscription import Subscription, SubscriptionStatus
from ..repositories.subscription import SubscriptionConflict, SubscriptionRepository
from ..repositories.tenant import TenantRepository
from ..schemas.pagination import PaginatedResponse
from ..services.api_key import APIKeyService
from ..services.keycloak_service import client_belongs_to_tenant, is_personal_service_account, keycloak_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/tenants/{tenant_id}/applications", tags=["Applications"])


def _demo_mode_enabled(request: Request) -> bool:
    return (
        bool(getattr(settings, "STOA_DISABLE_AUTH", False)) and request.headers.get("x-demo-mode", "").lower() == "true"
    )


def _demo_app_id(tenant_id: str, app_name: str) -> str:
    return f"demo-{tenant_id}-{app_name}"


def _demo_application_response(
    tenant_id: str, app_name: str, display_name: str, description: str = ""
) -> "AdminApplicationResponse":
    now = datetime.now(UTC).isoformat()
    return AdminApplicationResponse(
        id=_demo_app_id(tenant_id, app_name),
        tenant_id=tenant_id,
        name=app_name,
        display_name=display_name,
        description=description,
        client_id=_demo_app_id(tenant_id, app_name),
        api_subscriptions=[],
        environment="development",
        security_profile="demo_api_key",
        created_at=now,
        updated_at=now,
    )


class ApplicationCreate(BaseModel):
    name: str
    display_name: str
    description: str = ""
    redirect_uris: list[str] = []
    api_subscriptions: list[str] = []


class AdminApplicationResponse(BaseModel):
    """Admin tenant-scoped application view (disambiguated from portal_applications.ApplicationResponse).

    Renamed from ``ApplicationResponse`` — CAB-2159 BUG-1. The portal router owns the
    canonical ``ApplicationResponse`` schema name so the UI can import
    ``Schemas['ApplicationResponse']`` without the Pydantic namespace prefix.
    """

    id: str
    tenant_id: str
    name: str
    display_name: str
    description: str
    client_id: str
    status: str = "active"
    api_subscriptions: list[str] = []
    environment: str = "development"
    security_profile: str = "oauth2_confidential"
    created_at: str
    updated_at: str


class ApplicationCredentials(BaseModel):
    client_id: str
    client_secret: str


def _attr_str(attrs: dict, key: str, default: str = "") -> str:
    """Extract a string value from Keycloak attributes (may be a list)."""
    val = attrs.get(key, [default])
    return val[0] if isinstance(val, list) else val


def _kc_client_to_response(client: dict, tenant_id: str) -> AdminApplicationResponse:
    """Convert a Keycloak client dict to AdminApplicationResponse."""
    attrs = client.get("attributes", {})
    subs_raw = attrs.get("api_subscriptions", ["[]"])
    subs_val = subs_raw[0] if isinstance(subs_raw, list) else subs_raw
    return AdminApplicationResponse(
        id=client["id"],
        tenant_id=tenant_id,
        name=client.get("clientId", "").removeprefix(f"{tenant_id}-"),
        display_name=client.get("name", client.get("clientId", "")),
        description=client.get("description", ""),
        client_id=client.get("clientId", ""),
        status="active" if client.get("enabled", True) else "disabled",
        api_subscriptions=json.loads(subs_val),
        environment=_attr_str(attrs, "environment", "development"),
        security_profile=_attr_str(attrs, "security_profile", "oauth2_confidential"),
        created_at=_attr_str(attrs, "created_at"),
        updated_at=_attr_str(attrs, "updated_at"),
    )


async def _list_tenant_applications(tenant_id: str) -> list[dict]:
    """List the KC clients of a tenant, without the personal service accounts of its users."""
    clients = await keycloak_service.get_clients(tenant_id)
    return [c for c in clients if not is_personal_service_account(c)]


async def _get_tenant_client(app_id: str, tenant_id: str) -> dict:
    """Get a KC client by UUID, verify tenant ownership, or raise 404."""
    client = await keycloak_service.get_client_by_id(app_id)
    if not client or not client_belongs_to_tenant(client, tenant_id) or is_personal_service_account(client):
        raise HTTPException(status_code=404, detail="Application not found")
    return client


@router.get("", response_model=PaginatedResponse[AdminApplicationResponse], operation_id="tenant_list_applications")
@require_tenant_access
async def list_applications(
    tenant_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
):
    """List all applications for a tenant (paginated)."""
    clients = await _list_tenant_applications(tenant_id)
    items = [_kc_client_to_response(c, tenant_id) for c in clients]
    total = len(items)
    start = (page - 1) * page_size
    end = start + page_size
    return PaginatedResponse(items=items[start:end], total=total, page=page, page_size=page_size)


@router.get("/{app_id}", response_model=AdminApplicationResponse, operation_id="tenant_get_application")
@require_tenant_access
async def get_application(tenant_id: str, app_id: str, user: User = Depends(get_current_user)):
    """Get application by ID."""
    client = await _get_tenant_client(app_id, tenant_id)
    return _kc_client_to_response(client, tenant_id)


@router.post("", response_model=AdminApplicationResponse, status_code=201, operation_id="tenant_create_application")
@require_permission(Permission.APPS_CREATE)
@require_tenant_access
async def create_application(
    tenant_id: str,
    app: ApplicationCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new application (Keycloak client)."""
    if _demo_mode_enabled(request):
        return _demo_application_response(tenant_id, app.name, app.display_name, app.description)

    # Check tenant application limit (CAB-1549)
    from ..routers.tenants import get_tenant_limits

    repo = TenantRepository(db)
    tenant = await repo.get_by_id(tenant_id)
    if tenant:
        _, max_apps = get_tenant_limits(tenant)
        current_apps = await _list_tenant_applications(tenant_id)
        if len(current_apps) >= max_apps:
            raise HTTPException(status_code=429, detail=f"Application limit reached ({max_apps})")

    result = await keycloak_service.create_client(
        tenant_id=tenant_id,
        name=app.name,
        display_name=app.display_name,
        redirect_uris=app.redirect_uris,
        description=app.description,
    )
    now = datetime.now(UTC).isoformat()
    # Store extra attributes
    await keycloak_service.update_client(
        result["id"],
        {
            "attributes": {
                "tenant_id": tenant_id,
                "api_subscriptions": json.dumps(app.api_subscriptions),
                "created_at": now,
                "updated_at": now,
            }
        },
    )
    client = await keycloak_service.get_client_by_id(result["id"])
    return _kc_client_to_response(client, tenant_id)


@router.put("/{app_id}", response_model=AdminApplicationResponse, operation_id="tenant_update_application")
@require_permission(Permission.APPS_UPDATE)
@require_tenant_access
async def update_application(
    tenant_id: str, app_id: str, app: ApplicationCreate, user: User = Depends(get_current_user)
):
    """Update application."""
    client = await _get_tenant_client(app_id, tenant_id)
    now = datetime.now(UTC).isoformat()
    attrs = client.get("attributes", {})
    attrs["updated_at"] = now
    await keycloak_service.update_client(
        app_id,
        {
            "name": app.display_name,
            "description": app.description,
            "redirectUris": app.redirect_uris,
            "attributes": attrs,
        },
    )
    updated = await keycloak_service.get_client_by_id(app_id)
    return _kc_client_to_response(updated, tenant_id)


@router.delete("/{app_id}", status_code=204, operation_id="tenant_delete_application")
@require_permission(Permission.APPS_DELETE)
@require_tenant_access
async def delete_application(tenant_id: str, app_id: str, user: User = Depends(get_current_user)):
    """Delete application."""
    await _get_tenant_client(app_id, tenant_id)
    await keycloak_service.delete_client(app_id)


@router.post(
    "/{app_id}/regenerate-secret", response_model=ApplicationCredentials, operation_id="tenant_regenerate_secret"
)
@require_permission(Permission.APPS_UPDATE)
@require_tenant_access
async def regenerate_secret(tenant_id: str, app_id: str, user: User = Depends(get_current_user)):
    """Regenerate application client secret."""
    client = await _get_tenant_client(app_id, tenant_id)
    new_secret = await keycloak_service.regenerate_client_secret(app_id)
    return ApplicationCredentials(
        client_id=client.get("clientId", ""),
        client_secret=new_secret,
    )


@router.post("/{app_id}/subscribe/{api_id}")
@require_permission(Permission.APPS_UPDATE)
@require_tenant_access
async def subscribe_to_api(
    tenant_id: str,
    app_id: str,
    api_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Subscribe application to an API."""
    repo = SubscriptionRepository(db)
    try:
        await repo.lock_api(tenant_id, api_id)
    except SubscriptionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if _demo_mode_enabled(request) and app_id.startswith(f"demo-{tenant_id}-"):
        api_key, api_key_hash, api_key_prefix = APIKeyService.generate_key()
        application_name = app_id.removeprefix(f"demo-{tenant_id}-")
        subscription = Subscription(
            application_id=app_id,
            application_name=application_name,
            subscriber_id=user.id,
            subscriber_email=user.email,
            api_id=api_id,
            api_name=api_id,
            api_version="1.0",
            tenant_id=tenant_id,
            plan_name="demo",
            api_key_hash=api_key_hash,
            api_key_prefix=api_key_prefix,
            status=SubscriptionStatus.ACTIVE,
            approved_by="system:demo-smoke",
        )
        subscription = await repo.create(subscription)
        await db.commit()
        return {
            "id": str(subscription.id),
            "subscription_id": str(subscription.id),
            "api_key": api_key,
            "api_key_prefix": api_key_prefix,
            "status": subscription.status.value,
            "message": f"Demo application subscribed to API {api_id}",
        }

    client = await _get_tenant_client(app_id, tenant_id)
    attrs = client.get("attributes", {})
    subs_raw = attrs.get("api_subscriptions", ["[]"])
    subs_val = subs_raw[0] if isinstance(subs_raw, list) else subs_raw
    subs = json.loads(subs_val)
    if api_id in subs:
        raise HTTPException(status_code=409, detail="Already subscribed")
    subs.append(api_id)
    attrs["api_subscriptions"] = json.dumps(subs)
    await keycloak_service.update_client(app_id, {"attributes": attrs})

    if request.headers.get("x-demo-mode", "").lower() == "true":
        api_key, api_key_hash, api_key_prefix = APIKeyService.generate_key()
        subscription = Subscription(
            application_id=app_id,
            application_name=client.get("name") or client.get("clientId") or app_id,
            subscriber_id=user.id,
            subscriber_email=user.email,
            api_id=api_id,
            api_name=api_id,
            api_version="1.0",
            tenant_id=tenant_id,
            plan_name="demo",
            api_key_hash=api_key_hash,
            api_key_prefix=api_key_prefix,
            status=SubscriptionStatus.ACTIVE,
            approved_by="system:demo-smoke",
        )
        subscription = await repo.create(subscription)
        await db.commit()
        return {
            "id": str(subscription.id),
            "subscription_id": str(subscription.id),
            "api_key": api_key,
            "api_key_prefix": api_key_prefix,
            "status": subscription.status.value,
            "message": f"Application subscribed to API {api_id}",
        }

    return {"message": f"Application subscribed to API {api_id}"}


@router.delete("/{app_id}/subscribe/{api_id}")
@require_permission(Permission.APPS_UPDATE)
@require_tenant_access
async def unsubscribe_from_api(tenant_id: str, app_id: str, api_id: str, user: User = Depends(get_current_user)):
    """Unsubscribe application from an API."""
    client = await _get_tenant_client(app_id, tenant_id)
    attrs = client.get("attributes", {})
    subs_raw = attrs.get("api_subscriptions", ["[]"])
    subs_val = subs_raw[0] if isinstance(subs_raw, list) else subs_raw
    subs = json.loads(subs_val)
    if api_id not in subs:
        raise HTTPException(status_code=404, detail="Not subscribed to this API")
    subs.remove(api_id)
    attrs["api_subscriptions"] = json.dumps(subs)
    await keycloak_service.update_client(app_id, {"attributes": attrs})
    return {"message": f"Application unsubscribed from API {api_id}"}
