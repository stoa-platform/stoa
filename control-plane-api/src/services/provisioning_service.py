"""Provisioning service for gateway auto-provisioning on subscription approval (CAB-800).

Orchestrates application creation/deletion via the Gateway Adapter Pattern.
Uses AdapterRegistry to resolve the correct gateway adapter per API deployment.
A provisioned app stays bound to its original gateway across deployment changes.

CAB-1121 Phase 3: Enriches app_spec with consumer/plan context and pushes
rate-limit policies to the gateway on provision/deprovision.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from typing import cast
from uuid import UUID

from prometheus_client import Counter
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters import AdapterRegistry
from ..adapters.gateway_adapter_interface import GatewayAdapterInterface
from ..models.plan import Plan, PlanStatus
from ..models.subscription import ProvisioningStatus, Subscription, SubscriptionStatus
from ..repositories.consumer import ConsumerRepository
from ..repositories.plan import PlanRepository
from .credential_resolver import CredentialResolutionError

logger = logging.getLogger(__name__)

DEPROVISION_FAILURES_TOTAL = Counter(
    "stoa_control_plane_deprovision_failures_total",
    "Total terminal gateway application deprovisioning failures",
    ["reason"],
)
_DEPROVISION_RETRIES_EXHAUSTED = DEPROVISION_FAILURES_TOTAL.labels(reason="retries_exhausted")
_DEPROVISION_ADAPTER_UNRESOLVED = DEPROVISION_FAILURES_TOTAL.labels(reason="adapter_unresolved")

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAYS = [5, 15, 45]  # seconds

# Default adapter — resolved via AdapterRegistry (no hard-coded import)
_default_adapter = AdapterRegistry.create("webmethods")

# Backward-compatible alias used by tests that patch 'gateway_service'
gateway_service = _default_adapter._svc


DEMO_TENANT = "demo-client"
DEMO_API = "demo-api-client"
DEMO_BACKEND = "http://mock-backend:9090"
DEMO_VERSION = "1.0.0"


def uses_demo_route(subscription: Subscription) -> bool:
    return bool(
        subscription.tenant_id == DEMO_TENANT and subscription.api_id == DEMO_API and not subscription.oauth_client_id
    )


class DemoPlanError(ValueError):
    """The shared demo route cannot enforce this subscription plan."""


def validate_demo_plan(plan: Plan) -> None:
    # The shared route has no per-subscription policy acknowledgement.
    limits = (
        plan.rate_limit_per_second,
        plan.rate_limit_per_minute,
        plan.daily_request_limit,
        plan.monthly_request_limit,
        plan.burst_limit,
    )
    if any(limit is not None for limit in limits):
        raise DemoPlanError("The demo route cannot enforce plan limits")


async def verify_demo_route(db: AsyncSession) -> UUID:
    """Resolve the publication, current generation and actual authenticated route."""
    from ..adapters.stoa.mappers import map_api_spec_to_stoa
    from ..models.gateway_instance import GatewayType
    from ..repositories.catalog import CatalogRepository
    from ..repositories.gateway_deployment import GatewayDeploymentRepository
    from ..repositories.gateway_instance import GatewayInstanceRepository
    from .api_lifecycle.service import _spec_fingerprint
    from .credential_resolver import AgentManagedGatewayError, create_adapter_with_credentials
    from .gateway_deployment_service import GatewayDeploymentService

    catalog = CatalogRepository(db)
    route_id = await catalog.get_catalog_id(DEMO_TENANT, DEMO_API)
    api = await catalog.get_api_by_id(DEMO_TENANT, DEMO_API)
    if not route_id or not api or api.id != route_id or not api.portal_published or api.status != "ready":
        raise ValueError("Missing published catalog entry")
    desired = GatewayDeploymentService.build_desired_state(api)
    if (
        api.version != DEMO_VERSION
        or desired["backend_url"] != DEMO_BACKEND
        or "api-key" not in api.tags
        or "get" not in api.openapi_spec["paths"]["/get"]
    ):
        raise ValueError("Incompatible catalog entry")
    records = api.api_metadata["lifecycle"]["portal_publications"]
    publications = [record for record in records.values() if record["environment"] == "dev"]
    if len(publications) != 1:
        raise ValueError("Missing or ambiguous development publication")
    publication = publications[0]
    target = UUID(publication["gateway_instance_id"])
    deployments = GatewayDeploymentRepository(db)
    deployment = await deployments.get_primary_for_api(DEMO_API, DEMO_TENANT)
    if deployment and deployment.gateway_instance_id != target:
        deployment = await deployments.get_by_api_and_gateway(route_id, target)
    if (
        not deployment
        or deployment.sync_error
        or deployment.sync_status != "synced"
        or deployment.api_catalog_id != route_id
        or deployment.gateway_instance_id != target
        or str(deployment.id) != publication["deployment_id"]
        or publication["publication_status"] != "published"
        or publication["spec_hash"] != _spec_fingerprint(api.openapi_spec)
        or deployment.desired_generation < 1
        or deployment.synced_generation != deployment.desired_generation
        or any(deployment.desired_state.get(k) != v for k, v in desired.items())
    ):
        raise ValueError("Stale deployment")
    gateway = await GatewayInstanceRepository(db).get_by_id(target)
    if (
        not gateway
        or not gateway.enabled
        or gateway.environment != "dev"
        or gateway.tenant_id not in (None, DEMO_TENANT)
        or gateway.gateway_type not in (GatewayType.STOA_EDGE_MCP, GatewayType.STOA)
    ):
        raise ValueError("Incompatible development gateway")
    expected = map_api_spec_to_stoa(desired, DEMO_TENANT)
    if (
        expected["path_prefix"] != f"/apis/{DEMO_API}"
        or not expected["require_auth"]
        or "GET" not in expected["methods"]
    ):
        raise ValueError("Invalid route contract")
    try:
        adapter = await create_adapter_with_credentials(
            gateway.gateway_type.value,
            str(gateway.base_url),
            cast(dict, gateway.auth_config),
            source=str(gateway.source),
            gateway_name=str(gateway.name),
            deployment_mode=gateway.deployment_mode,
            topology=gateway.topology,
        )
    except AgentManagedGatewayError:
        if (
            not deployment.last_sync_success
            or deployment.sync_error
            or deployment.attempted_generation != deployment.desired_generation
        ):
            raise ValueError("Missing agent acknowledgement") from None
        return route_id
    await adapter.connect()
    try:
        live = await adapter.list_apis()
    finally:
        await adapter.disconnect()
    routes = [
        route
        for route in live
        if route.get("id") == str(route_id) or route.get("path_prefix") == expected["path_prefix"]
    ]
    keys = ("id", "tenant_id", "path_prefix", "backend_url", "activated", "require_auth", "spec_hash")
    if (
        len(routes) != 1
        or routes[0].get("public")
        or routes[0].get("upstreams")
        or any(routes[0].get(k) != expected[k] for k in keys)
        or sorted(routes[0]["methods"]) != sorted(expected["methods"])
    ):
        raise ValueError("Gateway route mismatch")
    return route_id


async def _provision_demo(db: AsyncSession, subscription: Subscription) -> None:
    from ..models.portal_application import PortalAppStatus, SecurityProfile
    from ..repositories.portal_application import PortalApplicationRepository

    try:
        async with db.begin_nested():
            app = await PortalApplicationRepository(db).get_by_id(UUID(str(subscription.application_id)))
            if (
                not app
                or app.status != PortalAppStatus.ACTIVE
                or app.security_profile != SecurityProfile.API_KEY
                or app.tenant_id != DEMO_TENANT
                or app.owner_id != subscription.subscriber_id
                or subscription.api_version != DEMO_VERSION
            ):
                raise ValueError("Invalid demo application")
            # Approval and retries can occur long after the subscription was created.
            if subscription.plan_id is not None:
                plan = await PlanRepository(db).get_by_id(UUID(str(subscription.plan_id)))
                if plan is None or plan.tenant_id != subscription.tenant_id or plan.status != PlanStatus.ACTIVE:
                    raise DemoPlanError("An active plan in the demo tenant is required")
                validate_demo_plan(plan)
            route_id = await verify_demo_route(db)
    except DemoPlanError as exc:
        await record_demo_result(db, subscription, error=str(exc))
    except Exception as exc:
        logger.warning("Demo route verification failed (%s)", type(exc).__name__)
        await record_demo_result(db, subscription, error="Cannot verify published development route")
    else:
        await record_demo_result(db, subscription, route_id=route_id)


async def record_demo_result(
    db: AsyncSession, subscription: Subscription, *, route_id: UUID | None = None, error: str | None = None
) -> None:
    """Do not restore access if revocation won the race with a slow gateway check."""
    from sqlalchemy import update

    await db.execute(
        update(Subscription)
        .where(Subscription.id == subscription.id, Subscription.status == SubscriptionStatus.ACTIVE)
        .values(
            provisioning_status=ProvisioningStatus.READY if route_id else ProvisioningStatus.FAILED,
            gateway_app_id=str(route_id) if route_id else None,
            provisioned_at=datetime.utcnow() if route_id else None,
            provisioning_error=error,
        )
    )
    await db.commit()
    await db.refresh(subscription)


@asynccontextmanager
async def _connected(adapter: GatewayAdapterInterface) -> AsyncIterator[None]:
    """Each attempt owns its HTTP client, including when a gateway is reused."""
    try:
        await adapter.connect()
        yield
    finally:
        with suppress(Exception):
            await adapter.disconnect()


async def _resolve_adapter(db: AsyncSession, subscription: Subscription) -> GatewayAdapterInterface | None:
    """Bind new applications to the selected gateway. Never guess an existing app's owner."""
    from ..repositories.gateway_deployment import GatewayDeploymentRepository
    from ..repositories.gateway_instance import GatewayInstanceRepository
    from .credential_resolver import create_adapter_with_credentials

    try:
        if subscription.gateway_app_id:
            gateway_id = subscription.provisioned_gateway_id
            if gateway_id is None:
                return None
        else:
            deployment = await GatewayDeploymentRepository(db).get_primary_for_api(
                str(subscription.api_id), str(subscription.tenant_id)
            )
            if not deployment:
                return None
            gateway_id = cast(UUID, deployment.gateway_instance_id)

        gateway = await GatewayInstanceRepository(db).get_by_id(gateway_id)
        if not gateway or gateway.tenant_id not in (None, subscription.tenant_id):
            return None

        adapter = await create_adapter_with_credentials(
            gateway.gateway_type.value,
            str(gateway.base_url),
            cast(dict, gateway.auth_config),
            source=str(gateway.source),
            gateway_name=str(gateway.name),
            deployment_mode=gateway.deployment_mode,
            topology=gateway.topology,
        )
        subscription.provisioned_gateway_id = gateway_id
        return cast(GatewayAdapterInterface, adapter)
    except CredentialResolutionError:
        raise
    except Exception as exc:
        logger.error("Adapter resolution failed for subscription %s: %s", subscription.id, type(exc).__name__)
        return None


