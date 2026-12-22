# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3302: exercise Connect and admin contracts against the same SQLite database."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import get_args
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import null, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import User
from src.config import settings
from src.database import get_db
from src.models.catalog import APICatalog
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType
from src.models.gateway_policy import GatewayPolicy, GatewayPolicyBinding, PolicyScope, PolicyType
from src.models.promotion import Promotion
from src.repositories.gateway_deployment import GatewayDeploymentRepository
from src.schemas.gateway import (
    GatewayInstanceCreate,
    GatewayInstanceResponse,
    GatewayInstanceUpdate,
    GatewayTypeLiteral,
)
from src.services.deployment_orchestration_service import DeploymentOrchestrationService
from src.services.gateway_deployment_service import GatewayDeploymentService
from src.services.gateway_metrics_service import GatewayMetricsService
from src.services.gateway_overview_service import GatewayOverviewService
from src.services.gateway_topology import normalize_gateway_topology
from tests.o1_support import local_session

INTERNAL = "/v1/internal/gateways"
ADMIN = "/v1/admin/gateways"
DEPLOYMENTS = "/v1/admin/deployments"
REGISTRATION = {"hostname": "link", "mode": "connect", "version": "1", "admin_url": "http://agent", "tenant_id": "blue"}
ACK = {"status": "acked", "current_version": "snap-z", "last_ack_at": "2026-01-02T03:00:00+02:00"}
NACK = {
    "status": "nacked",
    "current_version": "wrong",
    "last_nack_version": "snap-a",
    "last_nack_at": "2026-01-02T02:00:00Z",
    "last_nack_reason": "invalid cluster token=hidden",
}


@pytest.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    monkeypatch.setattr(settings, "DEPLOY_MODE", "legacy")
    async for session in local_session("sqlite+aiosqlite:///:memory:"):
        await (await session.connection()).run_sync(Promotion.__table__.create)
        with patch.object(GatewayDeploymentService, "_emit_sync_request", new_callable=AsyncMock):
            yield session


@pytest.fixture
async def api(app_with_cpi_admin: FastAPI, db: AsyncSession, gateway_key_headers: dict) -> AsyncIterator[AsyncClient]:
    app_with_cpi_admin.dependency_overrides[get_db] = lambda: db
    async with AsyncClient(
        transport=ASGITransport(app=app_with_cpi_admin), base_url="http://test", headers=gateway_key_headers
    ) as client:
        yield client


@pytest.fixture
async def gateway(api: AsyncClient, db: AsyncSession) -> GatewayInstance:
    response = await api.post(f"{INTERNAL}/register", json={**REGISTRATION, "target_gateway_type": "envoy"})
    assert response.status_code == 201, response.text
    instance = await db.get(GatewayInstance, UUID(response.json()["id"]))
    assert instance is not None
    return instance


@pytest.fixture
async def catalog(db: AsyncSession) -> APICatalog:
    entry = APICatalog(api_id="pets", api_name="Pets", tenant_id="blue", api_metadata={"backend_url": "https://pets"})
    db.add(entry)
    await db.commit()
    return entry


@pytest.fixture
async def dep(db: AsyncSession, gateway: GatewayInstance, catalog: APICatalog) -> GatewayDeployment:
    (deployment,) = await GatewayDeploymentService(db).deploy_api(catalog.id, [gateway.id], emit_sync_requests=False)
    await db.commit()
    return deployment


async def report(api: AsyncClient, dep: GatewayDeployment, **changes: object) -> int:
    result = {
        "deployment_id": str(dep.id),
        "generation": dep.desired_generation,
        "status": "applied",
        "xds_sync": ACK,
        **changes,
    }
    response = await api.post(
        f"{INTERNAL}/{dep.gateway_instance_id}/route-sync-ack",
        json={"sync_timestamp": ACK["last_ack_at"], "synced_routes": [result]},
    )
    assert response.status_code == 200, response.text
    return response.json()["processed"]


async def test_regression_cab3302_registration(api: AsyncClient, gateway: GatewayInstance) -> None:
    assert gateway.target_gateway_type == "envoy"
    response = await api.post(f"{INTERNAL}/register", json=REGISTRATION)
    assert response.status_code == 201
    row = GatewayInstanceResponse.model_validate(response.json())
    assert row.id == gateway.id
    assert (row.gateway_type, row.mode, row.target_gateway_type) == ("stoa", "connect", "envoy")
    assert (row.deployment_mode, row.topology) == ("connect", "remote-agent")
    assert response.json()["xds_sync"]["status"] == "unknown"


@pytest.mark.parametrize(
    ("name", "target", "expected"),
    [
        ("link-envoy-1", None, "envoy"),
        ("myenvoyish", None, "stoa"),
        ("envoy", "kong", "kong"),
    ],
)
def test_regression_cab3302_topology(name: str, target: str | None, expected: str) -> None:
    result = normalize_gateway_topology(
        gateway_type="stoa",
        mode="connect",
        source="self_register",
        deployment_mode="sidecar",
        topology="same-pod",
        name=name,
        target_gateway_type=target,
    )
    assert (result.target_gateway_type, result.topology) == (expected, "remote-agent")


