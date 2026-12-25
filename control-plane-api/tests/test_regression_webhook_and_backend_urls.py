# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The routes of webhooks, proxy backends and backend APIs refuse a URL that is not http(s)."""

from collections.abc import AsyncIterator
from typing import Any, NamedTuple

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.database import get_db
from src.models.backend_api import BackendApi
from src.models.proxy_backend import ProxyBackend
from src.models.webhook import TenantWebhook

URL = "https://example.com/v1"
Sessions = async_sessionmaker[AsyncSession]


class Resource(NamedTuple):
    model: Any
    route: str
    update: str
    url_field: str
    values: dict[str, Any]
    other_change: dict[str, Any]


TENANT = "/v1/tenants/acme"
RESOURCES = {
    "webhook": Resource(TenantWebhook, f"{TENANT}/webhooks", "PATCH", "url", {"events": ["*"]}, {"enabled": False}),
    "proxy-backend": Resource(ProxyBackend, "/v1/proxy-backends", "PUT", "base_url", {}, {"is_active": False}),
    "backend-api": Resource(BackendApi, f"{TENANT}/backend-apis", "PATCH", "backend_url", {}, {"status": "disabled"}),
    "backend-api-spec": Resource(
        BackendApi, f"{TENANT}/backend-apis", "PATCH", "openapi_spec_url", {"backend_url": URL}, {"status": "disabled"}
    ),
}
every_resource = pytest.mark.parametrize("resource", RESOURCES.values(), ids=RESOURCES)


@pytest.fixture
async def sessions(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Sessions]:
    spec = BackendApi.__table__.c.openapi_spec
    monkeypatch.setattr(spec, "type", JSONB().with_variant(JSON(), "sqlite"))
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (TenantWebhook, ProxyBackend, BackendApi):
            await connection.run_sync(model.__table__.create)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def client(app_with_cpi_admin: FastAPI, sessions: Sessions) -> AsyncIterator[AsyncClient]:
    async def database() -> AsyncIterator[AsyncSession]:
        async with sessions.begin() as db:
            yield db

    app_with_cpi_admin.dependency_overrides[get_db] = database
    async with AsyncClient(transport=ASGITransport(app=app_with_cpi_admin), base_url="http://test") as http:
        yield http


@every_resource
@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://example.com/v1", "example.com:8080/v1"])
async def test_regression_url_with_another_scheme_is_refused(client: AsyncClient, resource: Resource, url: str) -> None:
    field = resource.url_field
    message = "Value error, must be an http or https URL"
    refused = [{"loc": ["body", field], "msg": message, "type": "value_error"}]
    body = {"name": "orders", field: URL, **resource.values}

    created = await client.post(resource.route, json={**body, field: url})
    assert (created.status_code, created.json().get("detail")) == (422, refused)
    assert (await client.get(resource.route)).json()["items"] == []

    stored = await client.post(resource.route, json=body)
    assert (stored.status_code, stored.json()[field]) == (201, URL)
    updated = await client.request(resource.update, f"{resource.route}/{stored.json()['id']}", json={field: url})
    assert (updated.status_code, updated.json().get("detail")) == (422, refused)
    assert (await client.get(resource.route)).json()["items"] == [stored.json()]


@every_resource
async def test_regression_older_url_can_still_be_read_and_the_rest_updated(
    client: AsyncClient, sessions: Sessions, resource: Resource
) -> None:
    tenant = {"tenant_id": "acme"} if hasattr(resource.model, "tenant_id") else {}
    older = resource.model(name="orders", **{resource.url_field: "ftp://example.com/v1"}, **resource.values, **tenant)
    async with sessions.begin() as db:
        db.add(older)

    read = (await client.get(resource.route)).json()["items"]
    assert [item[resource.url_field] for item in read] == ["ftp://example.com/v1"]

    updated = await client.request(resource.update, f"{resource.route}/{older.id}", json=resource.other_change)
    assert updated.status_code == 200
    expected = {resource.url_field: "ftp://example.com/v1", **resource.other_change}
    assert {field: updated.json()[field] for field in expected} == expected
