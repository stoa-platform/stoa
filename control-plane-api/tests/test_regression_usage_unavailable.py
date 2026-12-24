# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Usage endpoints must not report 0 calls when Prometheus or Loki is down."""

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from respx import MockRouter, Route

from src.routers import usage
from src.services.loki_client import loki_client
from src.services.prometheus_client import prometheus_client

FROM_LOKI = {"/v1/usage/me/calls": "calls", "/v1/dashboard/activity": "activity", "/v1/logs/calls": "logs"}
ZERO = {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": [0, "0"]}]}}
NO_DAYS = {"status": "success", "data": {"resultType": "matrix", "result": []}}
NO_LOGS = {"status": "success", "data": {"resultType": "streams", "result": []}}

# Answers that claim to be successful but carry no result.
UNUSABLE = [
    {"status": "success"},
    {"status": "success", "data": {}},
    *({"status": "success", "data": {"result": result}} for result in (None, {}, [{}], ["series"])),
]
UNUSABLE_COUNTS = [
    {"metric": {}},
    {"value": None},
    {"value": [0]},
    {"value": [0, "NaN"]},
    {"value": [0, "+Inf"]},
    {"value": [0, "-1"]},
]


@pytest.fixture
def client(app_with_tenant_admin: FastAPI, mock_db_session: AsyncMock) -> Iterator[TestClient]:
    result = MagicMock()
    result.scalar_one.return_value = 3
    result.all.return_value = result.scalars.return_value.all.return_value = []
    mock_db_session.execute = AsyncMock(return_value=result)
    usage._dashboard_cache._cache.clear()
    with patch.object(prometheus_client, "_enabled", True), patch.object(loki_client, "_enabled", True):
        yield TestClient(app_with_tenant_admin)
    usage._dashboard_cache._cache.clear()


def _prometheus_zero(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=NO_DAYS if request.url.path.endswith("/query_range") else ZERO)


@pytest.fixture
def prometheus(respx_mock: MockRouter) -> Route:
    route = respx_mock.route(url__startswith=f"{prometheus_client._base_url}/api/v1/")
    return route.mock(side_effect=_prometheus_zero)


@pytest.fixture
def loki(respx_mock: MockRouter) -> Route:
    return respx_mock.route(url__startswith=f"{loki_client._base_url}/loki/api/v1/")


def test_regression_usage_summary_tells_zero_from_unavailable(client: TestClient, prometheus: Route) -> None:
    response = client.get("/v1/usage/me")
    assert (response.status_code, response.json()["today"]["total_calls"]) == (200, 0)

    prometheus.mock(side_effect=httpx.ConnectError("down"))
    assert client.get("/v1/usage/me").status_code == 503


def test_regression_usage_summary_tells_when_rest_calls_are_missing(
    client: TestClient, mock_db_session: AsyncMock, prometheus: Route, loki: Route
) -> None:
    mock_db_session.scalars = AsyncMock(return_value=[uuid4()])
    series = [
        {"metric": {"code": code}, "values": [[time.time(), count]]} for code, count in (("200", "3"), ("500", "1"))
    ]
    loki.respond(json={"status": "success", "data": {"resultType": "matrix", "result": series}})
    data = client.get("/v1/usage/me").json()
    assert (data["today"]["total_calls"], data["today"]["success_rate"], data["rest_calls_included"]) == (4, 75.0, True)
    assert data["daily_calls"][-1]["calls"] == 4

    for answer in ({"status_code": 503}, *({"json": payload} for payload in UNUSABLE)):
        loki.respond(**answer)
        data = client.get("/v1/usage/me").json()
        assert (data["today"]["total_calls"], data["rest_calls_included"]) == (0, False)


@pytest.mark.parametrize("payload", UNUSABLE)
def test_regression_an_answer_without_result_is_not_zero(
    client: TestClient, prometheus: Route, loki: Route, payload: dict
) -> None:
    prometheus.mock(return_value=httpx.Response(200, json=payload))
    loki.respond(json=payload)
    assert client.get("/v1/usage/me").status_code == 503
    assert client.get("/v1/dashboard/stats").json()["api_calls_this_week"] is None
    for path in FROM_LOKI:
        assert client.get(path).status_code == 503


@pytest.mark.parametrize(("status", "calls"), [(200, 0), (503, None)])
def test_regression_dashboard_keeps_database_counts(
    client: TestClient, prometheus: Route, status: int, calls: int | None
) -> None:
    prometheus.mock(return_value=httpx.Response(status, json=ZERO))
    data = client.get("/v1/dashboard/stats").json()
    assert (data["tools_available"], data["active_subscriptions"]) == (3, 3)
    assert (data["api_calls_this_week"], data["calls_trend"]) == (calls, None)


@pytest.mark.parametrize(("path", "items"), FROM_LOKI.items())
def test_regression_call_logs_tell_empty_from_unavailable(
    client: TestClient, loki: Route, path: str, items: str
) -> None:
    loki.respond(json=NO_LOGS)
    response = client.get(path)
    assert (response.status_code, response.json()[items]) == (200, [])

    loki.mock(side_effect=httpx.ConnectError("down"))
    assert client.get(path).status_code == 503


@pytest.mark.parametrize("sample", UNUSABLE_COUNTS)
def test_regression_a_count_without_usable_value_is_not_zero(
    client: TestClient, prometheus: Route, sample: dict
) -> None:
    prometheus.mock(
        return_value=httpx.Response(
            200, json={"status": "success", "data": {"resultType": "vector", "result": [sample]}}
        )
    )
    assert client.get("/v1/usage/me").status_code == 503
    assert client.get("/v1/dashboard/stats").json()["api_calls_this_week"] is None


@pytest.mark.parametrize("wrong", [NO_DAYS, {"status": "success", "data": {"result": []}}])
def test_regression_an_empty_answer_of_another_type_is_not_zero(
    client: TestClient, prometheus: Route, wrong: dict
) -> None:
    prometheus.mock(return_value=httpx.Response(200, json=wrong))
    assert client.get("/v1/usage/me").status_code == 503
    assert client.get("/v1/dashboard/stats").json()["api_calls_this_week"] is None


def _days(*series: object, kind: str = "matrix") -> dict:
    return {"status": "success", "data": {"resultType": kind, "result": list(series)}}


@pytest.mark.parametrize(
    ("days", "status"),
    [
        (NO_DAYS, 200),
        (_days(kind="vector"), 503),
        *((_days(series), 503) for series in ({}, None, {"values": []}, {"values": [[0, "NaN"]]}, {"values": [[0]]})),
        (_days(None, {"values": [None, [0, "4"]]}), 200),
    ],
)
def test_regression_an_unusable_daily_history_is_not_a_week_of_zeros(
    client: TestClient, prometheus: Route, days: dict, status: int
) -> None:
    prometheus.mock(
        side_effect=lambda r: httpx.Response(200, json=days if r.url.path.endswith("/query_range") else ZERO)
    )
    assert client.get("/v1/usage/me").status_code == status


def test_regression_one_malformed_day_keeps_the_others(client: TestClient, prometheus: Route) -> None:
    days = _days(None, {"values": [None, [0, "4"]]})
    prometheus.mock(
        side_effect=lambda r: httpx.Response(200, json=days if r.url.path.endswith("/query_range") else ZERO)
    )
    assert client.get("/v1/usage/me").json()["daily_calls"] == [{"date": "1970-01-01", "calls": 4}]


@pytest.mark.parametrize("tools", [_days(), _days({"value": [0, "many"]}, kind="vector")])
def test_regression_unusable_top_tools_are_not_an_empty_list(
    client: TestClient, prometheus: Route, tools: dict
) -> None:
    prometheus.mock(
        side_effect=lambda r: (
            httpx.Response(200, json=tools) if "topk" in r.url.params["query"] else _prometheus_zero(r)
        )
    )
    assert client.get("/v1/usage/me").status_code == 503


@pytest.mark.parametrize("path", [*FROM_LOKI, "/v1/logs/calls/req-1"])
@pytest.mark.parametrize("line", ["not json", "{}", "[1]", "3"])
def test_regression_unreadable_log_lines_are_not_an_empty_history(
    client: TestClient, loki: Route, path: str, line: str
) -> None:
    loki.respond(json=_days({"stream": {}, "values": [[str(time.time_ns()), line]]}, kind="streams"))
    assert client.get(path).status_code == 503


@pytest.mark.parametrize("path", ["/v1/usage/me/calls", "/v1/dashboard/activity"])
def test_regression_log_lines_of_another_shape_are_not_an_empty_history(
    client: TestClient, loki: Route, path: str
) -> None:
    line = json.dumps({"request_id": {}, "event_id": {}})
    loki.respond(json=_days({"stream": {}, "values": [[str(time.time_ns()), line]]}, kind="streams"))
    assert client.get(path).status_code == 503


def test_regression_one_malformed_log_entry_keeps_the_others(client: TestClient, loki: Route) -> None:
    values = [[str(time.time_ns()), json.dumps({"request_id": "req-1", "tool_id": "t", "tool_name": "t"})]]
    loki.respond(
        json={"status": "success", "data": {"resultType": "streams", "result": [{}, {"stream": {}, "values": values}]}}
    )
    assert len(client.get("/v1/usage/me/calls").json()["calls"]) == 1


def test_regression_the_dashboard_keeps_the_week_without_the_trend(client: TestClient, prometheus: Route) -> None:
    prometheus.mock(side_effect=lambda r: httpx.Response(503 if "14d" in r.url.params["query"] else 200, json=ZERO))
    data = client.get("/v1/dashboard/stats").json()
    assert (data["api_calls_this_week"], data["calls_trend"]) == (0, None)


@pytest.mark.parametrize("path", ["/v1/logs/calls/req-1", "/v1/logs/calls/export"])
def test_regression_other_log_routes_describe_the_failure(client: TestClient, loki: Route, path: str) -> None:
    loki.mock(side_effect=httpx.ConnectError("down"))
    now = datetime.now(UTC)
    window = {"start_time": (now - timedelta(hours=1)).isoformat(), "end_time": now.isoformat()}
    response = client.get(path, params=window)
    assert (response.status_code, response.json()) == (503, {"detail": "Call logs are unavailable"})


def test_regression_the_contract_declares_503(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    for path in ("/v1/usage/me", "/v1/dashboard/stats", "/v1/logs/calls/export", *FROM_LOKI):
        content = paths[path]["get"]["responses"]["503"]["content"]
        assert content["application/json"]["schema"]["$ref"].endswith("/ErrorDetail"), path
