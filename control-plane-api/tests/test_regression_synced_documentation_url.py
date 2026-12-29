# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Both syncs from Git store a documentation URL only if it is http(s): the Portal shows it as a link."""

from collections.abc import AsyncIterator, Awaitable, Callable
from unittest.mock import create_autospec

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.models.mcp_subscription import MCPServer, MCPServerSyncStatus, MCPServerTool
from src.services.catalog_sync_service import CatalogSyncService
from src.services.github_service import GitHubService, _normalize_mcp_server_data
from src.services.mcp_sync_service import MCPSyncService

URL = "https://docs.example.com/linear"


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (MCPServer, MCPServerTool):
            await connection.run_sync(model.__table__.create)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


def _git(url: object, display_name: str, *tools: str) -> GitHubService:
    """A repository that has one server.yaml."""
    manifest = {
        "metadata": {"name": "linear", "tenant": "acme"},
        "spec": {"displayName": display_name, "documentationUrl": url, "tools": [{"name": name} for name in tools]},
    }
    server = _normalize_mcp_server_data(manifest, "tenants/acme/mcp-servers/linear")
    git = create_autospec(GitHubService, instance=True)
    git.get_head_commit_sha.return_value = "018656d6"
    git.get_mcp_server.return_value = server
    git.list_mcp_servers.return_value = [server]
    return git


async def _sync_server(db: AsyncSession, git: GitHubService) -> None:
    assert await MCPSyncService(git, db).sync_server("acme", "linear")


async def _sync_catalog(db: AsyncSession, git: GitHubService) -> None:
    stats = await CatalogSyncService(db, git).sync_mcp_servers("acme")
    assert (stats["servers_synced"], stats["servers_failed"]) == (1, 0)


Sync = Callable[[AsyncSession, GitHubService], Awaitable[None]]
both_syncs = pytest.mark.parametrize("sync", [_sync_server, _sync_catalog], ids=["server", "catalog"])
new_or_known = pytest.mark.parametrize("known", [False, True], ids=["new", "known"])


async def _synced(db: AsyncSession, sync: Sync, url: object, known: bool) -> MCPServer:
    if known:
        await sync(db, _git(URL, "Linear"))
    await sync(db, _git(url, "Renamed", "search"))
    db.expire_all()
    server = (await db.scalars(select(MCPServer))).one()
    assert (server.display_name, server.sync_status) == ("Renamed", MCPServerSyncStatus.SYNCED)
    assert (await db.scalars(select(MCPServerTool.name))).all() == ["search"]
    return server


@both_syncs
@new_or_known
@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "ftp://docs.example.com", "docs.example.com", "https://", 42, [URL]]
)
async def test_regression_documentation_url_with_another_scheme_is_not_synced(
    db: AsyncSession, caplog: pytest.LogCaptureFixture, sync: Sync, known: bool, url: object
) -> None:
    server = await _synced(db, sync, url, known)

    assert server.documentation_url is None
    warnings = [record.getMessage() for record in caplog.records if record.levelname == "WARNING"]
    assert warnings == ["MCP server linear: documentation URL not synced, it must be an http or https URL"]


@both_syncs
@new_or_known
@pytest.mark.parametrize("url", ["http://docs.example.com:8080/a?b=c#d", URL, "", None])
async def test_regression_http_documentation_url_is_synced_as_written(
    db: AsyncSession, caplog: pytest.LogCaptureFixture, sync: Sync, known: bool, url: str | None
) -> None:
    server = await _synced(db, sync, url, known)

    assert server.documentation_url == url
    assert not [record for record in caplog.records if record.levelname == "WARNING"]
