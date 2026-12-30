# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Promote from a synchronized deployment of the requested catalog API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_db
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType
from src.models.promotion import Promotion
from src.services.api_lifecycle.ports import DeployApiCommand, PublishApiCommand
from src.services.api_lifecycle.repository import SqlAlchemyApiLifecycleRepository
from src.services.api_lifecycle.service import ApiLifecycleService
from tests.o1_support import local_session
from tests.test_api_lifecycle_promotion import InMemoryAuditSink, _actor, _api
from tests.test_api_lifecycle_promotion_router import _patch_service


def _instance(name: str, environment: str) -> GatewayInstance:
    return GatewayInstance(
        name=name,
        display_name=name,
        environment=environment,
        gateway_type=GatewayType.STOA,
        base_url="https://gateway.example.test",
        enabled=True,
        status=GatewayInstanceStatus.ONLINE,
    )


@dataclass
class Scenario:
    db: AsyncSession
    service: ApiLifecycleService
    client: AsyncClient
    audit: InMemoryAuditSink
    dev: GatewayInstance
    alias: GatewayInstance
    idle: GatewayInstance
    staging: GatewayInstance

    async def publish(self, gateway: GatewayInstance) -> GatewayDeployment:
        result = await self.service.deploy_to_environment(
            DeployApiCommand("acme", "payments-api", "dev", gateway.id), _actor()
        )
        deployment = await self.db.get(GatewayDeployment, result.deployment_id)
        assert deployment is not None
        deployment.sync_status = DeploymentSyncStatus.SYNCED
        deployment.synced_generation = deployment.desired_generation
        await self.service.publish_to_portal(PublishApiCommand("acme", "payments-api", "dev", gateway.id), _actor())
        return deployment

    async def promote(self, source: UUID | None = None) -> Response:
        await self.db.commit()
        data = {"source_environment": "dev", "target_environment": "staging"}
        if source:
            data["source_gateway_instance_id"] = str(source)
        return await self.client.post("/v1/tenants/acme/apis/payments-api/lifecycle/promotions", json=data)

    async def assert_no_promotion(self) -> None:
        assert await self.db.scalar(select(Promotion.id)) is None
        assert (
            await self.db.scalar(
                select(GatewayDeployment.id).where(GatewayDeployment.gateway_instance_id == self.staging.id)
            )
            is None
        )


@pytest.fixture
async def scenario(app_with_tenant_admin: FastAPI, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Scenario]:
    async with asynccontextmanager(local_session)() as db:
        await (await db.connection()).run_sync(Promotion.__table__.create, checkfirst=True)
        dev = _instance("edge-dev", "dev")
        alias = _instance("second-dev", "development")
        idle = _instance("idle-dev", "dev")
        staging = _instance("edge-staging", "staging")
        db.add_all([_api(), dev, alias, idle, staging])
        await db.flush()
        audit = InMemoryAuditSink()
        service = ApiLifecycleService(SqlAlchemyApiLifecycleRepository(db), audit)
        _patch_service(monkeypatch, service)
        monkeypatch.setitem(app_with_tenant_admin.dependency_overrides, get_db, lambda: db)
        async with AsyncClient(transport=ASGITransport(app=app_with_tenant_admin), base_url="http://test") as client:
            yield Scenario(db, service, client, audit, dev, alias, idle, staging)


@pytest.mark.parametrize("use_alias", [False, True])
async def test_regression_cab3319_only_one_of_three_dev_gateways_serves_api(
    scenario: Scenario, use_alias: bool
) -> None:
    source = scenario.alias if use_alias else scenario.dev
    deployment = await scenario.publish(source)
    response = await scenario.promote()
    assert response.status_code == 200, response.text
    assert response.json()["source_gateway_instance_id"] == str(source.id)
    assert await scenario.db.scalar(select(Promotion.source_deployment_id)) == deployment.id


async def test_regression_cab3319_no_deployment_returns_404(scenario: Scenario) -> None:
    response = await scenario.promote()
    assert response.status_code == 404
    assert "No source GatewayDeployment" in response.json()["detail"]
    assert scenario.audit.events[-1]["status_code"] == 404
    assert scenario.audit.events[-1]["details"]["promotion"]["code"] == "source_deployment_not_found"
    await scenario.assert_no_promotion()


