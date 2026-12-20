# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest

from src.schemas.monitoring import APITransaction
from src.services import tempo_service

START_NS = 1_712_016_000_000_000_000
FetchTrace = Callable[[list[dict[str, Any]]], Awaitable[APITransaction]]


def _span(name: str, start_ms: int, end_ms: int, *, parent: str = "") -> dict[str, Any]:
    return {
        "name": name,
        "spanId": name,
        "parentSpanId": parent,
        "startTimeUnixNano": str(START_NS + start_ms * 1_000_000),
        "endTimeUnixNano": str(START_NS + end_ms * 1_000_000),
    }


def _batch(service: str, *spans: dict[str, Any], scope_key: str = "scopeSpans") -> dict[str, Any]:
    return {
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
        scope_key: [{"spans": list(spans)}],
    }


@pytest.fixture
def fetch_trace(monkeypatch: pytest.MonkeyPatch) -> FetchTrace:
    monkeypatch.setattr(tempo_service, "_cb_failures", 0)
    monkeypatch.setattr(tempo_service, "_cb_open_since", 0.0)
    monkeypatch.setattr(tempo_service.settings, "TEMPO_ENABLED", True)
    monkeypatch.setattr(tempo_service.settings, "TEMPO_INTERNAL_URL", "http://tempo:3200")
    original_init = httpx.AsyncClient.__init__

    async def fetch(batches: list[dict[str, Any]]) -> APITransaction:
        def respond(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"batches": batches})

        transport = httpx.MockTransport(respond)

        def patched_init(client: httpx.AsyncClient, **kwargs: Any) -> None:
            original_init(client, transport=transport, **kwargs)

        monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_init)
        result = await tempo_service.get_trace("abc123")
        assert result is not None
        return result

    return fetch


async def test_regression_cab_2852_uses_latest_span_end(fetch_trace: FetchTrace) -> None:
    root = _span("root", 0, 100)
    child = _span("child", 10, 20, parent="root")

    trace = await fetch_trace([_batch("gateway", root, child)])

    assert trace.total_duration_ms == 100


async def test_regression_cab_2852_uses_earliest_span_start(fetch_trace: FetchTrace) -> None:
    root = _span("root", 20, 100)
    child = _span("child", 10, 30, parent="root")

    trace = await fetch_trace([_batch("gateway", root, child)])

    assert trace.started_at == "2024-04-02T00:00:00.010000+00:00"


async def test_regression_cab_2852_sorts_offsets_and_preserves_batch_services(fetch_trace: FetchTrace) -> None:
    root = _span("root", 0, 100)
    child = _span("child", 15, 60, parent="root")

    trace = await fetch_trace([_batch("backend", child), _batch("gateway", root)])

    assert [(span.name, span.service, span.start_offset_ms) for span in trace.spans] == [
        ("root", "gateway", 0),
        ("child", "backend", 15),
    ]


async def test_regression_cab_2852_parses_legacy_instrumentation_library_spans(fetch_trace: FetchTrace) -> None:
    root = _span("root", 0, 50)

    trace = await fetch_trace([_batch("legacy", root, scope_key="instrumentationLibrarySpans")])

    assert [(span.name, span.service) for span in trace.spans] == [("root", "legacy")]


async def test_regression_cab_2852_falls_back_to_http_url_for_root_path(fetch_trace: FetchTrace) -> None:
    root = _span("root", 0, 50)
    url = "https://example.test/v1/apis"
    root["attributes"] = [{"key": "http.url", "value": {"stringValue": url}}]

    trace = await fetch_trace([_batch("gateway", root)])

    assert trace.path == url
