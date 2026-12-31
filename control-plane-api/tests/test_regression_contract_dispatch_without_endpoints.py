# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Enabling a binding never empties a contract that a gateway already serves."""

import json
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import JSON, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.adapters.stoa.adapter import StoaGatewayAdapter
from src.database import Base, get_db
from src.models.contract import Contract, McpGeneratedTool, ProtocolBinding
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType
from src.routers import contracts
from src.services import outbound_url, uac_transformer

KEY = "acme:payments"
REASON = "test-stoa: contract not sent, the control plane has no endpoint to publish for it"
URL = "/v1/tenants/acme/contracts"
LIVE = {
    "name": "payments",
    "tenant_id": "acme",
    "version": "1.0.0",
    "description": "Published with stoactl",
    "status": "published",
    "endpoints": [{"path": "/payments", "methods": ["GET"], "backend_url": "https://backend.example.com/payments"}],
}
OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "Payments", "version": "1.0.0"},
    "servers": [{"url": "https://backend.example.com"}],
    "paths": {"/payments": {"get": {"operationId": "listPayments", "responses": {}}}},
}


class Gateway:
    """The /admin/contracts rules of stoa-gateway: POST replaces, the key is tenant:name."""

    def __init__(self, *contracts: dict[str, Any]) -> None:
        self.contracts = {f"{c['tenant_id']}:{c['name']}": c for c in contracts}
        self.writes: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = request.url.path.removeprefix("/admin/contracts").lstrip("/")
        if request.method == "GET":
            return httpx.Response(200, json=self.contracts[key]) if key in self.contracts else httpx.Response(404)
        self.writes.append(request.method)
        if request.method == "DELETE":
            return httpx.Response(204 if self.contracts.pop(key, None) else 404)
        contract = json.loads(request.content)
        if contract["status"] == "published" and not contract["endpoints"]:
            return httpx.Response(400, json={"errors": ["published contract must have at least one endpoint"]})
        self.contracts[f"{contract['tenant_id']}:{contract['name']}"] = contract
        return httpx.Response(200, json={"name": contract["name"]})


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Gateway:
    fake = Gateway(LIVE)

    async def connect(self: StoaGatewayAdapter) -> None:
        self._client = httpx.AsyncClient(transport=httpx.MockTransport(fake), base_url="http://gateway.test")

    monkeypatch.setattr(StoaGatewayAdapter, "connect", connect)
    return fake


@pytest.fixture
async def sessions(app_with_tenant_admin, monkeypatch) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    for column in GatewayInstance.__table__.columns:
        if isinstance(column.type, JSONB):
            monkeypatch.setattr(column, "type", column.type.with_variant(JSON(), "sqlite"))
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tables = [m.__table__ for m in (Contract, ProtocolBinding, McpGeneratedTool, GatewayInstance)]

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with factory.begin() as session:
            yield session

    monkeypatch.setitem(app_with_tenant_admin.dependency_overrides, get_db, override_get_db)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all, tables=tables)
    async with factory.begin() as session:
        session.add(
            GatewayInstance(
                name="test-stoa",
                display_name="Test STOA gateway",
                gateway_type=GatewayType.STOA,
                status=GatewayInstanceStatus.ONLINE,
                environment="test",
                tenant_id="acme",
                base_url="http://gateway.test",
                auth_config={},
                source="argocd",  # the control plane pushes nothing to a self-registered gateway
            )
        )
    yield factory
    await engine.dispose()


@pytest.fixture
async def client(app_with_tenant_admin, sessions) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app_with_tenant_admin)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def _create(client: httpx.AsyncClient, **fields: Any) -> str:
    created = await client.post(URL, json={"name": "payments", **fields})
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def _binding(client: httpx.AsyncClient, contract_id: str, protocol: str) -> dict[str, Any]:
    bindings = (await client.get(f"{URL}/{contract_id}/bindings")).json()["bindings"]
    return next(binding for binding in bindings if binding["protocol"] == protocol)


@pytest.mark.parametrize("protocol", ["rest", "mcp", "graphql"])
async def test_regression_contract_without_endpoints_is_not_sent(client, gateway, protocol) -> None:
    contract_id = await _create(client)
    enabled = await client.post(f"{URL}/{contract_id}/bindings", json={"protocol": protocol})
    assert enabled.status_code == 200
    assert gateway.contracts == {KEY: LIVE}
    assert gateway.writes == []
    binding = await _binding(client, contract_id, protocol)
    assert binding["enabled"] is True
    assert binding["generation_error"] == REASON


async def test_regression_contract_not_sent_still_generates_mcp_tools(client, gateway, monkeypatch) -> None:
    monkeypatch.setattr(uac_transformer, "fetch_openapi_spec", AsyncMock(return_value=OPENAPI))
    monkeypatch.setattr(outbound_url, "ensure_public_http_url", AsyncMock())
    contract_id = await _create(client, openapi_spec_url="https://specs.example.com/payments.json")
    enabled = await client.post(f"{URL}/{contract_id}/bindings", json={"protocol": "mcp"})
    assert enabled.status_code == 200
    assert gateway.contracts == {KEY: LIVE}
    assert (await _binding(client, contract_id, "mcp"))["generation_error"] == REASON
    tools = (await client.get(f"{URL}/{contract_id}/mcp-tools")).json()["tools"]
    assert [tool["tool_name"] for tool in tools] == ["acme:payments:listpayments"]


@pytest.mark.parametrize(("allowed_tenant", "expected_error"), [("other", None), ("acme", REASON)])
async def test_regression_shared_gateway_dispatch_respects_visibility(
    client: httpx.AsyncClient,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    allowed_tenant: str,
    expected_error: str | None,
) -> None:
    async with sessions.begin() as session:
        await session.execute(
            update(GatewayInstance).values(tenant_id=None, visibility={"tenant_ids": [allowed_tenant]})
        )
    create_adapter = AsyncMock(wraps=contracts.create_adapter_with_credentials)
    monkeypatch.setattr(contracts, "create_adapter_with_credentials", create_adapter)

    contract_id = await _create(client)
    enabled = await client.post(f"{URL}/{contract_id}/bindings", json={"protocol": "rest"})
    assert enabled.status_code == 200
    assert (await _binding(client, contract_id, "rest"))["generation_error"] == expected_error
    if expected_error is None:
        create_adapter.assert_not_called()
        assert "test-stoa" not in caplog.text
    else:
        create_adapter.assert_awaited_once()


async def test_regression_self_registered_gateway_reports_nothing(client, gateway, sessions) -> None:
    """The control plane never pushes to these gateways, so there is nothing to report."""
    async with sessions.begin() as session:
        await session.execute(update(GatewayInstance).values(source="self_register"))
    contract_id = await _create(client)
    assert (await client.post(f"{URL}/{contract_id}/bindings", json={"protocol": "rest"})).status_code == 200
    assert gateway.writes == []
    assert (await _binding(client, contract_id, "rest"))["generation_error"] is None