def test_regression_cab3302_trusted_sidecar_tags_and_proof() -> None:
    proof = {
        "declared_in_kubernetes": True,
        "containers": ["envoy", "stoa-sidecar"],
        "target_container": "envoy",
        "sidecar_container": "stoa-sidecar",
        "authz_url": "http://localhost:8080/authz",
    }
    result = normalize_gateway_topology(
        gateway_type=GatewayType.STOA_SIDECAR,
        mode="sidecar",
        source="manual",
        deployment_mode="sidecar",
        topology="same-pod",
        tags=["envoy"],
        health_details={"topology_proof": proof},
    )
    assert (result.target_gateway_type, result.topology) == ("envoy", "same-pod")


@pytest.mark.parametrize("runtime", ["apigee", "azure_apim", "aws_apigateway", "kong", "webmethods"])
def test_regression_cab3302_third_party_runtime(runtime: str) -> None:
    result = normalize_gateway_topology(
        gateway_type=GatewayType(runtime),
        mode=None,
        source="manual",
        name="envoy-link",
        tags=["envoy"],
        base_url="https://apigee-envoy-adapter",
        target_gateway_url="https://istio-envoy",
    )
    assert result.target_gateway_type == runtime


async def test_regression_cab3302_registration_ignores_agent_tags(api: AsyncClient) -> None:
    tags = ["envoy", "kong", "webmethods", "untrusted"]
    response = await api.post(f"{INTERNAL}/register", json={**REGISTRATION, "tags": tags})
    assert response.status_code == 201
    assert response.json()["target_gateway_type"] == "stoa"
    assert set(response.json()["tags"]).isdisjoint(tags)


@pytest.mark.parametrize("target", [None, "stoa", "kong"])
async def test_regression_cab3302_renamed_connect(api: AsyncClient, db: AsyncSession, target: str | None) -> None:
    data = {**REGISTRATION, "deployment_id": "one"}
    initial = await api.post(f"{INTERNAL}/register", json={**data, "target_gateway_type": target})
    old = await db.get(GatewayInstance, UUID(initial.json()["id"]))
    old.last_health_check = datetime.now(UTC) - timedelta(seconds=settings.GATEWAY_HEARTBEAT_TIMEOUT_SECONDS + 1)
    await db.commit()
    response = await api.post(f"{INTERNAL}/register", json={**data, "hostname": "envoy-link"})
    assert response.json()["target_gateway_type"] == "envoy"
    await db.refresh(old)
    assert (old.deleted_at is not None) == (target is None)


def test_regression_cab3302_schema_compatibility() -> None:
    assert set(get_args(GatewayTypeLiteral)) == {t.value for t in GatewayType}
    create = GatewayInstanceCreate(
        name="link",
        display_name="Link",
        gateway_type="stoa",
        environment="dev",
        base_url="http://link",
        target_gateway_type="envoy",
    )
    assert create.target_gateway_type == GatewayInstanceUpdate(target_gateway_type="envoy").target_gateway_type


async def test_regression_cab3302_route_ack(api: AsyncClient, db: AsyncSession, dep: GatewayDeployment) -> None:
    dep.actual_state = {"other": 1}
    await db.commit()
    desired = dict(dep.desired_state)
    assert await report(api, dep) == 1
    row = await db.get(GatewayDeployment, dep.id)
    assert row.sync_status == DeploymentSyncStatus.SYNCED
    assert row.synced_generation == row.desired_generation == 1
    assert row.desired_state == desired and row.actual_state["other"] == 1
    sync = row.actual_state["xds_sync"]
    assert sync["current_version"] == "snap-z" and sync["last_ack_at"] == "2026-01-02T01:00:00Z"
    assert (await api.get(f"{INTERNAL}/{dep.gateway_instance_id}/config")).json()["xds_sync"] == sync


async def test_regression_cab3302_unchanged_snapshot_retry(
    api: AsyncClient, db: AsyncSession, dep: GatewayDeployment
) -> None:
    assert await report(api, dep) == 1
    retry = await GatewayDeploymentService(db).force_sync(dep.id)
    await db.commit()
    assert retry.actual_state["xds_sync"]["status"] == "pending"
    assert await report(api, retry) == 1
    row = await db.get(GatewayDeployment, dep.id)
    assert row.sync_status == DeploymentSyncStatus.SYNCED and row.synced_generation == 2
    sync = row.actual_state["xds_sync"]
    assert (sync["status"], sync["current_version"], sync["last_ack_at"]) == ("acked", "snap-z", "2026-01-02T01:00:00Z")
    assert (await api.get(f"{INTERNAL}/{dep.gateway_instance_id}/config")).json()["xds_sync"] == sync
    assert await report(api, row, status="failed", xds_sync=NACK) == 1
    assert await report(api, row) == 0
    assert (await db.get(GatewayDeployment, dep.id)).actual_state["xds_sync"]["status"] == "nacked"


