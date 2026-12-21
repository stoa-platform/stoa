"""Regression tests for CAB-3213: partial routing fallback in kafka-bridge."""

import asyncio
import importlib.util
import sys
import types
from pathlib import Path


def _load_kafka_bridge_main():
    """Load services/kafka-bridge/main.py without requiring kafka-python."""
    try:
        import kafka  # noqa: F401
        import kafka.errors  # noqa: F401
    except ImportError:
        kafka_mod = types.ModuleType("kafka")
        kafka_errors_mod = types.ModuleType("kafka.errors")

        class _StubKafkaError(Exception):
            pass

        class _StubKafkaProducer:
            def __init__(self, *args, **kwargs):
                pass

            def send(self, *args, **kwargs):
                return None

            def close(self):
                return None

        kafka_errors_mod.KafkaError = _StubKafkaError
        kafka_mod.KafkaProducer = _StubKafkaProducer
        kafka_mod.errors = kafka_errors_mod
        sys.modules["kafka"] = kafka_mod
        sys.modules["kafka.errors"] = kafka_errors_mod

    module_name = "kafka_bridge_main"
    if module_name in sys.modules:
        return sys.modules[module_name]

    main_path = Path(__file__).resolve().parent / "main.py"
    spec = importlib.util.spec_from_file_location(module_name, main_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


main_mod = _load_kafka_bridge_main()


class _FakeProducer:
    def __init__(self):
        self.sent: list[tuple[str, dict]] = []

    def send(self, topic: str, value: dict):
        self.sent.append((topic, value))
        return None


def _base_snapshot_kwargs() -> dict:
    return {
        "tenant_id": "tenant-acme",
        "trigger": "5xx",
        "request": main_mod.RequestSnapshot(method="GET", path="/orders"),
        "response": main_mod.ResponseSnapshot(status=502, duration_ms=42),
    }


def test_regression_cab_3213_partial_routing_keeps_root_api_metadata(monkeypatch):
    """When routing only sets route, api_name and api_version fall back to root."""
    fake_producer = _FakeProducer()
    monkeypatch.setattr(main_mod, "producer", fake_producer)

    snapshot = main_mod.ErrorSnapshotInput(
        **_base_snapshot_kwargs(),
        api_name="Orders",
        api_version="v1",
        routing=main_mod.RoutingInfo(route="/v1/orders"),
    )

    result = asyncio.run(main_mod.publish_snapshot(snapshot))

    assert result["status"] == "accepted"
    assert len(fake_producer.sent) == 1
    _, published = fake_producer.sent[0]
    assert published["routing"] == {
        "api_name": "Orders",
        "api_version": "v1",
        "route": "/v1/orders",
        "backend_url": None,
    }


def test_regression_cab_3213_explicit_routing_takes_priority_over_root(monkeypatch):
    """Explicit api_name and api_version in routing override root values."""
    fake_producer = _FakeProducer()
    monkeypatch.setattr(main_mod, "producer", fake_producer)

    snapshot = main_mod.ErrorSnapshotInput(
        **_base_snapshot_kwargs(),
        api_name="Orders",
        api_version="v1",
        routing=main_mod.RoutingInfo(
            api_name="OrdersRouting",
            api_version="v2",
            route="/v2/orders",
            backend_url="http://orders-v2.internal:8080",
        ),
    )

    result = asyncio.run(main_mod.publish_snapshot(snapshot))

    assert result["status"] == "accepted"
    assert len(fake_producer.sent) == 1
    _, published = fake_producer.sent[0]
    assert published["routing"] == {
        "api_name": "OrdersRouting",
        "api_version": "v2",
        "route": "/v2/orders",
        "backend_url": "http://orders-v2.internal:8080",
    }


def test_regression_cab_3213_partial_routing_override_merges_with_root(monkeypatch):
    """Setting only api_name in routing keeps root api_version (and vice versa)."""
    fake_producer = _FakeProducer()
    monkeypatch.setattr(main_mod, "producer", fake_producer)

    snapshot = main_mod.ErrorSnapshotInput(
        **_base_snapshot_kwargs(),
        api_name="Orders",
        api_version="v1",
        routing=main_mod.RoutingInfo(api_name="OrdersOverride", route="/orders"),
    )

    asyncio.run(main_mod.publish_snapshot(snapshot))

    assert len(fake_producer.sent) == 1
    _, published = fake_producer.sent[0]
    assert published["routing"] == {
        "api_name": "OrdersOverride",
        "api_version": "v1",
        "route": "/orders",
        "backend_url": None,
    }


def test_regression_cab_3213_no_routing_keeps_root_behavior(monkeypatch):
    """Without routing, api_name and api_version come from root and route/backend_url are None."""
    fake_producer = _FakeProducer()
    monkeypatch.setattr(main_mod, "producer", fake_producer)

    snapshot = main_mod.ErrorSnapshotInput(
        **_base_snapshot_kwargs(),
        api_name="Orders",
        api_version="v1",
        routing=None,
    )

    result = asyncio.run(main_mod.publish_snapshot(snapshot))

    assert result["status"] == "accepted"
    assert len(fake_producer.sent) == 1
    _, published = fake_producer.sent[0]
    assert published["routing"] == {
        "api_name": "Orders",
        "api_version": "v1",
        "route": None,
        "backend_url": None,
    }
