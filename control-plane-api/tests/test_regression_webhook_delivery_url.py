# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Webhooks are only sent to public addresses, on the address that was checked."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest

from src.models.webhook import WebhookDelivery
from src.services import outbound_url, webhook_service
from src.services.webhook_service import INVALID_URL_MESSAGE, WebhookService

PUBLIC_IP = "93.184.215.14"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Keep the real client and its hooks; replace only the network."""
    requests: list[httpx.Request] = []

    async def send(_self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"location": "http://127.0.0.1/"}, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    return requests


async def _deliver(url: str, max_attempts: int) -> WebhookDelivery:
    webhook = MagicMock(id=uuid4(), url=url, secret=None, headers=None)
    delivery = WebhookDelivery(
        id=uuid4(), event_type="e", payload={}, status="pending", attempt_count=0, max_attempts=max_attempts
    )
    await WebhookService(AsyncMock())._deliver_webhook(webhook, delivery)
    return delivery


@pytest.mark.parametrize(
    ("url", "resolved"),
    [
        ("http://127.0.0.1:8200/", None),
        ("http://169.254.169.254/latest", None),
        ("http://[::1]/", None),
        ("ftp://example.com/", None),
        ("https://hook.example.com/", ["10.0.0.5"]),
        ("https://hook.example.com/", [PUBLIC_IP, "10.0.0.5"]),
    ],
)
async def test_regression_other_addresses_are_refused_once(monkeypatch, sent, url, resolved) -> None:
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(return_value=resolved))
    delivery = await _deliver(url, max_attempts=5)
    assert sent == []
    assert (delivery.status, delivery.attempt_count) == ("failed", 1)
    assert (delivery.error_message, delivery.next_retry_at) == (INVALID_URL_MESSAGE, None)


async def test_regression_checked_address_is_used_and_redirects_stop(monkeypatch, sent) -> None:
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(return_value=[PUBLIC_IP]))
    delivery = await _deliver("https://hook.example.com/path", max_attempts=1)
    assert [(r.url.host, r.headers["host"]) for r in sent] == [(PUBLIC_IP, "hook.example.com")]
    assert sent[0].extensions["sni_hostname"] == "hook.example.com"
    assert delivery.response_status_code == 302


async def test_regression_dns_failure_is_retried(monkeypatch, sent) -> None:
    sleep = AsyncMock()
    monkeypatch.setattr(webhook_service.asyncio, "sleep", sleep)
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(side_effect=[OSError, [PUBLIC_IP]]))
    delivery = await _deliver("https://hook.example.com/", max_attempts=2)
    assert [r.url.host for r in sent] == [PUBLIC_IP]
    assert delivery.attempt_count == 2
    sleep.assert_awaited_once_with(webhook_service.RETRY_DELAYS[0])


async def test_regression_retry_is_bound_to_its_webhook() -> None:
    db = AsyncMock(execute=AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None))))
    webhook_id = uuid4()
    assert await WebhookService(db).retry_delivery(uuid4(), webhook_id) is None
    where = db.execute.call_args.args[0].whereclause
    assert where.compile().params["webhook_id_1"] == webhook_id