async def provision_on_approval(
    db: AsyncSession,
    subscription: Subscription,
    auth_token: str | None,
    correlation_id: str,
) -> None:
    """Provision a gateway application after subscription approval.

    Sets provisioning_status through the lifecycle:
    PENDING -> PROVISIONING -> READY (or FAILED with retry).

    This function is meant to be called via asyncio.create_task()
    so that the approval endpoint returns immediately.

    IMPORTANT: This function creates its own DB session to avoid sharing
    the caller's session (which causes idle-in-transaction locks when
    the background task outlives the request lifecycle).

    Args:
        db: Database session (only used if no session factory available)
        subscription: The approved subscription
        auth_token: JWT token for OIDC proxy mode
        correlation_id: Request correlation ID
    """
    from ..database import get_async_session_factory

    # Unit tests pass plain AsyncMock sessions; do not let a developer .env create a real DB session there.
    factory = get_async_session_factory() if isinstance(db, AsyncSession) else None
    if factory is not None:
        try:
            async with factory() as own_db:
                from ..repositories.subscription import SubscriptionRepository

                repo = SubscriptionRepository(own_db)
                sub = await repo.get_by_id(subscription.id)
                if sub is None:
                    logger.error("Subscription %s not found for provisioning", subscription.id)
                    return
                await _provision_with_session(own_db, sub, auth_token, correlation_id)
                await own_db.commit()
                return
        except Exception as e:
            logger.warning("Own DB session failed (%s), falling back to shared session", e)

    await _provision_with_session(db, subscription, auth_token, correlation_id)


