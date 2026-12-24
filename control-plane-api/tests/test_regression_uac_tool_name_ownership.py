# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Generated MCP tools follow the gateway rules: one owner per name, no platform name."""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.models.contract import Contract, McpGeneratedTool
from src.schemas.uac import UacContractSpec, UacEndpointSpec
from src.services.uac_tool_generator import ToolNameError, UacToolGenerator


def _endpoint(tool_name: str | None = None, path: str = "/orders") -> UacEndpointSpec:
    llm = tool_name and {
        "summary": "List orders.",
        "intent": "Use to read orders.",
        "tool_name": tool_name,
        "side_effects": "read",
        "safe_for_agents": True,
        "requires_human_approval": False,
        "examples": [{"input": {}}],
    }
    return UacEndpointSpec(path=path, methods=["GET"], backend_url=f"https://b.example{path}", llm=llm or None)


def _spec(*endpoints: UacEndpointSpec, tenant: str = "tenant-a", name: str = "orders") -> UacContractSpec:
    return UacContractSpec(name=name, version="1.0.0", tenant_id=tenant, endpoints=list(endpoints))


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as connection:
        for model in (Contract, McpGeneratedTool):
            await connection.run_sync(model.__table__.create)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _contract(db: AsyncSession, tenant: str = "tenant-a", name: str = "orders") -> Contract:
    contract = Contract(id=uuid4(), tenant_id=tenant, name=name, version="1.0.0", status="published")
    db.add(contract)
    await db.flush()
    return contract


async def _stored(db: AsyncSession) -> list[tuple[str, str]]:
    rows = await db.execute(select(McpGeneratedTool.tenant_id, McpGeneratedTool.tool_name))
    return sorted((tenant, name) for tenant, name in rows)


@pytest.mark.parametrize("name", ["stoa_tools", "stoa_custom", "STOA_custom", " stoa_custom", "kafka_publish"])
async def test_regression_reserved_name_refused_and_current_tools_kept(db: AsyncSession, name: str) -> None:
    contract = await _contract(db)
    generator = UacToolGenerator(db)
    await generator.generate_tools(contract, _spec(_endpoint("list_orders")))
    with pytest.raises(ToolNameError, match="is reserved"):
        await generator.generate_tools(contract, _spec(_endpoint(name)))
    assert await _stored(db) == [("tenant-a", "list_orders")]


async def test_regression_spec_of_another_tenant_refused(db: AsyncSession) -> None:
    with pytest.raises(ToolNameError, match="does not belong"):
        await UacToolGenerator(db).generate_tools(await _contract(db), _spec(_endpoint(), tenant="tenant-b"))
    assert await _stored(db) == []


@pytest.mark.parametrize("tenant", ["tenant-a", "tenant-b"], ids=["same-tenant", "other-tenant"])
async def test_regression_name_keeps_its_first_owner(db: AsyncSession, tenant: str) -> None:
    generator = UacToolGenerator(db)
    await generator.generate_tools(await _contract(db), _spec(_endpoint("lookup")))
    second = await _contract(db, tenant, "billing")
    with pytest.raises(ToolNameError) as refused:
        await generator.generate_tools(second, _spec(_endpoint("lookup"), tenant=tenant, name="billing"))
    assert str(refused.value) == "Tool name 'lookup' is already in use"
    assert await _stored(db) == [("tenant-a", "lookup")]


async def test_regression_disabled_name_is_free_for_other_tenants_only(db: AsyncSession) -> None:
    generator = UacToolGenerator(db)
    first = await _contract(db)
    await generator.generate_tools(first, _spec(_endpoint("lookup")))
    await generator.invalidate_tools(first.id)
    with pytest.raises(ToolNameError):
        await generator.generate_tools(await _contract(db, name="billing"), _spec(_endpoint("lookup")))
    other = await _contract(db, "tenant-b")
    await generator.generate_tools(other, _spec(_endpoint("lookup"), tenant="tenant-b"))
    assert await _stored(db) == [("tenant-a", "lookup"), ("tenant-b", "lookup")]


async def test_regression_repeated_name_refused(db: AsyncSession) -> None:
    spec = _spec(_endpoint("lookup"), _endpoint("lookup", "/bills"))
    with pytest.raises(ToolNameError, match="several endpoints"):
        await UacToolGenerator(db).generate_tools(await _contract(db), spec)


async def test_regenerating_a_contract_keeps_its_names(db: AsyncSession) -> None:
    contract = await _contract(db)
    spec = _spec(_endpoint("lookup"), _endpoint(path="/bills"))
    for _ in range(2):
        await UacToolGenerator(db).generate_tools(contract, spec)
    assert await _stored(db) == [("tenant-a", "lookup"), ("tenant-a", "tenant-a:orders:get_bills")]


def test_regression_refused_name_returns_409(client_as_tenant_admin, mock_db_session) -> None:
    contract = Contract(
        id=uuid4(), tenant_id="acme", name="orders", version="1.0.0", openapi_spec_url="https://s.example"
    )
    mock_db_session.execute.return_value.scalars.return_value.first.return_value = contract
    fetch = AsyncMock(return_value=_spec(_endpoint("stoa_custom"), tenant="acme"))
    with patch("src.routers.contracts.fetch_contract_spec", fetch):
        response = client_as_tenant_admin.post(f"/v1/tenants/acme/contracts/{contract.id}/mcp-tools/generate")
    assert response.status_code == 409
    assert response.json() == {"detail": "Tool name 'stoa_custom' is reserved"}