async def test_regression_cab3302_route_nack(api: AsyncClient, db: AsyncSession, dep: GatewayDeployment) -> None:
    await report(api, dep)
    retry = await GatewayDeploymentService(db).force_sync(dep.id)
    await db.commit()
    assert await report(api, retry, status="failed", xds_sync=NACK, error="password=hidden") == 1
    response = await api.get(f"{DEPLOYMENTS}/{dep.id}")
    assert "hidden" not in response.text
    sync = response.json()["actual_state"]["xds_sync"]
    assert response.json()["sync_status"] == "error"
    assert (sync["status"], sync["current_version"], sync["last_nack_version"]) == ("nacked", "snap-z", "snap-a")
    assert sync["last_ack_at"] and sync["last_nack_at"] and sync["last_nack_reason"]


async def test_regression_cab3302_retry_after_nack(api: AsyncClient, db: AsyncSession, dep: GatewayDeployment) -> None:
    svc = GatewayDeploymentService(db)
    assert await report(api, dep) == 1
    assert await report(api, dep, status="failed", xds_sync=NACK) == 1
    retry = await svc.force_sync(dep.id)
    await db.commit()

    # Pending hides the status of the latest event, but its NACK still supersedes ACK.
    assert await report(api, retry) == 0
    await db.refresh(retry)
    assert retry.sync_status == DeploymentSyncStatus.PENDING and retry.synced_generation == 1
    assert retry.actual_state["xds_sync"]["last_nack_at"] == NACK["last_nack_at"]

    fresh = {**ACK, "current_version": "snap-b", "last_ack_at": "2026-01-02T03:00:00Z"}
    assert await report(api, retry, xds_sync=fresh) == 1
    await svc.undeploy(dep.id)
    await db.commit()
    removal = await db.get(GatewayDeployment, dep.id)
    assert await report(api, removal, status="removed", xds_sync=fresh) == 1
    config = (await api.get(f"{INTERNAL}/{dep.gateway_instance_id}/config")).json()
    assert not config["pending_deployments"]
    assert config["xds_sync"]["status"] == "acked"
    assert config["xds_sync"]["last_ack_at"] == fresh["last_ack_at"]
    assert config["xds_sync"]["last_nack_at"] == NACK["last_nack_at"]


async def test_regression_cab3302_unobserved_route(api: AsyncClient, db: AsyncSession, dep: GatewayDeployment) -> None:
    dep.actual_state = None
    dep.sync_error = "invalid backend token=hidden"
    await db.commit()
    detail = await api.get(f"{DEPLOYMENTS}/{dep.id}")
    listed = (await api.get(DEPLOYMENTS)).json()["items"][0]
    console = (await api.get(f"{DEPLOYMENTS}/console")).json()["items"][0]
    assert detail.json()["target_gateway_type"] == listed["target_gateway_type"] == "envoy"
    assert detail.json()["xds_sync"] == listed["xds_sync"] == console["xds_sync"]
    assert listed["xds_sync"]["status"] == "unknown" and listed["actual_state"] is None
    assert detail.json()["sync_error"] == listed["sync_error"] == "invalid backend"


@pytest.mark.parametrize("history", [False, True])
async def test_regression_cab3302_missing_and_stale_observations(
    api: AsyncClient, gateway: GatewayInstance, history: bool
) -> None:
    url = f"{INTERNAL}/{gateway.id}"
    observations = [ACK, {**ACK, "current_version": "duplicate"}, {**NACK, "last_nack_at": "2025-01-01T00:00:00Z"}]
    for observation in (observations if history else []) + [None]:
        assert (
            await api.post(f"{url}/heartbeat", json={"uptime_seconds": 1, "xds_sync": observation})
        ).status_code == 204
    invalid = {**ACK, "last_ack_at": "invalid-date"}
    assert (await api.post(f"{url}/heartbeat", json={"uptime_seconds": 2, "xds_sync": invalid})).status_code == 422
    policy_ack = {"sync_timestamp": ACK["last_ack_at"], "synced_policies": [{"policy_id": "p", "status": "applied"}]}
    assert (await api.post(f"{url}/sync-ack", json=policy_ack)).json()["applied"] == 1
    sync = (await api.get(f"{url}/config")).json()["xds_sync"]
    assert sync["status"] == ("acked" if history else "unknown")
    assert sync["current_version"] == ("snap-z" if history else None)
    assert sync["last_nack_at"] is None


