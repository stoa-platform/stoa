"""Gateway Sync Engine — reconciles desired vs actual state across gateways.

Implements two parallel activities:
1. Event-driven: Consumes gateway-sync-requests Kafka topic for immediate syncs
2. Periodic: Runs every SYNC_ENGINE_INTERVAL_SECONDS for reconciliation + drift detection

Pipeline: Control-Plane API -> Kafka -> SyncEngine -> Gateway Adapters -> DB update

Follows the ErrorSnapshotConsumer threading pattern for Kafka consumption
(kafka-python is synchronous) combined with an asyncio periodic loop.
"""

import asyncio
import contextlib
import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import yaml
from kafka import KafkaConsumer
from kafka.errors import KafkaError
from prometheus_client import Counter
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import _get_session_factory
from ..models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment, PolicySyncStatus
from ..models.gateway_instance import GatewayInstanceStatus
from ..repositories.gateway_deployment import GatewayDeploymentRepository
from ..repositories.gateway_instance import GatewayInstanceRepository
from ..services.credential_resolver import (
    AgentManagedGatewayError,
    create_adapter_with_credentials,
)
from ..services.kafka_service import Topics, kafka_service
from ..services.sync_step_tracker import SyncStepTracker

logger = logging.getLogger(__name__)

# ── Prometheus drift metrics (CAB-2026) ───────────────────────────────

CATALOG_PREFIX = "catalog"

DRIFT_DETECTED_TOTAL = Counter(
    f"{CATALOG_PREFIX}_drift_detected_total",
    "Total drift events detected between desired and actual gateway state",
    ["tenant_id", "repair_mode"],
)

DRIFT_REPAIRED_TOTAL = Counter(
    f"{CATALOG_PREFIX}_drift_repaired_total",
    "Total drift events auto-repaired via commit or PR",
    ["mode"],
)

CONSUMER_GROUP = "sync-engine"


async def _lock_unchanged(session: AsyncSession, deployment: GatewayDeployment) -> bool:
    """A timeout or drift observation may predate a removal or a newer generation."""
    expected = deployment.sync_status, deployment.desired_generation
    await session.refresh(deployment, with_for_update=True)
    return (deployment.sync_status, deployment.desired_generation) == expected


