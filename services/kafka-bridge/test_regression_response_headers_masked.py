"""Regression tests for CAB-3247: mask sensitive response headers in kafka-bridge."""

import importlib.util
import sys
import types
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

MAIN_PATH = Path(__file__).resolve().parent / "main.py"


class FakeProducer:
    """In-memory stub for KafkaProducer capturing published messages."""

    def __init__(self, **kwargs: Any) -> None:
        self.config = kwargs
        self.sent: list[tuple[str, Any]] = []
        self.closed = False

    def send(self, topic: str, value: Any = None, **kwargs: Any) -> None:
        self.sent.append((topic, value))

    def close(self) -> None:
        self.closed = True


def _load_kafka_bridge_main(monkeypatch: Any) -> tuple[types.ModuleType, list[FakeProducer]]:
    """Load services/kafka-bridge/main.py with a stub kafka module."""
    created_producers: list[FakeProducer] = []

    class StubKafkaError(Exception):
        pass

    class StubKafkaProducer(FakeProducer):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            created_producers.append(self)

    kafka_mod = types.ModuleType("kafka")
    kafka_errors_mod = types.ModuleType("kafka.errors")
    kafka_mod.KafkaProducer = StubKafkaProducer  # type: ignore[attr-defined]
    kafka_errors_mod.KafkaError = StubKafkaError  # type: ignore[attr-defined]
    kafka_mod.errors = kafka_errors_mod  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "kafka", kafka_mod)
    monkeypatch.setitem(sys.modules, "kafka.errors", kafka_errors_mod)

    spec = importlib.util.spec_from_file_location("kafka_bridge_main_cab_3247", MAIN_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, created_producers


def test_regression_cab_3247_response_headers_masked(monkeypatch: Any) -> None:
    """Sensitive response headers are redacted before publishing snapshots to Kafka."""
    module, created_producers = _load_kafka_bridge_main(monkeypatch)

    payload = {
        "tenant_id": "acme",
        "trigger": "5xx",
        "request": {
            "method": "GET",
            "path": "/v1/orders",
            "headers": {"Accept": "application/json"},
        },
        "response": {
            "status": 500,
            "headers": {
                "Set-Cookie": "s=1",
                "Authorization": "Bearer x",
                "Content-Type": "application/json",
            },
            "body": {"error": "upstream failure"},
            "duration_ms": 42,
        },
    }

    with TestClient(module.app) as client:
        response = client.post("/snapshots", json=payload)

    assert response.status_code == 202
    assert len(created_producers) == 1
    producer = created_producers[0]
    assert len(producer.sent) == 1

    _topic, published = producer.sent[0]
    response_headers = published["response"]["headers"]
    assert response_headers["Set-Cookie"] == "[REDACTED]"
    assert response_headers["Authorization"] == "[REDACTED]"
    assert response_headers["Content-Type"] == "application/json"

    masked_fields = published["masked_fields"]
    assert "headers.Set-Cookie" in masked_fields
    assert "headers.Authorization" in masked_fields
    assert "headers.Content-Type" not in masked_fields


def test_regression_cab_3247_set_cookie_in_sensitive_headers(monkeypatch: Any) -> None:
    """SENSITIVE_HEADERS includes set-cookie and masks it case-insensitively."""
    module, _ = _load_kafka_bridge_main(monkeypatch)

    assert "set-cookie" in module.SENSITIVE_HEADERS

    masked, fields = module.mask_headers(
        {
            "set-cookie": "session=abc",
            "Content-Type": "application/json",
        }
    )
    assert masked["set-cookie"] == "[REDACTED]"
    assert masked["Content-Type"] == "application/json"
    assert fields == ["headers.set-cookie"]