async def _provision_with_session(
    db: AsyncSession,
    subscription: Subscription,
    auth_token: str | None,
    correlation_id: str,
) -> None:
    """Internal provisioning logic with a given DB session."""
    if subscription.status != SubscriptionStatus.ACTIVE:
        return
    subscription.provisioning_status = ProvisioningStatus.PROVISIONING
    subscription.provisioning_error = None
    await db.commit()

    if uses_demo_route(subscription):
        await _provision_demo(db, subscription)
        return

    try:
        adapter = await _resolve_adapter(db, subscription)
    except CredentialResolutionError as error:
        subscription.provisioning_status = ProvisioningStatus.FAILED
        subscription.provisioning_error = str(error)
        subscription.provisioned_at = None
        await db.commit()
        return

    # No gateway deployment → virtual provisioning (OAuth2-only, no gateway route)
    if adapter is None:
        subscription.provisioning_status = ProvisioningStatus.READY
        subscription.provisioning_error = None
        subscription.provisioned_at = datetime.utcnow()
        await db.commit()
        logger.info(
            "Virtual provisioning for subscription %s (no gateway deployment)",
            subscription.id,
            extra={"correlation_id": correlation_id, "tenant_id": subscription.tenant_id},
        )
        return

    # Build base app_spec
    app_spec = {
        "subscription_id": str(subscription.id),
        "application_name": subscription.application_name,
        "api_id": subscription.api_id,
        "tenant_id": subscription.tenant_id,
        "subscriber_email": subscription.subscriber_email,
        "correlation_id": correlation_id,
    }

    # Enrich with consumer context (CAB-1121 Phase 3)
    consumer = None
    if subscription.consumer_id:
        try:
            consumer_repo = ConsumerRepository(db)
            consumer = await consumer_repo.get_by_id(
                subscription.consumer_id
                if isinstance(subscription.consumer_id, UUID)
                else UUID(str(subscription.consumer_id))
            )
        except Exception as e:
            logger.warning("Failed to load consumer %s: %s", subscription.consumer_id, e)

    if consumer:
        app_spec["consumer_id"] = str(consumer.id)
        app_spec["consumer_external_id"] = consumer.external_id
        app_spec["keycloak_client_id"] = consumer.keycloak_client_id or ""

    # Enrich with plan context (CAB-1121 Phase 3)
    plan = None
    if subscription.plan_id:
        try:
            plan_repo = PlanRepository(db)
            plan = await plan_repo.get_by_id(UUID(str(subscription.plan_id)))
        except Exception as e:
            logger.warning("Failed to load plan %s: %s", subscription.plan_id, e)

    if plan:
        app_spec["plan_slug"] = plan.slug
        app_spec["rate_limit_per_second"] = plan.rate_limit_per_second
        app_spec["rate_limit_per_minute"] = plan.rate_limit_per_minute
        app_spec["daily_request_limit"] = plan.daily_request_limit
        app_spec["monthly_request_limit"] = plan.monthly_request_limit
        app_spec["burst_limit"] = plan.burst_limit

    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            # Deletion locks open subscriptions before collecting app IDs.
            # Either it observes this app, or we observe revocation and stop.
            await db.refresh(subscription, ["status"], with_for_update=True)
            if subscription.status != SubscriptionStatus.ACTIVE:
                return
            async with _connected(adapter):
                result = await adapter.provision_application(app_spec, auth_token=auth_token)
                if not result.success:
                    raise RuntimeError(result.error or "Adapter returned failure")

                # Revocation cannot race a late policy write after the lock is released.
                await _push_rate_limit_policy(adapter, subscription, plan, consumer, auth_token, correlation_id)

            subscription.provisioning_status = ProvisioningStatus.READY
            subscription.gateway_app_id = result.resource_id
            subscription.provisioned_at = datetime.utcnow()
            subscription.provisioning_error = None
            await db.commit()

            logger.info(
                f"Provisioned gateway app {result.resource_id} for subscription "
                f"{subscription.id} (attempt {attempt})",
                extra={"correlation_id": correlation_id, "tenant_id": subscription.tenant_id},
            )
            return

        except Exception as e:
            last_error = str(e)
            logger.warning(
                f"Provisioning attempt {attempt}/{MAX_RETRIES} failed for " f"subscription {subscription.id}: {e}",
                extra={"correlation_id": correlation_id},
            )

            if attempt < MAX_RETRIES:
                await db.commit()  # Release the row lock before backing off.
                delay = RETRY_DELAYS[attempt - 1]
                await asyncio.sleep(delay)

    # All retries exhausted
    subscription.provisioning_status = ProvisioningStatus.FAILED
    subscription.provisioning_error = last_error
    await db.commit()

    logger.error(
        f"Provisioning failed after {MAX_RETRIES} attempts for " f"subscription {subscription.id}: {last_error}",
        extra={"correlation_id": correlation_id, "tenant_id": subscription.tenant_id},
    )


