"""Exercise permission decisions against a real isolated database."""

import uuid
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.database import get_db
from src.models.tenant_tool_permission import TenantToolPermission
from src.routers.tenant_tool_permissions import _permission_cache, check_tool_allowed


@pytest.fixture
async def permission_db(app_with_tenant_admin: FastAPI) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(TenantToolPermission.__table__.create)
        async with AsyncSession(engine) as db:
            app_with_tenant_admin.dependency_overrides[get_db] = lambda: db
            yield db
    finally:
        await engine.dispose()


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("allowed", [False, True])
async def test_regression_permission_write_requires_allowed(
    permission_db: AsyncSession, async_client: AsyncClient, existing: bool, allowed: bool
) -> None:
    url = "/v1/tenants/acme/tool-permissions"
    payload = {"mcp_server_id": str(uuid.uuid4()), "tool_name": "target"}
    flags = select(TenantToolPermission.allowed)
    if existing:
        created = await async_client.post(url, json={**payload, "allowed": not allowed})
        assert created.status_code == 201

    rejected = await async_client.post(url, json=payload)
    assert rejected.status_code == 422
    assert rejected.json()["detail"][0]["loc"] == ["body", "allowed"]
    assert (await permission_db.scalars(flags)).all() == ([not allowed] if existing else [])

    accepted = await async_client.post(url, json={**payload, "allowed": allowed})
    assert accepted.status_code == 201
    assert accepted.json()["allowed"] is allowed
    assert (await permission_db.scalars(flags)).all() == [allowed]


def test_regression_permission_allowed_has_no_default() -> None:
    column = TenantToolPermission.__table__.c.allowed
    assert column.nullable is False
    assert column.default is None
    assert column.server_default is None


@pytest.mark.parametrize("scoped", [False, True])
@pytest.mark.parametrize("rule", [None, False, True])
async def test_regression_explicit_allow_required(scoped: bool, rule: bool | None) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    server = uuid.uuid4()
    tenant = str(uuid.uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(TenantToolPermission.__table__.create)
        async with AsyncSession(engine) as db:
            db.add(
                TenantToolPermission(
                    tenant_id=tenant,
                    mcp_server_id=server,
                    tool_name="unrelated",
                    allowed=True,
                    created_by="test",
                )
            )
            if rule is not None:
                db.add(
                    TenantToolPermission(
                        tenant_id=tenant,
                        mcp_server_id=server,
                        tool_name="target",
                        allowed=rule,
                        created_by="test",
                    )
                )
            await db.commit()
            scope = server if scoped else None
            # Both the initial database load and the subsequent cache hit must agree.
            for _ in range(2):
                assert await check_tool_allowed(tenant, "target", db, scope) is (rule is True)
            assert await check_tool_allowed(tenant, "target", db, uuid.uuid4()) is False
            assert await check_tool_allowed(str(uuid.uuid4()), "target", db, scope) is False
    finally:
        await _permission_cache.clear()
        await engine.dispose()
