# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A deleted API must leave every gateway that serves it, and its subscriptions must end."""

import asyncio
import os
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import respx
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src import database
from src.adapters.gateway_adapter_interface import AdapterResult
from src.auth import User, get_current_user
from src.config import settings
from src.database import get_db
from src.events.event_bus import event_bus
from src.models.catalog import APICatalog
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType
from src.models.promotion import Promotion
from src.models.subscription import ProvisioningStatus, Subscription, SubscriptionStatus
from src.models.webhook import TenantWebhook, WebhookDelivery
from src.repositories.subscription import SubscriptionRepository
from src.routers import apis, gateway_deployments
from src.routers.api_lifecycle import _build_service
from src.routers.gateway_internal import (
    RouteSyncAckPayload,
    SyncedRouteResult,
    list_gateway_routes,
    route_sync_ack,
)
from src.services import gateway_deployment_service, provisioning_service, webhook_service
from src.services.api_lifecycle.ports import (
    CreateApiDraftCommand,
    DeployApiCommand,
    LifecycleActor,
    ValidateApiDraftCommand,
)
from src.services.kafka_service import Topics
from src.workers import sync_engine
from tests.o1_support import local_session

KEY = "o1-local-test-key"
BACKGROUND = re.compile("_publish_subscription_revoked|_deprovision")
ACTOR = LifecycleActor(actor_id="owner", email="owner@acme.test", username="owner")
OWNER = User(id="owner", email="owner@acme.test", username="owner", roles=["tenant-admin"], tenant_id="acme")
ADMIN = User(id="admin", email="admin@acme.test", username="admin", roles=["cpi-admin"], tenant_id=None)
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Orders", "version": "1.0.0"},
    "paths": {"/orders": {"get": {"responses": {"200": {"description": "ok"}}}}},
}


