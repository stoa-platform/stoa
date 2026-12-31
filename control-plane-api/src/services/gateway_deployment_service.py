"""Service layer for gateway deployment orchestration.

Extracts business logic from the gateway_deployments router and adds Kafka
event emission for the sync engine to consume.
"""

import hashlib
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.catalog import APICatalog
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance
from src.repositories.gateway_deployment import GatewayDeploymentRepository
from src.repositories.gateway_instance import GatewayInstanceRepository
from src.schemas.gateway import merge_xds
from src.services.credential_resolver import is_agent_managed
from src.services.gateway_topology import gateway_target, wire_value
from src.services.kafka_service import Topics, kafka_service
from src.services.sync_step_tracker import SyncStepTracker

logger = logging.getLogger(__name__)

LIFECYCLE_DEPLOYMENT_ENDPOINT = "POST /v1/tenants/{tenant_id}/apis/{api_id}/lifecycle/deployments"
API_DELETION_ENDPOINT = "DELETE /v1/tenants/{tenant_id}/apis/{api_id}"

# Announced at registration by the agents that also remove the routes of a webMethods gateway.
ROUTE_REMOVAL_CAPABILITY = "route_removal"
REMOVAL_NOT_SUPPORTED = (
    "The agent of this gateway does not remove routes: the gateway may still serve this API. "
    "Upgrade stoa-connect, and the new version will remove it."
)


class RemovalUnavailable(ValueError):
    """The control plane cannot safely request removal of a route or application."""


class EnvoyPrefixConflict(ValueError):
    """Another tenant owns an overlapping route on this gateway."""


class LifecycleManagedDeploymentError(ValueError):
    """The deployment exists, but only an operation on its API may change it."""


def _envoy_segment(value: str) -> str:
    """Keep normal IDs readable and encode unsafe IDs without merging distinct identifiers."""
    if re.fullmatch(r"[a-zA-Z0-9_.:-]+", value) and value not in (".", ".."):
        return value
    return "~" + value.encode().hex()


def _is_removed_by_agent(gateway: GatewayInstance | None) -> bool:
    """Only the agent of such a gateway can remove a route from it."""
    return (
        gateway is not None
        and gateway_target(gateway) in ("kong", "webmethods")
        and is_agent_managed(
            gateway.source, wire_value(gateway.gateway_type), gateway.deployment_mode, gateway.topology
        )
    )


def _removal_warning(gateway: GatewayInstance | None) -> str | None:
    """Tell why nobody will confirm a removal: older agents ignore those of a webMethods gateway."""
    if gateway is None or gateway_target(gateway) != "webmethods" or not _is_removed_by_agent(gateway):
        return None
    if ROUTE_REMOVAL_CAPABILITY in (gateway.capabilities or []):
        return None
    logger.warning("The agent of gateway %s does not remove routes: upgrade stoa-connect", gateway.name)
    return REMOVAL_NOT_SUPPORTED


def _named_like_route_table(desired_state: dict | None, api_catalog_id: UUID) -> dict | None:
    """Give an event the id, name and path that the polled route table gives the same route."""
    state = desired_state or {}
    # Envoy states already have them. Without a name, the route table would invent one.
    if state.get("target_gateway_type") == "envoy" or not (state.get("api_name") or state.get("apiName")):
        return desired_state
    from src.adapters.stoa.mappers import map_api_spec_to_stoa

    route = map_api_spec_to_stoa({"api_catalog_id": str(api_catalog_id), **state}, "")
    return {**state, **{key: route[key] for key in ("id", "name", "path_prefix")}}


def _prefixes_overlap(left: str, right: str) -> bool:
    # A final slash enforces segment boundaries and makes / overlap every route.
    left = left.rstrip("/") + "/"
    right = right.rstrip("/") + "/"
    return left.startswith(right) or right.startswith(left)


