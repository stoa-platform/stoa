# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import logging
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.auth.dependencies import User, get_current_user
from src.database import get_db
from src.models.subscription import Subscription, SubscriptionStatus
from src.routers import subscriptions
from tests.o1_support import local_session


@pytest.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    async for session in local_session("sqlite+aiosqlite:///:memory:"):
        async with session.begin():
            connection = await session.connection()
            await connection.run_sync(Subscription.__table__.create)
        yield async_sessionmaker(session.bind, expire_on_commit=False)


@pytest.mark.parametrize(
    "action,initial,expected,event,actor_field",
    [
        ("revoke", SubscriptionStatus.ACTIVE, SubscriptionStatus.REVOKED, "revoked", "revoked_by"),
        ("reject", SubscriptionStatus.PENDING, SubscriptionStatus.REJECTED, "rejected", "rejected_by"),
        ("cancel", SubscriptionStatus.ACTIVE, SubscriptionStatus.REVOKED, "cancelled", "revoked_by"),
        ("suspend", SubscriptionStatus.ACTIVE, SubscriptionStatus.SUSPENDED, "suspended", None),
        ("reactivate", SubscriptionStatus.SUSPENDED, SubscriptionStatus.ACTIVE, "reactivated", "approved_by"),
    ],
)
async def test_regression_subscription_logging(
    action: str,
    initial: SubscriptionStatus,
    expected: SubscriptionStatus,
    event: str,
    actor_field: str | None,
    sessions: async_sessionmaker[AsyncSession],
    sample_subscription_data: dict[str, object],
    sample_subscription_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    actor = User(
        id="reviewer", email="reviewer@example.invalid", username="reviewer", tenant_id="acme", roles=["tenant-admin"]
    )
    if action == "cancel":
        sample_subscription_data.update(subscriber_id=actor.id, subscriber_email=actor.email)
    async with sessions.begin() as session:
        session.add(Subscription(**(sample_subscription_data | {"status": initial})))

    async def database() -> AsyncIterator[AsyncSession]:
        async with sessions.begin() as session:
            yield session

    app = FastAPI()
    app.include_router(subscriptions.router)
    app.dependency_overrides[get_current_user] = lambda: actor
    app.dependency_overrides[get_db] = database
    if action != "cancel":
        monkeypatch.setattr(subscriptions, f"emit_subscription_{event}", AsyncMock())
    monkeypatch.setattr(subscriptions, "deprovision_on_revocation", AsyncMock())

    path = f"/v1/subscriptions/{sample_subscription_id}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test.invalid") as client:
        if action == "cancel":
            reason = "Cancelled by subscriber"
            response = await client.delete(path)
            assert response.status_code == 204
        else:
            reason = "Synthetic review note for application 742"
            reason_field = "status_reason" if action in {"suspend", "reactivate"} else "reason"
            response = await client.post(f"{path}/{action}", json={reason_field: reason})
            assert response.status_code == 200

    async with sessions() as session:
        stored = await session.get(Subscription, sample_subscription_id)
        assert stored is not None
        assert stored.status == expected
        if actor_field:
            assert getattr(stored, actor_field) == actor.id
        assert stored.status_reason == reason

    assert actor.email not in caplog.text
    assert reason not in caplog.text
    message = f"Subscription {sample_subscription_id} {event}"
    assert (subscriptions.logger.name, logging.INFO, message) in caplog.record_tuples
