# SPDX-License-Identifier: Apache-2.0
"""Contract outbound requests and write permissions, without network I/O."""

from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from src.auth.dependencies import User, get_current_user
from src.database import get_db
from src.models.contract import Contract
from src.routers.contracts import _get_or_create_default_bindings, router
from src.services import outbound_url, uac_transformer
from tests.test_regression_discovery_ssrf import DNS, PUBLIC_IP


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    requests: list[httpx.Request] = []

    async def send(_self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "/spec"})
        return httpx.Response(200, json={"info": {"title": "Sample"}})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    return requests


async def test_regression_cab_2777_pin(transport: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    host = uuid4().hex
    resolve = AsyncMock(side_effect=[[PUBLIC_IP]])
    monkeypatch.setattr(outbound_url, "_resolve", resolve)
    await uac_transformer.fetch_openapi_spec(f"https://{host}:8443/spec")
    resolve.assert_awaited_once_with(host, 8443)
    (request,) = transport
    assert request.url.host == PUBLIC_IP
    assert request.headers["host"] == f"{host}:8443"
    assert request.extensions["sni_hostname"] == host


async def test_regression_cab_2777_redirect(transport: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(return_value=[PUBLIC_IP]))
    with pytest.raises(httpx.HTTPStatusError):
        await uac_transformer.fetch_openapi_spec(f"https://{uuid4().hex}/redirect")
    assert len(transport) == 1


def test_regression_cab_2777_override() -> None:
    with pytest.raises(outbound_url.UnsafeOutboundURLError):
        uac_transformer.transform_openapi_to_uac(
            {"info": {"title": "Sample"}}, "tenant", backend_base_url="file:///blocked"
        )


async def test_regression_cab_2777_mixed_dns(transport: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    mixed = next(addresses for addresses in DNS.values() if len(addresses) > 1)
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(return_value=mixed))
    with pytest.raises(outbound_url.UnsafeOutboundURLError):
        await uac_transformer.fetch_openapi_spec(f"https://{uuid4().hex}/spec")
    assert not transport


async def test_regression_cab_2777_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = {"info": {"title": "Sample"}, "servers": [{"url": f"https://{uuid4().hex}"}], "paths": {"/a": {"get": {}}}}
    monkeypatch.setattr(uac_transformer, "fetch_openapi_spec", AsyncMock(return_value=spec))
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(side_effect=OSError))
    with pytest.raises(outbound_url.UnsafeOutboundURLError):
        await uac_transformer.fetch_contract_spec(f"https://{uuid4().hex}/spec", "tenant")


@pytest.mark.parametrize("role", ["viewer", "devops", "tenant-admin", "cpi-admin"])
async def test_regression_cab_2777_contract_roles(role: str) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: User(
        id="u", email="", username="u", roles=[role], tenant_id="t"
    )
    app.dependency_overrides[get_db] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"https://{uuid4().hex}") as client:
        for route in router.routes:
            for method in route.methods:
                path = route.path.format(tenant_id="t", contract_id="invalid", contract_name="sample", protocol="mcp")
                if method == "GET" and "invalid" not in path:
                    continue
                response = await client.request(method, path)
                denied = method != "GET" and role in {"viewer", "devops"}
                assert response.status_code == (403 if denied else 422), (method, path)


async def test_regression_cab_2777_read_only_bindings(mock_db_session: AsyncMock) -> None:
    assert await _get_or_create_default_bindings(mock_db_session, Contract(id=uuid4()), persist=False)
    mock_db_session.add.assert_not_called()
    mock_db_session.flush.assert_not_awaited()
