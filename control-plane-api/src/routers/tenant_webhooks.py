"""Tenant Webhooks router - Subscription event notification endpoints (CAB-315)

This router provides CRUD operations for tenant webhook configurations
and delivery history endpoints.
"""
import logging
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import User, get_current_user
from src.auth.rbac import ensure_tenant, require_role
from src.database import get_db
from src.models.webhook import TenantWebhook, WebhookEventType
from src.schemas.webhook import (
    EventTypeInfo,
    EventTypesResponse,
    WebhookCreate,
    WebhookDeliveryListResponse,
    WebhookDeliveryResponse,
    WebhookListResponse,
    WebhookResponse,
    WebhookTestRequest,
    WebhookTestResponse,
    WebhookUpdate,
)
from src.services.outbound_url import UnsafeOutboundURLError, public_client
from src.services.webhook_service import INVALID_URL_MESSAGE, WebhookService

logger = logging.getLogger(__name__)

# Any member of the tenant can read; only its administrators can change or send.
router = APIRouter(
    prefix="/tenants/{tenant_id}/webhooks", tags=["Tenant Webhooks"], dependencies=[Depends(ensure_tenant)]
)
_WEBHOOK_ADMIN_ROLES = ["cpi-admin", "tenant-admin"]
_require_webhook_admin = require_role(_WEBHOOK_ADMIN_ROLES)
_MASK = "***"


async def _get_tenant_webhook(service: WebhookService, tenant_id: str, webhook_id: UUID) -> TenantWebhook:
    """Return a webhook of this tenant. One that belongs to another tenant is a 404 as well."""
    webhook = await service.get_webhook(webhook_id)
    if not webhook or webhook.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return webhook


def _webhook_to_response(webhook) -> WebhookResponse:
    """Convert webhook model to response schema"""
    return WebhookResponse(
        id=webhook.id,
        tenant_id=webhook.tenant_id,
        name=webhook.name,
        url=webhook.url,
        events=webhook.events,
        has_secret=bool(webhook.secret),
        headers=webhook.headers,
        enabled=webhook.enabled,
        created_at=webhook.created_at,
        updated_at=webhook.updated_at,
        created_by=webhook.created_by,
    )


def _delivery_to_response(delivery) -> WebhookDeliveryResponse:
    """Convert delivery model to response schema"""
    return WebhookDeliveryResponse(
        id=delivery.id,
        webhook_id=delivery.webhook_id,
        subscription_id=delivery.subscription_id,
        event_type=delivery.event_type,
        payload=delivery.payload,
        status=delivery.status,
        attempt_count=delivery.attempt_count,
        max_attempts=delivery.max_attempts,
        response_status_code=delivery.response_status_code,
        response_body=delivery.response_body,
        error_message=delivery.error_message,
        created_at=delivery.created_at,
        last_attempt_at=delivery.last_attempt_at,
        next_retry_at=delivery.next_retry_at,
        delivered_at=delivery.delivered_at,
    )


