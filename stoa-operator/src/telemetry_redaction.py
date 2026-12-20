"""Bounded log, status and retry messages; transport logs (URLs, ids) keep warnings only."""

import logging
from collections.abc import Callable

import httpx

_HTTPCORE = ("connection", "http11", "http2", "proxy", "socks")
for _name in ("src.cp_client", "httpx", *(f"httpcore.{part}" for part in _HTTPCORE)):
    logging.getLogger(_name).addFilter(lambda record: record.levelno >= logging.WARNING)


def log_failure(
    log: Callable[[str], None], action: str, exc: httpx.HTTPStatusError | httpx.RequestError
) -> str:
    """Only include the operation, HTTP status and exception class."""
    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "unavailable"
    message = f"{action} failed status={status} error={type(exc).__name__}"
    log(message)
    return message
