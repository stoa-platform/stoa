"""Regression coverage for drift detection with empty spec hashes."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models.gateway_deployment import DeploymentSyncStatus
from src.workers.sync_engine import SyncEngine

from .test_sync_engine import TestSyncEngine as SyncEngineMocks


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("gateway_api", "desired_hash", "expected_status"),
    [
        pytest.param(
            {"id": "gw-api-1", "spec_hash": ""}, "desired-hash", DeploymentSyncStatus.DRIFTED, id="empty-gateway-hash"
        ),
        pytest.param({"id": "gw-api-1"}, "desired-hash", DeploymentSyncStatus.DRIFTED, id="missing-gateway-hash"),
        pytest.param(
            {"id": "gw-api-1", "spec_hash": "gateway-hash"}, "", DeploymentSyncStatus.DRIFTED, id="empty-desired-hash"
        ),
        pytest.param({"id": "gw-api-1", "spec_hash": ""}, "", DeploymentSyncStatus.SYNCED, id="both-hashes-empty"),
    ],
)
async def test_regression_cab_2890_drift_detect_empty_spec_hashes(
    gateway_api: dict[str, str], desired_hash: str, expected_status: DeploymentSyncStatus
) -> None:
    mocks = SyncEngineMocks()
    deployment = mocks._make_deployment(
        sync_status=DeploymentSyncStatus.SYNCED,
        gateway_resource_id="gw-api-1",
        desired_state={"spec_hash": desired_hash, "tenant_id": "acme"},
    )
    gateway = mocks._make_gateway(id=deployment.gateway_instance_id)
    adapter = mocks._make_adapter(list_apis_result=[gateway_api])

    session = AsyncMock()
    session_factory = MagicMock()
    session_factory.return_value.__aenter__.return_value = session
    deployment_repo = AsyncMock()
    deployment_repo.list_synced.return_value = [deployment]
    gateway_repo = AsyncMock()
    gateway_repo.get_by_id.return_value = gateway

    with (
        patch("src.workers.sync_engine._get_session_factory", return_value=session_factory),
        patch("src.workers.sync_engine.GatewayDeploymentRepository", return_value=deployment_repo),
        patch("src.workers.sync_engine.GatewayInstanceRepository", return_value=gateway_repo),
        patch("src.workers.sync_engine.create_adapter_with_credentials", return_value=adapter),
        patch("src.workers.sync_engine.kafka_service.publish", new_callable=AsyncMock),
        patch("src.workers.sync_engine.settings.DRIFT_AUTO_REPAIR", "none"),
    ):
        await SyncEngine()._detect_drift()

    session.commit.assert_awaited_once()
    assert deployment.sync_status == expected_status
    if expected_status == DeploymentSyncStatus.DRIFTED:
        assert "Spec hash mismatch" in deployment.sync_error
        deployment_repo.update.assert_awaited_once_with(deployment)
    else:
        assert deployment.sync_error is None
        deployment_repo.update.assert_not_awaited()
