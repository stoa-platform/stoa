"""Webhook service for subscription event notifications (CAB-315)

This service handles:
1. Webhook configuration management per tenant
2. Event dispatching to registered webhooks
3. Retry logic with exponential backoff
4. HMAC signature generation for payload verification
"""

import asyncio
import hashlib
import hmac
import json
import logging
from collections.abc import Coroutine
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.subscription import Subscription
from src.models.webhook import (
    TenantWebhook,
    WebhookDelivery,
    WebhookDeliveryStatus,
    WebhookEventType,
)
from src.services.kafka_service import Topics, kafka_service
from src.services.outbound_url import UnresolvedHostError, UnsafeOutboundURLError, public_client

logger = logging.getLogger(__name__)

# Retry configuration
MAX_RETRY_ATTEMPTS = 5
RETRY_DELAYS = [60, 300, 900, 3600, 7200]  # 1min, 5min, 15min, 1h, 2h

INVALID_URL_MESSAGE = "The webhook URL must be a public http(s) address"
UNRESOLVED_HOST_MESSAGE = "The webhook host does not resolve"

# Keep deliveries alive while they run, including during retry backoff.
_background_deliveries: set[asyncio.Task[None]] = set()


def _spawn_delivery(coro: Coroutine[Any, Any, None], webhook_id: UUID, delivery_id: UUID) -> None:
    task = asyncio.create_task(coro)
    _background_deliveries.add(task)

    def on_done(completed: asyncio.Task[None]) -> None:
        _background_deliveries.discard(completed)
        if completed.cancelled():
            return

        error = completed.exception()
        if error is not None:
            logger.error("Webhook %s delivery %s failed in background", webhook_id, delivery_id, exc_info=error)

    task.add_done_callback(on_done)


