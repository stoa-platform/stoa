"""Tests for Tempo Service — CAB-1984

Unit tests for tempo_service.py: Tempo API proxy, circuit breaker, span mapping.
Uses httpx.MockTransport for realistic HTTP mocking (Boundary Integrity Rule).
"""

import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from src.services import tempo_service
from src.services.tempo_service import (
    _CB_RESET_SECONDS,
    _CB_THRESHOLD,
    _map_spans,
    _map_trace_to_summary,
    _ns_to_iso,
    _ns_to_ms,
    _status_from_code,
    get_trace,
    search_traces,
)

# ---------------------------------------------------------------------------
# Unit tests: helper functions
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_ns_to_iso_converts_correctly(self):
        # 2024-04-02 00:00:00 UTC in nanoseconds
        ns = 1712016000_000_000_000
        result = _ns_to_iso(ns)
        assert result.startswith("2024-04-02")
        assert result.endswith("+00:00")

    def test_ns_to_ms(self):
        assert _ns_to_ms(150_000_000) == 150
        assert _ns_to_ms(0) == 0
        assert _ns_to_ms("500000000") == 500

    def test_status_from_code(self):
        assert _status_from_code(200) == "success"
        assert _status_from_code(201) == "success"
        assert _status_from_code(400) == "error"
        assert _status_from_code(500) == "error"
        assert _status_from_code(504) == "timeout"


# ---------------------------------------------------------------------------
# Unit tests: trace mapping
# ---------------------------------------------------------------------------


