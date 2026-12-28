# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Produce subscription snapshots from a real PostgreSQL database (CAB-3221)."""

import asyncio
import os
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.models.catalog import APICatalog
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance, GatewayType
from src.models.plan import Plan
from src.models.portal_application import PortalApplication, SecurityProfile
from src.models.subscription import Subscription, SubscriptionStatus
from src.services.subscription_snapshot import SnapshotUnavailable, SubscriptionSnapshotService

pytestmark = pytest.mark.integration
PAST = datetime.fromisoformat("2026-01-01")


def _subscription(s: SimpleNamespace, **fields) -> Subscription:
    values = {
        "application_id": str(s.app.id), "application_name": "app", "subscriber_id": "user",
        "subscriber_email": "user@example.com", "api_id": s.api.api_id, "api_name": "Payments", "api_version": "1",
        "tenant_id": "acme", "plan_id": str(s.plan.id), "oauth_client_id": "client-é", "status": SubscriptionStatus.ACTIVE,
    }  # fmt: skip
    return Subscription(**values | fields)


async def _seed(db) -> SimpleNamespace:
    """One gateway, one deployed API and one active subscription."""
    s = SimpleNamespace()
    tag = uuid.uuid4().hex[:8]
    s.gateway = GatewayInstance(
        id=uuid.uuid4(), name=f"gw-{tag}", display_name="gw", gateway_type=GatewayType.STOA, environment="test",
        base_url="http://gateway.test",
    )  # fmt: skip
    s.api = APICatalog(
        id=uuid.uuid4(), tenant_id="acme", api_id=f"payments-{tag}", api_name=f"Payments {tag}", api_metadata={}
    )
    s.app = PortalApplication(
        id=uuid.uuid4(), name=f"app-{tag}", display_name="app", owner_id="user", tenant_id="acme",
        keycloak_client_id="client-é", security_profile=SecurityProfile.FAPI_BASELINE,
    )  # fmt: skip
    s.plan = Plan(id=uuid.uuid4(), slug=f"plan-{tag}", name="plan", tenant_id="acme", rate_limit_per_second=5)
    db.add_all([s.gateway, s.api, s.app, s.plan])
    await db.flush()
    s.deployment = GatewayDeployment(
        api_catalog_id=s.api.id, gateway_instance_id=s.gateway.id, desired_state={"tenant_id": "acme"},
        desired_at=datetime.now(UTC), sync_status=DeploymentSyncStatus.SYNCED,
    )  # fmt: skip
    s.sub = _subscription(s)
    db.add_all([s.deployment, s.sub])
    await db.flush()
    return s


async def test_regression_cab3221_export_describes_each_active_subscription(integration_db) -> None:
    s = await _seed(integration_db)
    service = SubscriptionSnapshotService(integration_db)
    snapshot = await service.export(s.gateway.id)
    assert [entry.model_dump(mode="json") for entry in snapshot.subscriptions] == [{
        "tenant_id": "acme", "api_id": str(s.api.id), "oauth_client_id": "client-é",
        "subscription_id": str(s.sub.id), "security_profile": "fapi_baseline", "rate_limit": 5,
        "expires_at": None, "key_expires_at": None, "using_previous_key": False,
    }]  # fmt: skip
    # A subscription may also hold the catalog UUID, and its application may predate the portal.
    s.sub.api_id, s.sub.application_id, s.sub.plan_id = str(s.api.id), "legacy-app", None
    s.sub.expires_at = datetime.fromisoformat("2030-01-02T03:04:05")
    await integration_db.flush()
    entry = (await service.export(s.gateway.id)).subscriptions[0].model_dump(mode="json")
    assert (entry["security_profile"], entry["rate_limit"]) == ("oauth2_public", None)
    assert entry["expires_at"] == "2030-01-02T03:04:05.000000Z"


