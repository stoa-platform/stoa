# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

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
        assert fetch.await_args.kwargs["limit"] == 7
        assert last.has_more is False
        assert last.total == 5

        empty = await service.query_logs("user-1", "acme", LogQueryParams(offset=6, limit=2))
        assert empty.logs == []
        assert fetch.await_args.kwargs["limit"] == 9
        assert empty.has_more is False
        assert empty.total == 5


def test_regression_consumer_logs_rejects_excessive_offset() -> None:
    with pytest.raises(ValidationError) as exc:
        LogQueryParams(offset=10_001)

    assert exc.value.errors()[0]["loc"] == ("offset",)


async def test_regression_consumer_logs_allows_exact_window_with_lookahead() -> None:
    service = get_consumer_logs_service("acme")
    with patch.object(loki_client, "get_recent_calls", return_value=[]) as fetch:
        await service.query_logs("user-1", "acme", LogQueryParams(offset=9_950, limit=50))

    assert fetch.await_args.kwargs["limit"] == 10_001


@pytest.mark.parametrize("offset", [9_951, 10_000])
async def test_regression_consumer_logs_rejects_excessive_window_before_loki(offset: int) -> None:
    service = get_consumer_logs_service("acme")
    params = LogQueryParams(offset=offset, limit=50)
    with patch.object(loki_client, "get_recent_calls", return_value=[]) as fetch, pytest.raises(HTTPException) as exc:
        await service.query_logs("user-1", "acme", params)

    assert exc.value.status_code == 422
    assert exc.value.detail == "offset + limit must not exceed 10000"
    fetch.assert_not_called()


@pytest.mark.parametrize("offset", [10_000, 10_001])
def test_regression_consumer_logs_pagination_returns_422(client_as_tenant_admin: TestClient, offset: int) -> None:
    with patch.object(loki_client, "get_recent_calls", return_value=[]) as fetch:
        response = client_as_tenant_admin.get("/v1/logs/calls", params={"offset": offset, "limit": 50})

    assert response.status_code == 422
    detail = response.json()["detail"]
    if offset > 10_000:
        assert detail[0]["loc"] == ["query", "offset"]
    else:
        assert detail == "offset + limit must not exceed 10000"
    fetch.assert_not_called()
