# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A tenant update writes the changed settings to the database."""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.auth import User, get_current_user
from src.database import get_db
from src.models.tenant import Tenant
from src.routers import tenants

SETTINGS = {"owner_email": "old@example.test", "max_apis": 5, "max_applications": 8, "plan": "trial"}
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def sessions() -> AsyncIterator[Sessions]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Tenant.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as db:
        db.add(Tenant(id="acme", name="Acme", settings=SETTINGS))
    yield factory
    await engine.dispose()


@pytest.fixture
async def client(sessions: Sessions, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(tenants.kafka_service, "emit_audit_event", AsyncMock())

    async def database() -> AsyncIterator[AsyncSession]:
        async with sessions.begin() as db:  # Commits after the request, like get_db.
            yield db

    app = FastAPI()
    app.include_router(tenants.router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: User(
        id="admin", email="admin@example.test", username="admin", roles=["cpi-admin"]
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.mark.parametrize(
    "change",
    [{"owner_email": "new@example.test"}, {"max_apis": 50}, {"max_applications": 60}],
    ids=lambda c: next(iter(c)),
)
async def test_regression_tenant_settings_update_is_saved(
    client: AsyncClient, sessions: Sessions, change: dict[str, str | int]
) -> None:
    response = await client.put("/v1/tenants/acme", json=change)
    assert response.status_code == 200, response.text

    async with sessions() as db:  # A new session, so the row is read from the database.
        tenant = await db.get(Tenant, "acme")
    assert tenant.settings == {**SETTINGS, **change}


async def test_regression_tenant_settings_update_is_returned(client: AsyncClient) -> None:
    response = await client.put("/v1/tenants/acme", json={"owner_email": "new@example.test"})
    assert response.json()["owner_email"] == "new@example.test"
