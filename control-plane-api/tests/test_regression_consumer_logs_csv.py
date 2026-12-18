# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import csv
import io
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from src.schemas.logs import LogQueryParams, LogQueryResponse
from src.services.consumer_logs_service import get_consumer_logs_service
from src.services.loki_client import loki_client


async def _query_logs(params: LogQueryParams) -> LogQueryResponse:
    service = get_consumer_logs_service("acme")
    with patch.object(loki_client, "get_recent_calls", return_value=[]) as calls:
        result = await service.query_logs("user-1", "acme", params)
    assert calls.await_args.kwargs["from_date"] == result.time_range_start
    assert calls.await_args.kwargs["to_date"] == result.time_range_end
    return result


async def test_regression_consumer_logs_historical_end_time() -> None:
    end = datetime(2025, 1, 1, 12, tzinfo=UTC)
    result = await _query_logs(LogQueryParams(end_time=end))
    assert result.time_range_start == end - timedelta(hours=1)
    assert result.time_range_end == end


async def test_regression_consumer_logs_preserves_explicit_start() -> None:
    end = datetime(2025, 1, 1, 12, tzinfo=UTC)
    start = end - timedelta(hours=3)
    result = await _query_logs(LogQueryParams(start_time=start, end_time=end))
    assert result.time_range_start == start
    assert result.time_range_end == end


async def _export_entry(**fields: object) -> csv.DictReader:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    entry = {"timestamp": start.isoformat(), "tool_id": "weather", "status": "success", **fields}
    service = get_consumer_logs_service("acme")
    with patch.object(loki_client, "get_recent_calls", return_value=[entry]):
        output = await service.export_csv("user-1", "acme", start, start + timedelta(hours=1))
    return csv.DictReader(io.StringIO(output))


@pytest.mark.parametrize("latency_ms", [42.5, 0])
async def test_regression_consumer_logs_csv_preserves_request_id_and_latency(latency_ms: float) -> None:
    reader = await _export_entry(id="req-123", latency_ms=latency_ms)
    row = next(reader)
    assert (row["request_id"], row["latency_ms"]) == ("req-123", str(latency_ms))


async def test_regression_consumer_logs_csv_leaves_missing_values_empty() -> None:
    reader = await _export_entry()
    row = next(reader)
    assert row["request_id"] == ""
    assert row["latency_ms"] == ""


async def test_regression_consumer_logs_csv_keeps_headers_and_redaction() -> None:
    reader = await _export_entry(
        id="user@example.com", status="error", error_message="Failed, contact support@example.com"
    )
    assert reader.fieldnames == [
        "timestamp",
        "request_id",
        "tool_id",
        "tool_name",
        "status",
        "latency_ms",
        "error_message",
    ]
    row = next(reader)
    assert row["request_id"] == "u***@e***.com"
    assert row["error_message"] == "Failed, contact s***@e***.com"
