"""Tests for tracing_config module (CAB-1388)."""

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

from src.tracing_config import configure_tracing


class TestConfigureTracingDisabled:
    @pytest.mark.parametrize(
        "settings",
        [
            SimpleNamespace(),
            SimpleNamespace(LOG_TRACE_EXPORT_ENDPOINT=None),
            SimpleNamespace(LOG_TRACE_EXPORT_ENDPOINT=""),
        ],
        ids=["missing", "null", "empty"],
    )
    def test_returns_before_reading_rate_or_logging(self, settings: SimpleNamespace) -> None:
        with (
            patch("src.tracing_config.logger") as logger,
            patch("src.tracing_config.ParentBased") as sampler,
            patch("src.tracing_config.TracerProvider") as provider,
        ):
            assert configure_tracing(MagicMock(), settings) is None
            sampler.assert_not_called()
            provider.assert_not_called()
            assert not logger.mock_calls


def _make_otel_sys_modules() -> dict[str, MagicMock]:
    """Build sys.modules mocks for optional OTel packages not installed in dev."""
    mock_otlp_exporter_mod = MagicMock()
    mock_fastapi_instr_mod = MagicMock()
    mock_httpx_instr_mod = MagicMock()
    mock_sqla_instr_mod = MagicMock()
    return {
        "opentelemetry.exporter.otlp.proto.grpc.trace_exporter": mock_otlp_exporter_mod,
        "opentelemetry.exporter.otlp.proto.grpc": mock_otlp_exporter_mod,
        "opentelemetry.exporter.otlp.proto": mock_otlp_exporter_mod,
        "opentelemetry.exporter.otlp": mock_otlp_exporter_mod,
        "opentelemetry.exporter": mock_otlp_exporter_mod,
        "opentelemetry.instrumentation.fastapi": mock_fastapi_instr_mod,
        "opentelemetry.instrumentation.httpx": mock_httpx_instr_mod,
        "opentelemetry.instrumentation.sqlalchemy": mock_sqla_instr_mod,
    }


class TestConfigureTracingEnabled:
    @pytest.mark.parametrize(
        ("rate", "expected"),
        [(0.0, 0.0), (0.1, 0.1), (0.25, 0.25), (1.0, 1.0), ("0.25", 0.25), (-0.1, 0.0), (1.5, 1.0)],
    )
    def test_sets_tracer_provider_with_sampler(
        self, rate: float | str, expected: float, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.WARNING, logger="src.tracing_config")
        settings = SimpleNamespace(
            LOG_TRACE_EXPORT_ENDPOINT="http://otel-collector:4317",
            LOG_TRACE_SAMPLE_RATE=rate,
            VERSION="1.0.0",
            ENVIRONMENT="test",
        )
        with (
            patch.dict("sys.modules", _make_otel_sys_modules()),
            patch("src.tracing_config.TracerProvider") as provider,
            patch("src.tracing_config.BatchSpanProcessor"),
            patch("src.tracing_config.trace") as trace,
        ):
            configure_tracing(MagicMock(), settings)
            trace.set_tracer_provider.assert_called_once_with(provider.return_value)

        sampler = provider.call_args.kwargs["sampler"]
        assert isinstance(sampler, ParentBased)
        assert sampler.get_description() == ParentBased(TraceIdRatioBased(expected)).get_description()
        assert rate == settings.LOG_TRACE_SAMPLE_RATE

        if expected == float(rate):
            assert not caplog.messages
        else:
            (warning,) = caplog.records
            assert warning.levelname == "WARNING"
            assert "LOG_TRACE_SAMPLE_RATE" in warning.message
            assert str(rate) in warning.message
            assert str(expected) in warning.message

    def test_calls_instrument_app(self) -> None:
        mock_settings = MagicMock()
        mock_settings.LOG_TRACE_SAMPLE_RATE = 0.1
        mock_settings.LOG_TRACE_EXPORT_ENDPOINT = "http://otel-collector:4317"
        mock_settings.VERSION = "1.0.0"
        mock_settings.ENVIRONMENT = "test"

        mock_modules = _make_otel_sys_modules()
        mock_fastapi_instr = mock_modules["opentelemetry.instrumentation.fastapi"]
        mock_httpx_instr = mock_modules["opentelemetry.instrumentation.httpx"]
        mock_sqla_instr = mock_modules["opentelemetry.instrumentation.sqlalchemy"]

        with (
            patch.dict("sys.modules", mock_modules),
            patch("src.tracing_config.TracerProvider"),
            patch("src.tracing_config.BatchSpanProcessor"),
            patch("src.tracing_config.trace"),
        ):
            app = MagicMock()
            configure_tracing(app, mock_settings)
            mock_fastapi_instr.FastAPIInstrumentor.instrument_app.assert_called_once_with(app)
            mock_httpx_instr.HTTPXClientInstrumentor.return_value.instrument.assert_called_once()
            mock_sqla_instr.SQLAlchemyInstrumentor.return_value.instrument.assert_called_once()


class TestGetCurrentTraceId:
    def test_returns_none_when_no_active_span(self):
        from src.tracing_config import get_current_trace_id

        mock_ctx = MagicMock()
        mock_ctx.trace_id = 0

        mock_span = MagicMock()
        mock_span.get_span_context.return_value = mock_ctx

        with patch("src.tracing_config.trace") as mock_trace:
            mock_trace.get_current_span.return_value = mock_span
            result = get_current_trace_id()
            assert result is None

    def test_returns_none_when_context_is_none(self):
        from src.tracing_config import get_current_trace_id

        mock_span = MagicMock()
        mock_span.get_span_context.return_value = None

        with patch("src.tracing_config.trace") as mock_trace:
            mock_trace.get_current_span.return_value = mock_span
            result = get_current_trace_id()
            assert result is None

    def test_returns_hex_trace_id(self):
        from src.tracing_config import get_current_trace_id

        trace_id_int = 123456789012345678901234567890
        expected = format(trace_id_int, "032x")

        mock_ctx = MagicMock()
        mock_ctx.trace_id = trace_id_int

        mock_span = MagicMock()
        mock_span.get_span_context.return_value = mock_ctx

        with patch("src.tracing_config.trace") as mock_trace:
            mock_trace.get_current_span.return_value = mock_span
            result = get_current_trace_id()
            assert result == expected

    def test_returns_32_char_hex_string(self):
        from src.tracing_config import get_current_trace_id

        mock_ctx = MagicMock()
        mock_ctx.trace_id = 1

        mock_span = MagicMock()
        mock_span.get_span_context.return_value = mock_ctx

        with patch("src.tracing_config.trace") as mock_trace:
            mock_trace.get_current_span.return_value = mock_span
            result = get_current_trace_id()
            assert result is not None
            assert len(result) == 32


class TestShutdownTracing:
    def test_calls_shutdown_when_provider_has_it(self):
        from src.tracing_config import shutdown_tracing

        mock_provider = MagicMock()
        mock_provider.shutdown = MagicMock()

        with patch("src.tracing_config.trace") as mock_trace:
            mock_trace.get_tracer_provider.return_value = mock_provider
            shutdown_tracing()
            mock_provider.shutdown.assert_called_once()

    def test_noop_when_provider_has_no_shutdown(self):
        from src.tracing_config import shutdown_tracing

        mock_provider = object()  # Plain object — no shutdown method

        with patch("src.tracing_config.trace") as mock_trace:
            mock_trace.get_tracer_provider.return_value = mock_provider
            # Should not raise
            shutdown_tracing()
