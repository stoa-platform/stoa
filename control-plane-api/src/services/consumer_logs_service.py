"""
Consumer Logs Service (CAB-793)
Orchestrates Loki queries + PII masking for self-service logs.
"""

import csv
import io
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from ..core.pii import PIIMasker
from ..schemas.logs import (
    LogEntryResponse,
    LogQueryParams,
    LogQueryResponse,
    LogStatus,
)
from ..services.loki_client import LokiClient, loki_client as default_loki_client

MAX_TIME_RANGE_HOURS = 24
DEFAULT_LOOKBACK_HOURS = 1
MAX_PAGINATION_WINDOW = 10_000


def _as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_time_range(start_time: datetime | None, end_time: datetime) -> tuple[datetime, datetime]:
    end = _as_utc(end_time)
    start = _as_utc(start_time) if start_time is not None else end - timedelta(hours=DEFAULT_LOOKBACK_HOURS)
    if start > end:
        raise HTTPException(status_code=422, detail="start_time must be before or equal to end_time")

    max_range = timedelta(hours=MAX_TIME_RANGE_HOURS)
    if end - start > max_range:
        start = end - max_range
    return start, end


class ConsumerLogsService:
    """Service for consumer self-service log access."""

    def __init__(
        self,
        loki: LokiClient,
        pii_masker: PIIMasker,
    ):
        self._loki = loki
        self._pii_masker = pii_masker

    async def _recent_calls(self, **filters: Any) -> list[dict[str, Any]]:
        try:
            return await self._loki.get_recent_calls(**filters)
        except ConnectionError as exc:
            raise HTTPException(status_code=503, detail="Call logs are unavailable") from exc

    async def query_logs(
        self,
        user_id: str,
        tenant_id: str,
        params: LogQueryParams,
    ) -> LogQueryResponse:
        t0 = time.monotonic()

        start_time, end_time = _normalize_time_range(params.start_time, params.end_time or datetime.now(UTC))

        if params.offset + params.limit > MAX_PAGINATION_WINDOW:
            raise HTTPException(status_code=422, detail=f"offset + limit must not exceed {MAX_PAGINATION_WINDOW}")

        status_filter = None
        if params.status and params.status != LogStatus.ALL:
            status_filter = params.status

        raw_logs = await self._recent_calls(
            user_id=user_id,
            tenant_id=tenant_id,
            tool_id=params.tool_id,
            status=status_filter,
            from_date=start_time,
            to_date=end_time,
            limit=min(params.offset + params.limit + 1, MAX_PAGINATION_WINDOW + 1),
            search=params.search,
            level=params.level,
        )

        total = len(raw_logs)
        raw_logs = raw_logs[params.offset :]
        has_more = len(raw_logs) > params.limit
        if has_more:
            raw_logs = raw_logs[: params.limit]

        masked_logs = [LogEntryResponse(**self._mask_entry(entry)) for entry in raw_logs]

        query_time_ms = (time.monotonic() - t0) * 1000

        return LogQueryResponse(
            logs=masked_logs,
            total=total,
            limit=params.limit,
            offset=params.offset,
            has_more=has_more,
            query_time_ms=round(query_time_ms, 2),
            time_range_start=start_time,
            time_range_end=end_time,
        )

    async def export_csv(
        self,
        user_id: str,
        tenant_id: str,
        start_time: datetime,
        end_time: datetime,
        tool_id: str | None = None,
        status: str | None = None,
    ) -> str:
        start_time, end_time = _normalize_time_range(start_time, end_time)

        raw_logs = await self._recent_calls(
            user_id=user_id,
            tenant_id=tenant_id,
            tool_id=tool_id,
            status=status,
            from_date=start_time,
            to_date=end_time,
            limit=MAX_PAGINATION_WINDOW,
        )

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "timestamp",
                "request_id",
                "tool_id",
                "tool_name",
                "status",
                "latency_ms",
                "error_message",
            ]
        )

        for entry in raw_logs:
            masked = self._mask_entry(entry)
            writer.writerow(
                [
                    masked.get("timestamp", ""),
                    masked.get("request_id", ""),
                    masked.get("tool_id", ""),
                    masked.get("tool_name", ""),
                    masked.get("status", ""),
                    masked.get("duration_ms", ""),
                    masked.get("error_message", ""),
                ]
            )

        return output.getvalue()

    def _mask_entry(self, entry: dict) -> dict:
        """Apply PII masking and normalize keys for LogEntryResponse."""
        masked = self._pii_masker.mask_dict(entry)
        # Map LokiClient field names to LogEntryResponse field names
        return {
            "timestamp": masked.get("timestamp"),
            "request_id": masked.get("id", ""),
            "tool_id": masked.get("tool_id"),
            "tool_name": masked.get("tool_name"),
            "status": masked.get("status", "unknown"),
            "duration_ms": masked.get("latency_ms"),
            "error_message": masked.get("error_message"),
        }


# Convenience factory
def get_consumer_logs_service(tenant_id: str) -> ConsumerLogsService:
    pii_masker = PIIMasker.for_tenant(tenant_id)
    return ConsumerLogsService(default_loki_client, pii_masker)
