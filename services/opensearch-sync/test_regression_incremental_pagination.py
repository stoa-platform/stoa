"""Regression tests for incremental OpenSearch sync pagination (CAB-3212)."""

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec, module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

SINCE = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(scope="module")
def sync_module():
    # Allow a pytest-only runner without leaking stand-ins to other test modules.
    stubs = {
        "asyncpg": SimpleNamespace(Connection=object, Pool=object),
        "opensearchpy": SimpleNamespace(AsyncOpenSearch=object, helpers=object()),
        "pydantic": SimpleNamespace(BaseModel=object, Field=lambda **kwargs: None),
        "pydantic_settings": SimpleNamespace(BaseSettings=object),
    }
    spec = spec_from_file_location("sync_service", Path(__file__).with_name("sync_service.py"))
    module = module_from_spec(spec)
    with pytest.MonkeyPatch.context() as patch:
        for name, stub in stubs.items():
            if find_spec(name) is None:
                patch.setitem(sys.modules, name, stub)
        spec.loader.exec_module(module)
    return module


@pytest.fixture
def service(sync_module):
    sync = sync_module.SyncService(SimpleNamespace(batch_size=3))
    sync._last_sync_time = SINCE
    sync.os_client = AsyncMock()
    sync.fetch_deleted_tools = AsyncMock(return_value=[])
    sync.index_tools = AsyncMock(side_effect=lambda rows: {"indexed": len(rows), "errors": 0})
    return sync


def provide_updates(service, count):
    """Keep fetch_tools real so its default limit and SQL parameters are exercised."""
    rows = [{"id": str(i)} for i in range(count)]
    offsets = []

    async def fetch(query, since, limit, offset):
        assert since == service._last_sync_time == SINCE
        assert offset not in offsets
        offsets.append(offset)
        return rows[offset : offset + limit]

    service.pg_pool = MagicMock()
    service.pg_pool.acquire.return_value.__aenter__.return_value.fetch = fetch
    return offsets


def test_regression_cab_3212_indexes_1001_tools_once(service):
    service.settings.batch_size = 100
    offsets = provide_updates(service, 1001)

    result = asyncio.run(service.incremental_sync())

    assert result["indexed"] == 1001
    ids = [row["id"] for call in service.index_tools.await_args_list for row in call.args[0]]
    assert ids == [str(i) for i in range(1001)]
    assert offsets == [*range(0, 1001, 100), 1001]


def test_regression_cab_3212_sums_page_and_deletion_results(service):
    provide_updates(service, 7)
    service.index_tools.side_effect = [
        {"indexed": 2, "errors": 1},
        {"indexed": 1, "errors": 2},
        {"indexed": 1, "errors": 0},
    ]
    service.fetch_deleted_tools.return_value = ["a", "b"]
    service.delete_tools = AsyncMock(return_value={"deleted": 1, "errors": 1})

    result = asyncio.run(service.incremental_sync())

    assert result["indexed"] == 4
    assert result["errors"] == 4
    assert result["deleted"] == 1


def test_regression_cab_3212_advances_checkpoint_after_refresh(service, sync_module, monkeypatch):
    offsets = provide_updates(service, 5)
    start = SINCE + timedelta(hours=1)
    clock = Mock()
    clock.now.side_effect = [start, start + timedelta(seconds=1)]
    monkeypatch.setattr(sync_module, "datetime", clock)

    async def refresh(index):
        assert service._last_sync_time == SINCE
        assert service.index_tools.await_count == 2
        service.fetch_deleted_tools.assert_awaited_once_with(SINCE)

    service.os_client.indices.refresh.side_effect = refresh
    asyncio.run(service.incremental_sync())

    assert offsets == [0, 3, 5]
    service.os_client.indices.refresh.assert_awaited_once_with(index="tools")
    assert service._last_sync_time == start


def test_regression_cab_3212_keeps_checkpoint_on_second_page_failure(service):
    provide_updates(service, 7)
    service.index_tools.side_effect = [{"indexed": 3, "errors": 0}, RuntimeError("page failed")]

    with pytest.raises(RuntimeError, match="page failed"):
        asyncio.run(service.incremental_sync())

    assert service._last_sync_time == SINCE
    service.fetch_deleted_tools.assert_not_awaited()
    service.os_client.indices.refresh.assert_not_awaited()
