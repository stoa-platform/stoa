# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for Envoy and trace filters on monitoring transactions (CAB-3285, CAB-1977)."""

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opensearchpy import AsyncOpenSearch

from src.routers import monitoring
from src.services.monitoring_service import MonitoringService

URL = "/v1/monitoring/transactions"
TRACE_ID = "0123456789abcdef0123456789abcdef"
TENANT_FILTER = {"term": {"resource.attributes.tenant@id": "acme"}}
ENVOY_FILTER = {"term": {"serviceName": "envoy"}}
NO_HITS = {"hits": {"hits": []}}


@pytest.fixture
def opensearch(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    client = AsyncMock(spec=AsyncOpenSearch)
    client.search = AsyncMock(return_value=NO_HITS)
    service = MonitoringService(client)
    monkeypatch.setattr(monitoring, "_get_monitoring_service", lambda: service)
    monkeypatch.setattr(monitoring.settings, "OPENSEARCH_TRACES_ENABLED", True)
    return client


async def test_envoy_filter(opensearch: AsyncMock) -> None:
    await MonitoringService(opensearch).list_transactions_from_spans(service_type="envoy")
    assert ENVOY_FILTER in opensearch.search.await_args.kwargs["body"]["query"]["bool"]["filter"]


@pytest.mark.parametrize("trace_id", [TRACE_ID, f" {TRACE_ID} "])
async def test_trace_filter_keeps_tenant_on_parent_and_child_spans(opensearch: AsyncMock, trace_id: str) -> None:
    hit = {"_id": "span-1", "_source": {"traceId": TRACE_ID, "name": "HTTP GET"}}
    opensearch.search.side_effect = [{"hits": {"hits": [hit]}}, NO_HITS]

    result = await MonitoringService(opensearch).list_transactions_from_spans(tenant_id="acme", trace_id=trace_id)

    assert result and result[0].trace_id == TRACE_ID
    parent, children = [call.kwargs["body"]["query"]["bool"]["filter"] for call in opensearch.search.await_args_list]
    assert {"term": {"traceId": TRACE_ID}} in parent
    assert TENANT_FILTER in parent
    assert TENANT_FILTER in children


async def test_regression_child_spans_keep_tenant_without_optional_filters(opensearch: AsyncMock) -> None:
    hit = {"_id": "span-1", "_source": {"traceId": TRACE_ID, "name": "HTTP GET"}}
    opensearch.search.side_effect = [{"hits": {"hits": [hit]}}, NO_HITS]

    await MonitoringService(opensearch).list_transactions_from_spans(tenant_id="acme")

    _, child_query = opensearch.search.await_args_list
    filters = child_query.kwargs["body"]["query"]["bool"]["filter"]
    assert {"terms": {"traceId": [TRACE_ID]}} in filters
    assert TENANT_FILTER in filters


async def test_default_filters_ignore_unknown_service_and_blank_trace(opensearch: AsyncMock) -> None:
    service = MonitoringService(opensearch)
    await service.list_transactions_from_spans(tenant_id="acme")
    default = opensearch.search.await_args.kwargs["body"]
    filters = default["query"]["bool"]["filter"]
    assert [item for item in filters if "term" in item] == [TENANT_FILTER]
    assert {"range": {"startTime": {"gte": "now-60m"}}} in filters
    assert any("HTTP GET" in item.get("terms", {}).get("name", []) for item in filters)

    await service.list_transactions_from_spans(tenant_id="acme", service_type="unknown")
    assert opensearch.search.await_args.kwargs["body"] == default
    await service.list_transactions_from_spans(tenant_id="acme", trace_id="  ")
    assert opensearch.search.await_args.kwargs["body"] == default
    assert opensearch.search.await_count == 3


@pytest.mark.parametrize("trace_id", [TRACE_ID, "550e8400-e29b-41d4-a716-446655440000", "trace_ABC-1", "a" * 128])
def test_route_combines_envoy_trace_and_tenant(
    app_with_tenant_admin: FastAPI, opensearch: AsyncMock, monkeypatch: pytest.MonkeyPatch, trace_id: str
) -> None:
    tempo_search = AsyncMock(return_value=None)
    monkeypatch.setattr(monitoring.tempo_service, "search_traces", tempo_search)
    response = TestClient(app_with_tenant_admin).get(URL, params={"service_type": "envoy", "trace_id": trace_id})

    assert response.status_code == 200
    filters = opensearch.search.await_args.kwargs["body"]["query"]["bool"]["filter"]
    assert ENVOY_FILTER in filters
    assert {"term": {"traceId": trace_id}} in filters
    assert TENANT_FILTER in filters
    assert response.json()["transactions"] == []
    tempo_search.assert_not_awaited()


@pytest.mark.parametrize(
    ("params", "expected_source"),
    [
        ({}, "tempo"),
        ({"service_type": "unknown"}, "tempo"),
        ({"service_type": "envoy"}, "none"),
        ({"trace_id": TRACE_ID}, "none"),
    ],
)
def test_tempo_fallback_respects_filters(
    app_with_tenant_admin: FastAPI, monkeypatch: pytest.MonkeyPatch, params: dict[str, str], expected_source: str
) -> None:
    monkeypatch.setattr(monitoring, "_get_monitoring_service", lambda: None)
    tempo_search = AsyncMock(return_value=([], None))
    monkeypatch.setattr(monitoring.tempo_service, "search_traces", tempo_search)
    response = TestClient(app_with_tenant_admin).get(URL, params=params)

    assert response.status_code == 200
    assert response.json()["source"] == expected_source
    if expected_source == "tempo":
        assert tempo_search.await_args.kwargs["tenant_id"] == "acme"
    else:
        tempo_search.assert_not_awaited()


@pytest.mark.parametrize("trace_id", ["", "a" * 129, "trace id", "trace*"])
def test_route_rejects_invalid_trace_id(app_with_tenant_admin: FastAPI, opensearch: AsyncMock, trace_id: str) -> None:
    response = TestClient(app_with_tenant_admin).get(URL, params={"trace_id": trace_id})
    assert response.status_code == 422
    opensearch.search.assert_not_awaited()