@pytest.mark.parametrize("scope", list(PolicyScope))
async def test_regression_cab3302_policy_inventory(
    api: AsyncClient, db: AsyncSession, dep: GatewayDeployment, scope: PolicyScope
) -> None:
    fields = {
        PolicyScope.API: {"api_catalog_id": dep.api_catalog_id},
        PolicyScope.GATEWAY: {"gateway_instance_id": dep.gateway_instance_id},
        PolicyScope.TENANT: {"tenant_id": "blue"},
    }[scope]
    for name, bindings in {
        "valid": [GatewayPolicyBinding(**fields), GatewayPolicyBinding(**fields)],
        "empty": [],
        "disabled": [GatewayPolicyBinding(**fields, enabled=False)],
        "foreign": [GatewayPolicyBinding(gateway_instance_id=uuid4(), tenant_id="other")],
        "wrong-api": [GatewayPolicyBinding(api_catalog_id=uuid4())],
    }.items():
        db.add(
            GatewayPolicy(name=name, scope=scope, policy_type=PolicyType.CORS, bindings=bindings, config={"key": name})
        )
    await db.commit()
    response = await api.get(f"{INTERNAL}/{dep.gateway_instance_id}/config")
    rows = {p["name"]: p for p in response.json()["pending_policies"]}
    assert rows["valid"]["applicable"] is True
    assert rows["valid"]["api_catalog_ids"] == ([str(dep.api_catalog_id)] if scope == PolicyScope.API else [])
    assert all(p["applicable"] is False and not p["config"] for name, p in rows.items() if name != "valid")
    assert rows["empty"]["applicable"] is False
    url = f"{ADMIN}/{dep.gateway_instance_id}"
    overview = (await api.get(f"{url}/overview")).json()
    metrics = (await api.get(f"{url}/metrics")).json()
    assert (
        overview["summary"]["effective_policies_count"] == metrics["policy_inventory"]["effective_policies_count"] == 1
    )
    assert [p["name"] for p in overview["resolved_config"]["policies"]] == ["valid"]


async def test_regression_cab3302_deploy_generations(
    db: AsyncSession, gateway: GatewayInstance, catalog: APICatalog, dep: GatewayDeployment
) -> None:
    svc = GatewayDeploymentService(db)
    orchestration = DeploymentOrchestrationService(db)
    (check,) = await orchestration._preflight_gateway_ids(catalog, [gateway.id])
    assert check.deployable and check.target_gateway_type == "envoy"
    assert dep.desired_state["path_prefix"] == "/blue/pets"
    assert dep.desired_state["target_gateway_type"] == "envoy"
    with patch("src.services.credential_resolver.create_adapter_with_credentials") as adapter:
        await orchestration._try_inline_sync([dep])
        adapter.assert_not_called()
    (same,) = await svc.deploy_api(catalog.id, [gateway.id], emit_sync_requests=False)
    assert same.desired_generation == 1 and same.sync_status == DeploymentSyncStatus.PENDING
    catalog.api_metadata = {"backend_url": "https://new"}
    (changed,) = await svc.deploy_api(catalog.id, [gateway.id], emit_sync_requests=False)
    assert changed.desired_generation == 2 and changed.actual_state["xds_sync"]["status"] == "pending"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("backend_url", u)
        for u in (
            "",
            "ftp://host",
            "http://",
            "http://u@h",
            "http://x:0",
            "http://x:65536",
            "https://x/path",
            "http://x?q",
            "http://x#fragment",
            "http://bad host",
        )
    ]
    + [("api_id", " "), ("api_catalog_id", ""), ("tenant_id", "")]
    + [("path_prefix", path) for path in ("relative", "/a/../b", "/a//b", "/a%2fb")],
)
def test_regression_cab3302_invalid_preflight(field: str, value: str) -> None:
    state = {"api_id": "a", "api_catalog_id": "id", "tenant_id": "blue", "backend_url": "https://host", field: value}
    gw = GatewayInstance(id=uuid4(), name="link")
    errors = DeploymentOrchestrationService(AsyncMock())._validate_desired_state_for_gateway(state, "envoy", gw)
    assert errors and errors[0].target_gateway_type == "envoy" and field in errors[0].path


async def test_regression_cab3302_invalid_batch_is_atomic(
    api: AsyncClient, db: AsyncSession, gateway: GatewayInstance, catalog: APICatalog
) -> None:
    data = {**REGISTRATION, "hostname": "second", "target_gateway_type": "kong"}
    legacy_id = UUID((await api.post(f"{INTERNAL}/register", json=data)).json()["id"])
    svc = GatewayDeploymentService(db)
    (first,) = await svc.deploy_api(catalog.id, [legacy_id], emit_sync_requests=False)
    catalog.api_metadata = {"backend_url": "https://pets/invalid"}
    await db.commit()
    with pytest.raises(ValueError, match="Invalid Envoy route"):
        await svc.deploy_api(catalog.id, [legacy_id, gateway.id])
    await db.flush()
    await db.refresh(first)
    assert first.desired_generation == 1 and first.desired_state["backend_url"] == "https://pets"
    assert not await svc.deploy_repo.list_by_gateway(gateway.id)


async def test_regression_cab3302_first_report_race(db: AsyncSession, dep: GatewayDeployment) -> None:
    dep.actual_state = null()
    await db.commit()
    await db.refresh(dep)
    assert dep.actual_state is None
    winner = {"other": "first"}
    await db.execute(
        update(GatewayDeployment)
        .where(GatewayDeployment.id == dep.id)
        .values(actual_state=winner)
        .execution_options(synchronize_session=False)
    )
    assert not await GatewayDeploymentRepository(db).acknowledge(dep, {"actual_state": {"other": "second"}})
    assert (await db.get(GatewayDeployment, dep.id)).actual_state == winner


@pytest.mark.parametrize("generation", [0, 1, 2])
async def test_regression_cab3302_rejected_ack(api: AsyncClient, dep: GatewayDeployment, generation: int) -> None:
    with patch.object(GatewayDeploymentRepository, "acknowledge", return_value=False) as write:
        assert await report(api, dep, generation=generation) == 0
        assert write.await_count == int(generation == dep.desired_generation)
    assert (await api.get(f"{INTERNAL}/{dep.gateway_instance_id}/config")).json()["xds_sync"]["current_version"] is None


