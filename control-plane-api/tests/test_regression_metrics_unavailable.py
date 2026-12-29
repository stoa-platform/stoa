# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A source that is down must not look like a source that reports 0."""

import logging
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers.business import _extract_scalar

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


MALFORMED_SAMPLES = (
    {"metric": {}},
    {"metric": {}, "value": None},
    {"metric": {}, "value": [0]},
    {"metric": {}, "value": "12"},
    {"metric": {}, "value": [0, "not-a-number"]},
    {"metric": {}, "value": [0, "NaN"]},
    {"metric": {}, "value": [0, True]},
    None,
    "sample",
)
# A number of calls cannot be negative.
NEGATIVE_SAMPLES = tuple({"metric": {"tool": "broken"}, "value": [0, value]} for value in ("-1", "-0.5"))
# The value is usable, but nothing tells which tool it belongs to.
UNNAMED_SAMPLES = (
    {"value": [0, "9"]},
    *({"metric": metric, "value": [0, "9"]} for metric in (None, {}, {"tool": 5}, {"tool": ""}, {"tool": " "})),
)


@pytest.mark.parametrize("sample", MALFORMED_SAMPLES)
def test_regression_business_malformed_sample_is_unknown(
    client: TestClient, prometheus: AsyncMock, sample: object
) -> None:
    prometheus.return_value = {"resultType": "vector", "result": [sample]}
    assert _extract_scalar(prometheus.return_value) is None
    data = client.get("/v1/business/metrics").json()
    assert (data["apdex_score"], data["total_tokens"], data["total_calls"]) == (None, None, None)


@pytest.mark.parametrize("sample", (*MALFORMED_SAMPLES, *NEGATIVE_SAMPLES, *UNNAMED_SAMPLES))
def test_regression_top_apis_skip_malformed_sample(client: TestClient, prometheus: AsyncMock, sample: object) -> None:
    valid = [{"metric": {"tool": "used"}, "value": [0, "7"]}, {"metric": {"tool": "unused"}, "value": [0, "0"]}]
    prometheus.return_value = {"resultType": "vector", "result": [sample, *valid]}
    response = client.get("/v1/business/top-apis")
    assert response.status_code == 200
    assert [(api["tool_name"], api["calls"]) for api in response.json()] == [("used", 7), ("unused", 0)]


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"resultType": "vector"},
        {"resultType": "vector", "result": None},
        {"resultType": "matrix", "result": []},
        {"result": []},
        *(
            {"resultType": "vector", "result": [sample]}
            for sample in (*MALFORMED_SAMPLES, *NEGATIVE_SAMPLES, *UNNAMED_SAMPLES)
        ),
    ],
)
def test_regression_top_apis_without_usable_sample_are_unavailable(
    client: TestClient, prometheus: AsyncMock, answer: dict
) -> None:
    prometheus.return_value = answer
    response = client.get("/v1/business/top-apis")
    assert (response.status_code, response.json()) == (503, {"detail": "Usage metrics are unavailable"})


def test_regression_top_apis_without_calls_are_an_empty_list(client: TestClient, prometheus: AsyncMock) -> None:
    prometheus.return_value = EMPTY
    response = client.get("/v1/business/top-apis")
    assert (response.status_code, response.json()) == (200, [])


def test_regression_top_apis_contract_declares_503(app: FastAPI) -> None:
    operation = app.openapi()["paths"]["/v1/business/top-apis"]["get"]
    content = operation["responses"]["503"]["content"]
    assert content["application/json"]["schema"]["$ref"].endswith("/ErrorDetail")


@pytest.mark.parametrize(
    ("path", "source", "status", "level"),
    [
        ("/v1/business/metrics", "prometheus", 200, logging.WARNING),
        ("/v1/business/metrics", "database", 200, logging.ERROR),
        ("/v1/business/top-apis", "prometheus", 503, logging.ERROR),
    ],
)
def test_regression_business_log_omits_exception_text(
    client: TestClient,
    prometheus: AsyncMock,
    mock_db_session: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    path: str,
    source: str,
    status: int,
    level: int,
) -> None:
    marker = "distinctive-marker-7c2a"
    prometheus.return_value = ZERO
    failing = prometheus if source == "prometheus" else mock_db_session.execute
    failing.side_effect = ConnectionError(f"cannot reach {marker}")
    with caplog.at_level(logging.DEBUG):
        response = client.get(path)
    assert response.status_code == status
    assert marker not in response.text
    # caplog.text is the formatted output, so it would include a traceback too.
    assert marker not in caplog.text
    records = [record for record in caplog.records if record.name == "src.routers.business"]
    messages = [record.getMessage() for record in records if record.levelno == level]
    assert messages
    assert all("ConnectionError" in message for message in messages)