def _valid_envoy_backend(value: object) -> bool:
    if not isinstance(value, str) or re.search(r"[\s\\?#\x00-\x1f]", value):
        return False
    try:
        url = urlsplit(value)
        host = url.hostname
        if not host or url.scheme not in ("http", "https") or url.path not in ("", "/"):
            return False
        if url.username is not None or url.port == 0 or url.netloc.endswith(":"):
            return False
        if ":" in host:
            # urlsplit validates bracketed IPv6 addresses.
            return bool(re.fullmatch(r"\[[0-9a-fA-F:.]+\](?::[0-9]+)?", url.netloc))
        return len(host) <= 253 and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.removesuffix(".").split(".")
        )
    except ValueError:
        return False


def envoy_route_errors(state: dict) -> dict[str, str]:
    errors = {}
    for key in ("api_id", "api_catalog_id", "tenant_id"):
        if not isinstance(state.get(key), str) or not state[key].strip():
            errors[key] = "A non-empty route identity is required"
    route_id = state.get("id") or state.get("api_catalog_id")
    if not isinstance(route_id, str) or not route_id.strip():
        errors["id"] = "Cannot derive a route ID"
    prefix = state.get("path_prefix")
    if prefix not in (None, "") and (not isinstance(prefix, str) or not prefix.startswith("/")):
        errors["path_prefix"] = "Route prefix must start with /"
    elif prefix and (
        re.search(r"[\\\s%?#\x00-\x1f\x7f]|//", prefix) or any(part in (".", "..") for part in prefix.split("/"))
    ):
        errors["path_prefix"] = "Route prefix must be a normalized absolute path"
    if not _valid_envoy_backend(state.get("backend_url")):
        errors["backend_url"] = "Expected an HTTP(S) origin with a valid host and port, without credentials"
    return errors