async def test_regression_cab3302_legacy_ack_and_steps(api: AsyncClient, dep: GatewayDeployment) -> None:
    wrong = await api.post(
        f"{INTERNAL}/{uuid4()}/route-sync-ack",
        json={
            "sync_timestamp": ACK["last_ack_at"],
            "synced_routes": [{"deployment_id": str(dep.id), "generation": 1, "status": "applied", "xds_sync": ACK}],
        },
    )
    assert wrong.json() == {"processed": 0, "not_found": 1}
    assert await report(api, dep, steps=[{"name": "api_synced", "status": "failed", "detail": "token=hidden"}]) == 1
    row = await api.get(f"{DEPLOYMENTS}/{dep.id}")
    assert "hidden" not in row.text and row.json()["sync_status"] == "error"
    assert row.json()["xds_sync"]["current_version"] is None
    assert await report(api, dep, generation=None) == 1
    assert (await api.get(f"{DEPLOYMENTS}/{dep.id}")).json()["xds_sync"]["current_version"] is None
    assert await report(api, dep) == 1
    assert await report(api, dep, status="failed", xds_sync=None, error="timeout") == 1
    row = await api.get(f"{DEPLOYMENTS}/{dep.id}")
    assert row.json()["sync_status"] == "synced" and row.json()["xds_sync"]["status"] == "acked"


async def test_regression_cab3302_failed_step_fallback(api: AsyncClient, dep: GatewayDeployment) -> None:
    steps = [{"name": "api_synced", "status": "failed", "detail": "invalid route token=hidden"}]
    assert await report(api, dep, status="failed", error="", steps=steps, xds_sync=None) == 1
    row = await api.get(f"{DEPLOYMENTS}/{dep.id}")
    assert row.json()["sync_error"] == "invalid route" and "hidden" not in row.text


async def test_regression_cab3302_mismatched_target(
    api: AsyncClient, db: AsyncSession, dep: GatewayDeployment, caplog: pytest.LogCaptureFixture
) -> None:
    dep.desired_state = {**dep.desired_state, "target_gateway_type": "kong"}
    await db.commit()
    response = await api.post(
        f"{INTERNAL}/{dep.gateway_instance_id}/route-sync-ack",
        json={
            "sync_timestamp": ACK["last_ack_at"],
            "synced_routes": [{"deployment_id": str(dep.id), "generation": 1, "status": "applied", "xds_sync": ACK}],
        },
    )
    assert response.json() == {"processed": 0, "not_found": 1}
    assert "target mismatch" in caplog.text
    await db.refresh(dep)
    assert dep.sync_status == DeploymentSyncStatus.PENDING and dep.synced_generation == 0


async def test_regression_cab3302_reclassify_route(api: AsyncClient, db: AsyncSession, dep: GatewayDeployment) -> None:
    assert await report(api, dep) == 1
    response = await api.post(f"{INTERNAL}/register", json={**REGISTRATION, "target_gateway_type": "kong"})
    assert response.status_code == 201 and "xds_sync" not in response.text
    changed = await db.get(GatewayDeployment, dep.id)
    assert "target_gateway_type" not in changed.desired_state
    assert "xds_sync" not in changed.actual_state
    assert changed.desired_generation == 2 and changed.sync_status == DeploymentSyncStatus.PENDING
    assert await report(api, changed, generation=1) == 0
    assert await report(api, changed, xds_sync=None) == 1
    assert (await db.get(GatewayDeployment, dep.id)).synced_generation == 2


async def test_regression_cab3302_force_sync_and_removal(
    api: AsyncClient, db: AsyncSession, dep: GatewayDeployment
) -> None:
    await report(api, dep)
    svc = GatewayDeploymentService(db)
    retry = await svc.force_sync(dep.id)
    assert retry.desired_generation == 2 and retry.actual_state["xds_sync"]["current_version"] == "snap-z"
    await svc.undeploy(dep.id)
    await db.commit()
    config = (await api.get(f"{INTERNAL}/{dep.gateway_instance_id}/config")).json()
    (tombstone,) = config["pending_deployments"]
    assert (tombstone["sync_status"], tombstone["desired_generation"]) == ("deleting", 3)
    for generation in (None, 2, 4, 3):
        assert await report(api, retry, status="removed", generation=generation, xds_sync=None) == int(generation == 3)
    assert await db.get(GatewayDeployment, dep.id) is None


