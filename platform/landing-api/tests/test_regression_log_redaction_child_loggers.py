"""Regression tests for CAB-3230: log redaction on child loggers and all handlers."""

import logging

import pytest

from control_plane.redaction import install_log_redaction


def test_regression_cab_3230_child_logger_redacts_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Secrets logged on child loggers must be redacted via the LogRecord factory."""
    original_factory = logging.getLogRecordFactory()
    try:
        logging.setLogRecordFactory(logging.LogRecord)
        install_log_redaction()

        synthetic_key = "stoa_sk_" + "0123456789abcdef"
        logger = logging.getLogger("control_plane.api.v1.welcome")

        with caplog.at_level(logging.INFO, logger="control_plane.api.v1.welcome"):
            logger.info("GET /welcome/test-secret-token api_key=%s", synthetic_key)

        assert "test-secret-token" not in caplog.text
        assert synthetic_key not in caplog.text
        assert "/welcome/[redacted]" in caplog.text
        assert "stoa_sk_[redacted]" in caplog.text
    finally:
        logging.setLogRecordFactory(original_factory)


def test_regression_cab_3230_install_log_redaction_is_idempotent() -> None:
    """Calling install_log_redaction repeatedly must not double-wrap the factory."""
    original_factory = logging.getLogRecordFactory()
    try:
        logging.setLogRecordFactory(logging.LogRecord)
        install_log_redaction()
        first_factory = logging.getLogRecordFactory()

        assert first_factory is not logging.LogRecord
        assert getattr(first_factory, "_stoa_redacting", False) is True

        install_log_redaction()
        second_factory = logging.getLogRecordFactory()

        assert second_factory is first_factory
    finally:
        logging.setLogRecordFactory(original_factory)
