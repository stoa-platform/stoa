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
from src.schemas.backend_api import BackendApiCreate, BackendApiUpdate
from src.schemas.contract import ContractCreate, ContractUpdate
from src.schemas.external_mcp_server import (
    ExternalMCPServerCreate,
    ExternalMCPServerUpdate,
    OAuth2Credentials,
    TenantMCPServerCreate,
    TenantMCPServerUpdate,
)
from src.schemas.gateway import GatewayInstanceCreate, GatewayInstanceUpdate
from src.schemas.mcp_subscription import MCPServerCreate
from src.schemas.proxy_backend import ProxyBackendCreate, ProxyBackendUpdate
from src.schemas.uac import UacContractSpec, UacEndpointSpec
from src.schemas.webhook import WebhookCreate, WebhookUpdate

MESSAGE = "must be an http or https URL"
SERVER = {"name": "linear", "display_name": "Linear", "base_url": "https://mcp.example.com/sse"}
CREDENTIALS = {"client_id": "id", "client_secret": "CHANGE_ME"}
GATEWAY = {
    "name": "kong",
    "display_name": "Kong",
    "gateway_type": "kong",
    "environment": "dev",
    "base_url": "https://kong.example.com",
}
ENDPOINT = {"path": "/orders", "methods": ["GET"]}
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
    "gateway-create-target": lambda url: GatewayInstanceCreate(**GATEWAY, target_gateway_url=url).target_gateway_url,
    "gateway-create-public": lambda url: GatewayInstanceCreate(**GATEWAY, public_url=url).public_url,
    "gateway-create-ui": lambda url: GatewayInstanceCreate(**GATEWAY, ui_url=url).ui_url,
    "gateway-create-map": lambda url: GatewayInstanceCreate(**GATEWAY, endpoints={"uiUrl": url}).endpoints["uiUrl"],
    "gateway-update-target": lambda url: GatewayInstanceUpdate(target_gateway_url=url).target_gateway_url,
    "gateway-update-public": lambda url: GatewayInstanceUpdate(public_url=url).public_url,
    "gateway-update-ui": lambda url: GatewayInstanceUpdate(ui_url=url).ui_url,
    "gateway-update-map": lambda url: (GatewayInstanceUpdate(endpoints={"uiUrl": url}).endpoints or {})["uiUrl"],
    "uac-source": lambda url: UacContractSpec(name="orders", tenant_id="acme", source_spec_url=url).source_spec_url,
    "backend-api-create-spec": lambda url: BackendApiCreate(
        name="orders", backend_url=HTTP[0], openapi_spec_url=url
    ).openapi_spec_url,
    "backend-api-update-spec": lambda url: BackendApiUpdate(openapi_spec_url=url).openapi_spec_url,
}

# The same for the URLs that cannot be left blank.
REQUIRED_URLS: dict[str, Callable[[str | None], str | None]] = {
    "gateway-create": lambda url: GatewayInstanceCreate(**{**GATEWAY, "base_url": url}).base_url,
    "gateway-update": lambda url: GatewayInstanceUpdate(base_url=url).base_url,
    "uac-endpoint": lambda url: UacEndpointSpec(**ENDPOINT, backend_url=url).backend_url,
    "webhook-create": lambda url: WebhookCreate(name="orders", url=url, events=["*"]).url,
    "webhook-update": lambda url: WebhookUpdate(url=url).url,
    "proxy-backend-create": lambda url: ProxyBackendCreate(name="orders", base_url=url).base_url,
    "proxy-backend-update": lambda url: ProxyBackendUpdate(base_url=url).base_url,
    "backend-api-create": lambda url: BackendApiCreate(name="orders", backend_url=url).backend_url,
    "backend-api-update": lambda url: BackendApiUpdate(backend_url=url).backend_url,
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


@pytest.mark.parametrize("url", NOT_HTTP)
@pytest.mark.parametrize("field", REQUIRED_URLS)
def test_regression_required_url_with_another_scheme_is_refused(field: str, url: str) -> None:
    with pytest.raises(ValidationError, match=MESSAGE):
        REQUIRED_URLS[field](url)


@pytest.mark.parametrize("url", HTTP)
@pytest.mark.parametrize("field", REQUIRED_URLS)
def test_regression_required_http_url_is_kept_as_sent(field: str, url: str) -> None:
    assert REQUIRED_URLS[field](url) == url


@pytest.mark.parametrize("field", REQUIRED_URLS)
def test_regression_required_url_cannot_be_blank(field: str) -> None:
    with pytest.raises(ValidationError):
        REQUIRED_URLS[field]("")


@pytest.mark.parametrize("field", ["gateway-update", "webhook-update", "proxy-backend-update", "backend-api-update"])
def test_regression_update_may_leave_out_a_required_url(field: str) -> None:
    assert REQUIRED_URLS[field](None) is None


def test_regression_uac_backend_url_may_only_repeat_the_endpoint_path() -> None:
    """The OpenAPI import gives the endpoint path when the document names no server."""
    assert UacEndpointSpec(**ENDPOINT, backend_url="/orders").backend_url == "/orders"
    with pytest.raises(ValidationError, match=MESSAGE):
        UacEndpointSpec(**ENDPOINT, backend_url="/admin")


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
