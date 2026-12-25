# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A URL that a client sends and the API stores is http(s): the UIs show some of them as links."""

from collections.abc import AsyncIterator, Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.auth import User, get_current_user
from src.database import get_db
from src.models.external_mcp_server import ExternalMCPServer, ExternalMCPServerTool
from src.routers import external_mcp_servers, tenant_mcp_servers
from src.schemas.contract import ContractCreate, ContractUpdate
from src.schemas.external_mcp_server import (
    ExternalMCPServerCreate,
    ExternalMCPServerUpdate,
    OAuth2Credentials,
    TenantMCPServerCreate,
    TenantMCPServerUpdate,
)
from src.schemas.mcp_subscription import MCPServerCreate

MESSAGE = "must be an http or https URL"
SERVER = {"name": "linear", "display_name": "Linear", "base_url": "https://mcp.example.com/sse"}
CREDENTIALS = {"client_id": "id", "client_secret": "CHANGE_ME"}
HTTP = ["https://example.com/openapi.json?v=1#top", "http://localhost:8080", "HTTPS://user@[::1]:8443/"]
NOT_HTTP = [
    "javascript:alert(1)",
    " JavaScript:alert(1)",
    "java\nscript:alert(1)",
    "data:text/html,hello",
    "ftp://files.example.com/openapi.json",
    "//files.example.com/openapi.json",
    "files.example.com/openapi.json",
    "https:files.example.com",
    "https://",
]

# Each entry sends one optional URL, and returns the value that would be stored.
OPTIONAL_URLS: dict[str, Callable[[str | None], str | None]] = {
    "contract-create": lambda url: ContractCreate(name="orders", openapi_spec_url=url).openapi_spec_url,
    "contract-update": lambda url: ContractUpdate(openapi_spec_url=url).openapi_spec_url,
    "mcp-server-create": lambda url: MCPServerCreate(
        name="weather", display_name="Weather", description="Weather", documentation_url=url
    ).documentation_url,
    "external-server-create": lambda url: ExternalMCPServerCreate(**SERVER, icon=url).icon,
    "external-server-update": lambda url: ExternalMCPServerUpdate(icon=url).icon,
    "tenant-server-create": lambda url: TenantMCPServerCreate(**SERVER, icon=url).icon,
    "tenant-server-update": lambda url: TenantMCPServerUpdate(icon=url).icon,
}


@pytest.mark.parametrize("url", NOT_HTTP)
@pytest.mark.parametrize("field", OPTIONAL_URLS)
def test_regression_optional_url_with_another_scheme_is_refused(field: str, url: str) -> None:
    with pytest.raises(ValidationError, match=MESSAGE):
        OPTIONAL_URLS[field](url)


# The Console sends "" for an optional URL left blank.
@pytest.mark.parametrize("url", [*HTTP, "", None])
@pytest.mark.parametrize("field", OPTIONAL_URLS)
def test_regression_optional_http_url_is_kept_as_sent(field: str, url: str | None) -> None:
    assert OPTIONAL_URLS[field](url) == url


def test_regression_token_url_with_another_scheme_is_refused_and_not_repeated() -> None:
    with pytest.raises(ValidationError, match=MESSAGE) as error:
        OAuth2Credentials.model_validate({**CREDENTIALS, "token_url": "ftp://private.example.com"})
    assert "private" not in str(error.value)


@pytest.mark.parametrize("url", [HTTP[0], ""])
def test_regression_http_token_url_is_kept_as_sent(url: str) -> None:
    credentials = OAuth2Credentials.model_validate({**CREDENTIALS, "token_url": url})
    assert credentials.token_url.get_secret_value() == url


Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def sessions() -> AsyncIterator[Sessions]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (ExternalMCPServer, ExternalMCPServerTool):
            await connection.run_sync(model.__table__.create)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def client(sessions: Sessions) -> AsyncIterator[AsyncClient]:
    async def database() -> AsyncIterator[AsyncSession]:
        async with sessions() as db:
            yield db

    app = FastAPI()
    app.include_router(external_mcp_servers.admin_router)
    app.include_router(tenant_mcp_servers.router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: User(
        id="admin", email="admin@example.test", username="admin", roles=["cpi-admin"]
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def _stored_urls(sessions: Sessions) -> list[str]:
    async with sessions() as db:
        return list(await db.scalars(select(ExternalMCPServer.base_url)))


both_routes = pytest.mark.parametrize(
    "route", ["/v1/admin/external-mcp-servers", "/v1/tenants/acme/mcp-servers"], ids=["admin", "tenant"]
)


@both_routes
@pytest.mark.parametrize("url", [*NOT_HTTP, "", "wss://mcp.example.com/mcp"])
async def test_regression_mcp_server_with_another_url_scheme_is_refused(
    client: AsyncClient, sessions: Sessions, route: str, url: str
) -> None:
    created = await client.post(route, json={**SERVER, "base_url": url})
    assert (created.status_code, created.json().get("detail")) == (422, f"base_url {MESSAGE}")
    assert await _stored_urls(sessions) == []

    server = await client.post(route, json=SERVER)
    updated = await client.put(f"{route}/{server.json()['id']}", json={"base_url": url})
    assert (updated.status_code, updated.json().get("detail")) == (422, f"base_url {MESSAGE}")
    assert await _stored_urls(sessions) == [SERVER["base_url"]]


@both_routes
@pytest.mark.parametrize("stored", ["wss://mcp.example.com/mcp", "mcp.example.com"])
async def test_regression_mcp_server_with_an_older_url_can_still_be_renamed(
    client: AsyncClient, sessions: Sessions, route: str, stored: str
) -> None:
    """A client may send back the URL it read. It is not a new URL, so it is not checked."""
    server = ExternalMCPServer(name="linear", display_name="Linear", base_url=stored, tenant_id="acme")
    async with sessions() as db:
        db.add(server)
        await db.commit()
    read = (await client.get(f"{route}/{server.id}")).json()

    updated = await client.put(f"{route}/{server.id}", json={"base_url": read["base_url"], "display_name": "Renamed"})

    assert (updated.status_code, updated.json().get("display_name")) == (200, "Renamed")
    assert await _stored_urls(sessions) == [stored]
