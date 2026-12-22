"""Unit tests for K8s health check endpoints in src/routers/health.py (#1301).

Covers /health/live, /health/ready, /health/startup, /health/workers, and
degraded/error/timeout edge cases across Kafka, Keycloak, Git, Gateway, and Vault.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers import health as health_router
from src.workers.gateway_health_worker import gateway_health_worker
from src.workers.gateway_reconciler import gateway_reconciler


@pytest.fixture(autouse=True)
def reset_vault_cache():
    """Ensure Vault readiness cache starts clean for every test."""
    health_router._reset_vault_readiness_cache()
    yield
    health_router._reset_vault_readiness_cache()


@pytest.fixture
def health_client() -> TestClient:
    """Minimal FastAPI app mounting only the health router."""
    app = FastAPI()
    app.include_router(health_router.router)
    return TestClient(app)


def _mock_vault(*, enabled: bool = False, healthy: bool = True, side_effect=None) -> MagicMock:
    vault = MagicMock()
    vault.enabled = enabled
    if side_effect is not None:
        vault.health_check.side_effect = side_effect
    else:
        vault.health_check.return_value = healthy
    return vault


class TestLivenessAndStartup:
    """Tests for /health/live and /health/startup probes."""

    def test_liveness_returns_200_healthy(self, health_client: TestClient) -> None:
        resp = health_client.get("/health/live")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["version"] == health_router.settings.VERSION
        assert body["timestamp"]
        assert body["checks"] is None

    def test_startup_returns_200_healthy(self, health_client: TestClient) -> None:
        resp = health_client.get("/health/startup")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["version"] == health_router.settings.VERSION
        assert body["timestamp"]


class TestReadinessHealthyAndDisabled:
    """Tests for /health/ready healthy and disabled-dependency paths."""

    def test_ready_all_dependencies_healthy_returns_200(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", True),
            patch.object(health_router, "_check_kafka_connected", return_value=True),
            patch.object(health_router, "_check_keycloak_connected", return_value=True),
            patch.object(health_router, "_check_git_connected", return_value=True),
            patch.object(health_router, "_check_gateway_connected", return_value=True),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(return_value="ok"),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["checks"] == {
            "kafka": "ok",
            "keycloak": "ok",
            "git": "ok",
            "gateway": "ok",
            "vault": "ok",
        }

    def test_ready_kafka_disabled_reports_disabled_and_returns_200(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", False),
            patch.object(health_router, "_check_keycloak_connected", return_value=True),
            patch.object(health_router, "_check_git_connected", return_value=True),
            patch.object(health_router, "_check_gateway_connected", return_value=True),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(return_value="disabled"),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["checks"]["kafka"] == "disabled"
        assert body["checks"]["vault"] == "disabled"


class TestReadinessCriticalFailures:
    """Critical dependency failures (Kafka / Keycloak) must return HTTP 503."""

    def test_ready_kafka_disconnected_returns_503_degraded(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", True),
            patch.object(health_router, "_check_kafka_connected", return_value=False),
            patch.object(health_router, "_check_keycloak_connected", return_value=True),
            patch.object(health_router, "_check_git_connected", return_value=True),
            patch.object(health_router, "_check_gateway_connected", return_value=True),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(return_value="disabled"),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert detail["status"] == "degraded"
        assert detail["checks"]["kafka"] == "disconnected"
        assert detail["checks"]["keycloak"] == "ok"

    def test_ready_kafka_exception_returns_503_with_fixed_error_label(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", True),
            patch.object(
                health_router,
                "_check_kafka_connected",
                side_effect=ConnectionError("broker://secret-host:9092 refused"),
            ),
            patch.object(health_router, "_check_keycloak_connected", return_value=True),
            patch.object(health_router, "_check_git_connected", return_value=True),
            patch.object(health_router, "_check_gateway_connected", return_value=True),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(return_value="disabled"),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert detail["status"] == "degraded"
        assert detail["checks"]["kafka"] == "error"
        assert "secret-host" not in str(detail)

    def test_ready_keycloak_disconnected_returns_503_degraded(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", True),
            patch.object(health_router, "_check_kafka_connected", return_value=True),
            patch.object(health_router, "_check_keycloak_connected", return_value=False),
            patch.object(health_router, "_check_git_connected", return_value=True),
            patch.object(health_router, "_check_gateway_connected", return_value=True),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(return_value="disabled"),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert detail["status"] == "degraded"
        assert detail["checks"]["keycloak"] == "disconnected"
        assert detail["checks"]["kafka"] == "ok"

    def test_ready_keycloak_timeout_exception_returns_503_error(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", True),
            patch.object(health_router, "_check_kafka_connected", return_value=True),
            patch.object(
                health_router,
                "_check_keycloak_connected",
                side_effect=TimeoutError("Keycloak admin timeout"),
            ),
            patch.object(health_router, "_check_git_connected", return_value=True),
            patch.object(health_router, "_check_gateway_connected", return_value=True),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(return_value="disabled"),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert detail["status"] == "degraded"
        assert detail["checks"]["keycloak"] == "error"


class TestReadinessPartialDegradation:
    """Non-critical failures (Git, Gateway, Vault) must not fail readiness (200)."""

    def test_ready_non_critical_disconnected_still_returns_200(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", True),
            patch.object(health_router, "_check_kafka_connected", return_value=True),
            patch.object(health_router, "_check_keycloak_connected", return_value=True),
            patch.object(health_router, "_check_git_connected", return_value=False),
            patch.object(health_router, "_check_gateway_connected", return_value=False),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(return_value="disconnected"),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["checks"] == {
            "kafka": "ok",
            "keycloak": "ok",
            "git": "disconnected",
            "gateway": "disconnected",
            "vault": "disconnected",
        }

    def test_ready_non_critical_exceptions_return_200_with_error_labels(self, health_client: TestClient) -> None:
        with (
            patch.object(health_router.settings, "KAFKA_ENABLED", True),
            patch.object(health_router, "_check_kafka_connected", return_value=True),
            patch.object(health_router, "_check_keycloak_connected", return_value=True),
            patch.object(
                health_router,
                "_check_git_connected",
                side_effect=RuntimeError("git provider failure"),
            ),
            patch.object(
                health_router,
                "_check_gateway_connected",
                side_effect=RuntimeError("gateway client failure"),
            ),
            patch.object(
                health_router,
                "_vault_readiness_status",
                new=AsyncMock(side_effect=RuntimeError("vault boom")),
            ),
        ):
            resp = health_client.get("/health/ready")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["checks"]["git"] == "error"
        assert body["checks"]["gateway"] == "error"
        assert body["checks"]["vault"] == "error"


class TestVaultReadinessStatus:
    """Tests for bounded & cached _vault_readiness_status()."""

    @pytest.mark.asyncio
    async def test_vault_disabled_returns_disabled(self) -> None:
        with patch.object(health_router, "get_vault_client", return_value=_mock_vault(enabled=False)):
            assert await health_router._vault_readiness_status() == "disabled"

    @pytest.mark.asyncio
    async def test_vault_healthy_returns_ok_and_caches_result(self) -> None:
        vault = _mock_vault(enabled=True, healthy=True)
        with patch.object(health_router, "get_vault_client", return_value=vault):
            assert await health_router._vault_readiness_status() == "ok"
            assert await health_router._vault_readiness_status() == "ok"
        assert vault.health_check.call_count == 1

    @pytest.mark.asyncio
    async def test_vault_unhealthy_returns_disconnected(self) -> None:
        vault = _mock_vault(enabled=True, healthy=False)
        with patch.object(health_router, "get_vault_client", return_value=vault):
            assert await health_router._vault_readiness_status() == "disconnected"

    @pytest.mark.asyncio
    async def test_vault_exception_returns_error(self) -> None:
        vault = _mock_vault(enabled=True, side_effect=OSError("vault unreachable"))
        with patch.object(health_router, "get_vault_client", return_value=vault):
            assert await health_router._vault_readiness_status() == "error"

    @pytest.mark.asyncio
    async def test_vault_timeout_returns_timeout_and_caches(self) -> None:
        vault = _mock_vault(enabled=True, healthy=True)

        async def _slow_wait_for(awaitable, timeout):
            # Cancel/close the shielded wrapper and simulate timeout
            awaitable.cancel()
            raise TimeoutError

        with (
            patch.object(health_router, "get_vault_client", return_value=vault),
            patch.object(health_router.asyncio, "wait_for", side_effect=_slow_wait_for),
        ):
            first = await health_router._vault_readiness_status()
            second = await health_router._vault_readiness_status()

        assert first == "timeout"
        assert second == "timeout"
        if health_router._vault_readiness_task is not None:
            await asyncio.gather(health_router._vault_readiness_task, return_exceptions=True)


class TestDependencyHelperChecks:
    """Tests for individual dependency check helpers."""

    def test_check_git_connected_handles_factory_exception(self) -> None:
        with patch.object(health_router, "git_provider_factory", side_effect=RuntimeError("no git")):
            assert health_router._check_git_connected() is False

    def test_check_gateway_connected_respects_oidc_proxy_mode(self) -> None:
        with patch.object(health_router.settings, "GATEWAY_USE_OIDC_PROXY", True):
            assert health_router._check_gateway_connected() is True
        with (
            patch.object(health_router.settings, "GATEWAY_USE_OIDC_PROXY", False),
            patch.object(health_router.gateway_service, "_client", None),
        ):
            assert health_router._check_gateway_connected() is False


class TestWorkersStatus:
    """Tests for /health/workers background worker status reporting."""

    def test_workers_returns_200_with_expected_shape(
        self, health_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gateway_health_worker, "_running", False)
        monkeypatch.setattr(gateway_reconciler, "_running", False)
        monkeypatch.setattr(gateway_reconciler, "_last_run", None)
        monkeypatch.setattr(gateway_reconciler, "_last_error", None)
        monkeypatch.setattr(gateway_reconciler, "_reconcile_interval", 60)

        resp = health_client.get("/health/workers")

        assert resp.status_code == 200
        assert resp.json() == {
            "gateway_health_worker": {"active": False},
            "gateway_reconciler": {
                "active": False,
                "last_run": None,
                "last_error": None,
                "interval_seconds": 60,
            },
        }

    def test_workers_health_worker_active_follows_running_flag(
        self, health_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gateway_health_worker, "_running", False)
        assert health_client.get("/health/workers").json()["gateway_health_worker"] == {"active": False}

        monkeypatch.setattr(gateway_health_worker, "_running", True)
        resp = health_client.get("/health/workers")
        assert resp.status_code == 200
        assert resp.json()["gateway_health_worker"] == {"active": True}

    def test_workers_reconciler_reports_active_and_last_run(
        self, health_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        last_run = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
        monkeypatch.setattr(gateway_reconciler, "_running", True)
        monkeypatch.setattr(gateway_reconciler, "_last_run", last_run)
        monkeypatch.setattr(gateway_reconciler, "_last_error", None)
        monkeypatch.setattr(gateway_reconciler, "_reconcile_interval", 30)

        resp = health_client.get("/health/workers")

        assert resp.status_code == 200
        assert resp.json()["gateway_reconciler"] == {
            "active": True,
            "last_run": "2026-12-01T12:00:00+00:00",
            "last_error": None,
            "interval_seconds": 30,
        }

    def test_workers_reconciler_reports_last_error(
        self, health_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gateway_reconciler, "_running", True)
        monkeypatch.setattr(gateway_reconciler, "_last_run", None)
        monkeypatch.setattr(gateway_reconciler, "_last_error", "argocd unreachable")

        resp = health_client.get("/health/workers")

        assert resp.status_code == 200
        reconciler = resp.json()["gateway_reconciler"]
        assert reconciler["active"] is True
        assert reconciler["last_error"] == "argocd unreachable"
