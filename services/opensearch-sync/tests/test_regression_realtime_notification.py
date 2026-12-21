import asyncio
import importlib
import json
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

SERVICE_DIR = str(Path(__file__).resolve().parent.parent)
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)

try:
    importlib.import_module("asyncpg")
except ImportError:
    asyncpg_stub = types.ModuleType("asyncpg")
    asyncpg_stub.Connection = object
    asyncpg_stub.Pool = object
    sys.modules["asyncpg"] = asyncpg_stub

try:
    importlib.import_module("opensearchpy")
except ImportError:
    opensearchpy_stub = types.ModuleType("opensearchpy")
    opensearchpy_stub.AsyncOpenSearch = object
    opensearchpy_stub.helpers = types.SimpleNamespace()
    sys.modules["opensearchpy"] = opensearchpy_stub

from sync_service import Settings, SyncService  # noqa: E402


class _FakeConnection:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.calls: list[tuple[str, tuple]] = []

    async def fetch(self, query: str, *args):
        self.calls.append((query, args))
        return self.rows


class _FakeAcquireContext:
    def __init__(self, conn: _FakeConnection):
        self._conn = conn

    async def __aenter__(self) -> _FakeConnection:
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _FakePool:
    def __init__(self, conn: _FakeConnection):
        self._conn = conn

    def acquire(self) -> _FakeAcquireContext:
        return _FakeAcquireContext(self._conn)


def test_regression_cab_3252_update_notification_reindexes_non_latest_tool() -> None:
    service = SyncService(Settings())

    async def fake_fetch_tools(since=None, limit=1000, offset=0, tool_id=None):
        if tool_id == "target":
            return [{"id": "target"}]
        if limit == 1:
            return [{"id": "newer"}]
        return []

    service.fetch_tools = AsyncMock(side_effect=fake_fetch_tools)
    service.index_tools = AsyncMock(return_value={"indexed": 1, "errors": 0})

    payload = json.dumps({"operation": "UPDATE", "id": "target"})
    asyncio.run(service._handle_notification(None, 1234, "tool_changes", payload))

    service.fetch_tools.assert_awaited_once_with(tool_id="target")
    service.index_tools.assert_awaited_once_with([{"id": "target"}])


def test_regression_cab_3252_fetch_tools_by_id_uses_parameterized_query() -> None:
    conn = _FakeConnection(rows=[{"id": "target", "name": "Target Tool"}])
    service = SyncService(Settings())
    service.pg_pool = _FakePool(conn)

    result = asyncio.run(service.fetch_tools(tool_id="target"))

    assert result == [{"id": "target", "name": "Target Tool"}]
    assert len(conn.calls) == 1
    query, args = conn.calls[0]
    assert "$1" in query
    assert "WHERE t.id::text = $1" in query
    assert "LIMIT" not in query.upper()
    assert "target" not in query
    assert args == ("target",)