async def test_regression_cab3302_http_projections(
    api: AsyncClient, db: AsyncSession, gateway: GatewayInstance, dep: GatewayDeployment
) -> None:
    policy = GatewayPolicy(
        name="cors",
        scope=PolicyScope.API,
        policy_type=PolicyType.CORS,
        tenant_id=gateway.tenant_id,
        bindings=[GatewayPolicyBinding(api_catalog_id=dep.api_catalog_id)],
        config={"origins": ["internal-only"]},
    )
    db.add(policy)
    await db.commit()
    assert await report(api, dep) == 1
    heartbeat = await api.post(f"{INTERNAL}/{gateway.id}/heartbeat", json={"uptime_seconds": 4, "policies_count": 2})
    assert heartbeat.status_code == 204
    policy_ack = await api.post(
        f"{INTERNAL}/{gateway.id}/sync-ack",
        json={
            "sync_timestamp": ACK["last_ack_at"],
            "synced_policies": [{"policy_id": str(policy.id), "status": "applied"}],
        },
    )
    assert policy_ack.json()["applied"] == 1
    gateway.status = GatewayInstanceStatus.OFFLINE
    await db.commit()
    url = f"{ADMIN}/{gateway.id}"
    config = (await api.get(f"{INTERNAL}/{gateway.id}/config")).json()
    overview = (await api.get(f"{url}/overview")).json()
    metrics = (await api.get(f"{url}/metrics")).json()
    detail = (await api.get(f"{DEPLOYMENTS}/{dep.id}")).json()
    listed = (await api.get(DEPLOYMENTS)).json()["items"][0]
    console = (await api.get(f"{DEPLOYMENTS}/console")).json()["items"][0]
    assert config["target_gateway_type"] == overview["gateway"]["target_gateway_type"] == "envoy"
    assert metrics["target_gateway_type"] == console["gateway_target"]["target_gateway_type"] == "envoy"
    assert config["xds_sync"]["current_version"] == "snap-z"
    assert (
        metrics["policy_inventory"]
        == overview["sync"]["policy_inventory"]
        == {
            "effective_policies_count": 1,
            "reported_policies_count": 2,
            "sync_applied": 1,
            "sync_removed": 0,
            "sync_failed": 0,
        }
    )
    assert "internal-only" not in str(overview) and "internal-only" not in str(metrics)
    assert config["xds_sync"] == overview["sync"]["xds_sync"] == metrics["xds_sync"] == console["xds_sync"]
    assert detail["actual_state"]["xds_sync"] == listed["xds_sync"] == console["xds_sync"]
    assert console["last_ack"] != console["xds_sync"]["last_ack_at"]
    changed = await api.post(f"{INTERNAL}/register", json={**REGISTRATION, "target_gateway_type": "kong"})
    assert changed.status_code == 201 and "xds_sync" not in changed.text
    assert "xds_sync" not in (await api.get(f"{DEPLOYMENTS}/{dep.id}")).text


async def test_regression_cab3302_visibility_and_redaction(db: AsyncSession, gateway: GatewayInstance) -> None:
    with pytest.raises(HTTPException) as exc:
        await GatewayOverviewService(db).get_overview(
            gateway.id, SimpleNamespace(roles=["tenant-admin"], tenant_id="red")
        )
    assert exc.value.status_code == 403
    assert await GatewayMetricsService(db).get_gateway_metrics(gateway.id, "red") is None


@pytest.mark.parametrize("target", ["stoa", "kong", "webmethods"])
async def test_regression_cab3302_legacy_gateways(
    api: AsyncClient, target: str, db: AsyncSession, catalog: APICatalog
) -> None:
    response = await api.post(f"{INTERNAL}/register", json={**REGISTRATION, "target_gateway_type": target})
    assert response.status_code == 201 and "xds_sync" not in response.text
    gw_id = response.json()["id"]
    (deployment,) = await GatewayDeploymentService(db).deploy_api(catalog.id, [UUID(gw_id)], emit_sync_requests=False)
    assert "target_gateway_type" not in deployment.desired_state
    assert not deployment.actual_state
    for url in (f"{INTERNAL}/{gw_id}/config", f"{ADMIN}/{gw_id}/metrics"):
        row = await api.get(url)
        assert row.status_code == 200 and "xds_sync" not in row.text and "policy_inventory" not in row.text


@pytest.mark.parametrize(
    ("tenant", "owner", "allowed", "visible"),
    [
        ("red", "blue", None, False),
        ("blue", "blue", None, True),
        ("red", None, ["blue"], False),
        ("blue", None, ["blue"], True),
        (None, None, None, False),
    ],
)
async def test_regression_cab3302_gateway_access(
    api: AsyncClient,
    db: AsyncSession,
    gateway: GatewayInstance,
    mock_user_cpi_admin: User,
    tenant: str | None,
    owner: str | None,
    allowed: list[str] | None,
    visible: bool,
) -> None:
    gateway.tenant_id = owner
    gateway.visibility = {"tenant_ids": allowed} if allowed else None
    await db.commit()
    url = f"{ADMIN}/{gateway.id}"
    assert (await api.get(url)).status_code == 200
    mock_user_cpi_admin.roles = ["tenant-admin"]
    mock_user_cpi_admin.tenant_id = tenant
    response = await api.get(url)
    if visible:
        assert response.status_code == 200 and "xds_sync" in response.json()
    else:
        missing = await api.get(f"{ADMIN}/{uuid4()}")
        assert response.status_code == missing.status_code == 404
        assert response.json() == missing.json()
    listed = (await api.get(ADMIN)).json()["items"]
    assert any(item["id"] == str(gateway.id) for item in listed) is visible


