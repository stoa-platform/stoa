# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A revocation is saved first, then announced, and Kafka can neither delay nor undo it."""

import asyncio
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.requests import Request

from src.auth import User
from src.models.subscription import Subscription, SubscriptionStatus
from src.routers import subscriptions
from src.schemas.subscription import SubscriptionRevoke
from src.services import webhook_service
from src.services.kafka_service import Topics

ADMIN = User(id="owner", email="owner@acme.test", username="owner", roles=["tenant-admin"], tenant_id="acme")


@pytest.fixture
async def sessions(tmp_path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # A file: a second session sees only what the first one committed.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'revoke.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Subscription.__table__.create)
    monkeypatch.setattr(subscriptions, "emit_subscription_revoked", AsyncMock())
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _active_subscription(sessions: async_sessionmaker[AsyncSession]) -> UUID:
    subscription = Subscription(
        id=uuid4(),
        application_id=str(uuid4()),
        application_name="Orders app",
        subscriber_id=ADMIN.id,
        subscriber_email=ADMIN.email,
        api_id="orders",
        api_name="Orders",
        api_version="1",
        tenant_id="acme",
        oauth_client_id="client-orders",
        status=SubscriptionStatus.ACTIVE,
    )
    async with sessions() as db:
        db.add(subscription)
        await db.commit()
    return subscription.id


async def _end(action: str, subscription_id: UUID, db: AsyncSession) -> None:
    if action == "cancel":
        await subscriptions.cancel_subscription(subscription_id, user=ADMIN, db=db)
        return
    request = Request({"type": "http", "headers": []})
    await subscriptions.revoke_subscription(
        subscription_id, SubscriptionRevoke(reason="Policy violation"), request, user=ADMIN, db=db
    )


async def _announced() -> None:
    await asyncio.wait_for(asyncio.gather(*webhook_service._background_deliveries), timeout=5)


@pytest.mark.parametrize("action", ["revoke", "cancel"])
async def test_regression_revocation_is_saved_before_it_is_announced(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    subscription_id = await _active_subscription(sessions)
    seen: list[tuple[SubscriptionStatus, dict]] = []

    async def publish(**message: object) -> str:
        async with sessions() as reader:
            row = await reader.get(Subscription, subscription_id)
            seen.append((row.status, message))
        return "event"

    monkeypatch.setattr(webhook_service.kafka_service, "publish", publish)
    async with sessions() as db:
        await _end(action, subscription_id, db)
        await _announced()

    ((status, message),) = seen
    assert status == SubscriptionStatus.REVOKED
    assert (message["topic"], message["event_type"]) == (Topics.RESOURCE_LIFECYCLE, "resource-revoked")
    assert message["tenant_id"] == "acme"
    expected = {"subscription_id": str(subscription_id), "api_id": "orders", "oauth_client_id": "client-orders"}
    assert expected.items() <= message["payload"].items()


async def test_regression_revocation_does_not_wait_for_kafka(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    subscription_id = await _active_subscription(sessions)
    release = asyncio.Event()

    async def publish(**_message: object) -> str:
        await release.wait()
        raise ConnectionError("broker.internal.test refused")

    monkeypatch.setattr(webhook_service.kafka_service, "publish", publish)
    async with sessions() as db:
        await asyncio.wait_for(_end("revoke", subscription_id, db), timeout=5)
    release.set()
    await _announced()

    async with sessions() as reader:
        assert (await reader.get(Subscription, subscription_id)).status == SubscriptionStatus.REVOKED
    assert "ConnectionError" in caplog.text
    assert "broker.internal.test" not in caplog.text


async def test_regression_webhook_failure_does_not_undo_a_revocation(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    subscription_id = await _active_subscription(sessions)
    monkeypatch.setattr(webhook_service.kafka_service, "publish", AsyncMock())

    async def broken_webhook(db: AsyncSession, _subscription: Subscription) -> None:
        await db.rollback()
        raise RuntimeError("webhook table is missing")

    monkeypatch.setattr(subscriptions, "emit_subscription_revoked", broken_webhook)
    async with sessions() as db:
        await _end("revoke", subscription_id, db)
        await _announced()

    async with sessions() as reader:
        assert (await reader.get(Subscription, subscription_id)).status == SubscriptionStatus.REVOKED
