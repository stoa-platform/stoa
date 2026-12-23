# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Usage endpoints must not report 0 calls when Prometheus or Loki is down."""

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from respx import MockRouter

from src.routers import usage
from src.services.loki_client import loki_client
from src.services.prometheus_client import prometheus_client

FROM_LOKI = ("/v1/usage/me/calls", "/v1/dashboard/activity", "/v1/logs/calls")
ZERO = {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": [0, "0"]}]}}
NO_LOGS = {"status": "success", "data": {"resultType": "streams", "result": []}}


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


@pytest.fixture
def prometheus(respx_mock: MockRouter) -> MockRouter:
    return respx_mock.route(url__startswith=f"{prometheus_client._base_url}/api/v1/")


@pytest.fixture
def loki(respx_mock: MockRouter) -> MockRouter:
    return respx_mock.route(url__startswith=f"{loki_client._base_url}/loki/api/v1/")


def test_regression_usage_summary_tells_zero_from_unavailable(client: TestClient, prometheus: MockRouter) -> None:
    prometheus.respond(json=ZERO)
    response = client.get("/v1/usage/me")
    assert (response.status_code, response.json()["today"]["total_calls"]) == (200, 0)

    prometheus.mock(side_effect=httpx.ConnectError("down"))
    assert client.get("/v1/usage/me").status_code == 503


@pytest.mark.parametrize(("status", "calls"), [(200, 0), (503, None)])
def test_regression_dashboard_keeps_database_counts(
    client: TestClient, prometheus: MockRouter, status: int, calls: int | None
) -> None:
    prometheus.respond(status, json=ZERO)
    data = client.get("/v1/dashboard/stats").json()
    assert (data["tools_available"], data["active_subscriptions"]) == (3, 3)
    assert (data["api_calls_this_week"], data["calls_trend"]) == (calls, None)


@pytest.mark.parametrize("path", FROM_LOKI)
def test_regression_call_logs_tell_empty_from_unavailable(client: TestClient, loki: MockRouter, path: str) -> None:
    loki.respond(json=NO_LOGS)
    assert client.get(path).status_code == 200
    loki.mock(side_effect=httpx.ConnectError("down"))
    assert client.get(path).status_code == 503
