# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-1977 / CAB-3282: verify sampling decisions made by the configured SDK provider."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from opentelemetry.context import Context
from opentelemetry.sdk.trace.sampling import Decision, Sampler, TraceIdRatioBased
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from src.config import Settings
from src.tracing_config import configure_tracing

# Spread the low 64 bits across the sampling range, including between 10% and 25%.
TRACE_IDS = (1, 1 << 60, 1 << 61, 1 << 62, (1 << 64) - 1)


def _configured_sampler(rate: float) -> Sampler:
    settings = SimpleNamespace(
        LOG_TRACE_EXPORT_ENDPOINT="http://otel-collector:4317",
        LOG_TRACE_SAMPLE_RATE=rate,
        VERSION="test",
        ENVIRONMENT="test",
    )
    with (
        patch("src.tracing_config.trace.set_tracer_provider") as register,
        patch("src.tracing_config.BatchSpanProcessor"),
        patch("opentelemetry.exporter.otlp.proto.grpc.trace_exporter.OTLPSpanExporter"),
        patch("opentelemetry.instrumentation.fastapi.FastAPIInstrumentor"),
        patch("opentelemetry.instrumentation.httpx.HTTPXClientInstrumentor"),
        patch("opentelemetry.instrumentation.sqlalchemy.SQLAlchemyInstrumentor"),
    ):
        configure_tracing(MagicMock(), settings)
        provider = register.call_args.args[0]
        provider.shutdown()
        return provider.sampler


@pytest.mark.parametrize(
    ("rate", "expected"),
    [(Settings.model_fields["LOG_TRACE_SAMPLE_RATE"].default, 0.1), (0.25, 0.25)],
    ids=["default", "custom"],
)
def test_root_sampling_matches_sdk(rate: float, expected: float) -> None:
    assert rate == expected
    sampler = _configured_sampler(rate)
    reference = TraceIdRatioBased(expected)
    for trace_id in TRACE_IDS:
        actual = sampler.should_sample(Context(), trace_id, "root")
        assert actual.decision == reference.should_sample(Context(), trace_id, "root").decision


@pytest.mark.parametrize(
    ("rate", "decision", "warns"),
    [
        (0.0, Decision.DROP, False),
        (1.0, Decision.RECORD_AND_SAMPLE, False),
        (-0.1, Decision.DROP, True),
        (1.5, Decision.RECORD_AND_SAMPLE, True),
    ],
)
def test_root_sampling_limits(rate: float, decision: Decision, warns: bool, caplog: pytest.LogCaptureFixture) -> None:
    sampler = _configured_sampler(rate)
    assert ("LOG_TRACE_SAMPLE_RATE" in caplog.text) is warns
    for trace_id in TRACE_IDS:
        assert sampler.should_sample(Context(), trace_id, "root").decision == decision


@pytest.mark.parametrize(
    ("flags", "rate", "decision"), [("01", 0.0, Decision.RECORD_AND_SAMPLE), ("00", 1.0, Decision.DROP)]
)
def test_remote_parent_overrides_rate(flags: str, rate: float, decision: Decision) -> None:
    trace_id = 123
    traceparent = f"00-{trace_id:032x}-0123456789abcdef-{flags}"
    parent = TraceContextTextMapPropagator().extract({"traceparent": traceparent})
    sampler = _configured_sampler(rate)
    assert sampler.should_sample(parent, trace_id, "child").decision == decision


@pytest.mark.parametrize("endpoint", [None, ""])
def test_disabled_tracing_ignores_invalid_rate(endpoint: str | None, caplog: pytest.LogCaptureFixture) -> None:
    settings = SimpleNamespace(LOG_TRACE_EXPORT_ENDPOINT=endpoint, LOG_TRACE_SAMPLE_RATE=-0.1)
    with patch("src.tracing_config.trace.set_tracer_provider") as register:
        configure_tracing(MagicMock(), settings)
        register.assert_not_called()
    assert not caplog.messages
