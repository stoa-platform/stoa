# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A synchronised MCP server keeps its owner, whoever else uses the same name."""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from src.models.mcp_subscription import MCPServer, MCPServerSyncStatus, MCPServerTool
from src.services.catalog_sync_service import CatalogSyncService
from src.services.mcp_sync_service import MCPSyncService

NAME = "billing-tools"


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (MCPServer, MCPServerTool):
            await connection.run_sync(model.__table__.create)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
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


async def _sync(service: str, db: AsyncSession, git: Git) -> None:
    if service == "gitops":
        await MCPSyncService(git, db).sync_all_servers()
        return
    catalog = CatalogSyncService(db, git)
    catalog._get_current_commit_sha = AsyncMock(return_value="abc")
    catalog._list_tenants = AsyncMock(return_value=[t for t in git.declared if t != "_platform"])
    await catalog.sync_mcp_servers()


async def _record(db: AsyncSession) -> MCPServer:
    db.expire_all()
    return (await db.execute(select(MCPServer).options(selectinload(MCPServer.tools)))).scalar_one()


@pytest.mark.parametrize("service", ["gitops", "catalog"])
@pytest.mark.parametrize(("owner", "other"), [("acme", "globex"), ("_platform", "globex"), ("acme", "_platform")])
async def test_regression_mcp_server_keeps_its_owner(db, service, owner, other):
    await _sync(service, db, Git(owner))
    before = await _record(db)
    identity = before.id

    for git in (Git(owner, other), Git(other, owner)):
        await _sync(service, db, git)
        after = await _record(db)
        assert after.id == identity
        assert after.tenant_id == (None if owner == "_platform" else owner)
        assert (after.display_name, [tool.name for tool in after.tools]) == (f"{owner} billing", [f"{owner}-tool"])
        assert (after.sync_status, after.sync_error) == (MCPServerSyncStatus.SYNCED, None)


@pytest.mark.parametrize("service", ["gitops", "catalog"])
async def test_regression_mcp_server_removed_from_git_is_not_kept_by_a_namesake(db, service):
    await _sync(service, db, Git("acme"))
    await _sync(service, db, Git("globex"))
    after = await _record(db)
    assert (after.tenant_id, after.sync_status) == ("acme", MCPServerSyncStatus.ORPHAN)


@pytest.mark.parametrize("service", ["gitops", "catalog"])
async def test_regression_mcp_server_is_still_updated_by_its_owner(db, service):
    git = Git("acme")
    await _sync(service, db, git)
    git.declared["acme"]["display_name"] = "New name"
    await _sync(service, db, git)
    assert (await _record(db)).display_name == "New name"