def _masked_url(url: str) -> str:
    """Keep the scheme and the host only."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return _MASK
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}/{_MASK}"


def _webhook_for_reader(webhook, user: User) -> WebhookResponse:
    """Return the summary of a webhook, with its settings for administrators only."""
    response = _webhook_to_response(webhook)
    if any(role in user.roles for role in _WEBHOOK_ADMIN_ROLES):
        return response
    headers = dict.fromkeys(response.headers, _MASK) if response.headers else response.headers
    return response.model_copy(update={"url": _masked_url(response.url), "headers": headers})


# ============ Event Types Info ============

@router.get("/events", response_model=EventTypesResponse)
async def list_event_types(tenant_id: str):
    """
    List all available webhook event types with descriptions and payload examples.
    """
    events = [
        EventTypeInfo(
            event=WebhookEventType.SUBSCRIPTION_CREATED.value,
            description="Triggered when a new subscription request is created",
            payload_example={
                "event": "subscription.created",
                "timestamp": "2026-01-09T12:00:00Z",
                "data": {
                    "subscription_id": "sub-123",
                    "application_id": "app-456",
                    "application_name": "My App",
                    "api_id": "api-789",
                    "api_name": "Weather API",
                    "tenant_id": "acme",
                    "subscriber_id": "user-001",
                    "subscriber_email": "alice@example.com",
                    "status": "pending",
                }
            }
        ),
        EventTypeInfo(
            event=WebhookEventType.SUBSCRIPTION_APPROVED.value,
            description="Triggered when a subscription is approved by an admin",
            payload_example={
                "event": "subscription.approved",
                "timestamp": "2026-01-09T12:00:00Z",
                "data": {
                    "subscription_id": "sub-123",
                    "application_id": "app-456",
                    "application_name": "My App",
                    "api_id": "api-789",
                    "api_name": "Weather API",
                    "tenant_id": "acme",
                    "subscriber_id": "user-001",
                    "subscriber_email": "alice@example.com",
                    "status": "active",
                    "approved_by": "admin-001",
                    "approved_at": "2026-01-09T12:00:00Z",
                }
            }
        ),
        EventTypeInfo(
            event=WebhookEventType.SUBSCRIPTION_REVOKED.value,
            description="Triggered when a subscription is revoked",
            payload_example={
                "event": "subscription.revoked",
                "timestamp": "2026-01-09T12:00:00Z",
                "data": {
                    "subscription_id": "sub-123",
                    "application_id": "app-456",
                    "application_name": "My App",
                    "api_id": "api-789",
                    "api_name": "Weather API",
                    "tenant_id": "acme",
                    "subscriber_id": "user-001",
                    "subscriber_email": "alice@example.com",
                    "status": "revoked",
                    "revoked_by": "admin-001",
                    "revoked_at": "2026-01-09T12:00:00Z",
                    "reason": "Policy violation",
                }
            }
        ),
        EventTypeInfo(
            event=WebhookEventType.SUBSCRIPTION_KEY_ROTATED.value,
            description="Triggered when an API key is rotated",
            payload_example={
                "event": "subscription.key_rotated",
                "timestamp": "2026-01-09T12:00:00Z",
                "data": {
                    "subscription_id": "sub-123",
                    "application_id": "app-456",
                    "application_name": "My App",
                    "api_id": "api-789",
                    "api_name": "Weather API",
                    "tenant_id": "acme",
                    "subscriber_id": "user-001",
                    "subscriber_email": "alice@example.com",
                    "status": "active",
                    "rotation_count": 2,
                    "last_rotated_at": "2026-01-09T12:00:00Z",
                    "grace_period_expires_at": "2026-01-10T12:00:00Z",
                    "grace_period_hours": 24,
                }
            }
        ),
        EventTypeInfo(
            event=WebhookEventType.SUBSCRIPTION_EXPIRED.value,
            description="Triggered when a subscription expires",
            payload_example={
                "event": "subscription.expired",
                "timestamp": "2026-01-09T12:00:00Z",
                "data": {
                    "subscription_id": "sub-123",
                    "application_id": "app-456",
                    "application_name": "My App",
                    "api_id": "api-789",
                    "api_name": "Weather API",
                    "tenant_id": "acme",
                    "subscriber_id": "user-001",
                    "subscriber_email": "alice@example.com",
                    "status": "expired",
                }
            }
        ),
    ]
    return EventTypesResponse(events=events)


# ============ Webhook CRUD ============

@router.post("", response_model=WebhookResponse, status_code=201)
async def create_webhook(
    tenant_id: str,
    webhook_data: WebhookCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_webhook_admin),
):
    """
    Create a new webhook configuration for a tenant.

    Requires tenant-admin or cpi-admin role.
    """
    service = WebhookService(db)

    try:
        webhook = await service.create_webhook(
            tenant_id=tenant_id,
            name=webhook_data.name,
            url=webhook_data.url,
            events=webhook_data.events,
            secret=webhook_data.secret,
            headers=webhook_data.headers,
            created_by=current_user.id,
        )
        await db.commit()
        logger.info(f"Created webhook {webhook.id} for tenant {tenant_id} by {current_user.id}")
        return _webhook_to_response(webhook)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("", response_model=WebhookListResponse)
async def list_webhooks(
    tenant_id: str,
    enabled_only: bool = Query(False, description="Only return enabled webhooks"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    List all webhooks for a tenant.
    """
    service = WebhookService(db)
    webhooks = await service.list_webhooks(tenant_id, enabled_only=enabled_only)

    return WebhookListResponse(
        items=[_webhook_for_reader(w, current_user) for w in webhooks],
        total=len(webhooks),
    )


