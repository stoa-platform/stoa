"""Delete an API together with its routes and its subscriptions."""

import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from src.adapters.gateway_adapter_interface import GatewayAdapterInterface
from src.models.catalog import APICatalog
from src.models.subscription import Subscription, SubscriptionStatus
from src.repositories.subscription import SubscriptionRepository
from src.services.credential_resolver import CredentialResolutionError
from src.services.gateway_deployment_service import GatewayDeploymentService, RemovalUnavailable
from src.services.provisioning_service import _resolve_adapter, deprovision_on_revocation, uses_demo_route
from src.services.webhook_service import emit_subscription_revoked, notify_subscription_revoked

logger = logging.getLogger(__name__)

REVOCATION_REASON = "API deleted"

_background: set[asyncio.Task] = set()


async def delete_api(db: AsyncSession, api: APICatalog, *, actor_id: str, auth_token: str | None) -> int:
    """Soft-delete an API, take it off its gateways and revoke its subscriptions, or change nothing.

    Commits, then tells the gateways and the subscribers. Return the number of revoked subscriptions.
    """
    # All subscription writers take the catalog lock before subscription locks.
    await db.refresh(api, with_for_update=True)
    if api.deleted_at is not None:
        raise RemovalUnavailable("API has already been deleted")
    deployments = GatewayDeploymentService(db)
    subscriptions = SubscriptionRepository(db)
    # Portal subscriptions store the catalog api_id. Others may hold the catalog UUID.
    revoked = await subscriptions.list_open_for_api(api.tenant_id, [api.api_id, str(api.id)])
    provisioned = [subscription for subscription in revoked if subscription.gateway_app_id]
    adapters: dict[UUID, GatewayAdapterInterface] = {}
    for subscription in provisioned:
        if uses_demo_route(subscription):
            continue  # Shared catalog route, not a private gateway application.
        gateway_id = subscription.provisioned_gateway_id
        if gateway_id in adapters:
            continue
        try:
            adapter = await _resolve_adapter(db, subscription)
        except CredentialResolutionError:
            adapter = None
        if gateway_id is None or adapter is None:
            raise RemovalUnavailable("Cannot verify the provisioning gateway for application removal.")
        adapters[gateway_id] = adapter

    api.deleted_at = datetime.now(UTC)
    for subscription in revoked:
        await subscriptions.update_status(
            subscription, SubscriptionStatus.REVOKED, reason=REVOCATION_REASON, actor_id=actor_id
        )
    removed = await deployments.undeploy_deleted_api(api.id)
    await db.commit()

    # From here the API is deleted: whoever reads the database again must see it.
    await deployments.request_sync(removed, api.tenant_id)
    for subscription in revoked:
        notify_subscription_revoked(subscription)
        try:
            await emit_subscription_revoked(db, subscription)
        except Exception as e:
            logger.warning("Failed to emit subscription.revoked webhook: %s", type(e).__name__)
    if provisioned:
        task = asyncio.create_task(_deprovision(db, provisioned, auth_token, adapters))
        _background.add(task)
        task.add_done_callback(_background.discard)
    return len(revoked)


async def _deprovision(
    db: AsyncSession,
    subscriptions: list[Subscription],
    auth_token: str | None,
    adapters: dict[UUID, GatewayAdapterInterface],
) -> None:
    """Remove the applications one by one: a popular API must not flood its gateway."""
    for subscription in subscriptions:
        try:
            gateway_id = subscription.provisioned_gateway_id
            adapter = adapters[gateway_id] if gateway_id else None
            await deprovision_on_revocation(db, subscription, auth_token, str(uuid4()), adapter)
        except Exception as e:
            logger.error("Deprovisioning of subscription %s failed: %s", subscription.id, type(e).__name__)
