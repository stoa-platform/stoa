"""Regression tests for inclusive Prometheus daily usage ranges."""

from datetime import timedelta
from functools import partial

import httpx
import pytest

from src.config import settings
from src.services.prometheus_client import PrometheusClient


@pytest.fixture
def daily_requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.QueryParams]:
    monkeypatch.setattr(settings, "PROMETHEUS_ENABLED", True)
    requests: list[httpx.QueryParams] = []

    def respond(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        requests.append(params)
        start, end = int(float(params["start"])), int(float(params["end"]))
        values = [[timestamp, "1"] for timestamp in range(start, end + 1, 86_400)]
        return httpx.Response(200, json={"status": "success", "data": {"resultType": "matrix", "result": [{"values": values}]}})

    monkeypatch.setattr(httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)))
    return requests


@pytest.mark.parametrize("days", [0, -1])
async def test_regression_daily_calls_skip_nonpositive_days(days: int, daily_requests: list[httpx.QueryParams]) -> None:
    assert await PrometheusClient().get_daily_calls("user", "tenant", days=days) == []
    assert daily_requests == []


@pytest.mark.parametrize(("days", "span"), [(7, timedelta(days=6)), (1, timedelta(0))])
async def test_regression_daily_calls_inclusive_window(
    days: int, span: timedelta, daily_requests: list[httpx.QueryParams]
) -> None:
    daily = await PrometheusClient().get_daily_calls("user", "tenant", days=days)

    (params,) = daily_requests
    assert params["step"] == "1d"
    assert "[1d]" in params["query"]
    assert float(params["end"]) - float(params["start"]) == span.total_seconds()
    assert len(daily) == days