class TestTraceMapping:
    def test_map_trace_to_summary_basic(self):
        trace = {
            "traceID": "abc123",
            "rootServiceName": "stoa-gateway",
            "rootTraceName": "GET /v1/apis",
            "startTimeUnixNano": 1712000000000000000,
            "durationMs": 150,
            "spanCount": 4,
        }
        summary = _map_trace_to_summary(trace)
        assert summary.id == "abc123"
        assert summary.trace_id == "abc123"
        assert summary.api_name == "stoa-gateway"
        assert summary.method == "GET"
        assert summary.path == "/v1/apis"
        assert summary.total_duration_ms == 150
        assert summary.spans_count == 4

    @pytest.mark.parametrize(
        ("match_count", "expected_spans_count"),
        [(3, 3), (0, 9)],
        ids=["match-count-takes-precedence", "zero-falls-back-to-span-count"],
    )
    def test_regression_map_trace_to_summary_span_count_precedence(
        self, match_count: int, expected_spans_count: int
    ) -> None:
        trace = {"traceID": "abc123", "spanSets": [{"matchCount": match_count}], "spanCount": 9}

        assert _map_trace_to_summary(trace).spans_count == expected_spans_count

    def test_map_trace_to_summary_no_space_in_name(self):
        trace = {
            "traceID": "def456",
            "rootServiceName": "svc",
            "rootTraceName": "/health",
            "startTimeUnixNano": 0,
            "durationMs": 5,
            "spanCount": 1,
        }
        summary = _map_trace_to_summary(trace)
        assert summary.method == "GET"  # default
        assert summary.path == "/health"

    def test_map_spans_builds_waterfall(self):
        data = {
            "batches": [
                {
                    "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "stoa-gateway"}}]},
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "name": "ingress",
                                    "spanId": "s1",
                                    "parentSpanId": "",
                                    "startTimeUnixNano": "1000000000",
                                    "endTimeUnixNano": "1050000000",
                                    "status": {"code": 1},
                                    "attributes": [
                                        {"key": "http.method", "value": {"stringValue": "POST"}},
                                        {"key": "http.status_code", "value": {"intValue": 201}},
                                    ],
                                },
                                {
                                    "name": "backend",
                                    "spanId": "s2",
                                    "parentSpanId": "s1",
                                    "startTimeUnixNano": "1050000000",
                                    "endTimeUnixNano": "1100000000",
                                    "status": {"code": 1},
                                    "attributes": [],
                                },
                            ]
                        }
                    ],
                }
            ]
        }
        spans, root_info = _map_spans(data)
        assert len(spans) == 2
        assert spans[0].name == "ingress"
        assert spans[0].start_offset_ms == 0
        assert spans[0].duration_ms == 50
        assert spans[1].name == "backend"
        assert spans[1].start_offset_ms == 50
        assert root_info["method"] == "POST"
        assert root_info["status_code"] == 201

    def test_regression_map_spans_preserves_child_http_metadata(self) -> None:
        root_span = {
            "name": "ingress",
            "spanId": "s1",
            "startTimeUnixNano": "1000000000",
            "endTimeUnixNano": "1100000000",
        }
        child_span = {
            "name": "backend",
            "spanId": "s2",
            "parentSpanId": "s1",
            "startTimeUnixNano": "1010000000",
            "endTimeUnixNano": "1050000000",
            "attributes": [
                {"key": "http.method", "value": {"stringValue": "POST"}},
                {"key": "http.status_code", "value": {"intValue": 201}},
                {"key": "http.request.retried", "value": {"boolValue": False}},
                {"key": "db.system", "value": {"stringValue": "postgresql"}},
            ],
        }

        spans, _ = _map_spans({"batches": [{"scopeSpans": [{"spans": [root_span, child_span]}]}]})

        metadata = next(span for span in spans if span.name == "backend").metadata
        assert metadata == {"method": "POST", "status_code": 201, "request.retried": False}
        assert isinstance(metadata["method"], str)
        assert isinstance(metadata["status_code"], int)
        assert metadata["request.retried"] is False

    def test_map_spans_empty_batches(self):
        spans, root_info = _map_spans({"batches": []})
        assert spans == []
        assert root_info == {}

    def test_map_spans_error_status(self):
        data = {
            "batches": [
                {
                    "resource": {"attributes": []},
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "name": "fail",
                                    "spanId": "s1",
                                    "parentSpanId": "",
                                    "startTimeUnixNano": "1000000000",
                                    "endTimeUnixNano": "1050000000",
                                    "status": {"code": 2},  # ERROR
                                    "attributes": [],
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        spans, _ = _map_spans(data)
        assert spans[0].status == "error"


# ---------------------------------------------------------------------------
# Integration tests: search_traces with httpx.MockTransport
# ---------------------------------------------------------------------------


def _make_transport(response_json: dict, status_code: int = 200):
    """Create an httpx.MockTransport that returns the given JSON."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=status_code,
            json=response_json,
        )

    return handler


MockSearch = Callable[[Callable[[httpx.Request], httpx.Response]], list[httpx.Request]]


class TestSearchTraces:
    @pytest.fixture(autouse=True)
    def _reset_circuit_breaker(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Reset circuit breaker state between tests."""
        monkeypatch.setattr(tempo_service, "_cb_failures", 0)
        monkeypatch.setattr(tempo_service, "_cb_open_since", 0.0)

    @pytest.fixture
    def mock_search(self, monkeypatch: pytest.MonkeyPatch) -> MockSearch:
        monkeypatch.setattr(tempo_service.settings, "TEMPO_ENABLED", True)
        monkeypatch.setattr(tempo_service.settings, "TEMPO_INTERNAL_URL", "http://tempo:3200")
        monkeypatch.setattr(tempo_service.settings, "TEMPO_TIMEOUT_SECONDS", 5)
        original_init = httpx.AsyncClient.__init__

        def install(handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
            requests: list[httpx.Request] = []

            def record_request(request: httpx.Request) -> httpx.Response:
                requests.append(request)
                return handler(request)

            transport = httpx.MockTransport(record_request)

            def patched_init(client: httpx.AsyncClient, **kwargs: Any) -> None:
                kwargs["transport"] = transport
                original_init(client, **kwargs)

            monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)
            return requests

        return install

    @pytest.mark.asyncio
    async def test_search_traces_success(self, mock_search: MockSearch) -> None:
        """search_traces returns mapped summaries from Tempo."""
        response_data = {
            "traces": [
                {
                    "traceID": "t1",
                    "rootServiceName": "gw",
                    "rootTraceName": "GET /api",
                    "startTimeUnixNano": 1712000000000000000,
                    "durationMs": 100,
                    "spanCount": 2,
                },
            ]
        }

        mock_search(_make_transport(response_data))

        result = await search_traces(limit=10)
        assert result is not None
        traces, _ = result
        assert len(traces) == 1
        assert traces[0].trace_id == "t1"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("trace_count, expected_cursor", [(2, "1712000000000000000"), (1, None)])
    async def test_regression_cab_2835_next_cursor(
        self, mock_search: MockSearch, trace_count: int, expected_cursor: str | None
    ) -> None:
        response_data = {
            "traces": [
                {"traceID": "newer", "startTimeUnixNano": 1712000001000000000},
                {"traceID": "older", "startTimeUnixNano": 1712000000000000000},
            ][:trace_count]
        }
        requests = mock_search(_make_transport(response_data))

        result = await search_traces(limit=2)

        assert result is not None
        traces, next_cursor = result
        assert len(traces) == trace_count
        assert next_cursor == expected_cursor
        assert len(requests) == 1
        assert requests[0].url.params["limit"] == "2"

    @pytest.mark.asyncio
    async def test_regression_cab_2835_cursor_overrides_start(self, mock_search: MockSearch) -> None:
        requests = mock_search(_make_transport({"traces": []}))

        assert await search_traces(cursor="123") == ([], None)

        assert len(requests) == 1
        assert requests[0].url.params["start"] == "123"

    @pytest.mark.asyncio
    async def test_regression_cab_2835_joins_query_tags(self, mock_search: MockSearch) -> None:
        requests = mock_search(_make_transport({"traces": []}))

        assert await search_traces(api_name="x", status="error") == ([], None)

        assert len(requests) == 1
        assert requests[0].url.params["tags"] == 'service.name=stoa-gateway && name="x" && status=error'

    @pytest.mark.asyncio
    async def test_regression_cab_2835_http_500_records_failure(self, mock_search: MockSearch) -> None:
        requests = mock_search(_make_transport({}, status_code=500))

        assert await search_traces() is None

        assert len(requests) == 1
        assert tempo_service._cb_failures == 1

    @pytest.mark.asyncio
    async def test_regression_cab_2835_read_timeout_returns_none(self, mock_search: MockSearch) -> None:
        def timeout(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("Tempo search timed out", request=request)

        requests = mock_search(timeout)

        assert await search_traces() is None

        assert len(requests) == 1
        assert tempo_service._cb_failures == 1

    @pytest.mark.asyncio
    async def test_search_traces_disabled(self, monkeypatch):
        """search_traces returns None when TEMPO_ENABLED=False."""
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_ENABLED", False)
        result = await search_traces()
        assert result is None

    @pytest.mark.asyncio
    async def test_regression_cab_2835_circuit_breaker_opens_after_threshold(self, mock_search: MockSearch) -> None:
        requests = mock_search(_make_transport({}, status_code=500))

        for expected_failures in range(1, _CB_THRESHOLD + 1):
            assert await search_traces() is None
            assert len(requests) == expected_failures
            assert tempo_service._cb_failures == expected_failures

        assert await search_traces() is None
        assert len(requests) == _CB_THRESHOLD
        assert tempo_service._cb_failures == _CB_THRESHOLD

    @pytest.mark.asyncio
    async def test_regression_cab_2835_success_resets_failures(self, mock_search: MockSearch) -> None:
        responses = iter([httpx.Response(500), httpx.Response(500), httpx.Response(200, json={"traces": []})])

        def handler(_request: httpx.Request) -> httpx.Response:
            return next(responses)

        requests = mock_search(handler)

        assert await search_traces() is None
        assert await search_traces() is None
        assert tempo_service._cb_failures == 2

        assert await search_traces() == ([], None)
        assert len(requests) == 3
        assert tempo_service._cb_failures == 0

    @pytest.mark.asyncio
    async def test_circuit_breaker_half_open_after_reset(self, mock_search: MockSearch) -> None:
        """Circuit breaker allows retry after reset period."""
        tempo_service._cb_failures = _CB_THRESHOLD
        tempo_service._cb_open_since = time.monotonic() - _CB_RESET_SECONDS - 1
        requests = mock_search(_make_transport({"traces": []}))

        assert await search_traces() == ([], None)
        assert len(requests) == 1


class TestGetTrace:
    @pytest.fixture(autouse=True)
    def _reset_circuit_breaker(self):
        import src.services.tempo_service as ts

        ts._cb_failures = 0
        ts._cb_open_since = 0.0

    @pytest.mark.asyncio
    async def test_get_trace_success(self, monkeypatch):
        """get_trace returns mapped APITransaction from Tempo."""
        response_data = {
            "batches": [
                {
                    "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "stoa-gateway"}}]},
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "name": "ingress",
                                    "spanId": "s1",
                                    "parentSpanId": "",
                                    "startTimeUnixNano": "1000000000",
                                    "endTimeUnixNano": "1050000000",
                                    "status": {"code": 1},
                                    "attributes": [
                                        {"key": "http.method", "value": {"stringValue": "GET"}},
                                        {"key": "http.target", "value": {"stringValue": "/v1/apis"}},
                                        {"key": "http.status_code", "value": {"intValue": 200}},
                                    ],
                                }
                            ]
                        }
                    ],
                }
            ]
        }

        transport = httpx.MockTransport(_make_transport(response_data))
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_ENABLED", True)
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_INTERNAL_URL", "http://tempo:3200")
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_TIMEOUT_SECONDS", 5)

        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, *args, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, *args, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        result = await get_trace("abc123")
        assert result is not None
        assert result.trace_id == "abc123"
        assert result.method == "GET"
        assert result.path == "/v1/apis"
        assert len(result.spans) == 1

    @pytest.mark.asyncio
    async def test_get_trace_disabled(self, monkeypatch):
        """get_trace returns None when TEMPO_ENABLED=False."""
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_ENABLED", False)
        result = await get_trace("abc123")
        assert result is None

    @pytest.mark.asyncio
    async def test_get_trace_empty_batches(self, monkeypatch):
        """get_trace returns None when trace has no spans."""
        transport = httpx.MockTransport(_make_transport({"batches": []}))
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_ENABLED", True)
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_INTERNAL_URL", "http://tempo:3200")
        monkeypatch.setattr("src.services.tempo_service.settings.TEMPO_TIMEOUT_SECONDS", 5)

        original_init = httpx.AsyncClient.__init__

        def patched_init(self_client, *args, **kwargs):
            kwargs["transport"] = transport
            original_init(self_client, *args, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)

        result = await get_trace("empty-trace")
        assert result is None
