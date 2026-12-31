# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Deleting a contract leaves the gateways alone and tells where it is still served."""

import asyncio
from typing import Any

import httpx
import pytest
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.adapters.stoa.adapter import StoaGatewayAdapter
from src.database import Base, get_db
from src.models.contract import Contract, ProtocolBinding
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType
from src.routers import contracts as contracts_router

URL = "/v1/tenants/acme/contracts"


class Gateway:
    """A gateway that serves acme:payments, published with stoactl for example."""

    def __init__(self) -> None:
        self.answer: Any = httpx.Response(200, json=[{"tenant_id": "acme", "name": "payments"}])
        self.requests: list[tuple[str, str]] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        if request.url.path != "/admin/contracts":
            return httpx.Response(404)
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is None:
            await asyncio.sleep(5)
        return self.answer


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Gateway:
    fake = Gateway()

    async def connect(self: StoaGatewayAdapter) -> None:
        self._client = httpx.AsyncClient(transport=httpx.MockTransport(fake), base_url="http://gateway.test")

    monkeypatch.setattr(StoaGatewayAdapter, "connect", connect)
    return fake


@pytest.fixture
async def delete(app_with_tenant_admin, monkeypatch):
    """Register a gateway that the control plane may read, create a contract, delete it, return the answer."""
    for column in GatewayInstance.__table__.columns:
        if isinstance(column.type, JSONB):
            monkeypatch.setattr(column, "type", column.type.with_variant(JSON(), "sqlite"))
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db():
        async with sessions.begin() as session:
            yield session

    monkeypatch.setitem(app_with_tenant_admin.dependency_overrides, get_db, override_get_db)
    async with engine.begin() as connection:
        tables = [model.__table__ for model in (Contract, ProtocolBinding, GatewayInstance)]
        await connection.run_sync(Base.metadata.create_all, tables=tables)

    async def run(**fields: Any) -> dict[str, Any]:
        fields = {"gateway_type": GatewayType.STOA, "source": "argocd", "base_url": "http://gateway.test", **fields}
        async with sessions.begin() as session:
            session.add(GatewayInstance(name="test-stoa", display_name="Test", environment="test", **fields))
        transport = httpx.ASGITransport(app=app_with_tenant_admin)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            contract_id = (await client.post(URL, json={"name": "payments"})).json()["id"]
            deleted = await client.delete(f"{URL}/{contract_id}")
            assert deleted.status_code == 200, deleted.text
            assert (await client.get(f"{URL}/{contract_id}")).status_code == 404
        return deleted.json()

    yield run
    await engine.dispose()


@pytest.mark.parametrize("status", list(GatewayInstanceStatus))
async def test_regression_contract_delete_reports_and_keeps_a_served_contract(delete, gateway, status) -> None:
    deleted = await delete(status=status)
    assert (deleted.get("name"), deleted["gateways"]) == ("payments", {"test-stoa": "served"})
    assert gateway.requests == [("GET", "/admin/contracts")]


async def test_regression_contract_delete_ignores_the_contract_of_another_tenant(delete, gateway) -> None:
    gateway.answer = httpx.Response(200, json=[{"tenant_id": "other", "name": "payments"}])
    assert (await delete())["gateways"] == {"test-stoa": "not_found"}


@pytest.mark.parametrize(
    "answer",
    [httpx.ConnectError("down"), None, httpx.Response(404, json=[]), httpx.Response(200), httpx.Response(200, json={})],
    ids=["unreachable", "slow", "not-found", "not-json", "not-a-list"],
)
async def test_regression_contract_delete_failed_read_is_not_an_absence(delete, gateway, monkeypatch, answer) -> None:
    monkeypatch.setattr(contracts_router, "_GATEWAY_READ_TIMEOUT_SECONDS", 0.05)
    gateway.answer = answer
    assert (await delete())["gateways"] == {"test-stoa": "not_checked"}


@pytest.mark.parametrize("fields", [{}, {"gateway_type": GatewayType.STOA_SIDECAR, "deployment_mode": "connect"}])
async def test_regression_contract_delete_reports_a_self_registered_gateway(delete, gateway, fields) -> None:
    assert (await delete(source="self_register", **fields))["gateways"] == {"test-stoa": "not_checked"}
    assert gateway.requests == []


@pytest.mark.parametrize("fields", [{"tenant_id": "other"}, {"visibility": {"tenant_ids": ["other"]}}])
async def test_regression_contract_delete_does_not_name_a_hidden_gateway(delete, gateway, fields) -> None:
    assert (await delete(**fields))["gateways"] == {}
    assert gateway.requests == []


@pytest.mark.parametrize("key", ["payments", "acme:", ":payments"])
async def test_regression_contract_delete_with_an_incomplete_key_is_not_a_success(gateway, key) -> None:
    adapter = StoaGatewayAdapter({"base_url": "http://gateway.test"})
    await adapter.connect()
    assert not (await adapter.delete_contract(key)).success