@pytest.mark.parametrize(
    ("target", "field", "value"),
    [
        ("sub", "status", SubscriptionStatus.SUSPENDED),
        ("sub", "status", SubscriptionStatus.REVOKED),
        ("sub", "expires_at", PAST),
        ("sub", "oauth_client_id", None),
        ("sub", "tenant_id", "other"),
        ("sub", "application_id", str(uuid.UUID(int=1))),
        ("app", "security_profile", SecurityProfile.API_KEY),
        ("app", "keycloak_client_id", "another-client"),
        ("api", "deleted_at", PAST.replace(tzinfo=UTC)),
        ("deployment", "sync_status", DeploymentSyncStatus.ERROR),
        ("gateway", "tenant_id", "other"),
        ("gateway", "visibility", {"tenant_ids": ["other"]}),
    ],
)
async def test_regression_cab3221_ineligible_subscription_is_left_out(integration_db, target, field, value) -> None:
    s = await _seed(integration_db)
    service = SubscriptionSnapshotService(integration_db)
    before = await service.export(s.gateway.id)
    setattr(getattr(s, target), field, value)
    await integration_db.flush()
    after = await service.export(s.gateway.id)
    assert (len(before.subscriptions), after.subscriptions) == (1, [])
    assert after.generation > before.generation


@pytest.mark.parametrize(
    ("target", "field", "value"),
    [("app", "tenant_id", "other"), ("deployment", "desired_state", {"tenant_id": "other"})],
)
async def test_regression_cab3221_mixed_tenants_produce_no_snapshot(integration_db, target, field, value) -> None:
    s = await _seed(integration_db)
    setattr(getattr(s, target), field, value)
    await integration_db.flush()
    with pytest.raises(SnapshotUnavailable, match="mixes tenants"):
        await SubscriptionSnapshotService(integration_db).export(s.gateway.id)


async def test_regression_cab3221_duplicate_client_produces_no_snapshot(integration_db) -> None:
    s = await _seed(integration_db)
    # The database refuses the same reference twice, but not the slug and the UUID of one API.
    integration_db.add(_subscription(s, api_id=str(s.api.id)))
    await integration_db.flush()
    with pytest.raises(SnapshotUnavailable, match="share a tenant"):
        await SubscriptionSnapshotService(integration_db).export(s.gateway.id)


async def test_regression_cab3221_export_covers_one_live_gateway(integration_db) -> None:
    first, second = await _seed(integration_db), await _seed(integration_db)
    service = SubscriptionSnapshotService(integration_db)
    for s in (first, second):
        assert [e.subscription_id for e in (await service.export(s.gateway.id)).subscriptions] == [s.sub.id]
    first.gateway.deleted_at = datetime.now(UTC)
    await integration_db.flush()
    assert await service.export(first.gateway.id) is None
    assert await service.export(uuid.uuid4()) is None


async def test_regression_cab3221_waiting_export_sees_the_latest_revocation(integration_db) -> None:
    """An export that waited for another one must not number an older view higher."""
    engine = create_async_engine(os.environ["DATABASE_URL"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as db:
        s = await _seed(db)
    try:
        async with sessions() as one, sessions() as two:
            first = await SubscriptionSnapshotService(one).export(s.gateway.id)
            waiting = asyncio.create_task(SubscriptionSnapshotService(two).export(s.gateway.id))
            assert not (await asyncio.wait([waiting], timeout=0.3))[0], "the second export must wait"
            async with sessions.begin() as db:
                (await db.get(Subscription, s.sub.id)).status = SubscriptionStatus.REVOKED
            await one.commit()
            second = await asyncio.wait_for(waiting, timeout=5)
        assert (len(first.subscriptions), second.subscriptions) == (1, [])
        assert second.generation > first.generation
    finally:
        async with sessions.begin() as db:
            for record in (s.sub, s.deployment, s.plan, s.app, s.api, s.gateway):
                await db.execute(delete(type(record)).where(type(record).id == record.id))
        await engine.dispose()