class GatewayDeploymentService:
    """Business logic for deploying APIs to gateways."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.deploy_repo = GatewayDeploymentRepository(db)
        self.gw_repo = GatewayInstanceRepository(db)

    @staticmethod
    def _desired_state_git_metadata(api_catalog) -> dict:
        """Return Git provenance metadata for a materialized desired state."""
        git_path = getattr(api_catalog, "git_path", None) or (
            f"tenants/{api_catalog.tenant_id}/apis/{api_catalog.api_name}"
        )
        git_commit_sha = getattr(api_catalog, "git_commit_sha", None)
        if git_commit_sha:
            return {
                "desired_source": "git",
                "git_sync_status": "up_to_date",
                "desired_commit_sha": git_commit_sha,
                "desired_git_path": git_path,
            }
        return {
            "desired_source": "db_shortcut",
            "git_sync_status": "git_sync_disabled" if not settings.GIT_SYNC_ON_WRITE else "missing_commit",
            "desired_commit_sha": None,
            "desired_git_path": git_path,
        }

    @staticmethod
    def build_desired_state(api_catalog) -> dict:
        """Build desired state dict from an API catalog entry.

        Computes a SHA256 spec_hash from the OpenAPI spec or metadata.
        """
        spec_data = api_catalog.openapi_spec or api_catalog.api_metadata or {}
        spec_hash = hashlib.sha256(json.dumps(spec_data, sort_keys=True, default=str).encode()).hexdigest()

        # Extract backend_url from OpenAPI servers or api_metadata
        backend_url = ""
        metadata = api_catalog.api_metadata or {}
        if isinstance(metadata, dict):
            backend_url = metadata.get("backend_url", metadata.get("url", ""))
        if not backend_url and isinstance(spec_data, dict):
            servers = spec_data.get("servers", [])
            if servers and isinstance(servers, list) and isinstance(servers[0], dict):
                backend_url = servers[0].get("url", "")

        # Extract HTTP methods from OpenAPI spec paths
        methods: set[str] = set()
        if isinstance(spec_data, dict):
            paths = spec_data.get("paths", {})
            if isinstance(paths, dict):
                for path_item in paths.values():
                    if isinstance(path_item, dict):
                        for method in path_item:
                            if method.lower() in {"get", "post", "put", "patch", "delete", "head", "options"}:
                                methods.add(method.upper())

        return {
            "spec_hash": spec_hash,
            "version": api_catalog.version,
            "api_name": api_catalog.api_name,
            "api_id": api_catalog.api_id,
            "api_catalog_id": str(api_catalog.id),
            "tenant_id": api_catalog.tenant_id,
            "backend_url": backend_url,
            "methods": sorted(methods) if methods else ["GET", "POST", "PUT", "DELETE"],
            "activated": True,
            "openapi_spec": spec_data if spec_data else None,
            **GatewayDeploymentService._desired_state_git_metadata(api_catalog),
        }

    @staticmethod
    def _requires_git_backed_desired_state(gateway) -> bool:
        """Return True for environments where direct DB-only deployment is forbidden."""
        environment = (getattr(gateway, "environment", "") or "").strip().lower()
        return environment in {"prod", "production"}

    @classmethod
    def require_git_backed_desired_state(cls, api_catalog: APICatalog, gateway: Any) -> None:
        """Apply the same production provenance gate to every deployment path."""
        if cls._requires_git_backed_desired_state(gateway) and not getattr(api_catalog, "git_commit_sha", None):
            raise PermissionError(
                "Production deployment requires a Git-backed UAC/catalog desired state "
                f"before targeting gateway '{gateway.name}'."
            )

    @classmethod
    def build_desired_state_for_gateway(cls, api_catalog, gateway, *, target_source: str) -> dict:
        """Build desired state and stamp the concrete gateway target."""
        state = {
            **cls.build_desired_state(api_catalog),
            "target_gateway_name": getattr(gateway, "name", None),
            "target_environment": getattr(gateway, "environment", None),
            "target_source": target_source,
        }

        if gateway_target(gateway) == "envoy":
            metadata = api_catalog.api_metadata or {}
            prefix = metadata.get("path_prefix") if isinstance(metadata, dict) else None
            if prefix in (None, ""):
                prefix = f"/{_envoy_segment(api_catalog.tenant_id)}/{_envoy_segment(api_catalog.api_id)}"
            state.update(
                target_gateway_type="envoy",
                id=str(api_catalog.id) if api_catalog.id else "",
                name=api_catalog.api_name,
                path_prefix=prefix,
            )
            if not api_catalog.id:
                state["api_catalog_id"] = ""
        return state

    @staticmethod
    def _pending_xds(deployment: GatewayDeployment, gateway: GatewayInstance) -> None:
        deployment.actual_state = merge_xds(deployment.actual_state, pending=True)
        gateway.health_details = merge_xds(gateway.health_details, pending=True)

    async def _envoy_for_retry(self, deployment: GatewayDeployment) -> GatewayInstance | None:
        gateway = await self.db.get(GatewayInstance, deployment.gateway_instance_id)
        if gateway and gateway_target(gateway) == "envoy":
            await self.db.refresh(gateway, with_for_update=True)
            await self.db.refresh(deployment, with_for_update=True)
            if gateway_target(gateway) == "envoy":
                return gateway
        return None

    async def deploy_api(
        self,
        api_catalog_id: UUID,
        gateway_instance_ids: list[UUID],
        emit_sync_requests: bool = True,
    ) -> list[GatewayDeployment]:
        """Deploy an API to one or more gateways.

        Creates or updates GatewayDeployment records with PENDING status,
        then emits Kafka events on gateway-sync-requests.

        Raises:
            ValueError: If API catalog entry or gateway not found.
        """
        # Keep the catalog live until the inline push and deployment write commit.
        result = await self.db.execute(
            select(APICatalog).where(APICatalog.id == api_catalog_id, APICatalog.deleted_at.is_(None)).with_for_update()
        )
        api_catalog = result.scalar_one_or_none()
        if not api_catalog:
            raise ValueError("API catalog entry not found")
        if _is_lifecycle_managed_catalog(api_catalog):
            raise PermissionError(
                f"API '{api_catalog.api_id}' is lifecycle-managed. Use {LIFECYCLE_DEPLOYMENT_ENDPOINT} instead."
            )

        now = datetime.now(UTC)
        deployments: list[GatewayDeployment] = []
        unchanged_envoy: set[UUID] = set()

        # Validate the entire batch before any deployment or gateway state is changed.
        targets: list[tuple[UUID, GatewayInstance, dict]] = []
        for gw_id in gateway_instance_ids:
            gateway = await self.gw_repo.get_by_id(gw_id)
            if not gateway:
                raise ValueError(f"Gateway instance {gw_id} not found")
            if gateway_target(gateway) == "envoy":
                await self.db.refresh(gateway, with_for_update=True)
            if not gateway.enabled:
                raise PermissionError(f"Gateway '{gateway.name}' is disabled. Enable it before deploying.")
            self.require_git_backed_desired_state(api_catalog, gateway)

            desired_state = self.build_desired_state_for_gateway(api_catalog, gateway, target_source="direct")
            if desired_state.get("target_gateway_type") == "envoy":
                if errors := envoy_route_errors(desired_state):
                    raise ValueError(f"Invalid Envoy route for {gateway.name}: {errors}")
                # The gateway row lock serializes competing claims, including explicit vs default prefixes.
                prefixes = await self.deploy_repo.other_tenant_prefixes(gw_id, api_catalog.tenant_id)
                if any(_prefixes_overlap(desired_state["path_prefix"], other) for other in prefixes):
                    raise EnvoyPrefixConflict("Envoy path prefix overlaps another tenant's route on this gateway")
            targets.append((gw_id, gateway, desired_state))

        for gw_id, gateway, desired_state in targets:
            envoy = desired_state.get("target_gateway_type") == "envoy"
            existing = await self.deploy_repo.get_by_api_and_gateway(api_catalog_id, gw_id)
            if existing:
                deleting = existing.sync_status == DeploymentSyncStatus.DELETING
                if existing.desired_state == desired_state and not deleting:
                    if envoy:
                        unchanged_envoy.add(existing.id)
                    deployments.append(existing)
                    continue
                existing.desired_state = desired_state
                existing.desired_at = now
                existing.sync_status = DeploymentSyncStatus.PENDING
                existing.sync_error = None
                existing.sync_attempts = 0
                existing.desired_generation = (existing.desired_generation or 0) + 1
                if envoy:
                    self._pending_xds(existing, gateway)
                await self.deploy_repo.update(existing)
                deployments.append(existing)
            else:
                deployment = GatewayDeployment(
                    api_catalog_id=api_catalog_id,
                    gateway_instance_id=gw_id,
                    desired_state=desired_state,
                    desired_at=now,
                    sync_status=DeploymentSyncStatus.PENDING,
                )
                if envoy:
                    self._pending_xds(deployment, gateway)
                deployment = await self.deploy_repo.create(deployment)
                deployments.append(deployment)

        requests = [dep for dep in deployments if dep.id not in unchanged_envoy]
        if requests and emit_sync_requests and settings.is_sync_engine_enabled:
            await self._emit_sync_requests(requests, api_catalog.tenant_id)

        if requests and settings.is_sse_enabled:
            await self._emit_sse_events(requests, api_catalog.tenant_id)

        # Record event_emitted step for observability
        for dep in requests:
            tracker = SyncStepTracker.from_list(dep.sync_steps or [])
            tracker.start("event_emitted")
            tracker.complete(
                "event_emitted",
                detail=f"kafka={'yes' if emit_sync_requests and settings.is_sync_engine_enabled else 'no'} "
                f"sse={'yes' if settings.is_sse_enabled else 'no'}",
            )
            dep.sync_steps = tracker.to_list()
            await self.deploy_repo.update(dep)

        logger.info(
            "Deployed API %s to %d gateway(s) (mode=%s)",
            api_catalog.api_name,
            len(deployments),
            settings.DEPLOY_MODE,
        )
        return deployments

    async def undeploy(self, deployment_id: UUID) -> None:
        """Undeploy an API from a gateway."""
        deployment = await self.deploy_repo.get_by_id(deployment_id)
        if not deployment:
            raise ValueError("Deployment not found")
        await self._raise_if_lifecycle_managed_deployment(deployment, removal=True)

        if await self._remove(deployment) and settings.is_sync_engine_enabled:
            await self._emit_sync_request(deployment)

    async def undeploy_deleted_api(self, api_catalog_id: UUID) -> list[GatewayDeployment]:
        """Take an API that is being deleted off every gateway, lifecycle-managed or not.

        Once the deletion is committed, the caller passes the result to request_sync().
        """
        deployments = await self.deploy_repo.list_by_api(api_catalog_id)
        # Always lock the gateways in the same order.
        deployments.sort(key=lambda deployment: str(deployment.gateway_instance_id))
        removed = []
        for deployment in deployments:
            gateway = await self.gw_repo.get_by_id(cast(UUID, deployment.gateway_instance_id))
            if not gateway:
                raise RemovalUnavailable("Cannot confirm route removal for a missing gateway.")
            target = gateway_target(gateway)
            agent = is_agent_managed(
                wire_value(gateway.source), wire_value(gateway.gateway_type), gateway.deployment_mode, gateway.topology
            )
            # Unlike a standalone undeploy, API deletion requires a working removal path now.
            agent_can_remove = _is_removed_by_agent(gateway) and _removal_warning(gateway) is None
            if target != "envoy" and not agent_can_remove:
                native = target == "stoa" and not agent
                push = (
                    not agent
                    and target == wire_value(gateway.gateway_type)
                    and settings.SYNC_ENGINE_ENABLED
                    and settings.is_sync_engine_enabled
                    and bool(deployment.gateway_resource_id)
                )
                if not native and not push:
                    raise RemovalUnavailable("No supported route removal path for this gateway. Verify removal first.")
            if deployment.sync_status != DeploymentSyncStatus.DELETING and await self._remove(deployment):
                removed.append(deployment)
        return removed

    async def request_sync(self, deployments: list[GatewayDeployment], tenant_id: str) -> None:
        """Ask the sync engine to handle committed deployments now."""
        if settings.is_sync_engine_enabled:
            await self._emit_sync_requests(deployments, tenant_id)

    async def _remove(self, deployment: GatewayDeployment) -> bool:
        """Remove a deployment. Return True if its gateway must still remove the route.

        Keep a deletion tombstone for Envoy, SSE, previously synced resources and Kong or
        webMethods behind an agent: that agent acknowledges a route without any resource
        ID, so only the tombstone tells it to remove the route.
        """
        envoy = await self._envoy_for_retry(deployment)
        if not envoy:
            await self.db.refresh(deployment, with_for_update=True)
        gateway = await self.db.get(GatewayInstance, deployment.gateway_instance_id)
        if not (
            envoy
            or deployment.sync_status == DeploymentSyncStatus.SYNCING
            or deployment.gateway_resource_id
            or settings.is_sse_enabled
            or _is_removed_by_agent(gateway)
        ):
            await self.deploy_repo.delete(deployment)
            return False
        if envoy:
            if deployment.sync_status == DeploymentSyncStatus.DELETING:
                return False
            self._pending_xds(deployment, envoy)
        deployment.sync_status = DeploymentSyncStatus.DELETING
        deployment.sync_error = _removal_warning(gateway) or deployment.sync_error
        deployment.desired_generation = (deployment.desired_generation or 0) + 1
        await self.deploy_repo.update(deployment)
        if settings.is_sse_enabled:
            # Fail the transaction if enqueueing fails. The session publishes
            # only after the outer commit and discards the queue on rollback.
            self.queue_sse_event(self.db, deployment, (deployment.desired_state or {}).get("tenant_id", ""))
        return True

    async def force_sync(self, deployment_id: UUID) -> GatewayDeployment:
        """Force re-sync a deployment (reset to PENDING, emit Kafka)."""
        deployment = await self.deploy_repo.get_by_id(deployment_id)
        if not deployment:
            raise ValueError("Deployment not found")
        # Retrying a removal publishes nothing.
        removal = deployment.sync_status == DeploymentSyncStatus.DELETING
        await self._raise_if_lifecycle_managed_deployment(deployment, removal=removal)

        envoy = await self._envoy_for_retry(deployment)
        if envoy:
            self._pending_xds(deployment, envoy)
        else:
            await self.db.refresh(deployment, with_for_update=True)
        # A retry must not publish again an API that is being removed.
        deployment.sync_error = None
        if deployment.sync_status != DeploymentSyncStatus.DELETING:
            deployment.sync_status = DeploymentSyncStatus.PENDING
        else:
            deployment.sync_error = _removal_warning(await self.db.get(GatewayInstance, deployment.gateway_instance_id))
        deployment.sync_attempts = 0
        deployment.desired_generation = (deployment.desired_generation or 0) + 1
        await self.deploy_repo.update(deployment)

        if settings.is_sync_engine_enabled:
            await self._emit_sync_request(deployment)
        if settings.is_sse_enabled:
            await self._emit_sse_events([deployment], (deployment.desired_state or {}).get("tenant_id", ""))
        return deployment

    async def _emit_sync_requests(self, deployments: list[GatewayDeployment], tenant_id: str) -> None:
        """Emit Kafka events for a batch of deployments."""
        for dep in deployments:
            try:
                await kafka_service.publish(
                    topic=Topics.GATEWAY_SYNC_REQUESTS,
                    event_type="sync-deployment",
                    tenant_id=tenant_id or "",
                    payload={"deployment_id": str(dep.id)},
                )
            except Exception as e:
                logger.warning("Failed to emit sync request for %s: %s", dep.id, e)

    async def _emit_sync_request(self, deployment: GatewayDeployment) -> None:
        """Emit a single Kafka sync request event."""
        tenant_id = (deployment.desired_state or {}).get("tenant_id", "")
        try:
            await kafka_service.publish(
                topic=Topics.GATEWAY_SYNC_REQUESTS,
                event_type="sync-deployment",
                tenant_id=tenant_id,
                payload={"deployment_id": str(deployment.id)},
            )
        except Exception as e:
            logger.warning("Failed to emit sync request for %s: %s", deployment.id, e)

    @staticmethod
    def queue_sse_event(db: AsyncSession, dep: GatewayDeployment, tenant_id: str) -> None:
        """Queue one O1 payload in its transaction; delivery happens after commit."""
        from src.events.transactional import queue_link_event

        queue_link_event(
            db,
            tenant_id=tenant_id,
            event_type="undeploy" if dep.sync_status == DeploymentSyncStatus.DELETING else "sync-deployment",
            data={
                "deployment_id": str(dep.id),
                "api_catalog_id": str(dep.api_catalog_id),
                "gateway_instance_id": str(dep.gateway_instance_id),
                "sync_status": dep.sync_status.value,
                "desired_state": _named_like_route_table(dep.desired_state, dep.api_catalog_id),
                "desired_generation": dep.desired_generation,
            },
            gateway_id=str(dep.gateway_instance_id),
        )

    async def _emit_sse_events(self, deployments: list[GatewayDeployment], tenant_id: str) -> None:
        """Preserve the existing producer's best-effort notification behavior."""
        for dep in deployments:
            try:
                self.queue_sse_event(self.db, dep, tenant_id)
            except Exception as e:
                logger.warning("Failed to emit SSE event for deployment %s: %s", dep.id, e)

    async def _raise_if_lifecycle_managed_deployment(self, deployment: GatewayDeployment, *, removal: bool) -> None:
        """Let only the lifecycle change a live API. What a deleted API left behind can still be removed."""
        result = await self.db.execute(select(APICatalog).where(APICatalog.id == deployment.api_catalog_id))
        api_catalog = result.scalar_one_or_none()
        if api_catalog is None or not _is_lifecycle_managed_catalog(api_catalog):
            return
        if api_catalog.deleted_at is not None:
            if removal:
                return
            instead = "This API is deleted: remove the deployment instead."
        elif removal:
            instead = f"Delete the API with {API_DELETION_ENDPOINT} to remove its routes."
        else:
            instead = f"Use {LIFECYCLE_DEPLOYMENT_ENDPOINT} with force=true instead."
        raise LifecycleManagedDeploymentError(
            f"GatewayDeployment '{deployment.id}' belongs to lifecycle-managed API '{api_catalog.api_id}'. {instead}"
        )


def _is_lifecycle_managed_catalog(api_catalog: object) -> bool:
    metadata = getattr(api_catalog, "api_metadata", None)
    return isinstance(metadata, dict) and isinstance(metadata.get("lifecycle"), dict)
