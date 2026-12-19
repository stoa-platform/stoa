# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from datetime import UTC, datetime
from unittest.mock import patch

from src.schemas.logs import LogQueryParams
from src.services.consumer_logs_service import get_consumer_logs_service
from src.services.loki_client import loki_client


async def test_regression_consumer_logs_honors_offset() -> None:
    timestamp = datetime.now(UTC)
    entries = [{"id": f"req-{i}", "timestamp": timestamp, "status": "success"} for i in range(5)]
    service = get_consumer_logs_service("acme")

    with patch.object(loki_client, "get_recent_calls", return_value=entries) as fetch:
        page = await service.query_logs("user-1", "acme", LogQueryParams(offset=2, limit=2))
        assert [log.request_id for log in page.logs] == ["req-2", "req-3"]
        assert fetch.await_args.kwargs["limit"] == 5
        assert page.has_more is True
        assert page.total == 5

        last = await service.query_logs("user-1", "acme", LogQueryParams(offset=4, limit=2))
        assert [log.request_id for log in last.logs] == ["req-4"]
        assert last.has_more is False
        assert last.total == 5

        empty = await service.query_logs("user-1", "acme", LogQueryParams(offset=6, limit=2))
        assert empty.logs == []
        assert empty.has_more is False
        assert empty.total == 5
