# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for monitoring data source selection (CAB-2853)."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.routers import monitoring
from src.schemas.monitoring import APITransaction, APITransactionStats, APITransactionSummary, TransactionSpan
from src.services.monitoring_service import MonitoringService

TRANSACTIONS_URL = "/v1/monitoring/transactions"


@pytest.fixture
async def monitoring_client(
    app_with_tenant_admin: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(monitoring, "settings", SimpleNamespace(OPENSEARCH_TRACES_ENABLED=True))
    transport = ASGITransport(app=app_with_tenant_admin)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def opensearch(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    service = create_autospec(MonitoringService, instance=True, spec_set=True)
    monkeypatch.setattr(monitoring, "_get_monitoring_service", lambda: service)
    return service


@pytest.fixture
def tempo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    service = create_autospec(monitoring.tempo_service, spec_set=True)
    service.search_traces.return_value = None
    service.get_trace.return_value = None
    monkeypatch.setattr(monitoring, "tempo_service", service)
    return service


@pytest.fixture
def transaction_summary() -> APITransactionSummary:
    return APITransactionSummary(
        id="trace-123",
        trace_id="trace-123",
        api_name="catalog",
        method="GET",
        path="/catalog",
        status_code=200,
        status="success",
        started_at="2026-01-01T10:00:00Z",
        total_duration_ms=25,
        spans_count=1,
    )


async def test_regression_cab_2853_list_prefers_opensearch(
    monitoring_client: AsyncClient, opensearch: MagicMock, tempo: MagicMock, transaction_summary: APITransactionSummary
) -> None:
    opensearch.list_transactions_from_spans.return_value = [transaction_summary]

    response = await monitoring_client.get(TRANSACTIONS_URL)

    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "opensearch"
    assert data["transactions"] == [transaction_summary.model_dump()]
    assert data["total"] == 1
    assert data["next_cursor"] is None
    opensearch.list_transactions_from_spans.assert_awaited_once()
    tempo.search_traces.assert_not_awaited()


async def test_regression_cab_2853_list_falls_back_when_opensearch_returns_none(
    monitoring_client: AsyncClient, opensearch: MagicMock, tempo: MagicMock, transaction_summary: APITransactionSummary
) -> None:
    opensearch.list_transactions_from_spans.return_value = None
    tempo.search_traces.return_value = ([transaction_summary], "next-page")

    response = await monitoring_client.get(TRANSACTIONS_URL)

    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "tempo"
    assert data["transactions"] == [transaction_summary.model_dump()]
    assert data["next_cursor"] == "next-page"
    opensearch.list_transactions_from_spans.assert_awaited_once()
    tempo.search_traces.assert_awaited_once()


async def test_regression_cab_2853_list_skips_disabled_opensearch(
    monitoring_client: AsyncClient, opensearch: MagicMock, tempo: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(monitoring.settings, "OPENSEARCH_TRACES_ENABLED", False)
    opensearch.list_transactions_from_spans.return_value = []
    tempo.search_traces.return_value = ([], None)

    response = await monitoring_client.get(TRANSACTIONS_URL)

    assert response.status_code == 200
    assert response.json()["source"] == "tempo"
    opensearch.list_transactions_from_spans.assert_not_called()
    tempo.search_traces.assert_awaited_once()


async def test_regression_cab_2853_stats_fall_back_to_audit(
    monitoring_client: AsyncClient, opensearch: MagicMock, tempo: MagicMock
) -> None:
    audit_stats = APITransactionStats(
        total_requests=5,
        success_count=4,
        error_count=1,
        timeout_count=0,
        avg_latency_ms=25,
        p95_latency_ms=45,
        p99_latency_ms=50,
        requests_per_minute=0.5,
        by_api={"catalog": 5},
        by_status_code={"200": 4, "500": 1},
    )
    opensearch.get_transaction_stats_from_spans.return_value = None
    opensearch.get_transaction_stats.return_value = audit_stats

    response = await monitoring_client.get(f"{TRANSACTIONS_URL}/stats")

    assert response.status_code == 200
    assert response.json() == {**audit_stats.model_dump(), "source": "opensearch", "demo_mode": False}
    opensearch.get_transaction_stats_from_spans.assert_awaited_once()
    opensearch.get_transaction_stats.assert_awaited_once()


async def test_regression_cab_2853_detail_prefers_opensearch(
    monitoring_client: AsyncClient, opensearch: MagicMock, tempo: MagicMock
) -> None:
    transaction = APITransaction(
        id="trace-123",
        trace_id="trace-123",
        api_name="catalog",
        method="GET",
        path="/catalog",
        status_code=200,
        status="success",
        started_at="2026-01-01T10:00:00Z",
        total_duration_ms=25,
        spans=[
            TransactionSpan(name="GET /catalog", service="catalog", start_offset_ms=0, duration_ms=25, status="success")
        ],
    )
    opensearch.get_transaction_from_spans.return_value = transaction

    response = await monitoring_client.get(f"{TRANSACTIONS_URL}/{transaction.trace_id}")

    assert response.status_code == 200
    assert response.json() == {**transaction.model_dump(), "source": "opensearch", "demo_mode": False}
    opensearch.get_transaction_from_spans.assert_awaited_once()
    tempo.get_trace.assert_not_awaited()
