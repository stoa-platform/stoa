# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Direct tests of WebhookService delivery and retry behavior (CAB-2793)."""

from collections.abc import Iterator
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch
from uuid import uuid4

import httpx
import pytest

from src.models.webhook import TenantWebhook, WebhookDelivery, WebhookEventType
from src.services import webhook_service
from src.services.webhook_service import MAX_RETRY_ATTEMPTS, RETRY_DELAYS, WebhookService
from tests.test_webhook_service import _mock_db, _mock_webhook


@pytest.fixture
def service() -> WebhookService:
    return WebhookService(_mock_db())


@pytest.fixture
def webhook() -> TenantWebhook:
    return _mock_webhook()


@pytest.fixture
def delivery(webhook: TenantWebhook) -> WebhookDelivery:
    return WebhookDelivery(
        id=uuid4(),
        webhook_id=webhook.id,
        event_type=WebhookEventType.SUBSCRIPTION_APPROVED.value,
        payload={"data": {"subscription_id": "sub-1"}},
        status="pending",
        attempt_count=0,
        max_attempts=MAX_RETRY_ATTEMPTS,
    )


@pytest.fixture
def post() -> Iterator[AsyncMock]:
    with patch.object(httpx.AsyncClient, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = httpx.Response(200, text="accepted")
        yield mock_post


@pytest.fixture
def retry_sleep(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    sleep = AsyncMock()
    monkeypatch.setattr(webhook_service, "asyncio", SimpleNamespace(sleep=sleep))
    return sleep


class TestDeliverWebhook:
    async def test_succeeds_on_first_attempt(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
    ) -> None:
        await service._deliver_webhook(webhook, delivery)

        post.assert_awaited_once()
        assert delivery.status == "success"
        assert delivery.attempt_count == 1
        assert delivery.delivered_at is not None
        assert delivery.next_retry_at is None
        assert delivery.response_status_code == 200
        assert delivery.response_body == "accepted"
        retry_sleep.assert_not_called()
        service.db.commit.assert_awaited_once()

    @pytest.mark.parametrize(
        "secret", [pytest.param(None, id="unsigned"), pytest.param("test-signing-key", id="signed")]
    )
    async def test_sends_request_headers(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
        secret: str | None,
    ) -> None:
        webhook.secret = secret
        webhook.headers = {"X-Custom-Header": "custom-value"}

        await service._deliver_webhook(webhook, delivery)

        expected_headers = {
            "Content-Type": "application/json",
            "User-Agent": "STOA-Webhook/1.0",
            "X-Webhook-Event": delivery.event_type,
            "X-Webhook-Delivery": str(delivery.id),
            "X-Custom-Header": "custom-value",
        }
        if secret is not None:
            expected_headers["X-Webhook-Signature"] = service._generate_signature(secret, delivery.payload)
        post.assert_awaited_once_with(webhook.url, json=delivery.payload, headers=expected_headers)
        retry_sleep.assert_not_called()

    async def test_retries_http_error_then_succeeds(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
    ) -> None:
        post.side_effect = [httpx.Response(500, text="try again"), httpx.Response(200, text="accepted")]
        committed: list[tuple[str, int, datetime | None, str | None]] = []

        def capture_commit() -> None:
            committed.append((delivery.status, delivery.attempt_count, delivery.next_retry_at, delivery.error_message))

        service.db.commit.side_effect = capture_commit

        await service._deliver_webhook(webhook, delivery)

        assert post.await_count == 2
        retry_sleep.assert_awaited_once_with(RETRY_DELAYS[0])
        retry, success = committed
        status, attempt, next_retry_at, error = retry
        assert (status, attempt, error) == ("retrying", 1, "HTTP 500: try again")
        assert next_retry_at is not None
        assert success[:3] == ("success", 2, None)
        assert delivery.status == "success"
        assert delivery.attempt_count == 2
        assert delivery.delivered_at is not None
        assert delivery.next_retry_at is None

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="A successful automatic retry retains the previous attempt's error message",
    )
    async def test_successful_retry_clears_previous_error(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
    ) -> None:
        post.side_effect = [httpx.Response(500, text="try again"), httpx.Response(200, text="accepted")]

        await service._deliver_webhook(webhook, delivery)

        assert delivery.status == "success"
        assert delivery.error_message is None

    @pytest.mark.parametrize(
        ("exception", "expected_prefix"),
        [
            pytest.param(httpx.TimeoutException("timed out"), "Timeout:", id="timeout"),
            pytest.param(httpx.ConnectError("connection refused"), "Request error:", id="connect-error"),
            pytest.param(Exception("unexpected failure"), "Unexpected error:", id="unexpected-error"),
        ],
    )
    async def test_records_exception(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
        exception: Exception,
        expected_prefix: str,
    ) -> None:
        delivery.max_attempts = 1
        post.side_effect = exception

        await service._deliver_webhook(webhook, delivery)

        post.assert_awaited_once()
        assert delivery.status == "failed"
        assert delivery.attempt_count == 1
        assert delivery.error_message == f"{expected_prefix} {exception}"
        retry_sleep.assert_not_called()
        service.db.commit.assert_awaited_once()

    async def test_fails_when_all_attempts_are_exhausted(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
    ) -> None:
        post.return_value = httpx.Response(503, text="unavailable")
        committed_statuses: list[str] = []

        def capture_commit() -> None:
            committed_statuses.append(delivery.status)

        service.db.commit.side_effect = capture_commit

        await service._deliver_webhook(webhook, delivery)

        assert delivery.status == "failed"
        assert delivery.attempt_count == delivery.max_attempts
        assert delivery.next_retry_at is None
        assert delivery.delivered_at is None
        assert delivery.error_message == "HTTP 503: unavailable"
        assert post.await_count == delivery.max_attempts
        assert retry_sleep.await_args_list == [call(delay) for delay in RETRY_DELAYS[: delivery.max_attempts - 1]]
        assert committed_statuses == ["retrying"] * (delivery.max_attempts - 1) + ["failed"]

    async def test_truncates_http_response_body_and_error_message(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
    ) -> None:
        body = "a" * 500 + "b" * 1500 + "trailing text"
        delivery.max_attempts = 1
        post.return_value = httpx.Response(500, text=body)

        await service._deliver_webhook(webhook, delivery)

        post.assert_awaited_once()
        retry_sleep.assert_not_called()
        assert delivery.response_status_code == 500
        assert delivery.response_body == body[:2000]
        assert delivery.error_message == f"HTTP 500: {body[:500]}"

    async def test_fails_without_retry_when_max_attempts_is_one(
        self,
        service: WebhookService,
        webhook: TenantWebhook,
        delivery: WebhookDelivery,
        post: AsyncMock,
        retry_sleep: AsyncMock,
    ) -> None:
        delivery.max_attempts = 1
        post.return_value = httpx.Response(500, text="server error")

        await service._deliver_webhook(webhook, delivery)

        post.assert_awaited_once()
        retry_sleep.assert_not_called()
        assert delivery.status == "failed"
        assert delivery.attempt_count == 1
        assert delivery.next_retry_at is None
        service.db.commit.assert_awaited_once()
