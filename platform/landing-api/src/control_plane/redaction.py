"""Redact secrets from logs and stored event metadata.

The raw API key and invite token must never be written to logs or returned
from list responses. This module is the single scrubber for both paths.
"""

import logging
import re
from typing import Any

_API_KEY = re.compile(r"stoa_sk_[0-9a-fA-F]{8,}")
_BEARER = re.compile(r"(?i)(bearer\s+)\S+")
_WELCOME = re.compile(r"(/welcome/)[^/\s\"']+")

_SENSITIVE_KEYS = frozenset(
    {
        "token",
        "api_key",
        "apikey",
        "authorization",
        "password",
        "secret",
        "access_token",
        "refresh_token",
    }
)


def scrub_text(value: str) -> str:
    """Remove API keys, bearer tokens, and welcome tokens from a string."""
    value = _API_KEY.sub("stoa_sk_[redacted]", value)
    value = _BEARER.sub(r"\1[redacted]", value)
    value = _WELCOME.sub(r"\1[redacted]", value)
    return value


def _scrub_value(value: Any) -> Any:
    """Recursively scrub nested containers and strings without mutating input."""
    if isinstance(value, dict):
        return _scrub_dict(value)
    if isinstance(value, list):
        return [_scrub_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(item) for item in value)
    if isinstance(value, str):
        return scrub_text(value)
    return value


def _scrub_dict(mapping: dict[Any, Any]) -> dict[Any, Any]:
    """Return a recursively scrubbed copy of a dictionary."""
    cleaned: dict[Any, Any] = {}
    for key, value in mapping.items():
        if str(key).lower() in _SENSITIVE_KEYS:
            continue
        if isinstance(value, str):
            if "stoa_sk_" in value or "/welcome/" in value:
                continue
            cleaned[key] = scrub_text(value)
            continue
        cleaned[key] = _scrub_value(value)
    return cleaned


def scrub_metadata(metadata: dict | None) -> dict:
    """Drop secret fields before they are stored or listed."""
    if not metadata:
        return {}
    return _scrub_dict(metadata)


class SecretRedactionFilter(logging.Filter):
    """Logging filter that strips credentials from messages and arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = scrub_text(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                scrub_text(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                key: scrub_text(val) if isinstance(val, str) else val
                for key, val in record.args.items()
            }
        return True


def install_log_redaction() -> None:
    """Attach the redaction filter to process loggers, including access logs."""
    redactor = SecretRedactionFilter()
    names = ("uvicorn", "uvicorn.access", "uvicorn.error", "control_plane")
    loggers = [logging.getLogger(), *(logging.getLogger(name) for name in names)]
    for target in loggers:
        if not any(isinstance(existing, SecretRedactionFilter) for existing in target.filters):
            target.addFilter(redactor)

    previous = logging.getLogRecordFactory()
    if getattr(previous, "_stoa_redacting", False):
        return

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        redactor.filter(record)
        return record

    factory._stoa_redacting = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)
