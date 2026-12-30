"""Tests for SyncEngine worker (CAB-1388)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from src.adapters.gateway_adapter_interface import AdapterResult, GatewayAdapterInterface
from src.models.gateway_deployment import DeploymentSyncStatus, PolicySyncStatus
from src.models.gateway_instance import GatewayInstanceStatus
from src.models.gateway_policy import GatewayPolicy, PolicyType
from src.services.sync_step_tracker import SyncStepTracker
from src.workers.sync_engine import CONSUMER_GROUP, SyncEngine

# ── Helpers ──


def _make_session_factory(session):
    """Return a mock _get_session_factory that yields the given session."""
    mock_cm = AsyncMock()
    mock_cm.__aenter__ = AsyncMock(return_value=session)
    mock_cm.__aexit__ = AsyncMock(return_value=None)
    factory = MagicMock(return_value=mock_cm)
    return MagicMock(return_value=factory)


def _mock_session():
    s = AsyncMock()
    s.commit = AsyncMock()
    return s


def _mock_deployment(**kwargs):
    d = MagicMock()
    d.id = kwargs.get("id", uuid4())
    d.gateway_instance_id = kwargs.get("gateway_instance_id", uuid4())
    d.sync_status = kwargs.get("sync_status", DeploymentSyncStatus.PENDING)
    d.sync_attempts = kwargs.get("sync_attempts", 0)
    d.sync_error = kwargs.get("sync_error", None)
    d.desired_state = kwargs.get("desired_state", {"tenant_id": "acme"})
    d.actual_state = kwargs.get("actual_state", None)
    d.gateway_resource_id = kwargs.get("gateway_resource_id", "gw-res-1")
    d.api_catalog_id = kwargs.get("api_catalog_id", uuid4())
    d.last_sync_attempt = None
    d.last_sync_success = None
    d.desired_generation = kwargs.get("desired_generation", 1)
    d.attempted_generation = kwargs.get("attempted_generation", 0)
    d.synced_generation = kwargs.get("synced_generation", 0)
    return d


def _mock_gateway(**kwargs):
    from src.models.gateway_instance import GatewayInstanceStatus

    g = MagicMock()
    g.id = kwargs.get("id", uuid4())
    g.name = kwargs.get("name", "test-gw")
    g.status = kwargs.get("status", GatewayInstanceStatus.ONLINE)
    g.gateway_type = MagicMock(value=kwargs.get("gateway_type_value", "stoa"))
    g.base_url = kwargs.get("base_url", "http://gw:8080")
    g.auth_config = kwargs.get("auth_config", {})
    return g


def _mock_policy_repo(*policy_names: str) -> AsyncMock:
    policy_repo = AsyncMock()
    policy_repo.get_policies_for_deployment.return_value = [
        GatewayPolicy(id=uuid4(), name=name, policy_type=PolicyType.RATE_LIMIT, config={}, priority=100)
        for name in policy_names
    ]
    return policy_repo


async def _run_policy_sync(deployment: MagicMock, adapter: AsyncMock, policy_repo: AsyncMock) -> None:
    session = _mock_session()
    repo = AsyncMock()
    repo.get_by_id.return_value = deployment
    with patch("src.repositories.gateway_policy.GatewayPolicyRepository", return_value=policy_repo):
        await SyncEngine()._handle_sync(deployment, adapter, repo, session, SyncStepTracker())
    repo.get_by_id.assert_awaited_once_with(deployment.id, for_update=True)


# ── Constants ──


class TestConstants:
    def test_consumer_group(self):
        assert CONSUMER_GROUP == "sync-engine"


# ── Lifecycle ──


class TestSyncEngineLifecycle:
    def test_initial_state(self):
        engine = SyncEngine()
        assert engine._running is False
        assert engine._consumer is None
        assert engine._thread is None
        assert engine._loop is None
        assert engine._semaphore is None

    async def test_stop_with_consumer(self):
        engine = SyncEngine()
        engine._running = True
        mock_consumer = MagicMock()
        engine._consumer = mock_consumer
        await engine.stop()
        assert engine._running is False
        mock_consumer.close.assert_called_once()

    async def test_stop_without_consumer(self):
        engine = SyncEngine()
        engine._running = True
        engine._consumer = None
        await engine.stop()
        assert engine._running is False


# ── _create_consumer ──


class TestCreateConsumer:
    def test_kafka_error_returns_none(self):
        engine = SyncEngine()
        from kafka.errors import KafkaError

        with patch("src.workers.sync_engine.KafkaConsumer", side_effect=KafkaError("refused")):
            result = engine._create_consumer()
            assert result is None

    def test_success_without_sasl(self):
        engine = SyncEngine()
        mock_kafka = MagicMock()
        with patch("src.workers.sync_engine.KafkaConsumer", return_value=mock_kafka):
            with patch("src.workers.sync_engine.settings") as mock_settings:
                mock_settings.KAFKA_BOOTSTRAP_SERVERS = "localhost:9092"
                mock_settings.KAFKA_SASL_USERNAME = None
                result = engine._create_consumer()
                assert result is mock_kafka

    def test_success_with_sasl(self):
        engine = SyncEngine()
        mock_kafka = MagicMock()
        with patch("src.workers.sync_engine.KafkaConsumer", return_value=mock_kafka):
            with patch("src.workers.sync_engine.settings") as mock_settings:
                mock_settings.KAFKA_BOOTSTRAP_SERVERS = "kafka:9092"
                mock_settings.KAFKA_SASL_USERNAME = "user"
                mock_settings.KAFKA_SASL_PASSWORD = "pass"
                result = engine._create_consumer()
                assert result is mock_kafka


# ── _handle_sync_event ──


class TestHandleSyncEvent:
    def test_dispatches_reconcile_for_valid_event(self):
        engine = SyncEngine()
        engine._loop = MagicMock()
        dep_id = str(uuid4())
        message = MagicMock()
        message.value = {"payload": {"deployment_id": dep_id}}
        mock_future = MagicMock()

        with patch("asyncio.run_coroutine_threadsafe", return_value=mock_future):
            with patch.object(engine, "_reconcile_one", new_callable=AsyncMock):
                engine._handle_sync_event(message)
                mock_future.add_done_callback.assert_called_once()

    def test_logs_warning_missing_deployment_id(self):
        engine = SyncEngine()
        engine._loop = MagicMock()
        message = MagicMock()
        message.value = {"payload": {}}
        # Should return early without dispatching
        with patch("asyncio.run_coroutine_threadsafe") as mock_dispatch:
            engine._handle_sync_event(message)
            mock_dispatch.assert_not_called()

    def test_no_loop_skips_dispatch(self):
        engine = SyncEngine()
        engine._loop = None
        dep_id = str(uuid4())
        message = MagicMock()
        message.value = {"payload": {"deployment_id": dep_id}}
        with patch("asyncio.run_coroutine_threadsafe") as mock_dispatch:
            engine._handle_sync_event(message)
            mock_dispatch.assert_not_called()

    def test_exception_logs_error(self):
        engine = SyncEngine()
        engine._loop = MagicMock()
        message = MagicMock()
        message.value = None  # causes AttributeError on .get()
        # Should not raise
        engine._handle_sync_event(message)


# ── _reconcile_callback ──


class TestReconcileCallback:
    def test_no_exception_passes(self):
        future = MagicMock()
        future.result.return_value = None
        # Should not raise
        SyncEngine._reconcile_callback(future)
        future.result.assert_called_once()

    def test_exception_logs_error(self):
        future = MagicMock()
        future.result.side_effect = RuntimeError("db down")
        # Should not raise — swallowed
        SyncEngine._reconcile_callback(future)


# ── _consume_thread ──


class TestConsumeThread:
    def test_none_consumer_exits_early(self):
        engine = SyncEngine()
        engine._running = True
        with patch.object(engine, "_create_consumer", return_value=None):
            engine._consume_thread()
            # No exception — returned early

    def test_stops_when_not_running(self):
        engine = SyncEngine()
        engine._running = False
        mock_kafka = MagicMock()
        mock_kafka.poll.return_value = {}
        with patch.object(engine, "_create_consumer", return_value=mock_kafka):
            engine._consume_thread()
            mock_kafka.close.assert_called_once()


# ── _reconcile_all ──


class TestReconcileAll:
    async def test_empty_deployments_returns_early(self):
        engine = SyncEngine()
        session = _mock_session()
        mock_repo = AsyncMock()
        mock_repo.list_by_statuses = AsyncMock(return_value=[])

        with patch("src.workers.sync_engine._get_session_factory", _make_session_factory(session)):
            with patch("src.workers.sync_engine.GatewayDeploymentRepository", return_value=mock_repo):
                # Should return without dispatching any tasks
                await engine._reconcile_all()

    async def test_filters_exceeded_retries(self):
        engine = SyncEngine()
        session = _mock_session()

        dep_ok = _mock_deployment(sync_status=DeploymentSyncStatus.PENDING, sync_attempts=0)
        dep_over = _mock_deployment(sync_status=DeploymentSyncStatus.ERROR, sync_attempts=10)

        mock_repo = AsyncMock()
        mock_repo.list_by_statuses = AsyncMock(return_value=[dep_ok, dep_over])

        reconciled = []

        async def fake_reconcile_one(dep_id):
            reconciled.append(dep_id)

        with patch("src.workers.sync_engine._get_session_factory", _make_session_factory(session)):
            with patch("src.workers.sync_engine.GatewayDeploymentRepository", return_value=mock_repo):
                with patch("src.workers.sync_engine.settings") as mock_settings:
                    mock_settings.SYNC_ENGINE_RETRY_MAX = 3
                    mock_settings.SYNC_ENGINE_INTERVAL_SECONDS = 300
                    with patch.object(engine, "_reconcile_one", side_effect=fake_reconcile_one):
                        await engine._reconcile_all()

        # Only dep_ok should be reconciled (dep_over exceeded retries)
        assert dep_ok.id in reconciled
        assert dep_over.id not in reconciled

    async def test_dispatches_all_actionable(self):
        engine = SyncEngine()
        session = _mock_session()

        dep1 = _mock_deployment(sync_status=DeploymentSyncStatus.PENDING, sync_attempts=0)
        dep2 = _mock_deployment(sync_status=DeploymentSyncStatus.DRIFTED, sync_attempts=0)

        mock_repo = AsyncMock()
        mock_repo.list_by_statuses = AsyncMock(return_value=[dep1, dep2])

        reconciled = []

        async def fake_reconcile_one(dep_id):
            reconciled.append(dep_id)

        with patch("src.workers.sync_engine._get_session_factory", _make_session_factory(session)):
            with patch("src.workers.sync_engine.GatewayDeploymentRepository", return_value=mock_repo):
                with patch("src.workers.sync_engine.settings") as mock_settings:
                    mock_settings.SYNC_ENGINE_RETRY_MAX = 3
                    mock_settings.SYNC_ENGINE_INTERVAL_SECONDS = 300
                    with patch.object(engine, "_reconcile_one", side_effect=fake_reconcile_one):
                        await engine._reconcile_all()

        assert dep1.id in reconciled
        assert dep2.id in reconciled


# ── _reconcile_one ──


class TestReconcileOne:
    async def test_deployment_not_found_returns_early(self):
        engine = SyncEngine()
        engine._semaphore = asyncio.Semaphore(5)
        session = _mock_session()

        mock_dep_repo = AsyncMock()
        mock_dep_repo.get_by_id = AsyncMock(return_value=None)
        mock_gw_repo = AsyncMock()

        with patch("src.workers.sync_engine._get_session_factory", _make_session_factory(session)):
            with patch("src.workers.sync_engine.GatewayDeploymentRepository", return_value=mock_dep_repo):
                with patch("src.workers.sync_engine.GatewayInstanceRepository", return_value=mock_gw_repo):
                    await engine._reconcile_one(uuid4())

        mock_dep_repo.update.assert_not_called()

    async def test_gateway_not_found_marks_error(self):
        engine = SyncEngine()
        engine._semaphore = asyncio.Semaphore(5)
        session = _mock_session()

        dep = _mock_deployment()
        mock_dep_repo = AsyncMock()
        mock_dep_repo.get_by_id = AsyncMock(return_value=dep)
        mock_dep_repo.update = AsyncMock()

        mock_gw_repo = AsyncMock()
        mock_gw_repo.get_by_id = AsyncMock(return_value=None)

        with patch("src.workers.sync_engine._get_session_factory", _make_session_factory(session)):
            with patch("src.workers.sync_engine.GatewayDeploymentRepository", return_value=mock_dep_repo):
                with patch("src.workers.sync_engine.GatewayInstanceRepository", return_value=mock_gw_repo):
                    await engine._reconcile_one(dep.id)

        assert dep.sync_status == DeploymentSyncStatus.ERROR
        mock_dep_repo.update.assert_called_once_with(dep)

    async def test_gateway_offline_skips(self):
        engine = SyncEngine()
        engine._semaphore = asyncio.Semaphore(5)
        session = _mock_session()

        dep = _mock_deployment()
        gw = _mock_gateway(status=GatewayInstanceStatus.OFFLINE)

        mock_dep_repo = AsyncMock()
        mock_dep_repo.get_by_id = AsyncMock(return_value=dep)
        mock_gw_repo = AsyncMock()
        mock_gw_repo.get_by_id = AsyncMock(return_value=gw)

        with patch("src.workers.sync_engine._get_session_factory", _make_session_factory(session)):
            with patch("src.workers.sync_engine.GatewayDeploymentRepository", return_value=mock_dep_repo):
                with patch("src.workers.sync_engine.GatewayInstanceRepository", return_value=mock_gw_repo):
                    await engine._reconcile_one(dep.id)

        mock_dep_repo.update.assert_not_called()


# ── _handle_sync ──


class TestHandleSync:
    @pytest.fixture
    def policy_adapter(self) -> AsyncMock:
        adapter = AsyncMock(spec=GatewayAdapterInterface)
        adapter.sync_api.return_value = AdapterResult(success=True, resource_id="synced-resource")
        adapter.upsert_policy.return_value = AdapterResult(success=True)
        return adapter

    async def test_success_marks_synced(self):
        engine = SyncEngine()
        session = _mock_session()

        dep = _mock_deployment()
        repo = AsyncMock()
        repo.get_by_id.return_value = dep

        adapter = AsyncMock()
        mock_result = MagicMock(success=True, data={"synced": True}, resource_id="res-1", error=None)
        adapter.sync_api = AsyncMock(return_value=mock_result)
        adapter.upsert_policy = AsyncMock()

        tracker = SyncStepTracker()

        with patch("src.repositories.gateway_policy.GatewayPolicyRepository") as mock_policy_repo_cls:
            mock_policy_repo = AsyncMock()
            mock_policy_repo.get_policies_for_deployment = AsyncMock(return_value=[])
            mock_policy_repo_cls.return_value = mock_policy_repo
            await engine._handle_sync(dep, adapter, repo, session, tracker)

        assert dep.sync_status == DeploymentSyncStatus.SYNCED
        repo.update.assert_called()
        session.commit.assert_called()

    async def test_failure_marks_error(self):
        engine = SyncEngine()
        session = _mock_session()

        dep = _mock_deployment()
        repo = AsyncMock()
        repo.get_by_id.return_value = dep

        adapter = AsyncMock()
        mock_result = MagicMock(success=False, data=None, resource_id=None, error="Gateway refused")
        adapter.sync_api = AsyncMock(return_value=mock_result)

        tracker = SyncStepTracker()
        await engine._handle_sync(dep, adapter, repo, session, tracker)

        assert dep.sync_status == DeploymentSyncStatus.ERROR
        assert "Gateway refused" in dep.sync_error

    async def test_no_bound_policies_clear_previous_policy_status(self, policy_adapter: AsyncMock) -> None:
        dep = _mock_deployment()
        dep.policy_sync_status = PolicySyncStatus.PARTIAL
        dep.policy_sync_error = "Previous policy failure"

        await _run_policy_sync(dep, policy_adapter, _mock_policy_repo())

        assert dep.policy_sync_status is None
        assert dep.policy_sync_error is None
        policy_adapter.upsert_policy.assert_not_awaited()

    async def test_two_applied_policies_mark_policy_sync_as_synced(self, policy_adapter: AsyncMock) -> None:
        dep = _mock_deployment()
        dep.policy_sync_status = PolicySyncStatus.ERROR
        dep.policy_sync_error = "Previous policy lookup failure"

        await _run_policy_sync(dep, policy_adapter, _mock_policy_repo("tenant-limit", "api-limit"))

        assert dep.policy_sync_status == PolicySyncStatus.SYNCED
        assert dep.policy_sync_error is None
        assert [call.args[0]["name"] for call in policy_adapter.upsert_policy.await_args_list] == [
            "tenant-limit",
            "api-limit",
        ]

    async def test_policy_upsert_exception_marks_policy_sync_as_partial(self, policy_adapter: AsyncMock) -> None:
        dep = _mock_deployment()
        error = "Gateway rejected tenant limit"
        policy_adapter.upsert_policy.side_effect = [RuntimeError(error), AdapterResult(success=True)]

        await _run_policy_sync(dep, policy_adapter, _mock_policy_repo("tenant-limit", "api-limit"))

        assert dep.policy_sync_status == PolicySyncStatus.PARTIAL
        assert error in dep.policy_sync_error
        assert policy_adapter.upsert_policy.await_count == 2

    async def test_policy_lookup_exception_marks_policy_sync_as_error(self, policy_adapter: AsyncMock) -> None:
        dep = _mock_deployment()
        policy_repo = _mock_policy_repo()
        policy_repo.get_policies_for_deployment.side_effect = RuntimeError("Policy lookup failed")

        await _run_policy_sync(dep, policy_adapter, policy_repo)

        assert dep.policy_sync_status == PolicySyncStatus.ERROR
        assert dep.policy_sync_error == "Policy lookup failed"
        policy_adapter.upsert_policy.assert_not_awaited()

    async def test_bound_policy_uses_gateway_resource_id(self, policy_adapter: AsyncMock) -> None:
        dep = _mock_deployment(gateway_resource_id="previous-resource")

        await _run_policy_sync(dep, policy_adapter, _mock_policy_repo("api-limit"))

        assert dep.gateway_resource_id == "synced-resource"
        policy_adapter.upsert_policy.assert_awaited_once()
        assert policy_adapter.upsert_policy.await_args.args[0]["api_id"] == dep.gateway_resource_id

    async def test_api_sync_failure_preserves_previous_policy_status(self, policy_adapter: AsyncMock) -> None:
        dep = _mock_deployment()
        dep.policy_sync_status = PolicySyncStatus.PENDING
        policy_adapter.sync_api.return_value = AdapterResult(success=False, error="Gateway refused API")
        policy_repo = _mock_policy_repo("api-limit")

        await _run_policy_sync(dep, policy_adapter, policy_repo)

        assert dep.policy_sync_status == PolicySyncStatus.PENDING
        policy_repo.get_policies_for_deployment.assert_not_awaited()
        policy_adapter.upsert_policy.assert_not_awaited()


# ── _handle_delete ──


class TestHandleDelete:
    async def test_success_deletes_deployment(self):
        engine = SyncEngine()
        session = _mock_session()

        dep = _mock_deployment()
        repo = AsyncMock()
        repo.delete = AsyncMock()

        adapter = AsyncMock()
        mock_result = MagicMock(success=True, error=None)
        adapter.delete_api = AsyncMock(return_value=mock_result)

        await engine._handle_delete(dep, adapter, repo, session)

        repo.delete.assert_called_once_with(dep)
        session.commit.assert_called()

    async def test_failure_marks_error(self):
        engine = SyncEngine()
        session = _mock_session()

        dep = _mock_deployment(sync_attempts=0)
        repo = AsyncMock()
        repo.update = AsyncMock()

        adapter = AsyncMock()
        mock_result = MagicMock(success=False, error="Delete refused")
        adapter.delete_api = AsyncMock(return_value=mock_result)

        await engine._handle_delete(dep, adapter, repo, session)

        assert dep.sync_error == "Delete refused"
        assert dep.sync_attempts == 1
        repo.update.assert_called_once_with(dep)


# ── _emit_drift_event ──


class TestEmitDriftEvent:
    async def test_success_publishes_event(self):
        engine = SyncEngine()
        dep = _mock_deployment()

        with patch("src.workers.sync_engine.kafka_service") as mock_kafka:
            mock_kafka.publish = AsyncMock()
            await engine._emit_drift_event(dep, "api_missing")
            mock_kafka.publish.assert_called_once()

    async def test_exception_is_swallowed(self):
        engine = SyncEngine()
        dep = _mock_deployment()

        with patch("src.workers.sync_engine.kafka_service") as mock_kafka:
            mock_kafka.publish = AsyncMock(side_effect=RuntimeError("Kafka down"))
            # Should not raise
            await engine._emit_drift_event(dep, "spec_hash_mismatch")
