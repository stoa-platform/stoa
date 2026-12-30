"""Batched bulk writer for gateway telemetry logs to OpenSearch.

Accumulates log entries in an in-memory buffer and flushes them
to OpenSearch in bulk when either:
- Buffer reaches BATCH_SIZE (500 entries), or
- FLUSH_INTERVAL (5 seconds) elapses since last flush.

Includes a circuit breaker that opens after MAX_FAILURES consecutive
OpenSearch errors (fail-open: logs are dropped, API keeps running).

See CAB-1682 for architectural context.
"""

import asyncio
import logging
import re
import time
from datetime import UTC, datetime

from prometheus_client import Counter, Gauge, Histogram

logger = logging.getLogger("stoa.telemetry.log_writer")

# --- Prometheus Metrics ---

TELEMETRY_BULK_WRITES = Counter(
    "stoa_telemetry_bulk_writes_total",
    "Total bulk write operations to OpenSearch",
    ["status"],
)

TELEMETRY_BULK_WRITE_DURATION = Histogram(
    "stoa_telemetry_bulk_write_duration_seconds",
    "Duration of bulk write operations",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

TELEMETRY_BUFFER_SIZE = Gauge(
    "stoa_telemetry_buffer_size",
    "Current number of entries in the log writer buffer",
)

TELEMETRY_CIRCUIT_BREAKER = Gauge(
    "stoa_telemetry_circuit_breaker_open",
    "1 if circuit breaker is open (OS unreachable), 0 if closed",
)

# --- Constants ---

BATCH_SIZE = 500
FLUSH_INTERVAL = 5.0  # seconds
SHUTDOWN_TIMEOUT = 2.0  # seconds, including any in-flight write
MAX_FAILURES = 5
RECOVERY_TIMEOUT = 30.0  # seconds
BACKPRESSURE_LIMIT = 10_000


def _index_part(value: object, max_length: int, fallback: str) -> str:
    """Return ``value`` when it can be part of an index name, else ``fallback``."""
    usable = isinstance(value, str) and len(value) <= max_length and re.fullmatch(r"[a-z0-9._-]+", value)
    return str(value) if usable else fallback


class LogWriter:
    """Batched, circuit-breaker-protected bulk writer to OpenSearch."""

    def __init__(self, os_client=None):
        self._client = os_client
        self._buffer: list[dict] = []
        self._lock = asyncio.Lock()
        self._consecutive_failures = 0
        self._circuit_open = False
        self._circuit_opened_at: float = 0.0
        self._flush_task: asyncio.Task | None = None
        self._running = False
        self._shutdown_pending: int | None = None
        self._shutdown_failed = False

    def set_client(self, client) -> None:
        self._client = client

    async def start(self) -> None:
        self._shutdown_pending = None
        self._shutdown_failed = False
        self._running = True
        self._flush_task = asyncio.create_task(self._periodic_flush())
        logger.info("LogWriter started (batch=%d, flush_interval=%.1fs)", BATCH_SIZE, FLUSH_INTERVAL)

    async def stop(self) -> None:
        if self._shutdown_pending is not None:
            return
        self._running = False
        # Count only acknowledged entries as delivered, including a batch already in flight.
        self._shutdown_pending = len(self._buffer)
        deadline = asyncio.get_running_loop().time() + SHUTDOWN_TIMEOUT
        drain = asyncio.create_task(self._drain(deadline))
        try:
            # A transport may take time to unwind cancellation. Do not wait for that cleanup.
            done, _ = await asyncio.wait({drain}, timeout=SHUTDOWN_TIMEOUT)
            if done:
                drain.result()
        finally:
            drain.cancel()
            if self._flush_task:
                self._flush_task.cancel()
            if self._shutdown_pending:
                logger.warning("LogWriter shutdown dropped %d unconfirmed entries", self._shutdown_pending)
            self._buffer = []
            TELEMETRY_BUFFER_SIZE.set(0)
        logger.info("LogWriter stopped")

    async def _drain(self, deadline: float) -> None:
        async with self._lock:
            while self._buffer and not self._shutdown_failed and asyncio.get_running_loop().time() < deadline:
                await self._do_flush()

    def buffer_count(self) -> int:
        return len(self._buffer)

    async def add(self, entries: list[dict]) -> bool:
        """Add log entries to the buffer. Refuse new entries during shutdown or at the buffer limit."""
        if self._shutdown_pending is not None:
            return False
        async with self._lock:
            if self._shutdown_pending is not None:
                return False
            if len(self._buffer) + len(entries) > BACKPRESSURE_LIMIT:
                logger.warning(
                    "Backpressure limit reached (%d + %d > %d), rejecting entries",
                    len(self._buffer),
                    len(entries),
                    BACKPRESSURE_LIMIT,
                )
                return False

            self._buffer.extend(entries)
            TELEMETRY_BUFFER_SIZE.set(len(self._buffer))

            if len(self._buffer) >= BATCH_SIZE:
                await self._do_flush()

        return True

    async def flush(self) -> None:
        async with self._lock:
            if self._shutdown_pending is None:
                await self._do_flush()

    async def _periodic_flush(self) -> None:
        while self._running:
            await asyncio.sleep(FLUSH_INTERVAL)
            try:
                async with self._lock:
                    if self._running and self._buffer:
                        await self._do_flush()
            except Exception as e:
                logger.error("Periodic flush error: %s", e)

    async def _do_flush(self) -> None:
        if not self._buffer:
            return

        if self._circuit_open:
            elapsed = time.monotonic() - self._circuit_opened_at
            if elapsed < RECOVERY_TIMEOUT:
                logger.debug("Circuit breaker open, dropping %d entries", len(self._buffer))
                self._buffer.clear()
                TELEMETRY_BUFFER_SIZE.set(0)
                return
            logger.info("Circuit breaker recovery attempt after %.1fs", elapsed)

        if not self._client:
            logger.warning("No OpenSearch client configured, dropping %d entries", len(self._buffer))
            self._buffer.clear()
            TELEMETRY_BUFFER_SIZE.set(0)
            return

        buffer = self._buffer
        batch = buffer[:BATCH_SIZE]
        start = time.perf_counter()

        try:
            body = self._build_bulk_body(batch)
            result = await self._client.bulk(body=body)
            if buffer is not self._buffer:  # Shutdown expired during this request.
                return

            duration = time.perf_counter() - start
            TELEMETRY_BULK_WRITE_DURATION.observe(duration)

            error_count = 0
            if result.get("errors"):
                # A partial response confirms only successful items present in the reply.
                results = (item.get("index", {}) for item in result.get("items", [])[: len(batch)])
                error_count = len(batch) - sum(
                    1 for action in results if "error" not in action and 200 <= action.get("status", 0) < 300
                )
                logger.warning("Bulk write partial failure: %d/%d errors", error_count, len(batch))
                TELEMETRY_BULK_WRITES.labels(status="partial_error").inc()
            else:
                TELEMETRY_BULK_WRITES.labels(status="success").inc()

            if self._shutdown_pending is not None:
                self._shutdown_pending -= len(batch) - error_count
                self._shutdown_failed = bool(result.get("errors"))
            self._buffer = self._buffer[len(batch) :]
            TELEMETRY_BUFFER_SIZE.set(len(self._buffer))
            self._consecutive_failures = 0

            if self._circuit_open:
                self._circuit_open = False
                TELEMETRY_CIRCUIT_BREAKER.set(0)
                logger.info("Circuit breaker closed — OpenSearch recovered")

        except Exception as e:
            if buffer is not self._buffer:
                return
            duration = time.perf_counter() - start
            TELEMETRY_BULK_WRITE_DURATION.observe(duration)
            TELEMETRY_BULK_WRITES.labels(status="error").inc()

            if self._shutdown_pending is not None:
                self._shutdown_failed = True
                return

            self._consecutive_failures += 1
            logger.error(
                "Bulk write failed (%d/%d consecutive): %s",
                self._consecutive_failures,
                MAX_FAILURES,
                e,
            )

            if self._consecutive_failures >= MAX_FAILURES and not self._circuit_open:
                self._circuit_open = True
                self._circuit_opened_at = time.monotonic()
                TELEMETRY_CIRCUIT_BREAKER.set(1)
                logger.error(
                    "Circuit breaker OPEN after %d consecutive failures — " "dropping logs for %.0fs",
                    MAX_FAILURES,
                    RECOVERY_TIMEOUT,
                )
                self._buffer.clear()
                TELEMETRY_BUFFER_SIZE.set(0)

    @staticmethod
    def _build_bulk_body(entries: list[dict]) -> str:
        import json

        lines = []
        for entry in entries:
            ts = entry.get("timestamp", datetime.now(UTC).isoformat())
            gateway_type = _index_part(entry.get("gateway_type"), 64, "unknown")
            tenant_id = _index_part(entry.get("tenant_id"), 128, "platform")

            date_str = ts.strftime("%Y.%m.%d") if isinstance(ts, datetime) else ts[:10].replace("-", ".")

            index_name = f"stoa-gw-{gateway_type}-{tenant_id}-{date_str}"
            lines.append(json.dumps({"index": {"_index": index_name}}))
            lines.append(json.dumps(entry))

        return "\n".join(lines) + "\n"


# Global instance
log_writer = LogWriter()