class SyncEngine:
    """Reconciliation engine for multi-gateway deployments.

    Uses threading for Kafka consumption (kafka-python is synchronous)
    and asyncio for periodic reconciliation and adapter calls.
    """

    def __init__(self):
        self._running = False
        self._consumer: KafkaConsumer | None = None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._semaphore: asyncio.Semaphore | None = None

    async def start(self) -> None:
        """Start the sync engine (event consumer + periodic loop)."""
        logger.info("Starting Sync Engine...")
        self._loop = asyncio.get_event_loop()
        self._running = True
        self._semaphore = asyncio.Semaphore(settings.SYNC_ENGINE_MAX_CONCURRENT)

        # Start Kafka consumer in a background thread
        self._thread = threading.Thread(target=self._consume_thread, daemon=True)
        self._thread.start()

        logger.info(
            "Sync Engine started (interval=%ds, max_concurrent=%d, max_retries=%d)",
            settings.SYNC_ENGINE_INTERVAL_SECONDS,
            settings.SYNC_ENGINE_MAX_CONCURRENT,
            settings.SYNC_ENGINE_RETRY_MAX,
        )

        # Run periodic reconciliation loop (blocks until _running is False)
        await self._periodic_loop()

    async def stop(self) -> None:
        """Stop the sync engine."""
        logger.info("Stopping Sync Engine...")
        self._running = False
        if self._consumer:
            self._consumer.close()
        logger.info("Sync Engine stopped")

    # ── Kafka consumer thread ──────────────────────────────────────────

    def _consume_thread(self) -> None:
        """Thread that runs the Kafka consumer for immediate sync triggers."""
        try:
            self._consumer = self._create_consumer()
            if self._consumer is None:
                logger.warning("Sync Engine Kafka consumer not available, event-driven sync disabled")
                return

            logger.info("Sync Engine Kafka consumer connected, listening on %s", Topics.GATEWAY_SYNC_REQUESTS)

            while self._running:
                try:
                    messages = self._consumer.poll(timeout_ms=1000)
                    for _topic_partition, records in messages.items():
                        for message in records:
                            if not self._running:
                                break
                            self._handle_sync_event(message)
                except Exception as e:
                    if self._running:
                        logger.error("Error polling sync messages: %s", e, exc_info=True)

        except Exception as e:
            logger.error("Error in sync engine consumer thread: %s", e, exc_info=True)
        finally:
            if self._consumer:
                self._consumer.close()

    def _create_consumer(self) -> KafkaConsumer | None:
        """Create and configure Kafka consumer for sync requests."""
        try:
            kafka_config = {
                "bootstrap_servers": settings.KAFKA_BOOTSTRAP_SERVERS.split(","),
                "group_id": CONSUMER_GROUP,
                "auto_offset_reset": "latest",
                "enable_auto_commit": True,
                "value_deserializer": lambda m: json.loads(m.decode("utf-8")),
            }

            # Add SASL config if credentials are provided
            if hasattr(settings, "KAFKA_SASL_USERNAME") and settings.KAFKA_SASL_USERNAME:
                kafka_config.update(
                    {
                        "security_protocol": "SASL_PLAINTEXT",
                        "sasl_mechanism": "SCRAM-SHA-256",
                        "sasl_plain_username": settings.KAFKA_SASL_USERNAME,
                        "sasl_plain_password": settings.KAFKA_SASL_PASSWORD,
                    }
                )

            return KafkaConsumer(Topics.GATEWAY_SYNC_REQUESTS, **kafka_config)

        except KafkaError as e:
            logger.error("Failed to create Kafka consumer for sync engine: %s", e)
            return None

    def _handle_sync_event(self, message) -> None:
        """Handle a sync request from Kafka — dispatches to async reconcile."""
        try:
            data = message.value
            payload = data.get("payload", {})
            deployment_id = payload.get("deployment_id")
            if not deployment_id:
                logger.warning("Sync event missing deployment_id: %s", data)
                return

            if self._loop:
                future = asyncio.run_coroutine_threadsafe(
                    self._reconcile_one(UUID(deployment_id)),
                    self._loop,
                )
                future.add_done_callback(self._reconcile_callback)
        except Exception as e:
            logger.error("Failed to handle sync event: %s", e, exc_info=True)

    @staticmethod
    def _reconcile_callback(future):
        """Log any exceptions from async reconcile dispatched from thread."""
        try:
            future.result()
        except Exception as e:
            logger.error("Reconcile from Kafka event failed: %s", e, exc_info=True)

    # ── Periodic reconciliation loop ───────────────────────────────────

    async def _periodic_loop(self) -> None:
        """Periodic reconciliation loop — runs every SYNC_ENGINE_INTERVAL_SECONDS."""
        while self._running:
            try:
                # Phase A: Reconcile actionable deployments
                await self._reconcile_all()

                # Phase B: Drift detection on SYNCED deployments
                await self._detect_drift()

            except Exception as e:
                logger.error("Error in periodic reconciliation: %s", e, exc_info=True)

            # Sleep in 1-second intervals to check _running flag
            for _ in range(settings.SYNC_ENGINE_INTERVAL_SECONDS):
                if not self._running:
                    return
                await asyncio.sleep(1)

    # ── Phase A: Reconcile actionable deployments ──────────────────────

    async def _reconcile_all(self) -> None:
        """Fetch all actionable deployments and reconcile them concurrently."""
        async with _get_session_factory()() as session:
            repo = GatewayDeploymentRepository(session)
            deployments = await repo.list_by_statuses(
                [
                    DeploymentSyncStatus.PENDING,
                    DeploymentSyncStatus.SYNCING,
                    DeploymentSyncStatus.DRIFTED,
                    DeploymentSyncStatus.ERROR,
                    DeploymentSyncStatus.DELETING,
                ]
            )

            if not deployments:
                return

            # Filter out SYNCING deployments that are still fresh (inline sync in progress)
            stale_threshold = datetime.now(UTC) - timedelta(seconds=settings.SYNC_ENGINE_INTERVAL_SECONDS)
            deployments = [
                dep
                for dep in deployments
                if dep.sync_status != DeploymentSyncStatus.SYNCING
                or (dep.last_sync_attempt and dep.last_sync_attempt < stale_threshold)
            ]

            if not deployments:
                return

            logger.info("Reconciling %d deployments", len(deployments))

            now = datetime.now(UTC)
            timeout_seconds = getattr(settings, "SYNC_ENGINE_PENDING_TIMEOUT_SECONDS", 0)
            if not isinstance(timeout_seconds, int | float):
                timeout_seconds = 0

            # Fail old PENDING/SYNCING records explicitly instead of leaving
            # them as an ambiguous in-progress state forever.
            actionable = []
            for dep in deployments:
                if timeout_seconds > 0 and dep.sync_status in (
                    DeploymentSyncStatus.PENDING,
                    DeploymentSyncStatus.SYNCING,
                ):
                    stale_after = timedelta(seconds=timeout_seconds)
                    reference_time = dep.last_sync_attempt or dep.desired_at or dep.created_at
                    if reference_time and now - reference_time > stale_after:
                        if not await _lock_unchanged(session, dep):
                            continue
                        dep.sync_status = DeploymentSyncStatus.ERROR
                        dep.sync_error = (
                            f"Gateway did not acknowledge deployment within {timeout_seconds} seconds; "
                            "force sync or redeploy after checking the target gateway."
                        )
                        dep.sync_attempts = max(dep.sync_attempts, settings.SYNC_ENGINE_RETRY_MAX)
                        await repo.update(dep)
                        continue

                if (
                    dep.sync_status == DeploymentSyncStatus.ERROR
                    and dep.sync_attempts >= settings.SYNC_ENGINE_RETRY_MAX
                ):
                    logger.debug(
                        "Deployment %s exceeded max retries (%d), skipping",
                        dep.id,
                        settings.SYNC_ENGINE_RETRY_MAX,
                    )
                    continue
                actionable.append(dep)

            if not actionable:
                await session.commit()
                return

            await session.commit()

            # Dispatch bounded concurrent tasks
            tasks = [self._reconcile_one(dep.id) for dep in actionable]
            await asyncio.gather(*tasks, return_exceptions=True)

    # ── Core reconciliation for one deployment ─────────────────────────

    async def _reconcile_one(self, deployment_id: UUID) -> None:
        """Reconcile a single deployment against its gateway."""
        async with self._semaphore, _get_session_factory()() as session:
            repo = GatewayDeploymentRepository(session)
            gw_repo = GatewayInstanceRepository(session)

            deployment = await repo.get_by_id(deployment_id, for_update=True)
            if not deployment:
                logger.warning("Deployment %s not found, skipping", deployment_id)
                return

            gateway = await gw_repo.get_by_id(deployment.gateway_instance_id)
            if not gateway:
                logger.error(
                    "Gateway %s not found for deployment %s",
                    deployment.gateway_instance_id,
                    deployment_id,
                )
                if deployment.sync_status != DeploymentSyncStatus.DELETING:
                    deployment.sync_status = DeploymentSyncStatus.ERROR
                deployment.sync_error = "Gateway instance not found"
                await repo.update(deployment)
                await session.commit()
                return

            # Generation check (CAB-1950): skip if this generation was already attempted
            if deployment.attempted_generation >= deployment.desired_generation and deployment.sync_status not in (
                DeploymentSyncStatus.ERROR,
                DeploymentSyncStatus.DELETING,
            ):
                logger.debug(
                    "Deployment %s: generation %d already attempted (desired=%d), skipping",
                    deployment_id,
                    deployment.attempted_generation,
                    deployment.desired_generation,
                )
                return

            # Skip if gateway is offline
            if gateway.status == GatewayInstanceStatus.OFFLINE:
                logger.debug(
                    "Gateway %s is offline, skipping deployment %s",
                    gateway.name,
                    deployment_id,
                )
                return

            adapter = None
            tracker = SyncStepTracker()
            try:
                adapter = await create_adapter_with_credentials(
                    gateway.gateway_type.value,
                    gateway.base_url,
                    gateway.auth_config,
                    source=gateway.source,
                    gateway_name=gateway.name,
                    deployment_mode=getattr(gateway, "deployment_mode", None),
                    topology=getattr(gateway, "topology", None),
                )

                tracker.start("adapter_connected")
                await adapter.connect()
                tracker.complete("adapter_connected")

                if deployment.sync_status == DeploymentSyncStatus.DELETING:
                    await self._handle_delete(deployment, adapter, repo, session)
                elif deployment.sync_status in (
                    DeploymentSyncStatus.PENDING,
                    DeploymentSyncStatus.DRIFTED,
                    DeploymentSyncStatus.ERROR,
                ):
                    await self._handle_sync(deployment, adapter, repo, session, tracker)

            except AgentManagedGatewayError:
                logger.debug(
                    "Skipping push sync for agent-managed gateway %s (deployment %s)",
                    gateway.name,
                    deployment_id,
                )
                return
            except Exception as e:
                logger.error(
                    "Reconcile failed for deployment %s: %s",
                    deployment_id,
                    e,
                    exc_info=True,
                )
                # Mark current running step as failed, skip remaining
                if tracker.first_error() is None:
                    running = [s for s in tracker.to_list() if s.get("status") == "running"]
                    if running:
                        tracker.fail(running[-1]["name"], detail=str(e)[:500])
                    else:
                        tracker.start("adapter_connected")
                        tracker.fail("adapter_connected", detail=str(e)[:500])
                for skip_name in ("api_synced", "policies_applied"):
                    if not any(s.get("name") == skip_name for s in tracker.to_list()):
                        tracker.skip(skip_name, reason="previous step failed")

                # ERROR would make the next run publish again an API that is being removed.
                if deployment.sync_status != DeploymentSyncStatus.DELETING:
                    deployment.sync_status = DeploymentSyncStatus.ERROR
                deployment.sync_error = tracker.first_error() or str(e)[:500]
                deployment.sync_steps = tracker.to_list()
                deployment.sync_attempts += 1
                deployment.last_sync_attempt = datetime.now(UTC)
                await repo.update(deployment)
                await session.commit()
            finally:
                if adapter:
                    with contextlib.suppress(Exception):
                        await adapter.disconnect()

    async def _handle_sync(self, deployment, adapter, repo, session, tracker: SyncStepTracker) -> None:
        """Handle PENDING/DRIFTED/ERROR deployment — sync API to gateway."""
        now = datetime.now(UTC)
        deployment.sync_status = DeploymentSyncStatus.SYNCING
        deployment.last_sync_attempt = now
        await repo.update(deployment)
        await session.commit()

        tenant_id = (deployment.desired_state or {}).get("tenant_id", "")

        tracker.start("api_synced")
        generation = deployment.desired_generation
        try:
            result = await adapter.sync_api(deployment.desired_state, tenant_id)
        except Exception:
            if await _lock_unchanged(session, deployment):
                raise
            return

        # The SYNCING commit released the row. Read through the identity map and
        # hold the lock until the result (including policy state) is committed.
        current = await repo.get_by_id(deployment.id, for_update=True)
        if current is None or current.sync_status == DeploymentSyncStatus.DELETING:
            if not result.success:
                return
            resource_id = result.resource_id or deployment.gateway_resource_id
            if current is None:
                # A removal ACK won the race. Give the late route a fresh
                # tombstone so a failed compensating delete can be retried.
                current = await repo.create(
                    GatewayDeployment(
                        api_catalog_id=deployment.api_catalog_id,
                        gateway_instance_id=deployment.gateway_instance_id,
                        desired_state=deployment.desired_state,
                        desired_at=now,
                        desired_generation=generation + 1,
                        sync_status=DeploymentSyncStatus.DELETING,
                        gateway_resource_id=resource_id,
                    )
                )
            else:
                current.gateway_resource_id = resource_id
                await repo.update(current)
            await self._handle_delete(current, adapter, repo, session)
            return
        if current.sync_status != DeploymentSyncStatus.SYNCING or current.desired_generation != generation:
            return

        # Mark this generation as attempted regardless of outcome (CAB-1950)
        deployment.attempted_generation = deployment.desired_generation

        if result.success:
            tracker.complete("api_synced", detail=f"resource={result.resource_id}")
            deployment.sync_status = DeploymentSyncStatus.SYNCED
            deployment.actual_state = result.data or deployment.desired_state
            deployment.actual_at = now
            deployment.gateway_resource_id = result.resource_id or deployment.gateway_resource_id
            deployment.last_sync_success = now
            deployment.sync_error = None
            deployment.synced_generation = deployment.desired_generation

            # Sync bound policies (non-blocking — failure is warned, not fatal)
            tracker.start("policies_applied")
            policy_failures = []
            try:
                from ..repositories.gateway_policy import GatewayPolicyRepository

                policy_repo = GatewayPolicyRepository(session)
                policies = await policy_repo.get_policies_for_deployment(
                    api_catalog_id=deployment.api_catalog_id,
                    gateway_instance_id=deployment.gateway_instance_id,
                    tenant_id=tenant_id,
                )
                for policy in policies:
                    try:
                        policy_spec = {
                            "name": policy.name,
                            "type": policy.policy_type.value,
                            "config": policy.config,
                            "priority": policy.priority,
                            "api_id": deployment.gateway_resource_id,
                        }
                        await adapter.upsert_policy(policy_spec)
                    except Exception as pe:
                        policy_failures.append(str(pe)[:100])
                        logger.warning(
                            "Failed to apply policy %s to deployment %s: %s",
                            policy.id,
                            deployment.id,
                            pe,
                        )

                if not policies:
                    tracker.complete("policies_applied", detail="no policies bound")
                    deployment.policy_sync_status = None
                    deployment.policy_sync_error = None
                elif policy_failures:
                    tracker.fail(
                        "policies_applied",
                        detail=f"{len(policy_failures)} failed: {'; '.join(policy_failures)}"[:500],
                    )
                    deployment.policy_sync_status = PolicySyncStatus.PARTIAL
                    deployment.policy_sync_error = "; ".join(policy_failures)[:500]
                else:
                    tracker.complete("policies_applied", detail=f"{len(policies)} applied")
                    deployment.policy_sync_status = PolicySyncStatus.SYNCED
                    deployment.policy_sync_error = None
            except Exception as e:
                tracker.fail("policies_applied", detail=str(e)[:500])
                deployment.policy_sync_status = PolicySyncStatus.ERROR
                deployment.policy_sync_error = str(e)[:500]
                logger.warning("Policy sync failed for deployment %s: %s", deployment.id, e)

            deployment.sync_steps = tracker.to_list()
            deployment.sync_error = tracker.first_error()
            await repo.update(deployment)
            await session.commit()
            logger.info(
                "Synced deployment %s (resource=%s)",
                deployment.id,
                deployment.gateway_resource_id,
            )
        else:
            tracker.fail("api_synced", detail=result.error or "Sync failed")
            tracker.skip("policies_applied", reason="previous step failed")
            deployment.sync_status = DeploymentSyncStatus.ERROR
            deployment.sync_error = tracker.first_error()
            deployment.sync_steps = tracker.to_list()
            deployment.sync_attempts += 1
            await repo.update(deployment)
            await session.commit()
            logger.warning("Sync failed for deployment %s: %s", deployment.id, result.error)

    async def _handle_delete(self, deployment, adapter, repo, session) -> None:
        """Handle DELETING deployment — remove API from gateway."""
        if not deployment.gateway_resource_id:
            # A push in flight has yet to supply the ID, or an agent owns removal.
            return
        try:
            result = await adapter.delete_api(deployment.gateway_resource_id)
        except Exception as exc:
            deployment.sync_error = str(exc)[:500]
            deployment.sync_attempts += 1
            await repo.update(deployment)
            await session.commit()
            return
        if result.success:
            await repo.delete(deployment)
            await session.commit()
            logger.info("Deleted deployment %s from gateway", deployment.id)
        else:
            deployment.sync_error = result.error or "Delete failed"
            deployment.sync_attempts += 1
            deployment.last_sync_attempt = datetime.now(UTC)
            await repo.update(deployment)
            await session.commit()
            logger.warning("Delete failed for deployment %s: %s", deployment.id, result.error)

    # ── Phase B: Drift detection ───────────────────────────────────────

    async def _detect_drift(self) -> None:
        """Check SYNCED deployments for drift against gateway actual state."""
        async with _get_session_factory()() as session:
            repo = GatewayDeploymentRepository(session)
            synced = await repo.list_synced()

            if not synced:
                return

            logger.debug("Checking drift for %d synced deployments", len(synced))

            # Group by gateway to minimize adapter connections
            by_gateway: dict[UUID, list] = {}
            for dep in synced:
                by_gateway.setdefault(dep.gateway_instance_id, []).append(dep)

            gw_repo = GatewayInstanceRepository(session)

            for gw_id, deps in by_gateway.items():
                gateway = await gw_repo.get_by_id(gw_id)
                if not gateway or gateway.status == GatewayInstanceStatus.OFFLINE:
                    continue

                adapter = None
                try:
                    adapter = await create_adapter_with_credentials(
                        gateway.gateway_type.value,
                        gateway.base_url,
                        gateway.auth_config,
                        source=gateway.source,
                        gateway_name=gateway.name,
                        deployment_mode=getattr(gateway, "deployment_mode", None),
                        topology=getattr(gateway, "topology", None),
                    )
                    await adapter.connect()
                    apis = await adapter.list_apis()

                    # Build lookup of gateway APIs by resource ID
                    gw_api_map: dict[str, dict] = {}
                    for api in apis:
                        api_id = api.get("id") or api.get("apiId") or api.get("resource_id")
                        if api_id:
                            gw_api_map[str(api_id)] = api

                    drift_grace = timedelta(seconds=60)
                    now = datetime.now(UTC)

                    for dep in deps:
                        if not dep.gateway_resource_id:
                            continue

                        tenant_id = (dep.desired_state or {}).get("tenant_id", "")
                        gw_api = gw_api_map.get(dep.gateway_resource_id)
                        if gw_api is None:
                            # Skip freshly synced deployments — gateway may not have indexed yet
                            if dep.last_sync_success and (now - dep.last_sync_success) < drift_grace:
                                logger.debug(
                                    "Skipping drift check for %s — synced %ds ago (grace period)",
                                    dep.id,
                                    (now - dep.last_sync_success).total_seconds(),
                                )
                                continue
                            if not await _lock_unchanged(session, dep):
                                continue
                            dep.sync_status = DeploymentSyncStatus.DRIFTED
                            dep.sync_error = "API not found on gateway (external deletion)"
                            await repo.update(dep)
                            await self._emit_drift_event(dep, "api_missing")
                            DRIFT_DETECTED_TOTAL.labels(
                                tenant_id=tenant_id, repair_mode=settings.DRIFT_AUTO_REPAIR
                            ).inc()
                            logger.warning(
                                "Drift detected: deployment %s API missing from gateway",
                                dep.id,
                            )
                        else:
                            gw_hash = gw_api.get("spec_hash", "")
                            desired_hash = (dep.desired_state or {}).get("spec_hash", "")
                            # Detect drift: mismatch OR one side missing hash while the other has it
                            if (gw_hash or desired_hash) and gw_hash != desired_hash:
                                if not await _lock_unchanged(session, dep):
                                    continue
                                dep.sync_status = DeploymentSyncStatus.DRIFTED
                                dep.sync_error = (
                                    f"Spec hash mismatch: " f"desired={desired_hash[:8]}... actual={gw_hash[:8]}..."
                                )
                                await repo.update(dep)
                                await self._emit_drift_event(dep, "spec_hash_mismatch")
                                DRIFT_DETECTED_TOTAL.labels(
                                    tenant_id=tenant_id, repair_mode=settings.DRIFT_AUTO_REPAIR
                                ).inc()
                                await self._repair_drift(dep, gw_api, "spec_hash_mismatch")
                                logger.warning(
                                    "Drift detected: deployment %s spec hash mismatch",
                                    dep.id,
                                )

                    await session.commit()
                except AgentManagedGatewayError:
                    logger.debug(
                        "Skipping drift detection for agent-managed gateway %s",
                        gateway.name,
                    )
                except Exception as e:
                    logger.error(
                        "Drift detection failed for gateway %s: %s",
                        gateway.name,
                        e,
                        exc_info=True,
                    )
                finally:
                    if adapter:
                        with contextlib.suppress(Exception):
                            await adapter.disconnect()

    async def _emit_drift_event(self, deployment, drift_type: str) -> None:
        """Emit a drift-detected event to gateway-events topic."""
        tenant_id = (deployment.desired_state or {}).get("tenant_id", "")
        try:
            await kafka_service.publish(
                topic=Topics.GATEWAY_EVENTS,
                event_type="drift-detected",
                tenant_id=tenant_id,
                payload={
                    "deployment_id": str(deployment.id),
                    "gateway_instance_id": str(deployment.gateway_instance_id),
                    "drift_type": drift_type,
                },
            )
        except Exception as e:
            logger.warning("Failed to emit drift event: %s", e)

    async def _repair_drift(self, deployment, gw_api: dict, drift_type: str) -> None:
        """Auto-repair drift by committing or creating a PR with the actual gateway state.

        Modes (DRIFT_AUTO_REPAIR setting):
        - none: no repair (default)
        - commit: commit actual state directly to main
        - pr: create a PR with the drift changes
        """
        repair_mode = settings.DRIFT_AUTO_REPAIR
        if repair_mode == "none":
            return

        tenant_id = (deployment.desired_state or {}).get("tenant_id", "")
        api_name = (deployment.desired_state or {}).get("api_name", str(deployment.id))

        # Serialize gateway actual state as api.yaml
        api_content = {
            "id": gw_api.get("id") or gw_api.get("apiId") or str(deployment.id),
            "name": api_name,
            "spec_hash": gw_api.get("spec_hash", ""),
            "drift_source": "gateway",
            "drift_type": drift_type,
            "synced_at": datetime.now(UTC).isoformat(),
        }
        api_yaml = yaml.dump(api_content, default_flow_style=False, allow_unicode=True)
        file_path = f"tenants/{tenant_id}/apis/{api_name}/api.yaml"

        try:
            from ..services.github_service import GitHubService

            gh = GitHubService()
            await gh.connect()
            project_id = gh._catalog_project_id()

            actions = [{"action": "update", "file_path": file_path, "content": api_yaml}]
            commit_msg = f"drift: update {api_name} to match gateway state ({drift_type})"

            if repair_mode == "commit":
                await gh.batch_commit(project_id, actions, commit_msg)
                DRIFT_REPAIRED_TOTAL.labels(mode="commit").inc()
                logger.info("Drift auto-repaired via commit for %s (deployment %s)", api_name, deployment.id)
            elif repair_mode == "pr":
                branch = f"drift/{api_name}-{uuid4().hex[:8]}"
                await gh.create_pull_request(
                    project_id,
                    branch=branch,
                    title=commit_msg,
                    body=f"Auto-generated drift repair.\n\nDeployment: `{deployment.id}`\nDrift type: `{drift_type}`",
                    actions=actions,
                )
                DRIFT_REPAIRED_TOTAL.labels(mode="pr").inc()
                logger.info("Drift auto-repaired via PR for %s (deployment %s)", api_name, deployment.id)

            await gh.disconnect()

            # Emit repair event
            await kafka_service.publish(
                topic=Topics.GATEWAY_EVENTS,
                event_type="drift-repaired",
                tenant_id=tenant_id,
                payload={
                    "deployment_id": str(deployment.id),
                    "drift_type": drift_type,
                    "repair_mode": repair_mode,
                    "api_name": api_name,
                },
            )
        except Exception as e:
            logger.error("Drift auto-repair failed for deployment %s: %s", deployment.id, e, exc_info=True)


# Singleton instance
sync_engine = SyncEngine()
