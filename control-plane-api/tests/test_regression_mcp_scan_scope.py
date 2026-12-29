# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""MCP servers of a tenant are reached at public addresses; scans are completed within their tenant."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services import outbound_url
from src.services.mcp_client import get_mcp_client_service
from src.services.outbound_url import UnsafeOutboundURLError
from src.services.security_scanner_service import SecurityScannerService

ID = "00000000-0000-4000-8000-000000000001"
PUBLIC_IP = "93.184.215.14"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Keep the real client and its hooks; replace only the network. The answer is a redirect."""
    requests: list[httpx.Request] = []

    async def send(_self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(307, headers={"location": "https://other.example.com/"}, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(return_value=[PUBLIC_IP]))
    return requests


@pytest.mark.parametrize("transport", ["http", "sse"])
async def test_regression_tenant_server_needs_a_public_address(sent: list[httpx.Request], transport: str) -> None:
    client = get_mcp_client_service(public_only=True)
    assert not (await client.test_connection("http://10.0.0.5/mcp", transport, "none")).success
    with pytest.raises(UnsafeOutboundURLError):
        await client.list_tools("http://10.0.0.5/mcp", transport, "none")
    assert sent == []


@pytest.mark.parametrize(
    ("public_only", "url", "host"),
    [(True, "https://mcp.example.com/mcp", PUBLIC_IP), (False, "http://10.0.0.5/mcp", "10.0.0.5")],
)
async def test_regression_connection_test_stops_at_a_redirect(sent, public_only: bool, url: str, host: str) -> None:
    client = get_mcp_client_service(public_only=public_only)
    result = await client.test_connection(url, "http", "none")
    assert (result.success, result.error) == (False, "HTTP 307")
    assert [request.url.host for request in sent] == [host]


@pytest.mark.parametrize("action", ["test-connection", "sync-tools"])
@pytest.mark.parametrize(
    ("prefix", "tenant_id", "public_only"),
    [
        ("/v1/tenants/acme/mcp-servers", "acme", True),
        ("/v1/admin/external-mcp-servers", "acme", True),
        ("/v1/admin/external-mcp-servers", None, False),
    ],
)
def test_regression_routes_choose_the_client(
    app_with_cpi_admin: FastAPI, action: str, prefix: str, tenant_id: str | None, public_only: bool
) -> None:
    module = "src.routers." + ("tenant_mcp_servers" if "tenants" in prefix else "external_mcp_servers")
    server = MagicMock(tenant_id=tenant_id, credential_vault_path=None)
    with (
        patch(f"{module}.ExternalMCPServerRepository") as repo,
        patch(f"{module}.get_mcp_client_service", side_effect=RuntimeError) as get_client,
    ):
        repo.return_value.get_by_id = AsyncMock(return_value=server)
        TestClient(app_with_cpi_admin, raise_server_exceptions=False).post(f"{prefix}/{ID}/{action}")
    get_client.assert_called_once_with(public_only=public_only)


async def test_regression_scan_is_completed_within_its_tenant() -> None:
    db = AsyncMock()
    await SecurityScannerService().complete_scan("acme", ID, 85.0, db)
    assert db.execute.call_args.args[0].whereclause.compile().params["tenant_id_1"] == "acme"