async def _push_rate_limit_policy(
    adapter: GatewayAdapterInterface,
    subscription: Subscription,
    plan: object | None,
    consumer: object | None,
    auth_token: str | None,
    correlation_id: str,
) -> None:
    """Push a rate-limit policy to the gateway after successful provisioning.

    Non-blocking: logs warnings on failure but does not raise.
    """
    if not plan:
        return

    rate_limit = getattr(plan, "rate_limit_per_minute", None) or getattr(plan, "rate_limit_per_second", None)
    if not rate_limit:
        return

    consumer_ext_id = getattr(consumer, "external_id", "unknown") if consumer else "unknown"
    plan_slug = getattr(plan, "slug", "default")

    policy_spec = {
        "id": f"quota-{subscription.id}",
        "name": f"rate-limit-{consumer_ext_id}-{plan_slug}",
        "type": "rate_limit",
        "api_id": subscription.api_id,
        "config": {
            "maxRequests": getattr(plan, "rate_limit_per_minute", None) or 100,
            "intervalSeconds": 60,
        },
        "priority": 50,
    }

    try:
        result = await adapter.upsert_policy(policy_spec, auth_token=auth_token)
        if result.success:
            logger.info(
                "Pushed rate-limit policy %s for subscription %s",
                policy_spec["id"],
                subscription.id,
                extra={"correlation_id": correlation_id},
            )
        else:
            logger.warning(
                "Failed to push rate-limit policy for subscription %s: %s",
                subscription.id,
                result.error,
                extra={"correlation_id": correlation_id},
            )
    except Exception as e:
        logger.warning(
            "Error pushing rate-limit policy for subscription %s: %s",
            subscription.id,
            e,
            extra={"correlation_id": correlation_id},
        )