@router.get("/{webhook_id}", response_model=WebhookResponse)
async def get_webhook(
    tenant_id: str,
    webhook_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get a specific webhook configuration.
    """
    service = WebhookService(db)
    webhook = await _get_tenant_webhook(service, tenant_id, webhook_id)

    return _webhook_for_reader(webhook, current_user)


@router.patch("/{webhook_id}", response_model=WebhookResponse)
async def update_webhook(
    tenant_id: str,
    webhook_id: UUID,
    webhook_data: WebhookUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_webhook_admin),
):
    """
    Update a webhook configuration.
    """
    service = WebhookService(db)
    await _get_tenant_webhook(service, tenant_id, webhook_id)

    try:
        updated = await service.update_webhook(
            webhook_id=webhook_id,
            name=webhook_data.name,
            url=webhook_data.url,
            events=webhook_data.events,
            secret=webhook_data.secret,
            headers=webhook_data.headers,
            enabled=webhook_data.enabled,
        )
        await db.commit()
        logger.info(f"Updated webhook {webhook_id} by {current_user.id}")
        return _webhook_to_response(updated)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{webhook_id}", status_code=204)
async def delete_webhook(
    tenant_id: str,
    webhook_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_webhook_admin),
):
    """
    Delete a webhook configuration.
    """
    service = WebhookService(db)
    await _get_tenant_webhook(service, tenant_id, webhook_id)

    await service.delete_webhook(webhook_id)
    await db.commit()
    logger.info(f"Deleted webhook {webhook_id} by {current_user.id}")


# ============ Delivery History ============

@router.get("/{webhook_id}/deliveries", response_model=WebhookDeliveryListResponse)
async def list_deliveries(
    tenant_id: str,
    webhook_id: UUID,
    limit: int = Query(50, ge=1, le=200, description="Max number of deliveries to return"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get delivery history for a webhook.
    """
    service = WebhookService(db)
    await _get_tenant_webhook(service, tenant_id, webhook_id)

    deliveries = await service.get_delivery_history(webhook_id, limit=limit)

    return WebhookDeliveryListResponse(
        items=[_delivery_to_response(d) for d in deliveries],
        total=len(deliveries),
    )


@router.post("/{webhook_id}/deliveries/{delivery_id}/retry", response_model=WebhookDeliveryResponse)
async def retry_delivery(
    tenant_id: str,
    webhook_id: UUID,
    delivery_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_webhook_admin),
):
    """
    Manually retry a failed webhook delivery.
    """
    service = WebhookService(db)
    await _get_tenant_webhook(service, tenant_id, webhook_id)

    try:
        delivery = await service.retry_delivery(delivery_id, webhook_id)
        if not delivery:
            raise HTTPException(status_code=404, detail="Delivery not found")

        await db.commit()
        logger.info(f"Retrying delivery {delivery_id} by {current_user.id}")
        return _delivery_to_response(delivery)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ============ Test Webhook ============

@router.post("/{webhook_id}/test", response_model=WebhookTestResponse)
async def test_webhook(
    tenant_id: str,
    webhook_id: UUID,
    test_data: WebhookTestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_webhook_admin),
):
    """
    Send a test event to a webhook to verify it's working.
    """
    import hashlib
    import hmac
    import json
    from datetime import datetime
    from uuid import uuid4

    import httpx

    service = WebhookService(db)
    webhook = await _get_tenant_webhook(service, tenant_id, webhook_id)

    # Build test payload
    payload = {
        "event": test_data.event_type,
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "test": True,
        "data": {
            "subscription_id": str(uuid4()),
            "application_id": "test-app-123",
            "application_name": "Test Application",
            "api_id": "test-api-456",
            "api_name": "Test API",
            "tenant_id": tenant_id,
            "subscriber_id": current_user.id,
            "subscriber_email": current_user.email,
            "status": "active",
        }
    }

    # Build headers
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "STOA-Webhook/1.0",
        "X-Webhook-Event": test_data.event_type,
        "X-Webhook-Delivery": str(uuid4()),
        "X-Webhook-Test": "true",
    }

    signature_header = None
    if webhook.secret:
        payload_bytes = json.dumps(payload, sort_keys=True).encode('utf-8')
        signature = hmac.new(
            webhook.secret.encode('utf-8'),
            payload_bytes,
            hashlib.sha256
        ).hexdigest()
        signature_header = f"sha256={signature}"
        headers["X-Webhook-Signature"] = signature_header

    if webhook.headers:
        headers.update(webhook.headers)

    # Send test request
    try:
        async with public_client(10.0) as client:
            response = await client.post(
                webhook.url,
                json=payload,
                headers=headers,
            )

            success = 200 <= response.status_code < 300
            logger.info(f"Test webhook {webhook_id}: status={response.status_code} success={success}")

            return WebhookTestResponse(
                success=success,
                status_code=response.status_code,
                response_body=response.text[:2000] if response.text else None,
                error=None if success else f"HTTP {response.status_code}",
                signature_header=signature_header,
            )

    except UnsafeOutboundURLError:
        return WebhookTestResponse(
            success=False,
            status_code=None,
            response_body=None,
            error=INVALID_URL_MESSAGE,
            signature_header=signature_header,
        )

    except httpx.TimeoutException:
        return WebhookTestResponse(
            success=False,
            status_code=None,
            response_body=None,
            error="Request timed out after 10 seconds",
            signature_header=signature_header,
        )

    except httpx.RequestError as e:
        return WebhookTestResponse(
            success=False,
            status_code=None,
            response_body=None,
            error=f"Request failed: {e!s}",
            signature_header=signature_header,
        )
