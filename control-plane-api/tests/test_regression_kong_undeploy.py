# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""An API removed from a gateway managed by an agent must really leave it."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.events.event_bus import event_bus
from src.models.catalog import APICatalog
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance, GatewayType
from src.routers.gateway_internal import (
    GatewayRegistration,
    RouteSyncAckPayload,
    SyncedRouteResult,
    get_gateway_config,
    list_gateway_routes,
    register_gateway,
    route_sync_ack,
)
from src.services.gateway_deployment_service import GatewayDeploymentService
from src.services.kafka_service import kafka_service
from tests.o1_support import local_session

KEY = "o1-local-test-key"
KONG_AGENT = {"source": "self_register", "deployment_mode": "connect", "target_gateway_type": "kong"}
WEBMETHODS_AGENT = {**KONG_AGENT, "target_gateway_type": "webmethods"}


@pytest.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async def publish(**_message: object) -> None:
        return None

    monkeypatch.setattr(settings, "DEPLOY_MODE", "legacy")
    monkeypatch.setattr(settings, "GATEWAY_API_KEYS", KEY)
    monkeypatch.setattr(kafka_service, "publish", publish)
    async for session in local_session():
        yield session


async def _deployment(db: AsyncSession, **topology: str) -> GatewayDeployment:
    """Deploy an API with the service itself, so that the state has the real contract."""
    catalog = APICatalog(
        id=uuid4(),
        api_id="orders-v1",
        api_name="Orders",
        tenant_id="tenant",
        version="1",
        api_metadata={"backend_url": "http://backend.test"},
    )
    gateway = GatewayInstance(
        id=uuid4(),
        name="gateway",
        display_name="Gateway",
        gateway_type=GatewayType.STOA,
        base_url="http://gateway.test",
        tenant_id="tenant",
        environment="test",
        enabled=True,
        **topology,
    )
    db.add_all([catalog, gateway])
    await db.flush()
    (deployment,) = await GatewayDeploymentService(db).deploy_api(catalog.id, [gateway.id])
    await db.commit()
    return deployment


async def _acknowledge(
    db: AsyncSession, deployment: GatewayDeployment, status: str, generation: int | None = None
) -> None:
    result = SyncedRouteResult(
        deployment_id=str(deployment.id), status=status, generation=generation or deployment.desired_generation
    )
    payload = RouteSyncAckPayload(sync_timestamp=datetime.now(UTC).isoformat(), synced_routes=[result])
    await route_sync_ack(deployment.gateway_instance_id, payload, x_gateway_key=KEY, db=db)
    # The acknowledgement is written in SQL: read the objects again.
    db.expire_all()


@pytest.mark.parametrize("agent", [KONG_AGENT, WEBMETHODS_AGENT], ids=["kong", "webmethods"])
async def test_regression_undeploy_waits_for_the_agent(db: AsyncSession, agent: dict[str, str]) -> None:
    deployment = await _deployment(db, **agent)
    deployment_id = deployment.id
    service = GatewayDeploymentService(db)
    await _acknowledge(db, deployment, "applied")
    deployment = await service.deploy_repo.get_by_id(deployment_id)
    assert (deployment.sync_status, deployment.gateway_resource_id) == (DeploymentSyncStatus.SYNCED, None)

    await service.undeploy(deployment_id)
    await db.commit()
    config = await get_gateway_config(deployment.gateway_instance_id, x_gateway_key=KEY, db=db)
    assert [(d["id"], d["sync_status"]) for d in config["pending_deployments"]] == [(str(deployment_id), "deleting")]
    assert await list_gateway_routes(gateway_name="gateway", db=db, _gateway_key=None) == []

    # A retry asks for the removal again, it does not publish the API again.
    deployment = await service.force_sync(deployment_id)
    await db.commit()
    assert deployment.sync_status == DeploymentSyncStatus.DELETING

    await _acknowledge(db, deployment, "removed")
    assert await service.deploy_repo.get_by_id(deployment_id) is None


