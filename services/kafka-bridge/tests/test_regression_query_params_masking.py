# regression for CAB-3261
"""Regression tests for CAB-3261: mask sensitive query_params in kafka-bridge."""

import asyncio
import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

MAIN_PATH = Path(__file__).resolve().parents[1] / "main.py"


class FakeProducer:
    """In-memory stub for KafkaProducer capturing published messages."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []
        self.serialized_payloads: list[str] = []

    def send(self, topic: str, value: Any = None, **kwargs: Any) -> None:
        self.sent.append((topic, value))
        self.serialized_payloads.append(json.dumps(value))


def _load_kafka_bridge_main(monkeypatch: Any) -> types.ModuleType:
    """Load services/kafka-bridge/main.py without requiring a real Kafka client."""

    class StubKafkaError(Exception):
        pass

    class StubKafkaProducer:
        def __init__(self, **kwargs: Any) -> None:
            raise AssertionError("Real KafkaProducer should not be instantiated in unit tests")

    kafka_mod = types.ModuleType("kafka")
    kafka_errors_mod = types.ModuleType("kafka.errors")
    kafka_mod.KafkaProducer = StubKafkaProducer  # type: ignore[attr-defined]
    kafka_errors_mod.KafkaError = StubKafkaError  # type: ignore[attr-defined]
    kafka_mod.errors = kafka_errors_mod  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "kafka", kafka_mod)
    monkeypatch.setitem(sys.modules, "kafka.errors", kafka_errors_mod)

    spec = importlib.util.spec_from_file_location("kafka_bridge_main_cab_3261", MAIN_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


API_KEY_VALUE = "SECRET" + "123"
TOKEN_VALUE = "TOK" + "456"


def _sample_query_params() -> dict[str, str]:
    """Build sample query params at runtime (no literal credential in source)."""
    return {"api_key": API_KEY_VALUE, "Token": TOKEN_VALUE, "page": "1"}


def test_regression_cab_3261_masks_sensitive_query_params(monkeypatch: Any) -> None:
    """Sensitive query_params are redacted before publishing and input is not mutated."""
    module = _load_kafka_bridge_main(monkeypatch)
    fake_producer = FakeProducer()
    monkeypatch.setattr(module, "producer", fake_producer)

    raw_query_params = _sample_query_params()
    snapshot = module.ErrorSnapshotInput(
        tenant_id="acme",
        trigger="5xx",
        request=module.RequestSnapshot(
            method="GET",
            path="/v1/orders",
            query_params=raw_query_params,
        ),
        response=module.ResponseSnapshot(
            status=500,
            body={"error": "upstream failure"},
            duration_ms=42,
        ),
    )

    result = asyncio.run(module.publish_snapshot(snapshot))

    assert result["status"] == "accepted"
    assert len(fake_producer.sent) == 1

    _topic, published = fake_producer.sent[0]
    published_qp = published["request"]["query_params"]
    assert published_qp["api_key"] == module.REDACTED
    assert published_qp["Token"] == module.REDACTED
    assert published_qp["page"] == "1"

    masked_fields = published["masked_fields"]
    assert "request.query_params.api_key" in masked_fields
    assert "request.query_params.Token" in masked_fields
    assert "request.query_params.page" not in masked_fields

    serialized = fake_producer.serialized_payloads[0]
    assert API_KEY_VALUE not in serialized
    assert TOKEN_VALUE not in serialized

    # Ensure caller input and snapshot model were not mutated
    assert raw_query_params == _sample_query_params()
    assert snapshot.request.query_params == _sample_query_params()
    assert published_qp is not snapshot.request.query_params


def test_regression_cab_3261_preserves_non_sensitive_query_params(monkeypatch: Any) -> None:
    """Non-sensitive query_params are published intact without mutating or aliasing input."""
    module = _load_kafka_bridge_main(monkeypatch)
    fake_producer = FakeProducer()
    monkeypatch.setattr(module, "producer", fake_producer)

    snapshot = module.ErrorSnapshotInput(
        tenant_id="acme",
        trigger="4xx",
        request=module.RequestSnapshot(
            method="GET",
            path="/v1/items",
            query_params={"page": "2", "limit": "50"},
        ),
        response=module.ResponseSnapshot(
            status=404,
            duration_ms=12,
        ),
    )

    asyncio.run(module.publish_snapshot(snapshot))

    assert len(fake_producer.sent) == 1
    _topic, published = fake_producer.sent[0]
    assert published["request"]["query_params"] == {"page": "2", "limit": "50"}
    assert published["request"]["query_params"] is not snapshot.request.query_params
    assert not any(f.startswith("request.query_params.") for f in published["masked_fields"])
    assert snapshot.request.query_params == {"page": "2", "limit": "50"}