class WebhookService:
    """Service for managing webhooks and dispatching events"""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ============ Webhook Configuration CRUD ============

    async def create_webhook(
        self,
        tenant_id: str,
        name: str,
        url: str,
        events: list[str],
        secret: str | None = None,
        headers: dict | None = None,
        created_by: str | None = None,
    ) -> TenantWebhook:
        """Create a new webhook configuration for a tenant"""
        # Validate events
        valid_events = {"*"} | {e.value for e in WebhookEventType}
        for event in events:
            if event not in valid_events:
                raise ValueError(f"Invalid event type: {event}. Valid types: {valid_events}")

        webhook = TenantWebhook(
            tenant_id=tenant_id,
            name=name,
            url=url,
            events=events,
            secret=secret,
            headers=headers or {},
            created_by=created_by,
        )
        self.db.add(webhook)
        await self.db.flush()
        logger.info(f"Created webhook {webhook.id} for tenant {tenant_id}: {name}")
        return webhook

    async def get_webhook(self, webhook_id: UUID) -> TenantWebhook | None:
        """Get a webhook by ID"""
        result = await self.db.execute(select(TenantWebhook).where(TenantWebhook.id == webhook_id))
        return result.scalar_one_or_none()

    async def list_webhooks(
        self,
        tenant_id: str,
        enabled_only: bool = False,
    ) -> list[TenantWebhook]:
        """List all webhooks for a tenant"""
        query = select(TenantWebhook).where(TenantWebhook.tenant_id == tenant_id)
        if enabled_only:
            query = query.where(TenantWebhook.enabled)
        result = await self.db.execute(query.order_by(TenantWebhook.created_at.desc()))
        return list(result.scalars().all())

    async def update_webhook(
        self,
        webhook_id: UUID,
        name: str | None = None,
        url: str | None = None,
        events: list[str] | None = None,
        secret: str | None = None,
        headers: dict | None = None,
        enabled: bool | None = None,
    ) -> TenantWebhook | None:
        """Update a webhook configuration"""
        webhook = await self.get_webhook(webhook_id)
        if not webhook:
            return None

        if name is not None:
            webhook.name = name
        if url is not None:
            webhook.url = url
        if events is not None:
            # Validate events
            valid_events = {"*"} | {e.value for e in WebhookEventType}
            for event in events:
                if event not in valid_events:
                    raise ValueError(f"Invalid event type: {event}")
            webhook.events = events
        if secret is not None:
            webhook.secret = secret
        if headers is not None:
            webhook.headers = headers
        if enabled is not None:
            webhook.enabled = enabled

        webhook.updated_at = datetime.utcnow()
        await self.db.flush()
        logger.info(f"Updated webhook {webhook_id}")
        return webhook

    async def delete_webhook(self, webhook_id: UUID) -> bool:
        """Delete a webhook configuration"""
        webhook = await self.get_webhook(webhook_id)
        if not webhook:
            return False
        await self.db.delete(webhook)
        await self.db.flush()
        logger.info(f"Deleted webhook {webhook_id}")
        return True

    # ============ Event Dispatching ============

    async def dispatch_event(
        self,
        event_type: str,
        subscription: Subscription,
        additional_data: dict | None = None,
    ) -> list[WebhookDelivery]:
        """
        Dispatch an event to all matching webhooks for the subscription's tenant.

        Args:
            event_type: The event type (e.g., "subscription.created")
            subscription: The subscription that triggered the event
            additional_data: Optional additional data to include in payload

        Returns:
            List of WebhookDelivery records created
        """
        # Get all enabled webhooks for this tenant that match the event
        webhooks = await self.list_webhooks(subscription.tenant_id, enabled_only=True)
        matching_webhooks = [w for w in webhooks if w.matches_event(event_type)]

        if not matching_webhooks:
            logger.debug(f"No webhooks configured for event {event_type} in tenant {subscription.tenant_id}")
            return []

        # Build the payload
        payload = self._build_payload(event_type, subscription, additional_data)

        # Create delivery records and dispatch
        deliveries = []
        for webhook in matching_webhooks:
            delivery = WebhookDelivery(
                webhook_id=webhook.id,
                subscription_id=subscription.id,
                event_type=event_type,
                payload=payload,
                status=WebhookDeliveryStatus.PENDING.value,
            )
            self.db.add(delivery)
            await self.db.flush()
            deliveries.append(delivery)

            # Dispatch asynchronously (fire and forget for immediate response)
            _spawn_delivery(self._deliver_webhook(webhook, delivery), webhook.id, delivery.id)

        logger.info(f"Dispatched {event_type} to {len(deliveries)} webhooks for subscription {subscription.id}")
        return deliveries

    def _build_payload(
        self,
        event_type: str,
        subscription: Subscription,
        additional_data: dict | None = None,
    ) -> dict:
        """Build the webhook payload"""
        payload = {
            "event": event_type,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "data": {
                "subscription_id": str(subscription.id),
                "application_id": subscription.application_id,
                "application_name": subscription.application_name,
                "api_id": subscription.api_id,
                "api_name": subscription.api_name,
                "tenant_id": subscription.tenant_id,
                "subscriber_id": subscription.subscriber_id,
                "subscriber_email": subscription.subscriber_email,
                "status": (
                    subscription.status.value if hasattr(subscription.status, "value") else str(subscription.status)
                ),
            },
        }

        # Add event-specific data
        if event_type == WebhookEventType.SUBSCRIPTION_APPROVED.value:
            payload["data"]["approved_by"] = subscription.approved_by
            payload["data"]["approved_at"] = (
                subscription.approved_at.isoformat() + "Z" if subscription.approved_at else None
            )

        elif event_type == WebhookEventType.SUBSCRIPTION_REVOKED.value:
            payload["data"]["revoked_by"] = subscription.revoked_by
            payload["data"]["revoked_at"] = (
                subscription.revoked_at.isoformat() + "Z" if subscription.revoked_at else None
            )
            payload["data"]["reason"] = subscription.status_reason

        elif event_type == WebhookEventType.SUBSCRIPTION_KEY_ROTATED.value:
            payload["data"]["rotation_count"] = subscription.rotation_count
            payload["data"]["last_rotated_at"] = (
                subscription.last_rotated_at.isoformat() + "Z" if subscription.last_rotated_at else None
            )
            payload["data"]["grace_period_expires_at"] = (
                subscription.previous_key_expires_at.isoformat() + "Z" if subscription.previous_key_expires_at else None
            )

        # Add any additional data
        if additional_data:
            payload["data"].update(additional_data)

        return payload

    def _generate_signature(self, secret: str, payload: dict) -> str:
        """Generate HMAC-SHA256 signature for the payload"""
        payload_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        signature = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
        return f"sha256={signature}"

    async def _deliver_webhook(
        self,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
    ) -> None:
        """
        Attempt to deliver a webhook with retry logic.

        Uses exponential backoff: 1min, 5min, 15min, 1h, 2h
        """
        async with public_client(30.0) as client:
            while delivery.attempt_count < delivery.max_attempts:
                delivery.attempt_count += 1
                delivery.last_attempt_at = datetime.utcnow()
                can_retry = True

                try:
                    # Build headers
                    headers = {
                        "Content-Type": "application/json",
                        "User-Agent": "STOA-Webhook/1.0",
                        "X-Webhook-Event": delivery.event_type,
                        "X-Webhook-Delivery": str(delivery.id),
                    }

                    # Add HMAC signature if secret is configured
                    if webhook.secret:
                        signature = self._generate_signature(webhook.secret, delivery.payload)
                        headers["X-Webhook-Signature"] = signature

                    # Add custom headers from webhook config
                    if webhook.headers:
                        headers.update(webhook.headers)

                    # Send the request
                    response = await client.post(
                        webhook.url,
                        json=delivery.payload,
                        headers=headers,
                    )

                    delivery.response_status_code = response.status_code
                    delivery.response_body = response.text[:2000] if response.text else None  # Truncate response

                    # Check for success (2xx status codes)
                    if 200 <= response.status_code < 300:
                        delivery.status = WebhookDeliveryStatus.SUCCESS.value
                        delivery.delivered_at = datetime.utcnow()
                        delivery.next_retry_at = None
                        await self.db.commit()
                        logger.info(f"Webhook {webhook.id} delivered successfully for delivery {delivery.id}")
                        return
                    else:
                        # Non-2xx response, will retry
                        delivery.error_message = f"HTTP {response.status_code}: {response.text[:500]}"
                        logger.warning(
                            f"Webhook {webhook.id} returned {response.status_code}, attempt {delivery.attempt_count}/{delivery.max_attempts}"
                        )

                except UnresolvedHostError:
                    delivery.error_message = UNRESOLVED_HOST_MESSAGE  # type: ignore[assignment]
                    logger.warning(
                        f"Webhook {webhook.id} host does not resolve, attempt {delivery.attempt_count}/{delivery.max_attempts}"
                    )

                except UnsafeOutboundURLError:
                    delivery.error_message = INVALID_URL_MESSAGE  # type: ignore[assignment]
                    can_retry = False  # The URL itself is refused: a retry would not change the result.

                except httpx.TimeoutException as e:
                    delivery.error_message = f"Timeout: {e!s}"
                    logger.warning(
                        f"Webhook {webhook.id} timed out, attempt {delivery.attempt_count}/{delivery.max_attempts}"
                    )

                except httpx.RequestError as e:
                    delivery.error_message = f"Request error: {e!s}"
                    logger.warning(
                        f"Webhook {webhook.id} request failed: {e}, attempt {delivery.attempt_count}/{delivery.max_attempts}"
                    )

                except Exception as e:
                    delivery.error_message = f"Unexpected error: {e!s}"
                    logger.error(f"Webhook {webhook.id} unexpected error: {e}", exc_info=True)

                # Schedule retry if attempts remaining
                if can_retry and delivery.attempt_count < delivery.max_attempts:
                    retry_delay = RETRY_DELAYS[min(delivery.attempt_count - 1, len(RETRY_DELAYS) - 1)]
                    delivery.next_retry_at = datetime.utcnow() + timedelta(seconds=retry_delay)
                    delivery.status = WebhookDeliveryStatus.RETRYING.value
                    await self.db.commit()

                    # Wait before retrying
                    await asyncio.sleep(retry_delay)
                else:
                    # Max attempts reached, or no point in a retry
                    delivery.status = WebhookDeliveryStatus.FAILED.value
                    delivery.next_retry_at = None
                    await self.db.commit()
                    logger.error(
                        f"Webhook {webhook.id} failed after {delivery.attempt_count} attempts for delivery {delivery.id}"
                    )
                    return

    # ============ Deployment Event Dispatching (CAB-1354) ============

    async def dispatch_deployment_event(
        self,
        event_type: str,
        deployment,
        additional_data: dict | None = None,
    ) -> list[WebhookDelivery]:
        """Dispatch a deployment event to all matching webhooks for the tenant."""
        webhooks = await self.list_webhooks(deployment.tenant_id, enabled_only=True)
        matching_webhooks = [w for w in webhooks if w.matches_event(event_type)]

        if not matching_webhooks:
            logger.debug(f"No webhooks for event {event_type} in tenant {deployment.tenant_id}")
            return []

        payload = self._build_deployment_payload(event_type, deployment, additional_data)

        deliveries = []
        for webhook in matching_webhooks:
            delivery = WebhookDelivery(
                webhook_id=webhook.id,
                event_type=event_type,
                payload=payload,
                status=WebhookDeliveryStatus.PENDING.value,
            )
            self.db.add(delivery)
            await self.db.flush()
            deliveries.append(delivery)
            _spawn_delivery(self._deliver_webhook(webhook, delivery), webhook.id, delivery.id)

        logger.info(f"Dispatched {event_type} to {len(deliveries)} webhooks for deployment {deployment.id}")
        return deliveries

    def _build_deployment_payload(
        self,
        event_type: str,
        deployment,
        additional_data: dict | None = None,
    ) -> dict:
        """Build the webhook payload for deployment events."""
        payload = {
            "event": event_type,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "data": {
                "deployment_id": str(deployment.id),
                "api_id": deployment.api_id,
                "api_name": deployment.api_name,
                "tenant_id": deployment.tenant_id,
                "environment": deployment.environment,
                "version": deployment.version,
                "status": deployment.status,
                "deployed_by": deployment.deployed_by,
            },
        }

        if event_type == WebhookEventType.DEPLOYMENT_FAILED.value:
            payload["data"]["error_message"] = deployment.error_message

        if event_type == WebhookEventType.DEPLOYMENT_ROLLED_BACK.value:
            payload["data"]["rollback_of"] = str(deployment.rollback_of) if deployment.rollback_of else None
            payload["data"]["rollback_version"] = deployment.rollback_version

        if additional_data:
            payload["data"].update(additional_data)

        return payload

    # ============ Delivery History ============

    async def get_delivery_history(
        self,
        webhook_id: UUID,
        limit: int = 50,
    ) -> list[WebhookDelivery]:
        """Get recent delivery history for a webhook"""
        result = await self.db.execute(
            select(WebhookDelivery)
            .where(WebhookDelivery.webhook_id == webhook_id)
            .order_by(WebhookDelivery.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def retry_delivery(self, delivery_id: UUID, webhook_id: UUID) -> WebhookDelivery | None:
        """Manually retry a failed delivery of this webhook"""
        result = await self.db.execute(
            select(WebhookDelivery).where(WebhookDelivery.id == delivery_id, WebhookDelivery.webhook_id == webhook_id)
        )
        delivery = result.scalar_one_or_none()
        if not delivery:
            return None

        if delivery.status != WebhookDeliveryStatus.FAILED.value:
            raise ValueError("Can only retry failed deliveries")

        # Get the webhook
        webhook = await self.get_webhook(delivery.webhook_id)
        if not webhook:
            raise ValueError("Webhook no longer exists")

        # Reset delivery for retry
        delivery.status = WebhookDeliveryStatus.PENDING.value
        delivery.attempt_count = 0
        delivery.next_retry_at = None
        delivery.error_message = None
        await self.db.flush()

        # Dispatch again
        _spawn_delivery(self._deliver_webhook(webhook, delivery), webhook.id, delivery.id)
        return delivery


# ============ Subscription Event Emission Helpers ============


async def emit_subscription_created(db: AsyncSession, subscription: Subscription) -> None:
    """Emit subscription.created event"""
    service = WebhookService(db)
    await service.dispatch_event(
        WebhookEventType.SUBSCRIPTION_CREATED.value,
        subscription,
    )


async def emit_subscription_approved(db: AsyncSession, subscription: Subscription) -> None:
    """Emit subscription.approved event"""
    service = WebhookService(db)
    await service.dispatch_event(
        WebhookEventType.SUBSCRIPTION_APPROVED.value,
        subscription,
    )


async def emit_subscription_revoked(db: AsyncSession, subscription: Subscription) -> None:
    """Emit subscription.revoked event"""
    service = WebhookService(db)
    await service.dispatch_event(
        WebhookEventType.SUBSCRIPTION_REVOKED.value,
        subscription,
    )


def notify_subscription_revoked(subscription: Subscription) -> None:
    """Announce a revocation without making the caller wait for Kafka.

    Call it after the commit: a consumer that reads the subscription again must see it revoked.
    """
    payload = _subscription_resource_payload(subscription)
    # Gateways cache their decision under the OAuth client and the API.
    payload["oauth_client_id"] = subscription.oauth_client_id
    task = asyncio.create_task(_publish_subscription_revoked(str(subscription.tenant_id), payload))
    _background_deliveries.add(task)
    task.add_done_callback(_background_deliveries.discard)


async def _publish_subscription_revoked(tenant_id: str, payload: dict) -> None:
    try:
        await kafka_service.publish(
            topic=Topics.RESOURCE_LIFECYCLE,
            event_type="resource-revoked",
            tenant_id=tenant_id,
            payload=payload,
        )
    except Exception as e:
        logger.warning(
            "Failed to emit resource-revoked for subscription %s: %s", payload["subscription_id"], type(e).__name__
        )


def _subscription_resource_payload(subscription: Subscription) -> dict:
    """Build the resource-lifecycle Kafka payload for subscription transitions."""
    return {
        "subscription_id": str(subscription.id),
        "application_id": subscription.application_id,
        "application_name": subscription.application_name,
        "api_id": subscription.api_id,
        "api_name": subscription.api_name,
        "api_version": subscription.api_version,
        "tenant_id": subscription.tenant_id,
        "subscriber_id": subscription.subscriber_id,
        "subscriber_email": subscription.subscriber_email,
        "status": subscription.status.value if hasattr(subscription.status, "value") else str(subscription.status),
    }


async def emit_subscription_suspended(db: AsyncSession, subscription: Subscription) -> None:
    """Emit subscription suspended Kafka event."""
    try:
        payload = _subscription_resource_payload(subscription)
        payload["status_reason"] = subscription.status_reason
        await kafka_service.publish(
            topic=Topics.RESOURCE_LIFECYCLE,
            event_type="resource-suspended",
            tenant_id=str(subscription.tenant_id),
            payload=payload,
        )
        logger.info(f"Emitted resource-suspended Kafka event for subscription {subscription.id}")
    except Exception as e:
        logger.warning(f"Failed to emit resource-suspended Kafka event: {e}")


async def emit_subscription_reactivated(db: AsyncSession, subscription: Subscription) -> None:
    """Emit subscription reactivated Kafka event."""
    try:
        payload = _subscription_resource_payload(subscription)
        payload["reactivation_reason"] = subscription.status_reason
        await kafka_service.publish(
            topic=Topics.RESOURCE_LIFECYCLE,
            event_type="resource-reactivated",
            tenant_id=str(subscription.tenant_id),
            payload=payload,
        )
        logger.info(f"Emitted resource-reactivated Kafka event for subscription {subscription.id}")
    except Exception as e:
        logger.warning(f"Failed to emit resource-reactivated Kafka event: {e}")


async def emit_subscription_rejected(db: AsyncSession, subscription: Subscription) -> None:
    """Emit subscription.rejected event"""
    service = WebhookService(db)
    await service.dispatch_event(
        WebhookEventType.SUBSCRIPTION_REJECTED.value,
        subscription,
    )


async def emit_subscription_key_rotated(
    db: AsyncSession,
    subscription: Subscription,
    grace_period_hours: int,
) -> None:
    """Emit subscription.key_rotated event"""
    service = WebhookService(db)
    await service.dispatch_event(
        WebhookEventType.SUBSCRIPTION_KEY_ROTATED.value,
        subscription,
        additional_data={"grace_period_hours": grace_period_hours},
    )


# ============ Deployment Event Emission Helpers (CAB-1354) ============


async def emit_deployment_started(db: AsyncSession, deployment) -> None:
    """Emit deployment.started event"""
    service = WebhookService(db)
    await service.dispatch_deployment_event(
        WebhookEventType.DEPLOYMENT_STARTED.value,
        deployment,
    )


async def emit_deployment_succeeded(db: AsyncSession, deployment) -> None:
    """Emit deployment.succeeded event"""
    service = WebhookService(db)
    await service.dispatch_deployment_event(
        WebhookEventType.DEPLOYMENT_SUCCEEDED.value,
        deployment,
    )


async def emit_deployment_failed(db: AsyncSession, deployment) -> None:
    """Emit deployment.failed event"""
    service = WebhookService(db)
    await service.dispatch_deployment_event(
        WebhookEventType.DEPLOYMENT_FAILED.value,
        deployment,
    )


async def emit_deployment_rolled_back(db: AsyncSession, deployment) -> None:
    """Emit deployment.rolled_back event"""
    service = WebhookService(db)
    await service.dispatch_deployment_event(
        WebhookEventType.DEPLOYMENT_ROLLED_BACK.value,
        deployment,
    )
