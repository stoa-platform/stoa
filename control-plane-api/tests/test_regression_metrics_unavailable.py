# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A source that is down must not look like a source that reports 0."""

import logging
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

EMPTY = {"resultType": "vector", "result": []}
ZERO = {"resultType": "vector", "result": [{"metric": {}, "value": [0, "0"]}]}
KPIS = {
    "/v1/operations/metrics": ("error_rate", "p95_latency_ms", "requests_per_minute", "active_alerts", "uptime"),
    "/v1/business/metrics": ("apdex_score", "total_tokens", "total_calls"),
}
QUERIES = ("/v1/metrics/query?query=up", "/v1/metrics/query_range?query=up&start=1000&end=2000")


@pytest.fixture
def prometheus() -> Iterator[AsyncMock]:
    """Answer every PromQL query of the routers with one mock."""
    client = MagicMock(is_enabled=True)
    client.query_range = client.query = AsyncMock()
    with (
        patch("src.routers.operations.prometheus_client", client),
        patch("src.routers.business.prometheus_client", client),
        patch("src.routers.metrics_proxy._prometheus", client),
    ):
        yield client.query


@pytest.fixture
def client(app_with_cpi_admin: FastAPI, mock_db_session: AsyncMock) -> TestClient:
    mock_db_session.execute = AsyncMock(return_value=MagicMock(scalar_one=MagicMock(return_value=0)))
    return TestClient(app_with_cpi_admin)


@pytest.mark.parametrize("path", KPIS)
@pytest.mark.parametrize(("answer", "expected"), [(ZERO, 0), (EMPTY, None), (None, None)])
def test_regression_kpis_tell_zero_from_unknown(
    client: TestClient, prometheus: AsyncMock, path: str, answer: dict | None, expected: int | None
) -> None:
    prometheus.return_value = answer
    data = client.get(path).json()
    assert {name: data[name] for name in KPIS[path]} == dict.fromkeys(KPIS[path], expected)


@pytest.mark.parametrize("path", KPIS)
def test_regression_kpi_queries_have_no_stand_in_value(client: TestClient, prometheus: AsyncMock, path: str) -> None:
    prometheus.return_value = ZERO
    client.get(path)
    stand_ins = [call.args[0] for call in prometheus.call_args_list if "or vector(" in call.args[0]]
    # Only the alert count may default to 0: Prometheus returns nothing when no alert fires.
    assert all("ALERTS" in query for query in stand_ins)


def test_regression_one_missing_kpi_keeps_the_others(client: TestClient, prometheus: AsyncMock) -> None:
    prometheus.side_effect = [ZERO, RuntimeError("down"), ZERO]
    data = client.get("/v1/business/metrics").json()
    assert (data["apdex_score"], data["total_tokens"], data["total_calls"]) == (0, None, 0)


def test_regression_tenant_counts_are_unknown_without_database(
    client: TestClient, prometheus: AsyncMock, mock_db_session: AsyncMock
) -> None:
    prometheus.return_value = ZERO
    data = client.get("/v1/business/metrics").json()
    assert (data["active_tenants"], data["new_tenants_30d"]) == (0, 0)

    mock_db_session.execute.side_effect = RuntimeError("down")
    data = client.get("/v1/business/metrics").json()
    assert (data["active_tenants"], data["new_tenants_30d"], data["tenant_growth"]) == (None, None, None)


@pytest.mark.parametrize("path", ["/v1/business/top-apis", *QUERIES])
def test_regression_lists_tell_empty_from_unavailable(client: TestClient, prometheus: AsyncMock, path: str) -> None:
    prometheus.return_value = EMPTY
    assert client.get(path).status_code == 200
    prometheus.return_value = None
    response = client.get(path)
    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"]


def test_regression_operations_log_omits_exception_text(
    client: TestClient, prometheus: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    marker = "distinctive-marker-5e1f"
    prometheus.side_effect = ConnectionError(f"cannot reach {marker}")
    with caplog.at_level(logging.DEBUG):
        assert client.get("/v1/operations/metrics").status_code == 200
    # caplog.text is the formatted output, so it would include a traceback too.
    assert marker not in caplog.text
    records = [record for record in caplog.records if record.name == "src.routers.operations"]
    warnings = [record.getMessage() for record in records if record.levelno == logging.WARNING]
    assert warnings
    assert all("ConnectionError" in message for message in warnings)