class Kafka:
    """Records what is published, with the state that another session reads at that moment."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions
        self.messages: list[dict] = []
        self.seen: list[str | None] = []
        self.audited: list[dict] = []

    async def publish(self, topic: str, event_type: str, tenant_id: str, payload: dict, *_args: object) -> str:
        self.messages.append({"topic": topic, "event_type": event_type, "tenant_id": tenant_id, "payload": payload})
        if topic == Topics.GATEWAY_SYNC_REQUESTS:
            async with self.sessions() as reader:
                row = await reader.get(GatewayDeployment, UUID(payload["deployment_id"]))
                self.seen.append(row.sync_status.value if row else None)
        return "event"

    async def emit_api_deleted(self, **_event: object) -> str:
        return "event"

    async def emit_audit_event(self, **event: object) -> str:
        self.audited.append(event)
        return "event"

    def of(self, event_type: str) -> list[dict]:
        return [message["payload"] for message in self.messages if message["event_type"] == event_type]


@pytest.fixture(params=["sqlite", pytest.param("postgresql", marks=pytest.mark.integration)])
async def db(request: pytest.FixtureRequest, tmp_path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    monkeypatch.setattr(settings, "DEPLOY_MODE", "legacy")
    monkeypatch.setattr(settings, "GATEWAY_API_KEYS", KEY)
    # Not in memory: other sessions must see only the committed rows.
    url = f"sqlite+aiosqlite:///{tmp_path / 'delete.db'}"
    if request.param == "postgresql":
        url = os.environ.get("STOA_O1_PG_TEST_URL") or pytest.skip("STOA_O1_PG_TEST_URL is not set")
    async for session in local_session(url):
        connection = await session.connection()
        for model in (Promotion, Subscription, TenantWebhook, WebhookDelivery):
            await connection.run_sync(model.__table__.create, checkfirst=True)
        await session.commit()
        monkeypatch.setattr(
            database, "_async_session_local", async_sessionmaker(session.bind, expire_on_commit=False, autoflush=False)
        )
        yield session


@pytest.fixture
def kafka(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> Kafka:
    kafka = Kafka(async_sessionmaker(db.bind))
    for module in (apis, gateway_deployment_service, webhook_service):
        monkeypatch.setattr(module, "kafka_service", kafka)
    return kafka


async def _call(db: AsyncSession, method: str, path: str, user: User = OWNER) -> httpx.Response:
    app = FastAPI()
    app.include_router(apis.router)
    app.include_router(gateway_deployments.router)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as client:
        response = await client.request(method, path)
    background = [task for task in asyncio.all_tasks() if BACKGROUND.search(repr(task.get_coro()))]
    await asyncio.wait_for(asyncio.gather(*background), timeout=5)
    # Other sessions write too: read the objects again.
    db.expire_all()
    return response


async def _delete(db: AsyncSession, api_id: str = "orders") -> httpx.Response:
    return await _call(db, "DELETE", f"/v1/tenants/acme/apis/{api_id}")


async def _lifecycle_api(db: AsyncSession) -> APICatalog:
    service = _build_service(db)

    async def no_audit(**_details: object) -> None:
        return None

    service.audit_sink = SimpleNamespace(record_transition=no_audit)
    await service.create_draft(
        CreateApiDraftCommand("acme", "orders", "Orders", "1.0.0", "", "http://backend.test", SPEC), ACTOR
    )
    await service.validate_draft(ValidateApiDraftCommand("acme", "orders"), ACTOR)
    api = await service.repository.get_api_by_id("acme", "orders")
    assert api is not None and "lifecycle" in api.api_metadata
    for name in ("edge-1", "edge-2"):
        gateway = GatewayInstance(
            id=uuid4(),
            name=name,
            display_name=name,
            gateway_type=GatewayType.STOA_EDGE_MCP,
            base_url="http://gateway.test",
            tenant_id="acme",
            environment="dev",
            enabled=True,
            source="self_register",
            status=GatewayInstanceStatus.ONLINE,
        )
        db.add(gateway)
        await db.flush()
        outcome = await service.deploy_to_environment(DeployApiCommand("acme", "orders", "dev", gateway.id), ACTOR)
        await db.commit()
        # The gateway confirms the route, as after each poll of the route table.
        result = SyncedRouteResult(deployment_id=str(outcome.deployment_id), status="applied", generation=1)
        ack = RouteSyncAckPayload(sync_timestamp=datetime.now(UTC).isoformat(), synced_routes=[result])
        await route_sync_ack(gateway.id, ack, x_gateway_key=KEY, db=db)
        db.expire_all()
    await db.refresh(api)
    return api


async def _deployments(db: AsyncSession) -> list[GatewayDeployment]:
    return list(await db.scalars(select(GatewayDeployment)))


async def _served(db: AsyncSession) -> list[str]:
    """What the gateways get when they poll their route table."""
    routes = [
        route
        for name in ("edge-1", "edge-2")
        for route in await list_gateway_routes(gateway_name=name, db=db, _gateway_key=None)
    ]
    return [route.path_prefix for route in routes]


def _subscription(status: SubscriptionStatus = SubscriptionStatus.ACTIVE, **values: object) -> Subscription:
    return Subscription(
        **{
            "id": uuid4(),
            "application_id": str(uuid4()),
            "application_name": "Orders app",
            "subscriber_id": "subscriber",
            "subscriber_email": "subscriber@acme.test",
            "api_id": "orders",
            "api_name": "Orders",
            "api_version": "1.0.0",
            "tenant_id": "acme",
            "status": status,
            **values,
        }
    )


@pytest.mark.parametrize("mode", ["legacy", "dual", "sse_only"])
async def test_regression_deleting_a_lifecycle_api_removes_its_routes(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_MODE", mode)
    await _lifecycle_api(db)
    assert await _served(db) == ["/apis/orders", "/apis/orders"]

    events = event_bus.subscribe(event_types=["undeploy"])
    try:
        response = await _delete(db)
    finally:
        event_bus.unsubscribe(events)

    assert (response.status_code, response.json()) == (200, {"message": "API deleted", "id": "orders"})
    assert await _served(db) == []
    assert all(row.sync_status == DeploymentSyncStatus.DELETING for row in await _deployments(db))
    assert events.queue.qsize() == (0 if mode == "legacy" else 2)


async def test_regression_a_pushed_route_is_removed_after_the_commit(db: AsyncSession, kafka: Kafka) -> None:
    """The sync engine reads the row as soon as it gets the request: an early one would be lost."""
    await _lifecycle_api(db)
    for row in await _deployments(db):
        row.gateway_resource_id = str(row.api_catalog_id)
    await db.commit()
    kafka.messages.clear()
    kafka.seen.clear()

    assert (await _delete(db)).status_code == 200

    rows = await _deployments(db)
    assert [(row.sync_status.value, row.desired_generation) for row in rows] == [("deleting", 2)] * 2
    requested = {payload["deployment_id"] for payload in kafka.of("sync-deployment")}
    assert requested == {str(row.id) for row in rows}
    assert kafka.seen == ["deleting", "deleting"]

    retry = await _call(db, "POST", f"/v1/admin/deployments/{requested.pop()}/sync", ADMIN)
    assert (retry.status_code, retry.json()["sync_status"]) == (200, "deleting")


async def test_regression_deleting_an_api_ends_its_subscriptions(db: AsyncSession, kafka: Kafka) -> None:
    api = await _lifecycle_api(db)
    ended = [
        _subscription(SubscriptionStatus.ACTIVE),
        _subscription(SubscriptionStatus.PENDING),
        _subscription(SubscriptionStatus.SUSPENDED),
        # Some subscriptions hold the catalog UUID.
        _subscription(SubscriptionStatus.ACTIVE, api_id=str(api.id)),
    ]
    kept = [
        _subscription(SubscriptionStatus.REJECTED, status_reason="Not allowed"),
        _subscription(SubscriptionStatus.ACTIVE, api_id="invoices"),
        _subscription(SubscriptionStatus.ACTIVE, tenant_id="other"),
    ]
    ended_ids = [row.id for row in ended]
    before = [(row.id, row.status) for row in kept]
    db.add_all([*ended, *kept])
    await db.commit()

    assert (await _delete(db)).status_code == 200

    rows = [await db.get(Subscription, row_id) for row_id in ended_ids]
    assert {(row.status, row.status_reason, row.revoked_by) for row in rows} == {
        (SubscriptionStatus.REVOKED, "API deleted", "owner")
    }
    assert [(row.id, row.status) for row in [await db.get(Subscription, row_id) for row_id, _ in before]] == before
    # Gateways drop their cached decision when they get this event.
    assert {payload["subscription_id"] for payload in kafka.of("resource-revoked")} == set(map(str, ended_ids))
    assert [event["details"] for event in kafka.audited] == [{"name": "orders", "subscriptions_revoked": 4}]


async def test_regression_applications_are_removed_although_the_route_is_gone(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch, respx_mock: respx.MockRouter
) -> None:
    """The real adapters must remove each app on its original host after a primary change."""
    monkeypatch.setattr(provisioning_service, "RETRY_DELAYS", [0, 0, 0])
    await _lifecycle_api(db)
    rows = await _deployments(db)
    subscriptions = []
    removals = []
    for row in rows:
        for target in rows:
            target.sync_status = DeploymentSyncStatus.SYNCED if target == row else DeploymentSyncStatus.PENDING
        gateway = await db.get(GatewayInstance, row.gateway_instance_id)
        gateway.source = "manual"
        gateway.gateway_type = GatewayType.WEBMETHODS
        gateway.base_url = f"https://{gateway.name}.test"
        gateway.auth_config = {"type": "basic"}
        row.gateway_resource_id = "orders"
        sub = _subscription(application_name=f"app-{gateway.name}")
        subscriptions.append(sub)
        db.add(sub)
        await db.commit()

        base = f"{gateway.base_url}/rest/apigateway"
        respx_mock.get(f"{base}/applications").respond(200, json={"applications": []})
        respx_mock.post(f"{base}/applications").respond(201, json={"id": sub.application_name})
        respx_mock.put(f"{base}/applications/{sub.application_name}/apis").respond(204)
        respx_mock.delete(f"{base}/policyActions/quota-{sub.id}").respond(204)
        removals.append(respx_mock.delete(f"{base}/applications/{sub.application_name}").respond(204))
        await provisioning_service.provision_on_approval(db, sub, None, "test")
        await db.refresh(sub)
        assert (sub.provisioned_gateway_id, sub.gateway_app_id) == (gateway.id, sub.application_name)
    assert (await _delete(db)).status_code == 200
    assert [route.call_count for route in removals] == [1, 1]
    for sub in subscriptions:
        await db.refresh(sub)
        assert sub.provisioning_status == ProvisioningStatus.DEPROVISIONED


@pytest.mark.parametrize("binding", ["missing", "foreign"])
async def test_regression_unverified_application_gateway_refuses_delete(
    db: AsyncSession, kafka: Kafka, binding: str
) -> None:
    api = await _lifecycle_api(db)
    sub = _subscription(gateway_app_id="old-app")
    if binding == "foreign":
        row, _ = await _deployments(db)
        gateway = await db.get(GatewayInstance, row.gateway_instance_id)
        gateway.tenant_id = "other"
        sub.provisioned_gateway_id = gateway.id
    db.add(sub)
    await db.commit()
    assert (await _delete(db)).status_code == 409
    await db.refresh(api)
    await db.refresh(sub)
    assert api.deleted_at is None
    assert sub.status == SubscriptionStatus.ACTIVE


async def test_regression_late_provisioning_cannot_restore_revoked_access(db: AsyncSession, kafka: Kafka) -> None:
    await _lifecycle_api(db)
    sub = _subscription()
    db.add(sub)
    await db.commit()
    sub_id = sub.id
    assert (await _delete(db)).status_code == 200
    sub = await db.get(Subscription, sub_id)
    await provisioning_service.provision_on_approval(db, sub, None, "late")
    await db.refresh(sub)
    assert sub.status == SubscriptionStatus.REVOKED
    assert sub.provisioning_status == ProvisioningStatus.NONE


async def test_regression_a_failed_teardown_deletes_nothing(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _lifecycle_api(db)
    subscription = _subscription()
    db.add(subscription)
    await db.commit()

    async def fail(*_args: object) -> None:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(gateway_deployment_service.GatewayDeploymentRepository, "list_by_api", fail)
    assert (await _delete(db)).status_code == 500

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatus.ACTIVE
    assert await _served(db) == ["/apis/orders", "/apis/orders"]
    assert (await _call(db, "GET", "/v1/tenants/acme/apis/orders")).status_code == 200


async def test_regression_the_refusal_says_what_is_wrong(db: AsyncSession, kafka: Kafka) -> None:
    await _lifecycle_api(db)
    row, _ = await _deployments(db)
    path = f"/v1/admin/deployments/{row.id}"

    undeploy = await _call(db, "DELETE", path, ADMIN)
    assert undeploy.status_code == 409
    assert "lifecycle-managed API 'orders'" in undeploy.json()["detail"]
    assert "DELETE /v1/tenants/{tenant_id}/apis/{api_id}" in undeploy.json()["detail"]

    sync = await _call(db, "POST", f"{path}/sync", ADMIN)
    assert sync.status_code == 409
    assert "/lifecycle/deployments" in sync.json()["detail"]

    missing = await _call(db, "DELETE", f"/v1/admin/deployments/{uuid4()}", ADMIN)
    assert (missing.status_code, missing.json()["detail"]) == (404, "Deployment not found")


async def test_regression_admin_can_remove_the_route_of_an_api_deleted_earlier(db: AsyncSession, kafka: Kafka) -> None:
    api = await _lifecycle_api(db)
    api.deleted_at = datetime.now(UTC)
    await db.commit()
    first, second = await _deployments(db)
    first_id, second_id = first.id, second.id

    # A new sync would publish the deleted API again.
    assert (await _call(db, "POST", f"/v1/admin/deployments/{first_id}/sync", ADMIN)).status_code == 409
    for row_id in (first_id, second_id):
        assert (await _call(db, "DELETE", f"/v1/admin/deployments/{row_id}", ADMIN)).status_code == 204
    assert await _served(db) == []


async def test_regression_a_failed_removal_is_not_turned_into_a_publication(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _lifecycle_api(db)
    for row in await _deployments(db):
        row.gateway_resource_id = str(row.api_catalog_id)
    await db.commit()
    assert (await _delete(db)).status_code == 200
    calls: list[str] = []

    class Adapter:
        async def connect(self) -> None:
            return None

        disconnect = connect

        async def sync_api(self, *_args: object) -> AdapterResult:
            calls.append("sync")
            return AdapterResult(success=True, resource_id="again")

        async def delete_api(self, *_args: object) -> AdapterResult:
            calls.append("delete")
            return AdapterResult(success=True)

    async def refuse(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("secret store unavailable")

    async def create(*_args: object, **_kwargs: object) -> Adapter:
        return Adapter()

    engine = sync_engine.SyncEngine()
    engine._semaphore = asyncio.Semaphore(1)
    monkeypatch.setattr(sync_engine, "create_adapter_with_credentials", refuse)
    await engine._reconcile_all()
    db.expire_all()
    rows = await _deployments(db)
    assert [row.sync_status for row in rows] == [DeploymentSyncStatus.DELETING] * 2
    assert {row.sync_error for row in rows} == {"secret store unavailable"}

    monkeypatch.setattr(sync_engine, "create_adapter_with_credentials", create)
    await engine._reconcile_all()
    db.expire_all()
    assert (calls, await _deployments(db)) == (["delete", "delete"], [])


async def test_regression_missing_gateway_only_retries_removal(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _lifecycle_api(db)
    row, _ = await _deployments(db)
    row.gateway_resource_id = "old-route"
    gateway = await db.get(GatewayInstance, row.gateway_instance_id)
    row_id = row.id
    await db.commit()
    assert (await _delete(db)).status_code == 200
    await db.refresh(gateway)
    gateway.deleted_at = datetime.now(UTC)
    await db.commit()
    engine = sync_engine.SyncEngine()
    engine._semaphore = asyncio.Semaphore(1)
    await engine._reconcile_one(row_id)
    await db.refresh(row)
    assert row.sync_status == DeploymentSyncStatus.DELETING
    assert row.sync_error == "Gateway instance not found"
    gateway.deleted_at = None
    await db.commit()
    removed = []

    async def remove(resource: str) -> AdapterResult:
        removed.append(resource)
        return AdapterResult(success=True)

    async def noop() -> None:
        pass

    async def create(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(connect=noop, disconnect=noop, delete_api=remove)

    monkeypatch.setattr(sync_engine, "create_adapter_with_credentials", create)
    await engine._reconcile_one(row_id)
    assert removed == ["old-route"]


@pytest.mark.parametrize("outcome", ["published", "removed", "error", "exception", "newer"])
async def test_regression_sync_finishing_after_delete(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    await _lifecycle_api(db)
    row, _ = await _deployments(db)
    row.sync_status = DeploymentSyncStatus.PENDING
    row.desired_generation += 1
    row.gateway_resource_id = None
    row_id = row.id
    await db.commit()
    removed = []

    async def sync(*_args: object) -> AdapterResult:
        if outcome == "newer":
            await db.refresh(row)
            row.desired_generation += 1
            row.sync_status = DeploymentSyncStatus.PENDING
            await db.commit()
        else:
            assert (await _delete(db)).status_code == 200
            if outcome == "removed":
                # A removal ACK may arrive while the adapter is still publishing.
                await db.delete(await db.get(GatewayDeployment, row_id))
                await db.commit()
        if outcome == "exception":
            raise ConnectionError("lost response")
        return AdapterResult(success=outcome != "error", resource_id="late-route")

    async def remove(resource: str) -> AdapterResult:
        removed.append(resource)
        return AdapterResult(success=len(removed) > 1, error="try again")

    async def noop() -> None:
        pass

    async def create(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(connect=noop, disconnect=noop, sync_api=sync, delete_api=remove)

    monkeypatch.setattr(sync_engine, "create_adapter_with_credentials", create)
    engine = sync_engine.SyncEngine()
    engine._semaphore = asyncio.Semaphore(1)
    await engine._reconcile_one(row_id)
    db.expire_all()
    current = await db.get(GatewayDeployment, row_id)
    if outcome == "newer":
        assert (current.sync_status, current.desired_generation, removed) == (DeploymentSyncStatus.PENDING, 3, [])
        return
    if outcome == "removed":
        (current,) = [dep for dep in await _deployments(db) if dep.gateway_resource_id == "late-route"]
        row_id = current.id
    assert current.sync_status == DeploymentSyncStatus.DELETING
    if outcome in ("published", "removed"):
        assert (current.gateway_resource_id, removed) == ("late-route", ["late-route"])
        await engine._reconcile_one(row_id)
        db.expire_all()
        assert removed == ["late-route", "late-route"]
        assert await db.get(GatewayDeployment, row_id) is None


@pytest.mark.parametrize("failure", ["commit", "queue"])
async def test_regression_rollback_discards_removal_events(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_MODE", "dual")
    await _lifecycle_api(db)
    events = event_bus.subscribe(event_types=["undeploy"])
    service = gateway_deployment_service.GatewayDeploymentService
    queue = service.queue_sse_event
    pending = []

    def enqueue(session: AsyncSession, deployment: GatewayDeployment, tenant: str) -> None:
        pending.append(deployment.id)
        if failure == "queue" and len(pending) == 2:
            raise RuntimeError("queue unavailable")
        queue(session, deployment, tenant)

    monkeypatch.setattr(service, "queue_sse_event", staticmethod(enqueue))
    commit = db.commit

    async def fail_commit() -> None:
        raise RuntimeError("commit failed")

    if failure == "commit":
        monkeypatch.setattr(db, "commit", fail_commit)
    try:
        assert (await _delete(db)).status_code == 500
        assert len(pending) == 2
        await commit()  # A later transaction must not publish the discarded events.
        assert events.queue.empty()
        assert await _served(db) == ["/apis/orders", "/apis/orders"]
    finally:
        event_bus.unsubscribe(events)


@pytest.mark.parametrize("mode", ["legacy", "dual", "sse_only"])
async def test_regression_delete_waits_for_webmethods_agent_with_route_removal(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_MODE", mode)
    await _lifecycle_api(db)
    row, _ = await _deployments(db)
    gateway = await db.get(GatewayInstance, row.gateway_instance_id)
    gateway.gateway_type = GatewayType.STOA
    gateway.target_gateway_type = "webmethods"
    gateway.deployment_mode = "connect"
    gateway.capabilities = ["route_removal"]
    await db.commit()

    assert (await _delete(db)).status_code == 200
    await db.refresh(row)
    assert (row.sync_status, row.sync_error) == (DeploymentSyncStatus.DELETING, None)


@pytest.mark.parametrize("mode", ["legacy", "dual", "sse_only"])
async def test_regression_unsupported_agent_removal_refuses_delete(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_MODE", mode)
    api = await _lifecycle_api(db)
    row, _ = await _deployments(db)
    gateway = await db.get(GatewayInstance, row.gateway_instance_id)
    gateway.gateway_type = GatewayType.STOA
    gateway.target_gateway_type = "webmethods"
    gateway.deployment_mode = "connect"
    subscription = _subscription()
    db.add(subscription)
    await db.commit()
    events = event_bus.subscribe(event_types=["undeploy"])
    try:
        response = await _delete(db)
        assert response.status_code == 409
        assert "removal" in response.json()["detail"]
        await db.refresh(api)
        await db.refresh(subscription)
        assert api.deleted_at is None
        assert subscription.status == SubscriptionStatus.ACTIVE
        assert await _served(db) == ["/apis/orders", "/apis/orders"]
        assert events.queue.empty()
    finally:
        event_bus.unsubscribe(events)


@pytest.mark.parametrize("by_uuid", [False, True])
async def test_regression_deleted_api_rejects_creation_and_stale_approval(
    db: AsyncSession, kafka: Kafka, by_uuid: bool
) -> None:
    api = await _lifecycle_api(db)
    reference = str(api.id) if by_uuid else api.api_id
    pending = _subscription(SubscriptionStatus.PENDING, api_id=reference)
    db.add(pending)
    await db.commit()
    async with AsyncSession(db.bind, expire_on_commit=False) as other:
        stale = await other.get(Subscription, pending.id)
        assert stale.status == SubscriptionStatus.PENDING
        assert (await _delete(db)).status_code == 200
        repo = SubscriptionRepository(other)
        with pytest.raises(ValueError, match="API has been deleted"):
            await repo.update_status(stale, SubscriptionStatus.ACTIVE)
        with pytest.raises(ValueError, match="API has been deleted"):
            await repo.create(_subscription(api_id=reference))
        await other.commit()
    await db.refresh(pending)
    assert pending.status == SubscriptionStatus.REVOKED


@pytest.mark.parametrize("db", [pytest.param("postgresql", marks=pytest.mark.integration)], indirect=True)
async def test_regression_delete_waits_for_subscription_writer(db: AsyncSession, kafka: Kafka) -> None:
    api = await _lifecycle_api(db)
    async with AsyncSession(db.bind, expire_on_commit=False) as writer:
        sub = await SubscriptionRepository(writer).create(_subscription(api_id=str(api.id)))
        deletion = asyncio.create_task(_delete(db))
        try:
            done, _ = await asyncio.wait([deletion], timeout=0.25)
            assert not done
        finally:
            await writer.commit()
            response = await asyncio.wait_for(deletion, timeout=5)
        assert response.status_code == 200
        await writer.refresh(sub)
        assert sub.status == SubscriptionStatus.REVOKED


async def test_regression_legacy_push_requires_a_running_removal_path(
    db: AsyncSession, kafka: Kafka, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _lifecycle_api(db)
    row, _ = await _deployments(db)
    gateway = await db.get(GatewayInstance, row.gateway_instance_id)
    gateway.gateway_type = GatewayType.WEBMETHODS
    gateway.source = "manual"
    row.gateway_resource_id = "published"
    await db.commit()
    monkeypatch.setattr(settings, "SYNC_ENGINE_ENABLED", False)
    assert (await _delete(db)).status_code == 409
    assert await _served(db) == ["/apis/orders", "/apis/orders"]


async def test_regression_legacy_deploy_cannot_republish_deleted_catalog(db: AsyncSession, kafka: Kafka) -> None:
    api = await _lifecycle_api(db)
    api.api_metadata = {}
    api_id = api.id
    row, _ = await _deployments(db)
    gateway_id = row.gateway_instance_id
    await db.commit()
    assert (await _delete(db)).status_code == 200
    with pytest.raises(ValueError, match="catalog entry not found"):
        await gateway_deployment_service.GatewayDeploymentService(db).deploy_api(api_id, [gateway_id])
    assert await _served(db) == []
