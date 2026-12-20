"""Kafka send can block on metadata before an acknowledgment future exists."""

from threading import get_ident
from unittest.mock import MagicMock

import pytest
from kafka.errors import KafkaTimeoutError

from src.config import settings
from src.services.kafka_service import KafkaService


@pytest.mark.asyncio
async def test_publish_offloads_send_and_propagates_metadata_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "KAFKA_ENABLED", True)
    loop_thread = get_ident()
    error = KafkaTimeoutError("metadata timed out")

    def send(topic, *, value, key):
        assert get_ident() != loop_thread, "Kafka send ran on the event loop"
        raise error

    service = KafkaService()
    producer = MagicMock()
    producer.send.side_effect = send
    service._producer = producer

    with pytest.raises(KafkaTimeoutError) as exc:
        await service.publish("topic", "event-type", "acme", {})

    assert exc.value is error
    producer.send.assert_called_once()