@pytest.mark.parametrize(("event", "field"), [(ACK, "last_ack_at"), (NACK, "last_nack_at")])
async def test_regression_cab3302_clock_skew(
    api: AsyncClient, gateway: GatewayInstance, event: dict, field: str
) -> None:
    url = f"{INTERNAL}/{gateway.id}"
    now = datetime.now(UTC)
    future = now + timedelta(minutes=6)
    for rejected in (future, future.replace(tzinfo=None)):
        payload = {"uptime_seconds": 1, "xds_sync": {**event, field: rejected.isoformat()}}
        assert (await api.post(f"{url}/heartbeat", json=payload)).status_code == 422
    accepted = (now + timedelta(minutes=4)).replace(tzinfo=None).isoformat()
    payload = {"uptime_seconds": 1, "xds_sync": {**event, field: accepted}}
    assert (await api.post(f"{url}/heartbeat", json=payload)).status_code == 204
    assert (await api.get(f"{url}/config")).json()["xds_sync"][field] == accepted + "Z"


async def test_regression_cab3302_safe_segments(gateway: GatewayInstance, catalog: APICatalog) -> None:
    catalog.tenant_id = ".."
    catalog.api_id = "pets/v1"
    build = GatewayDeploymentService.build_desired_state_for_gateway
    prefix = build(catalog, gateway, target_source="direct")["path_prefix"]
    _, tenant, api = prefix.split("/")
    assert tenant not in ("", ".", "..") and api
    catalog.api_id = api
    assert build(catalog, gateway, target_source="direct")["path_prefix"] != prefix


async def test_regression_cab3302_conflict_scoped_to_gateway(
    api: AsyncClient, db: AsyncSession, gateway: GatewayInstance, dep: GatewayDeployment
) -> None:
    response = await api.post(
        f"{INTERNAL}/register",
        json={**REGISTRATION, "hostname": "second", "target_gateway_type": "envoy", "tenant_id": None},
    )
    second = UUID(response.json()["id"])
    gateway.tenant_id = None
    red = APICatalog(
        api_id="pets",
        api_name="Other",
        tenant_id="red",
        api_metadata={"backend_url": "https://other", "path_prefix": dep.desired_state["path_prefix"]},
    )
    db.add(red)
    await db.commit()
    svc = GatewayDeploymentService(db)
    with pytest.raises(ValueError, match="prefix"):
        await svc.deploy_api(red.id, [second, gateway.id], emit_sync_requests=False)
    assert not await svc.deploy_repo.list_by_gateway(second)
    (created,) = await svc.deploy_api(red.id, [second], emit_sync_requests=False)
    assert created.desired_state["path_prefix"] == dep.desired_state["path_prefix"]


@pytest.mark.parametrize(
    ("tenant", "prefix", "conflict"),
    [
        ("red", None, False),
        ("red", "/blue/pets", True),
        ("red", "/blue/pets/v1", True),
        ("red", "/blue/", True),
        ("red", "/", True),
        ("red", "/blue/pets2", False),
        ("blue", "/blue/pets/v1", False),
    ],
)
async def test_regression_cab3302_route_ownership(
    api: AsyncClient,
    db: AsyncSession,
    gateway: GatewayInstance,
    dep: GatewayDeployment,
    tenant: str,
    prefix: str | None,
    conflict: bool,
) -> None:
    gateway.tenant_id = None
    other = APICatalog(
        api_id="pets" if tenant == "red" else "dogs",
        api_name="Other",
        tenant_id=tenant,
        api_metadata={"backend_url": "https://other", "path_prefix": prefix},
    )
    db.add(other)
    await db.commit()
    response = await api.post(
        DEPLOYMENTS, json={"api_catalog_id": str(other.id), "gateway_instance_ids": [str(gateway.id)]}
    )
    if conflict:
        assert response.status_code == 409 and "prefix" in response.json()["detail"]
        assert await GatewayDeploymentRepository(db).list_by_gateway(gateway.id) == [dep]
    else:
        assert response.status_code == 201
        routes = (await api.get(f"{INTERNAL}/routes", params={"gateway_name": gateway.name})).json()
        assert {route["path_prefix"] for route in routes} == {"/blue/pets", prefix or "/red/pets"}


@pytest.fixture
async def foreign_dep(db: AsyncSession, dep: GatewayDeployment) -> GatewayDeployment:
    """A newer deployment on the same gateway. Only the catalog identifies its owner."""
    entry = APICatalog(api_id="orders", api_name="Orders", tenant_id="red", api_metadata={})
    db.add(entry)
    await db.flush()
    other = GatewayDeployment(
        api_catalog_id=entry.id,
        gateway_instance_id=dep.gateway_instance_id,
        desired_state=dep.desired_state,
        desired_at=dep.desired_at,
        created_at=dep.created_at + timedelta(minutes=1),
        sync_status=DeploymentSyncStatus.ERROR,
        sync_error="foreign error",
    )
    db.add(other)
    await db.commit()
    return other


