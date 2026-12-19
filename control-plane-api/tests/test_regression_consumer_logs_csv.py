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


@pytest.mark.parametrize("end_time", ["2025-01-01T12:00Z", "2025-01-01T12:00"])
async def test_regression_consumer_logs_historical_end_time(end_time: str) -> None:
    end = datetime(2025, 1, 1, 12, tzinfo=UTC)
    result = await _query_logs(LogQueryParams(end_time=datetime.fromisoformat(end_time)))
    assert result.time_range_start == end - timedelta(hours=1)
    assert result.time_range_end == end


@pytest.mark.parametrize("operation", ["query", "export"])
@pytest.mark.parametrize(
    ("start", "end", "expected_hours"),
    [
        ("2025-01-02T09:00", "2025-01-02T12:00Z", 3),
        ("2025-01-02T10:00+02:00", "2025-01-02T12:00", 4),
        ("2025-01-01T11:00", "2025-01-02T14:00+02:00", 24),
    ],
)
async def test_regression_consumer_logs_utc_range(operation: str, start: str, end: str, expected_hours: int) -> None:
    start_time = datetime.fromisoformat(start)
    end_time = datetime.fromisoformat(end)
    expected_end = datetime(2025, 1, 2, 12, tzinfo=UTC)
    expected_start = expected_end - timedelta(hours=expected_hours)
    service = get_consumer_logs_service("acme")
    with patch.object(loki_client, "get_recent_calls", return_value=[]) as calls:
        if operation == "query":
            params = LogQueryParams(start_time=start_time, end_time=end_time)
            result = await service.query_logs("user-1", "acme", params)
            assert result.time_range_start == expected_start
            assert result.time_range_end == expected_end
            assert result.time_range_start.tzinfo is UTC
            assert result.time_range_end.tzinfo is UTC
        else:
            await service.export_csv("user-1", "acme", start_time, end_time)

    bounds = calls.await_args.kwargs
    assert bounds["from_date"] == expected_start
    assert bounds["to_date"] == expected_end
    assert bounds["from_date"].tzinfo is UTC
    assert bounds["to_date"].tzinfo is UTC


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
