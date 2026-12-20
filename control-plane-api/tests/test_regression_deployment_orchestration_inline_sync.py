# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for inline deployment sync outcomes (CAB-2849)."""

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.adapters.gateway_adapter_interface import AdapterResult, GatewayAdapterInterface
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType
from src.services.deployment_orchestration_service import DeploymentOrchestrationService


@pytest.fixture
def service() -> DeploymentOrchestrationService:
    return DeploymentOrchestrationService(AsyncMock(spec=AsyncSession))


@pytest.fixture
def deployment() -> GatewayDeployment:
    return GatewayDeployment(
        id=uuid4(),
        gateway_instance_id=uuid4(),
        desired_state={"tenant_id": "test-tenant"},
        gateway_resource_id="existing-resource-id",
        sync_status=DeploymentSyncStatus.PENDING,
        sync_attempts=0,
    )


@pytest.fixture
def gateway_repo(deployment: GatewayDeployment) -> Iterator[MagicMock]:
    gateway = GatewayInstance(
        id=deployment.gateway_instance_id,
        name="test-gateway",
        gateway_type=GatewayType.STOA,
        base_url="https://gateway.example.test",
        auth_config={},
        source="manual",
        status=GatewayInstanceStatus.ONLINE,
    )
    with patch("src.repositories.gateway_instance.GatewayInstanceRepository", autospec=True) as repository:
        repository.return_value.get_by_id.return_value = gateway
        yield repository.return_value


@pytest.fixture
def adapter_factory() -> Iterator[AsyncMock]:
    with patch("src.services.credential_resolver.create_adapter_with_credentials", new_callable=AsyncMock) as factory:
        factory.return_value = AsyncMock(spec=GatewayAdapterInterface)
        yield factory


@pytest.mark.usefixtures("gateway_repo")
@pytest.mark.parametrize(
    ("error", "expected_error"),
    [
        pytest.param("Gateway rejected the API", "Gateway rejected the API", id="adapter-error"),
        pytest.param(None, "Inline sync failed", id="default-error"),
    ],
)
async def test_regression_cab_2849_inline_sync_failure(
    service: DeploymentOrchestrationService,
    deployment: GatewayDeployment,
    adapter_factory: AsyncMock,
    error: str | None,
    expected_error: str,
) -> None:
    adapter_factory.return_value.sync_api.return_value = AdapterResult(success=False, error=error)

    await service._try_inline_sync([deployment])

    assert deployment.sync_status == DeploymentSyncStatus.ERROR
    assert deployment.sync_attempts == 1
    assert deployment.sync_error == expected_error


@pytest.mark.usefixtures("gateway_repo")
@pytest.mark.parametrize(
    ("resource_id", "expected_resource_id"),
    [
        pytest.param("new-resource-id", "new-resource-id", id="new-resource-id"),
        pytest.param(None, "existing-resource-id", id="preserved-resource-id"),
    ],
)
async def test_regression_cab_2849_inline_sync_success(
    service: DeploymentOrchestrationService,
    deployment: GatewayDeployment,
    adapter_factory: AsyncMock,
    resource_id: str | None,
    expected_resource_id: str,
) -> None:
    adapter_factory.return_value.sync_api.return_value = AdapterResult(success=True, resource_id=resource_id)

    await service._try_inline_sync([deployment])

    assert deployment.sync_status == DeploymentSyncStatus.SYNCED
    assert deployment.last_sync_success is not None
    assert deployment.gateway_resource_id == expected_resource_id


@pytest.mark.parametrize(
    "gateway_status",
    [pytest.param(GatewayInstanceStatus.OFFLINE, id="offline"), pytest.param(None, id="missing")],
)
async def test_regression_cab_2849_inline_sync_skips_unavailable_gateway(
    service: DeploymentOrchestrationService,
    deployment: GatewayDeployment,
    adapter_factory: AsyncMock,
    gateway_repo: MagicMock,
    gateway_status: GatewayInstanceStatus | None,
) -> None:
    gateway_repo.get_by_id.return_value = GatewayInstance(status=gateway_status) if gateway_status is not None else None
    deployment.sync_attempts = 2

    await service._try_inline_sync([deployment])

    gateway_repo.get_by_id.assert_awaited_once_with(deployment.gateway_instance_id)
    adapter_factory.assert_not_called()
    assert deployment.sync_status == DeploymentSyncStatus.PENDING
    assert deployment.sync_attempts == 2


@pytest.mark.usefixtures("gateway_repo")
async def test_regression_cab_2849_inline_sync_exception_disconnects_and_retries(
    service: DeploymentOrchestrationService,
    deployment: GatewayDeployment,
    adapter_factory: AsyncMock,
) -> None:
    adapter = adapter_factory.return_value
    adapter.sync_api.side_effect = RuntimeError("Adapter disconnected during sync")

    await service._try_inline_sync([deployment])

    adapter.sync_api.assert_awaited_once_with(deployment.desired_state, "test-tenant")
    adapter.disconnect.assert_awaited_once_with()
    assert deployment.sync_status == DeploymentSyncStatus.PENDING
    assert deployment.sync_attempts == 1