async def _cleanup_rate_limit_policy(
    adapter: GatewayAdapterInterface,
    subscription: Subscription,
    auth_token: str | None,
    correlation_id: str,
) -> None:
    """Remove the rate-limit policy from the gateway on deprovision.

    Non-blocking: logs warnings on failure but does not raise.
    """
    policy_id = f"quota-{subscription.id}"
    try:
        result = await adapter.delete_policy(policy_id, auth_token=auth_token)
        if result.success:
            logger.info(
                "Cleaned up rate-limit policy %s for subscription %s",
                policy_id,
                subscription.id,
                extra={"correlation_id": correlation_id},
            )
        else:
            logger.warning(
                "Failed to clean up rate-limit policy %s: %s",
                policy_id,
                result.error,
                extra={"correlation_id": correlation_id},
            )
    except Exception as e:
        logger.warning(
            "Error cleaning up rate-limit policy %s: %s",
            policy_id,
            e,
            extra={"correlation_id": correlation_id},
        )


async def deprovision_on_revocation(
    db: AsyncSession,
    subscription: Subscription,
    auth_token: str | None,
    correlation_id: str,
    adapter: GatewayAdapterInterface | None = None,
) -> None:
    """Remove a gateway application when a subscription is revoked.

    Uses its own DB session to avoid idle-in-transaction locks
    when called via asyncio.create_task().

    Pass the adapter if the API has no synced deployment left to find it with.
    """
    if not subscription.gateway_app_id:
        return

    from ..database import get_async_session_factory

    # Unit tests pass plain AsyncMock sessions; do not let a developer .env create a real DB session there.
    factory = get_async_session_factory() if isinstance(db, AsyncSession) else None
    if factory is not None:
        try:
            async with factory() as own_db:
                from ..repositories.subscription import SubscriptionRepository

                repo = SubscriptionRepository(own_db)
                sub = await repo.get_by_id(subscription.id)
                if sub is None:
                    return
                await _deprovision_with_session(own_db, sub, auth_token, correlation_id, adapter)
                await own_db.commit()
                return
        except Exception as e:
            logger.warning("Own DB session failed for deprovision (%s), using shared", e)

    await _deprovision_with_session(db, subscription, auth_token, correlation_id, adapter)