async def test_regression_cab3302_deployment_scope(
    api: AsyncClient, dep: GatewayDeployment, foreign_dep: GatewayDeployment, mock_user_cpi_admin: User
) -> None:
    mock_user_cpi_admin.tenant_id = "blue"
    assert (await api.get(DEPLOYMENTS)).json()["total"] == 2
    assert (await api.get(f"{DEPLOYMENTS}/{foreign_dep.id}")).status_code == 200
    mock_user_cpi_admin.roles = ["tenant-admin"]
    page = (await api.get(f"{DEPLOYMENTS}?page_size=1")).json()
    assert page["total"] == 1
    assert [item["id"] for item in page["items"]] == [str(dep.id)]
    assert (await api.get(f"{DEPLOYMENTS}?page_size=1&page=2")).json()["items"] == []
    assert (await api.get(f"{DEPLOYMENTS}?sync_status=error")).json()["total"] == 0
    status = (await api.get(f"{DEPLOYMENTS}/status")).json()
    assert status["total"] == 1 and status["error"] == 0
    assert (await api.get(f"{DEPLOYMENTS}/{dep.id}")).status_code == 200
    console = (await api.get(f"{DEPLOYMENTS}/console?tenant_id=red")).json()
    assert console["total"] == 1 and console["items"][0]["deployment_id"] == str(dep.id)


async def test_regression_cab3302_foreign_deployment(
    api: AsyncClient, foreign_dep: GatewayDeployment, mock_user_cpi_admin: User
) -> None:
    mock_user_cpi_admin.roles = ["tenant-admin"]
    mock_user_cpi_admin.tenant_id = "blue"
    url = f"{DEPLOYMENTS}/{foreign_dep.id}"
    missing = await api.get(f"{DEPLOYMENTS}/{uuid4()}")
    detail = await api.get(url)
    assert detail.status_code == missing.status_code == 404
    assert detail.json() == missing.json()
    with patch.object(AsyncClient, "get") as probe:
        assert (await api.post(f"{url}/test")).status_code == 404
        probe.assert_not_awaited()
    assert (await api.post(f"{url}/sync")).status_code == 403
    assert (await api.delete(url)).status_code == 403


@pytest.mark.parametrize("tenant", [None, "", "   "])
async def test_regression_cab3302_tenant_required(
    api: AsyncClient, dep: GatewayDeployment, mock_user_cpi_admin: User, tenant: str | None
) -> None:
    mock_user_cpi_admin.roles = ["tenant-admin"]
    mock_user_cpi_admin.tenant_id = tenant
    gateway_url = f"{ADMIN}/{dep.gateway_instance_id}"
    with (
        patch("src.opensearch.opensearch_integration.get_opensearch_client") as search,
        patch.object(GatewayMetricsService, "_fetch_guardrails_metrics") as fetch,
    ):
        for path in (
            f"{gateway_url}/metrics",
            f"{gateway_url}/health-history",
            f"{gateway_url}/overview",
            f"{ADMIN}/metrics",
            f"{ADMIN}/health-summary",
            f"{ADMIN}/metrics/guardrails/events",
            f"{ADMIN}/guardrails/config",
            DEPLOYMENTS,
            f"{DEPLOYMENTS}/status",
            f"{DEPLOYMENTS}/console?tenant_id=blue",
            f"{DEPLOYMENTS}/{dep.id}",
        ):
            assert (await api.get(path)).status_code == 403, path
        assert (await api.post(f"{DEPLOYMENTS}/{dep.id}/test")).status_code == 403
        search.assert_not_called()
        fetch.assert_not_awaited()


async def test_regression_cab3302_metrics_scope(
    api: AsyncClient, foreign_dep: GatewayDeployment, mock_user_cpi_admin: User
) -> None:
    url = f"{ADMIN}/{foreign_dep.gateway_instance_id}"
    mock_user_cpi_admin.tenant_id = "blue"
    global_metrics = (await api.get(f"{url}/metrics")).json()
    assert global_metrics["sync"]["total_deployments"] == 2
    assert global_metrics["recent_errors"][0]["deployment_id"] == str(foreign_dep.id)
    mock_user_cpi_admin.roles = ["tenant-admin"]
    mock_user_cpi_admin.tenant_id = " blue "
    metrics = (await api.get(f"{url}/metrics")).json()
    assert metrics["sync"]["total_deployments"] == 1
    assert metrics["sync"]["error"] == 0 and metrics["recent_errors"] == []
    assert (await api.get(f"{url}/overview")).json()["summary"]["apis_count"] == 1
    with patch.object(GatewayMetricsService, "_fetch_guardrails_metrics", return_value={}) as fetch:
        summary = (await api.get(f"{ADMIN}/metrics")).json()
        assert summary["health"]["total_gateways"] == summary["sync"]["total_deployments"] == 1
        assert summary["guardrails"]["state"] == "metrics_unavailable"
        assert summary["guardrails"]["stale_reason"] == "producer_absent"
        fetch.assert_not_awaited()
    mock_user_cpi_admin.tenant_id = "red"
    assert (await api.get(f"{url}/metrics")).status_code == 404
    assert (await api.get(f"{url}/health-history")).status_code == 404
    assert (await api.get(f"{ADMIN}/health-summary")).json()["total_gateways"] == 0
