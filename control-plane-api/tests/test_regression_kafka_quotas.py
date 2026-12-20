"""Regression tests for Kafka quota management."""

import pytest
from httpx import AsyncClient, MockTransport, Request, Response

from src.services.kafka_quotas import KafkaQuotaService
from tests.test_kafka_quotas import _MOCK_ADMIN_URL, _resp


@pytest.mark.asyncio
async def test_regression_cab_2819_health_check_returns_false_on_503(monkeypatch: pytest.MonkeyPatch) -> None:
    service = KafkaQuotaService(admin_url=_MOCK_ADMIN_URL)
    monkeypatch.setattr("src.services.kafka_quotas.settings.KAFKA_ENABLED", True)
    requests: list[Request] = []

    def handle_request(request: Request) -> Response:
        requests.append(request)
        return _resp(503)

    transport = MockTransport(handle_request)
    monkeypatch.setattr("httpx.AsyncClient", lambda **kwargs: AsyncClient(transport=transport, **kwargs))

    assert await service.health_check() is False
    assert [(request.method, str(request.url)) for request in requests] == [
        ("GET", f"{_MOCK_ADMIN_URL}/v1/status/ready")
    ]