async def _mark_deprovisioned(db: AsyncSession, subscription: Subscription) -> None:
    subscription.provisioning_status = ProvisioningStatus.DEPROVISIONED
    subscription.gateway_app_id = None
    subscription.provisioned_gateway_id = None
    await db.commit()


async def _deprovision_with_session(
    db: AsyncSession,
    subscription: Subscription,
    auth_token: str | None,
    correlation_id: str,
    adapter: GatewayAdapterInterface | None = None,
) -> None:
    """Internal deprovisioning logic with a given DB session."""
    if uses_demo_route(subscription):
        # The revoked entitlement is private, the catalog route is shared.
        await _mark_deprovisioned(db, subscription)
        return
    subscription.provisioning_status = ProvisioningStatus.DEPROVISIONING
    await db.commit()

    if adapter is None:
        try:
            adapter = await _resolve_adapter(db, subscription)
        except CredentialResolutionError:
            adapter = None
    if adapter is None:
        subscription.provisioning_status = ProvisioningStatus.DEPROVISIONING_FAILED
        subscription.provisioning_error = "Deprovision failed: no gateway adapter resolved for existing gateway_app_id"
        await db.commit()
        _DEPROVISION_ADAPTER_UNRESOLVED.inc()
        logger.error(
            "Deprovision failed for subscription %s: no gateway adapter resolved",
            subscription.id,
            extra={
                "correlation_id": correlation_id,
                "tenant_id": subscription.tenant_id,
                "subscription_id": str(subscription.id),
                "ops_alert": "deprovision_failed",
            },
        )
        return

    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with _connected(adapter):
                await _cleanup_rate_limit_policy(adapter, subscription, auth_token, correlation_id)
                result = await adapter.deprovision_application(subscription.gateway_app_id, auth_token=auth_token)

            if not result.success:
                raise RuntimeError(result.error or "Adapter returned failure")

            await _mark_deprovisioned(db, subscription)

            logger.info(
                f"Deprovisioned gateway app for subscription {subscription.id} (attempt {attempt})",
                extra={"correlation_id": correlation_id, "tenant_id": subscription.tenant_id},
            )
            return

        except Exception as e:
            last_error = str(e)
            logger.warning(
                f"Deprovision attempt {attempt}/{MAX_RETRIES} failed for " f"subscription {subscription.id}: {e}",
                extra={"correlation_id": correlation_id},
            )

            if attempt < MAX_RETRIES:
                delay = RETRY_DELAYS[attempt - 1]
                await asyncio.sleep(delay)

    # All retries exhausted.
    subscription.provisioning_status = ProvisioningStatus.DEPROVISIONING_FAILED
    subscription.provisioning_error = f"Deprovision failed after {MAX_RETRIES} attempts: {last_error}"
    await db.commit()
    _DEPROVISION_RETRIES_EXHAUSTED.inc()

    logger.error(
        f"Deprovision failed after {MAX_RETRIES} attempts for subscription {subscription.id}: {last_error}",
        extra={
            "correlation_id": correlation_id,
            "tenant_id": subscription.tenant_id,
            "subscription_id": str(subscription.id),
            "ops_alert": "deprovision_failed",
        },
    )
