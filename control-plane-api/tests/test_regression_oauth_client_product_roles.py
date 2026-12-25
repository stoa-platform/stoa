# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""An OAuth client is registered with known product roles only."""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import tests.o1_support  # noqa: F401 - lets SQLite store the JSONB columns
from src.auth import User, get_current_user
from src.database import get_db
from src.models.oauth_client import OAuthClient
from src.routers import oauth_clients
from src.services.audit_service import AuditService

ALL_ROLES = ["api:read", "api:write", "api:admin", "billing:read", "billing:write", "billing:admin"]
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def sessions() -> AsyncIterator[Sessions]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(OAuthClient.__table__.create)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def client(sessions: Sessions, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    # The audit trail needs PostgreSQL.
    monkeypatch.setattr(AuditService, "record_event", AsyncMock())

    async def database() -> AsyncIterator[AsyncSession]:
        async with sessions() as db:
            yield db

    app = FastAPI()
    app.include_router(oauth_clients.router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: User(
        id="admin", email="admin@example.test", username="admin", roles=["tenant-admin"], tenant_id="acme"
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def _stored_roles(sessions: Sessions) -> list[list[str]]:
    async with sessions() as db:
        return list(await db.scalars(select(OAuthClient.product_roles)))


@pytest.mark.parametrize(
    ("roles", "unknown"),
    [
        (["cpi-admin"], "cpi-admin"),
        (["api:read", "tenant-admin", "devops"], "devops, tenant-admin"),
        (["api:read,cpi-admin"], "api:read,cpi-admin"),
        (["API:READ"], "API:READ"),
    ],
    ids=["platform-role", "one-valid-role", "comma", "case"],
)
async def test_regression_oauth_client_with_an_unknown_product_role_is_refused(
    client: AsyncClient, sessions: Sessions, roles: list[str], unknown: str
) -> None:
    response = await client.post("/v1/oauth-clients/", json={"client_name": "billing", "product_roles": roles})

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == f"Invalid product_roles: {unknown}"
    assert await _stored_roles(sessions) == []


@pytest.mark.parametrize("roles", [[], ["api:read"], ALL_ROLES], ids=["none", "one", "all"])
async def test_regression_oauth_client_with_known_product_roles_is_registered(
    client: AsyncClient, sessions: Sessions, roles: list[str]
) -> None:
    response = await client.post("/v1/oauth-clients/", json={"client_name": "billing", "product_roles": roles})

    assert response.status_code == 201, response.text
    assert response.json()["product_roles"] == roles
    assert await _stored_roles(sessions) == [roles]
