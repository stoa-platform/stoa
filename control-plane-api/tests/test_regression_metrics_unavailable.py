# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A source that is down must not look like a source that reports 0."""

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

EMPTY = {"resultType": "vector", "result": []}
ZERO = {"resultType": "vector", "result": [{"metric": {}, "value": [0, "0"]}]}
KPIS = {
    "/v1/operations/metrics": ("error_rate", "p95_latency_ms", "requests_per_minute", "active_alerts", "uptime"),
}
QUERIES = ("/v1/metrics/query?query=up", "/v1/metrics/query_range?query=up&start=1000&end=2000")


@pytest.fixture
def prometheus() -> Iterator[AsyncMock]:
    """Answer every PromQL query of the routers with one mock."""
    client = MagicMock(is_enabled=True)
    client.query_range = client.query = AsyncMock()
    with (
        patch("src.routers.operations.prometheus_client", client),
        patch("src.routers.metrics_proxy._prometheus", client),
    ):
        yield client.query


@pytest.fixture
def client(app_with_cpi_admin: FastAPI) -> TestClient:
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


@pytest.mark.parametrize("path", QUERIES)
def test_regression_lists_tell_empty_from_unavailable(client: TestClient, prometheus: AsyncMock, path: str) -> None:
    prometheus.return_value = EMPTY
    assert client.get(path).status_code == 200
    prometheus.return_value = None
    response = client.get(path)
    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"]