async def test_regression_deploying_again_cancels_a_removal(db: AsyncSession) -> None:
    deployment = await _deployment(db, **KONG_AGENT)
    service = GatewayDeploymentService(db)
    await service.undeploy(deployment.id)
    removal = deployment.desired_generation

    (again,) = await service.deploy_api(deployment.api_catalog_id, [deployment.gateway_instance_id])
    assert (again.id, again.sync_status) == (deployment.id, DeploymentSyncStatus.PENDING)
    assert again.desired_generation == removal + 1
    await db.commit()

    # The agent confirms the old removal late: the new deployment must survive it.
    deployment_id = again.id
    await _acknowledge(db, again, "removed", generation=removal)
    kept = await service.deploy_repo.get_by_id(deployment_id)
    assert kept is not None
    assert (kept.sync_status, kept.desired_generation) == (DeploymentSyncStatus.PENDING, removal + 1)


@pytest.mark.parametrize(
    "topology",
    [
        {**KONG_AGENT, "target_gateway_type": "gravitee"},
        {**KONG_AGENT, "source": "manual"},
        {**WEBMETHODS_AGENT, "source": "manual"},
    ],
)
async def test_regression_other_gateways_still_delete_at_once(db: AsyncSession, topology: dict[str, str]) -> None:
    deployment = await _deployment(db, **topology)
    # Without an agent, a gateway of the pushed kind has no resource to remove yet.
    service = GatewayDeploymentService(db)
    await service.undeploy(deployment.id)
    assert await service.deploy_repo.get_by_id(deployment.id) is None


async def _register_webmethods_agent(db: AsyncSession, *capabilities: str) -> GatewayInstance:
    """Register like stoa-connect, which does not name the type of its gateway."""
    payload = GatewayRegistration(
        hostname="connect-webmethods",
        mode="connect",
        version="1",
        environment="test",
        capabilities=["policy_sync", "health_monitoring", *capabilities],
        admin_url="http://connect-webmethods:8090",
    )
    return await register_gateway(payload, x_gateway_key=KEY, db=db)


@pytest.mark.parametrize("mode", ["legacy", "sse_only"])
async def test_regression_webmethods_agent_too_old_to_remove_a_route_is_reported(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_MODE", mode)
    service = GatewayDeploymentService(db)
    gateway = await _register_webmethods_agent(db)
    deployment = await _deployment(db)
    (deployment,) = await service.deploy_api(deployment.api_catalog_id, [gateway.id])
    await _acknowledge(db, deployment, "applied")
    deployment_id = deployment.id

    # Nobody confirms the removal, so the deployment must say why, even after a retry.
    await service.undeploy(deployment_id)
    await db.commit()
    for deployment in (await service.deploy_repo.get_by_id(deployment_id), await service.force_sync(deployment_id)):
        assert deployment.sync_status == DeploymentSyncStatus.DELETING
        assert "Upgrade stoa-connect" in deployment.sync_error

    # The upgraded agent still finds the removal, and a retry has nothing left to report.
    await _register_webmethods_agent(db, "route_removal")
    deployment = await service.force_sync(deployment_id)
    await db.commit()
    assert deployment.sync_error is None
    config = await get_gateway_config(gateway.id, x_gateway_key=KEY, db=db)
    assert [(d["id"], d["sync_status"]) for d in config["pending_deployments"]] == [(str(deployment_id), "deleting")]
    await _acknowledge(db, deployment, "removed")
    assert await service.deploy_repo.get_by_id(deployment_id) is None


async def test_regression_webmethods_agent_that_removes_routes_is_not_reported(db: AsyncSession) -> None:
    service = GatewayDeploymentService(db)
    gateway = await _register_webmethods_agent(db, "route_removal")
    deployment = await _deployment(db)
    (deployment,) = await service.deploy_api(deployment.api_catalog_id, [gateway.id])
    await service.undeploy(deployment.id)
    assert (deployment.sync_status, deployment.sync_error) == (DeploymentSyncStatus.DELETING, None)


async def test_regression_kong_event_names_the_route_like_the_route_table(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_MODE", "sse_only")
    subscription = event_bus.subscribe(event_types=["sync-deployment"])
    try:
        deployment = await _deployment(db, **KONG_AGENT)
        state = subscription.queue.get_nowait()["data"]["desired_state"]
    finally:
        event_bus.unsubscribe(subscription)

    (route,) = await list_gateway_routes(gateway_name="gateway", db=db, _gateway_key=None)
    named = {"id": str(deployment.api_catalog_id), "name": "Orders", "path_prefix": "/apis/orders-v1"}
    assert {key: state[key] for key in named} == named
    assert {key: getattr(route, key) for key in named} == named
    # The stored state keeps its contract: comparing it must not start a new deployment.
    assert named.keys().isdisjoint(deployment.desired_state)
