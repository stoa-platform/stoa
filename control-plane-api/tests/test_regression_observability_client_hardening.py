# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""An unusable answer is a failure, and a failure does not leak the answer into the logs."""

from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

import httpx
import pytest

from src.config import settings
from src.services.loki_client import LokiClient
from src.services.prometheus_client import PrometheusClient

NOW = datetime(2026, 1, 2, tzinfo=UTC)
CLIENTS = [PrometheusClient, LokiClient]
Answer = Callable[[httpx.Response | Exception], None]


@pytest.fixture
def answer(monkeypatch: pytest.MonkeyPatch) -> Answer:
    """Give every HTTP request of the clients the same answer."""
    monkeypatch.setattr(settings, "PROMETHEUS_ENABLED", True)
    monkeypatch.setattr(settings, "LOKI_ENABLED", True)
    client = httpx.AsyncClient

    def install(result: httpx.Response | Exception) -> None:
        def respond(_request: httpx.Request) -> httpx.Response:
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(httpx, "AsyncClient", partial(client, transport=httpx.MockTransport(respond)))

    return install


def _success(kind: str, result: list[Any]) -> httpx.Response:
    return httpx.Response(200, json={"status": "success", "data": {"resultType": kind, "result": result}})


@pytest.mark.parametrize("timestamp", ["1767225600", 1767225600, 1767225600.0])
async def test_regression_daily_calls_accept_a_numeric_string_timestamp(answer: Answer, timestamp: Any) -> None:
    answer(_success("matrix", [{"values": [[timestamp, "4"]]}]))
    assert await PrometheusClient().get_daily_calls("user", "tenant") == [{"date": "2026-01-01", "calls": 4}]


@pytest.mark.parametrize("timestamp", [1e20, "1e20", -1e20, "bad", None])
async def test_regression_daily_calls_without_a_usable_date_are_a_failure(answer: Answer, timestamp: Any) -> None:
    answer(_success("matrix", [{"values": [[timestamp, "4"]]}]))
    with pytest.raises(ConnectionError, match="usable daily count"):
        await PrometheusClient().get_daily_calls("user", "tenant")


@pytest.mark.parametrize(("kind", "expected"), [("streams", []), ("matrix", None), ("vector", None)])
async def test_regression_empty_loki_answer_needs_the_streams_type(
    answer: Answer, kind: str, expected: list | None
) -> None:
    answer(_success(kind, []))
    assert await LokiClient().query_range("{}", NOW, NOW) == expected


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (httpx.ConnectError("private-detail"), "ConnectError"),
        (httpx.Response(502, text="private-detail"), "HTTP 502"),
        (httpx.Response(200, json={"status": "error", "error": "private-detail"}), None),
    ],
)
async def test_regression_failures_are_logged_without_their_content(
    answer: Answer, caplog: pytest.LogCaptureFixture, client: type, result: Any, reason: str | None
) -> None:
    answer(result)
    service = client()
    service._base_url = "http://user:private-detail@metrics.test"
    assert await service.query_range("up", NOW, NOW) is None
    if client is PrometheusClient:
        assert await service.query("up") is None

    messages = [record.getMessage() for record in caplog.records if record.name.startswith("src.services")]
    assert not any("private-detail" in message for message in messages)
    if reason:
        assert all(reason in message for message in messages)
        assert messages