async def test_regression_cab3319_ambiguity_lists_only_synced_sources_and_accepts_explicit_id(
    scenario: Scenario,
) -> None:
    await scenario.publish(scenario.dev)
    await scenario.publish(scenario.alias)
    response = await scenario.promote()
    assert response.status_code == 409
    assert scenario.audit.events[-1]["status_code"] == 409
    detail = response.json()["detail"]
    for source in (scenario.dev, scenario.alias):
        assert source.name in detail and str(source.id) in detail
    assert scenario.idle.name not in detail and str(scenario.idle.id) not in detail
    assert "source_gateway_instance_id" in detail
    await scenario.assert_no_promotion()
    explicit = await scenario.promote(scenario.alias.id)
    assert explicit.status_code == 200
    assert explicit.json()["source_gateway_instance_id"] == str(scenario.alias.id)


@pytest.mark.parametrize("status", [DeploymentSyncStatus.ERROR, DeploymentSyncStatus.PENDING])
async def test_regression_cab3319_unsynced_source_cannot_be_promoted(
    scenario: Scenario, status: DeploymentSyncStatus
) -> None:
    deployment = await scenario.publish(scenario.dev)
    deployment.sync_status = status
    assert (await scenario.promote()).status_code == 404
    assert (await scenario.promote(scenario.dev.id)).status_code == 409
    await scenario.assert_no_promotion()
    await scenario.publish(scenario.alias)
    response = await scenario.promote()
    assert response.status_code == 200
    assert response.json()["source_gateway_instance_id"] == str(scenario.alias.id)


@pytest.mark.parametrize("foreign_catalog", [False, True])
async def test_regression_cab3319_other_tenant_cannot_supply_a_source(
    scenario: Scenario, foreign_catalog: bool
) -> None:
    deployment = await scenario.publish(scenario.dev)
    if foreign_catalog:
        other = _api(tenant_id="other")
        scenario.db.add(other)
        await scenario.db.flush()
        deployment.api_catalog_id = other.id
    else:
        scenario.dev.tenant_id = "other"
    for source in (None, scenario.dev.id):
        response = await scenario.promote(source)
        assert response.status_code == 404
        if source is None:
            assert scenario.dev.name not in response.json()["detail"]
    await scenario.assert_no_promotion()


async def test_regression_cab3319_stale_generation_is_not_an_implicit_source(scenario: Scenario) -> None:
    deployment = await scenario.publish(scenario.dev)
    deployment.desired_generation += 1
    assert (await scenario.promote()).status_code == 404
    await scenario.assert_no_promotion()


@pytest.mark.parametrize(
    ("action", "field"),
    [
        ("deployments", "gateway_instance_id"),
        ("publications", "gateway_instance_id"),
        ("promotions", "source_gateway_instance_id"),
        ("promotions", "target_gateway_instance_id"),
    ],
)
async def test_regression_cab3319_explicit_hidden_gateway_looks_unknown(
    scenario: Scenario, action: str, field: str
) -> None:
    await scenario.publish(scenario.dev)
    gateway = scenario.staging if field == "target_gateway_instance_id" else scenario.dev
    gateway.visibility = {"tenant_ids": ["other"]}
    await scenario.db.commit()
    data = {"environment": "dev"}
    if action == "promotions":
        data = {"source_environment": "dev", "target_environment": "staging"}

    url = f"/v1/tenants/acme/apis/payments-api/lifecycle/{action}"
    missing_id, hidden_id = str(uuid4()), str(gateway.id)
    missing = await scenario.client.post(url, json={**data, field: missing_id})
    hidden = await scenario.client.post(url, json={**data, field: hidden_id})
    assert missing.status_code == hidden.status_code == 404
    assert hidden.text == missing.text.replace(missing_id, hidden_id)
    await scenario.assert_no_promotion()


async def test_regression_cab3319_explicit_visible_source_is_accepted(scenario: Scenario) -> None:
    scenario.dev.visibility = {"tenant_ids": ["acme"]}
    await scenario.publish(scenario.dev)
    assert (await scenario.promote(scenario.dev.id)).status_code == 200


@pytest.mark.parametrize("offset", [-1, 1])
async def test_regression_cab3319_explicit_source_requires_current_generation(scenario: Scenario, offset: int) -> None:
    deployment = await scenario.publish(scenario.dev)
    deployment.synced_generation = deployment.desired_generation + offset
    response = await scenario.promote(scenario.dev.id)
    assert response.status_code == 409
    assert scenario.audit.events[-1]["status_code"] == 409
    assert scenario.audit.events[-1]["details"]["promotion"]["code"] == "source_deployment_stale"
    await scenario.assert_no_promotion()
