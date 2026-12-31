# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A synchronised MCP server keeps its owner, whoever else uses the same name."""

import os
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import selectinload

from src.database import Base
from src.models.mcp_subscription import MCPServer, MCPServerSyncStatus, MCPServerTool
from src.routers.mcp_gitops import trigger_server_sync
from src.services.catalog_sync_service import CatalogSyncService
from src.services.mcp_sync_service import MCPSyncService

NAME = "billing-tools"


@pytest.fixture(params=["sqlite", pytest.param("postgresql", marks=pytest.mark.integration)])
async def db(request) -> AsyncIterator[AsyncSession]:
    """A session whose commits are undone after the test, in memory and on the real database engine."""
    url = "sqlite+aiosqlite:///:memory:" if request.param == "sqlite" else os.environ["DATABASE_URL"]
    engine = create_async_engine(url)
    async with engine.connect() as connection:
        outer = await connection.begin()
        await connection.run_sync(Base.metadata.create_all, tables=[MCPServer.__table__, MCPServerTool.__table__])
        async with AsyncSession(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        await outer.rollback()
    await engine.dispose()


def _server(tenant: str) -> dict:
    return {
        "name": NAME,
        "tenant_id": tenant,
        "display_name": f"{tenant} billing",
        "git_path": f"tenants/{tenant}/mcp-servers/{NAME}",
        "tools": [{"name": f"{tenant}-tool", "endpoint": f"https://{tenant}.example/tool"}],
    }


class Git:
    """The declarations of each tenant, as both services read them."""

    def __init__(self, *tenants: str):
        self.declared = {tenant: _server(tenant) for tenant in tenants}
        self.is_connected = MagicMock(return_value=True)

    async def get_mcp_server(self, tenant: str, _name: str) -> dict | None:
        return self.declared.get(tenant)

    async def list_mcp_servers(self, tenant: str) -> list[dict]:
        return [self.declared[tenant]] if tenant in self.declared else []

    async def list_all_mcp_servers(self) -> list[dict]:
        return list(self.declared.values())


async def _sync(service: str, db: AsyncSession, git: Git) -> int:
    """Run a full synchronisation and return how many declarations it reports as refused."""
    if service == "gitops":
        return len((await MCPSyncService(git, db).sync_all_servers()).errors)
    catalog = CatalogSyncService(db, git)
    catalog._get_current_commit_sha = AsyncMock(return_value="abc")
    catalog._list_tenants = AsyncMock(return_value=[t for t in git.declared if t != "_platform"])
    return (await catalog.sync_mcp_servers())["servers_failed"]


async def _record(db: AsyncSession) -> MCPServer:
    db.expire_all()
    query = select(MCPServer).where(MCPServer.name == NAME).options(selectinload(MCPServer.tools))
    return (await db.execute(query)).scalar_one()


@pytest.mark.parametrize("service", ["gitops", "catalog"])
@pytest.mark.parametrize(("owner", "other"), [("acme", "globex"), ("_platform", "globex"), ("acme", "_platform")])
async def test_regression_mcp_server_keeps_its_owner(db, service, owner, other):
    await _sync(service, db, Git(owner))
    before = await _record(db)
    identity = (before.id, [tool.id for tool in before.tools])

    for git in (Git(owner, other), Git(other, owner)):
        assert await _sync(service, db, git) == 1
        after = await _record(db)
        assert (after.id, [tool.id for tool in after.tools]) == identity
        assert after.tenant_id == (None if owner == "_platform" else owner)
        assert (after.display_name, [tool.name for tool in after.tools]) == (f"{owner} billing", [f"{owner}-tool"])
        assert (after.sync_status, after.sync_error) == (MCPServerSyncStatus.SYNCED, None)


@pytest.mark.parametrize("service", ["gitops", "catalog"])
@pytest.mark.parametrize("malformed", [{}, {"tools": [{"name": "twice"}, {"name": "twice"}]}, {"category": []}])
async def test_regression_mcp_server_removed_from_git_is_not_kept_by_a_namesake(db, service, malformed):
    """Even when the namesake is malformed, its owner is checked first."""
    await _sync(service, db, Git("acme"))
    git = Git("globex")
    git.declared["globex"] |= malformed
    assert await _sync(service, db, git) == 1
    after = await _record(db)
    assert (after.tenant_id, after.sync_status) == ("acme", MCPServerSyncStatus.ORPHAN)


@pytest.mark.parametrize("service", ["gitops", "catalog"])
async def test_regression_mcp_server_is_still_updated_by_its_owner(db, service):
    """Subscriptions refer to the ID of a tool: it survives an update."""
    git = Git("acme")
    await _sync(service, db, git)
    tool = (await _record(db)).tools[0].id
    git.declared["acme"] |= {"display_name": "New name"}
    git.declared["acme"]["tools"][0] |= {"description": "Now documented"}
    assert await _sync(service, db, git) == 0
    after = await _record(db)
    assert after.display_name == "New name"
    assert [(t.id, t.description) for t in after.tools] == [(tool, "Now documented")]


async def test_regression_mcp_server_refusal_is_explained(db):
    git = Git("acme", "globex")
    await _sync("gitops", db, Git("acme"))
    answer = await trigger_server_sync("globex", NAME, user=MagicMock(), db=db, git=git)
    assert (answer.success, answer.errors) == (False, [f"MCP server name {NAME} is already in use"])
    assert "acme" not in answer.model_dump_json()


async def test_regression_mcp_server_without_a_tenant_is_not_the_platform(db):
    """A null tenant in a declaration must not reach the records of the platform."""
    await _sync("gitops", db, Git("_platform"))
    git = Git("globex")
    git.declared[None] = git.declared.pop("globex") | {"tenant_id": None}
    git.declared["_platform"] = _server("_platform") | {"display_name": "Read again"}
    git.list_all_mcp_servers = AsyncMock(return_value=[git.declared[None]])
    assert await _sync("gitops", db, git) == 1
    for missing in (None, "", " ", " acme ", 42):
        with pytest.raises(ValueError, match="required"):
            await MCPSyncService(git, db).sync_server(missing, NAME)
    assert (await _record(db)).display_name == "_platform billing"


@pytest.mark.parametrize(("failing", "status"), [("globex", "synced"), ("_platform", "synced"), ("acme", "error")])
async def test_regression_mcp_server_error_is_written_for_its_owner_only(db, failing, status):
    await _sync("gitops", db, Git("acme"))
    git = Git("acme")
    git.get_mcp_server = AsyncMock(side_effect=RuntimeError("Git is down"))
    assert await MCPSyncService(git, db).sync_server(failing, NAME) is None
    after = await _record(db)
    assert (after.sync_status.value, after.sync_error) == (status, "Git is down" if status == "error" else None)


@pytest.mark.parametrize(
    "tools",
    [
        *([{"name": name}] for name in (["read"], False, None, "", " ")),
        [{"endpoint": "https://a"}],
        *(False, 0, "read", {"name": "read"}, ["read"]),
        [{"name": "acme-tool"}, {"name": "acme-tool", "endpoint": "https://b"}],
    ],
)
@pytest.mark.parametrize("service", ["gitops", "catalog"])
async def test_regression_mcp_server_malformed_tools_change_nothing(db, service, tools):
    """A private server must not become public with its former tools."""
    git = Git("acme")
    git.declared["acme"] |= {"visibility": {"public": False}, "requires_approval": True}
    await _sync(service, db, git)
    git.declared["acme"] |= {"visibility": {"public": True}, "requires_approval": False, "tools": tools}
    assert await _sync(service, db, git) == 1, "the refusal is reported"
    after = await _record(db)
    assert (after.visibility, after.requires_approval) == ({"public": False}, True)
    assert [(tool.name, tool.enabled) for tool in after.tools] == [("acme-tool", True)]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ({"field": "private-marker"}, "tool[1]: invalid name (type: dict)"),
        ("private-marker", "tool[1]: duplicate name"),
    ],
)
async def test_regression_mcp_server_malformed_tools_are_explained(
    db: AsyncSession, caplog: pytest.LogCaptureFixture, name: dict | str, expected: str
) -> None:
    git = Git("acme")
    git.declared["acme"]["tools"] = [{"name": "private-marker"}, {"name": name}]
    answer = await trigger_server_sync("acme", NAME, user=MagicMock(), db=db, git=git)
    assert "private-marker" not in answer.model_dump_json()
    assert "private-marker" not in caplog.text
    assert (answer.success, answer.errors) == (False, [expected])
    assert expected in caplog.text


async def test_regression_mcp_server_sync_hides_internal_errors(db):
    git = Git("acme")
    git.is_connected = MagicMock(return_value=False)
    git.connect = AsyncMock(side_effect=ValueError("internal address"))
    with pytest.raises(HTTPException) as error:
        await trigger_server_sync("acme", NAME, user=MagicMock(), db=db, git=git)
    assert error.value.status_code == 500
    assert "internal address" not in str(error.value.detail)
