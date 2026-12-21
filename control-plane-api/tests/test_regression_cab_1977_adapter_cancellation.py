# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import asyncio
from unittest.mock import Mock

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import REGISTRY

from src.adapters import GatewayAdapterInterface
from src.adapters.metrics import InstrumentedAdapter


def _counts(gateway_type: str, operation: str) -> dict[str, float]:
    def sample(name: str, **labels: str) -> float:
        return REGISTRY.get_sample_value(f"stoa_adapter_{name}", {"gateway_type": gateway_type, **labels}) or 0.0

    counts = {
        "duration": sample("operation_duration_seconds_count", operation=operation),
        "health_latency": sample("health_check_latency_seconds_count"),
    }
    for status in ("success", "error", "timeout"):
        counts[f"operations_{status}"] = sample("operations_total", operation=operation, status=status)
        counts[f"health_{status}"] = sample("health_checks_total", status=status)
    return counts


async def test_regression_cab_1977_cancelled_health_check_is_not_counted_as_success() -> None:
    gateway_type = "cab_3183_cancelled_health_check"
    cancellation = asyncio.CancelledError()
    inner = Mock(spec=GatewayAdapterInterface, _config={})
    inner.health_check.side_effect = cancellation
    adapter = InstrumentedAdapter(inner, gateway_type)
    expected = _counts(gateway_type, "health_check")

    with pytest.raises(asyncio.CancelledError) as caught:
        await adapter.health_check()

    assert caught.value is cancellation
    for key in ("operations_error", "health_error", "duration", "health_latency"):
        expected[key] += 1
    assert _counts(gateway_type, "health_check") == expected


async def test_cancelled_connect_records_error_and_preserves_span(monkeypatch: pytest.MonkeyPatch) -> None:
    gateway_type = "cab_3183_cancelled_connect"
    inner = Mock(spec=GatewayAdapterInterface, _config={})
    inner.connect.side_effect = asyncio.CancelledError()
    adapter = InstrumentedAdapter(inner, gateway_type)
    expected = _counts(gateway_type, "connect")

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    try:
        with monkeypatch.context() as patch:
            patch.setattr(trace, "get_tracer", provider.get_tracer)
            with pytest.raises(asyncio.CancelledError):
                await adapter.connect()
        (span,) = exporter.get_finished_spans()
    finally:
        provider.shutdown()

    expected["operations_error"] += 1
    expected["duration"] += 1
    assert _counts(gateway_type, "connect") == expected
    assert span.instrumentation_scope.name == "stoa.adapter"
    assert span.name == "adapter.connect"
    assert span.attributes["adapter.gateway_type"] == gateway_type
    assert span.attributes["adapter.operation"] == "connect"
    assert span.attributes["adapter.status"] == "error"
    assert span.attributes["adapter.duration_ms"] >= 0
