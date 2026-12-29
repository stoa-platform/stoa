"""Loki client for LogQL queries (CAB-840)

Provides access to Loki logs for call history and activity feeds.
Uses httpx.AsyncClient with context managers following existing patterns.
"""
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

import httpx

from ..config import settings
from .prometheus_client import failure_reason, url_origin

logger = logging.getLogger(__name__)


class LokiClient:
    """Service for Loki LogQL queries."""

    def __init__(self):
        self._base_url: str = settings.LOKI_INTERNAL_URL.rstrip("/")
        self._timeout: float = float(settings.LOKI_TIMEOUT_SECONDS)
        self._enabled: bool = settings.LOKI_ENABLED

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    async def connect(self):
        """Initialize Loki client (validates connectivity)."""
        if not self._enabled:
            logger.info("Loki client disabled via configuration")
            return

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self._base_url}/ready")
                if response.status_code == 200:
                    logger.info("Loki connected at %s", url_origin(self._base_url))
                else:
                    logger.warning(f"Loki health check failed: {response.status_code}")
        except Exception as e:
            logger.warning("Loki connectivity check failed: %s", failure_reason(e))

    async def disconnect(self):
        """Cleanup (no-op for stateless client)."""
        pass

    async def rest_counts(self, tenant_id: str, subscriptions: list[UUID]) -> list[tuple[str, int, int]]:
        """Thirty rolling one-day buckets of completed, authenticated gateway requests."""
        if not self._enabled:
            raise RuntimeError("Loki disabled")
        end = int(datetime.now(UTC).timestamp())
        start = end - 29 * 86400
        buckets = [[0, 0] for _ in range(30)]
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            # Bound URL size and series cardinality, irrespective of log volume.
            for offset in range(0, len(subscriptions), 40):
                ids = "|".join(str(value) for value in subscriptions[offset : offset + 40])
                query = (
                    'sum by (code) (count_over_time({service="stoa-gateway"} |= "API key request completed" '
                    '| json msg_text="fields.message", tenant="fields.tenant_id", sub="fields.subscription_id", '
                    'code="fields.status", route="fields.route_id", audited="fields.audit" '
                    '| __error__="" | audited="true" | msg_text="API key request completed" '
                    f'| tenant={json.dumps(tenant_id)} | sub=~"^({ids})$" '
                    '| route!="" | code=~"[2-5][0-9][0-9]" [1d]))'
                )
                response = await client.get(
                    f"{self._base_url}/loki/api/v1/query_range",
                    params={"query": query, "start": str(start * 10**9), "end": str(end * 10**9), "step": 86400},
                )
                response.raise_for_status()
                result = response.json()
                if result["status"] != "success" or result["data"]["resultType"] != "matrix":
                    raise ValueError("Invalid Loki range response")
                if not isinstance(result["data"]["result"], list):
                    raise ValueError("Invalid Loki range response")
                for series in result["data"]["result"]:
                    index = int(int(series["metric"]["code"]) >= 400)
                    for stamp, value in series["values"]:
                        day = round((stamp - start) / 86400)
                        if 0 <= day < 30:
                            buckets[day][index] += int(value)
        return [
            (datetime.fromtimestamp(start + day * 86400, UTC).date().isoformat(), ok, errors)
            for day, (ok, errors) in enumerate(buckets)
        ]

    async def query_range(
        self,
        logql: str,
        start: datetime,
        end: datetime,
        limit: int = 100,
        direction: str = "backward"
    ) -> list[dict[str, Any]] | None:
        """Execute LogQL range query.

        Args:
            logql: LogQL query string
            start: Start timestamp
            end: End timestamp
            limit: Maximum number of entries to return
            direction: Query direction ("forward" or "backward")

        Returns:
            List of log entries or None on error
        """
        if not self._enabled:
            return None

        try:
            async with httpx.AsyncClient(
                base_url=f"{self._base_url}/loki/api/v1",
                headers={"Content-Type": "application/json"},
                timeout=self._timeout,
            ) as client:
                response = await client.get("/query_range", params={
                    "query": logql,
                    "start": str(int(start.timestamp() * 1e9)),  # nanoseconds
                    "end": str(int(end.timestamp() * 1e9)),
                    "limit": limit,
                    "direction": direction,
                })
                response.raise_for_status()
                data = response.json()
                if data.get("status") == "success":
                    result = data.get("data")
                    if not isinstance(result, dict) or not isinstance(result.get("result"), list):
                        raise ValueError("Loki answered without a result")
                    if result.get("resultType") != "streams":
                        raise ValueError("Loki answered without log streams")
                    entries = self._extract_log_entries(result)
                    if result["result"] and not entries:
                        raise ValueError("Loki answered without a usable entry")
                    return entries
                return None
        except httpx.TimeoutException:
            logger.warning("Loki query timeout")
            return None
        except Exception as e:
            logger.warning("Loki query error: %s", failure_reason(e))
            return None

    # ===== Specific Query Methods =====

    async def get_recent_calls(
        self,
        user_id: str,
        tenant_id: str,
        limit: int = 20,
        tool_id: str | None = None,
        status: str | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        search: str | None = None,
        level: str | None = None,
    ) -> list[dict[str, Any]]:
        """Get recent API calls from logs.

        Args:
            user_id: User ID to filter by
            tenant_id: Tenant ID to filter by
            limit: Maximum number of calls to return
            tool_id: Optional tool ID filter
            status: Optional status filter (success, error, timeout)
            from_date: Optional start date
            to_date: Optional end date
            search: Optional free-text search (CAB-793)
            level: Optional log level filter (CAB-793)

        Returns:
            List of call entries
        """
        end = to_date or datetime.now(UTC)
        start = from_date or (end - timedelta(days=7))

        # Build LogQL query with stream selector and filters
        user_label = json.dumps(user_id, ensure_ascii=False)
        tenant_label = json.dumps(tenant_id, ensure_ascii=False)
        stream_selector = f'{{job="stoa-gateway",user_id={user_label},tenant_id={tenant_label}}}'
        line_filters = "| json"

        if tool_id:
            line_filters += f" | tool_id={json.dumps(tool_id, ensure_ascii=False)}"
        if status:
            line_filters += f" | status={json.dumps(status, ensure_ascii=False)}"
        if level:
            line_filters += f" | level={json.dumps(level, ensure_ascii=False)}"
        if search:
            line_filters += f" |~ {json.dumps(search, ensure_ascii=False)}"

        query = f"{stream_selector} {line_filters}"

        entries = await self.query_range(query, start, end, limit=limit)
        if entries is None:
            raise ConnectionError("Loki is unavailable")
        calls = self._format_call_entries(entries)
        if entries and not calls:
            raise ConnectionError("Loki answered without a readable call")
        return sorted(calls, key=lambda call: call["timestamp"], reverse=True)

    async def get_recent_activity(
        self,
        user_id: str,
        tenant_id: str,
        limit: int = 10
    ) -> list[dict[str, Any]]:
        """Get recent activity for dashboard.

        Args:
            user_id: User ID to filter by
            tenant_id: Tenant ID to filter by
            limit: Maximum number of activities to return

        Returns:
            List of activity entries
        """
        end = datetime.now(UTC)
        start = end - timedelta(days=30)

        # Query for all activity types from multiple sources
        tenant_label = json.dumps(tenant_id, ensure_ascii=False)
        user_label = json.dumps(user_id, ensure_ascii=False)
        query = (
            f'{{job=~"stoa-gateway|control-plane-api",tenant_id={tenant_label},user_id={user_label}}} '
            '| json | event_type=~"subscription.*|api.call|key.rotated"'
        )

        entries = await self.query_range(query, start, end, limit=limit)
        if entries is None:
            raise ConnectionError("Loki is unavailable")
        activities = self._format_activity_entries(entries)
        if entries and not activities:
            raise ConnectionError("Loki answered without a readable activity")
        return activities

    # ===== Helper Methods =====

    def _extract_log_entries(self, data: dict) -> list[dict[str, Any]]:
        """Extract log entries from Loki response."""
        entries = []
        for stream in data.get("result", []):
            if not isinstance(stream, dict):
                continue
            values = stream.get("values")
            if not isinstance(values, list):
                continue
            stream_labels = stream.get("stream", {})
            for value in values:
                if not isinstance(value, (list, tuple)) or len(value) != 2:
                    continue
                try:
                    timestamp_ns, log_line = value
                    timestamp = datetime.utcfromtimestamp(int(timestamp_ns) / 1e9)
                except (TypeError, ValueError, OverflowError, OSError):
                    logger.debug("Skipping malformed Loki entry")
                    continue
                entries.append({"timestamp": timestamp, "raw": log_line, "labels": stream_labels})
        return entries

    def _format_call_entries(self, entries: list[dict]) -> list[dict[str, Any]]:
        """Format log entries as UsageCall-compatible objects."""
        calls = []
        for i, entry in enumerate(entries):
            try:
                log_data = self._parse_log_line(entry.get("raw", "{}"))
                if not log_data:
                    continue

                calls.append({
                    "id": log_data.get("request_id", f"call-{i:04d}"),
                    "timestamp": entry.get("timestamp"),
                    "tool_id": log_data.get("tool_id", "unknown"),
                    "tool_name": log_data.get("tool_name", "Unknown"),
                    "status": log_data.get("status", "success"),
                    "latency_ms": int(log_data.get("duration_ms", 0)),
                    "error_message": log_data.get("error"),
                })
            except Exception as e:
                logger.debug(f"Skipping malformed call entry: {e}")
                continue
        return calls

    def _format_activity_entries(self, entries: list[dict]) -> list[dict[str, Any]]:
        """Format log entries as RecentActivityItem-compatible objects."""
        activities = []
        for i, entry in enumerate(entries):
            try:
                log_data = self._parse_log_line(entry.get("raw", "{}"))
                if not log_data:
                    continue

                event_type = log_data.get("event_type", "api.call")
                activities.append({
                    "id": log_data.get("event_id", f"act-{i:04d}"),
                    "type": event_type,
                    "title": self._get_activity_title(event_type, log_data),
                    "description": log_data.get("description"),
                    "tool_id": log_data.get("tool_id"),
                    "tool_name": log_data.get("tool_name"),
                    "timestamp": entry.get("timestamp"),
                })
            except Exception as e:
                logger.debug(f"Skipping malformed activity entry: {e}")
                continue
        return activities

    def _parse_log_line(self, log_line: str) -> dict[str, Any] | None:
        """Parse a log line as JSON."""
        try:
            return cast(dict[str, Any], json.loads(log_line))
        except json.JSONDecodeError:
            return None

    def _get_activity_title(self, event_type: str, data: dict) -> str:
        """Generate human-readable activity title."""
        tool_name = data.get("tool_name", "tool")
        titles = {
            "subscription.created": f"Subscribed to {tool_name}",
            "subscription.approved": f"Subscription approved for {tool_name}",
            "subscription.revoked": f"Subscription revoked for {tool_name}",
            "api.call": f"API call to {tool_name}",
            "key.rotated": f"API key rotated for {tool_name}",
        }
        return titles.get(event_type, f"Activity: {event_type}")


# Global instance
loki_client = LokiClient()
