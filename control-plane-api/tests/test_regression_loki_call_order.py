# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import json
from datetime import UTC, datetime

import httpx
import pytest
import respx

from src.config import settings
from src.services.loki_client import LokiClient
from src.services.metrics_service import MetricsService

DAY = datetime(2026, 1, 15, tzinfo=UTC)
HOURS = [11, 10, 9, 8]


def _ns(hour: int) -> str:
    return str(int(DAY.replace(hour=hour).timestamp()) * 1_000_000_000)


def _entry(hour: int) -> list[str]:
    line = {"request_id": f"req-{hour}", "tool_id": f"tool-{hour}", "tool_name": f"Tool {hour}"}
    return [_ns(hour), json.dumps({**line, "status": "success", "duration_ms": hour * 10})]


STREAM_A = [_entry(10), _entry(8)]
STREAM_B = [_entry(11), _entry(9)]
INVALID = [["not-a-number", _entry(7)[1]], [_ns(7)], [_ns(7), "not json"]]


def _data(a: list[list[str]], b: list[list[str]]) -> dict:
    return {"resultType": "streams", "result": [{"stream": {"pod": "a"}, "values": a}, {"stream": {"pod": "b"}, "values": b}]}


@pytest.fixture
def loki(monkeypatch: pytest.MonkeyPatch) -> LokiClient:
    monkeypatch.setattr(settings, "LOKI_ENABLED", True)
    return LokiClient()


def _respond(respx_mock: respx.MockRouter, data: dict) -> None:
    response = httpx.Response(200, json={"status": "success", "data": data})
    respx_mock.get(path="/loki/api/v1/query_range").mock(return_value=response)


async def test_regression_loki_calls_sorted_across_streams_before_pagination(
    loki: LokiClient, respx_mock: respx.MockRouter
) -> None:
    _respond(respx_mock, _data(STREAM_A, STREAM_B))
    calls = await loki.get_recent_calls("user", "tenant", limit=4)
    service = MetricsService(loki=loki)
    first = await service.get_user_calls("user", "tenant", limit=2, offset=0)
    second = await service.get_user_calls("user", "tenant", limit=2, offset=2)

    assert [call.timestamp.hour for call in first.calls] == [11, 10]
    assert [call.timestamp.hour for call in second.calls] == [9, 8]
    assert (first.total, first.limit, first.offset) == (4, 2, 0)
    assert (second.total, second.limit, second.offset) == (4, 2, 2)
    assert [call.id for call in first.calls + second.calls] == [f"req-{h}" for h in HOURS]
    assert [(c["id"], c["timestamp"], c["tool_id"], c["latency_ms"]) for c in calls] == [
        (f"req-{h}", DAY.replace(hour=h, tzinfo=None), f"tool-{h}", h * 10) for h in HOURS
    ]


async def test_regression_loki_call_order_skips_malformed_entries(
    loki: LokiClient, respx_mock: respx.MockRouter
) -> None:
    _respond(respx_mock, _data([_entry(10), *INVALID, _entry(8)], STREAM_B))
    calls = await loki.get_recent_calls("user", "tenant")
    page = await MetricsService(loki=loki).get_user_calls("user", "tenant", limit=10, offset=0)
    assert [call["timestamp"].hour for call in calls] == HOURS
    assert [call.timestamp.hour for call in page.calls] == HOURS
    assert page.total == 4


def test_regression_loki_call_order_preserves_raw_extraction() -> None:
    entries = LokiClient()._extract_log_entries(_data(STREAM_A, STREAM_B))
    assert entries == [
        {"timestamp": DAY.replace(hour=h, tzinfo=None), "raw": _entry(h)[1], "labels": {"pod": pod}}
        for h, pod in [(10, "a"), (8, "a"), (11, "b"), (9, "b")]
    ]


async def test_regression_loki_call_order_all_malformed_entries(loki: LokiClient, respx_mock: respx.MockRouter) -> None:
    _respond(respx_mock, _data(INVALID, []))
    # Calls were logged but none can be read: this is not an empty history.
    with pytest.raises(ConnectionError):
        await loki.get_recent_calls("user", "tenant")
    with pytest.raises(ConnectionError):
        await MetricsService(loki=loki).get_user_calls("user", "tenant")


async def test_regression_loki_call_order_stable_for_equal_timestamps(
    loki: LokiClient, respx_mock: respx.MockRouter
) -> None:
    data = _data([[_ns(10), '{"tool_id":"anonymous","duration_ms":42}']], [_entry(11), _entry(10)])
    _respond(respx_mock, data)
    original = loki._format_call_entries(loki._extract_log_entries(data))
    calls = await loki.get_recent_calls("user", "tenant")
    assert [call["id"] for call in calls] == ["req-11", "call-0000", "req-10"]
    assert calls == [original[1], original[0], original[2]]
