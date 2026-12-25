"""Prometheus client for PromQL queries (CAB-840)

Provides access to Prometheus metrics for usage statistics.
Uses httpx.AsyncClient with context managers following existing patterns.
"""

import logging
import math
import re
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

MCP_TOOL_CALLS_METRIC = "stoa_mcp_tools_calls_total"
MCP_TOOL_DURATION_METRIC = "stoa_mcp_tool_duration_seconds"
LEGACY_MCP_REQUEST_DURATION_METRIC = "mcp_request_duration_seconds"

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_TIME_RANGE_RE = re.compile(r"^[1-9][0-9]*(s|m|h|d|w)$")


def _prometheus_timestamp(value: datetime) -> str:
    """Return an epoch timestamp accepted by Prometheus HTTP APIs."""
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return str(value.timestamp())


def _result_data(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the data of a successful answer. One without a result list is a failure, not an empty result."""
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("result"), list):
        raise ValueError("Prometheus answered without a result")
    return data


def failure_reason(error: Exception) -> str:
    """Describe a failure for the logs. The message can hold the URL, the query or the answer."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    return type(error).__name__


def url_origin(url: str) -> str:
    """Return the scheme and host of a URL for the logs. The other parts can hold credentials."""
    parsed = httpx.URL(url)
    return f"{parsed.scheme}://{parsed.host}"


def _point_date(timestamp: Any) -> str:
    return datetime.fromtimestamp(float(timestamp), UTC).strftime("%Y-%m-%d")


class PrometheusClient:
    """Service for Prometheus PromQL queries."""

    def __init__(self):
        self._base_url: str = settings.PROMETHEUS_INTERNAL_URL.rstrip("/")
        self._timeout: float = float(settings.PROMETHEUS_TIMEOUT_SECONDS)
        self._enabled: bool = settings.PROMETHEUS_ENABLED

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    async def connect(self):
        """Initialize Prometheus client (validates connectivity)."""
        if not self._enabled:
            logger.info("Prometheus client disabled via configuration")
            return

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self._base_url}/-/healthy")
                if response.status_code == 200:
                    logger.info("Prometheus connected at %s", url_origin(self._base_url))
                else:
                    logger.warning(f"Prometheus health check failed: {response.status_code}")
        except Exception as e:
            logger.warning("Prometheus connectivity check failed: %s", failure_reason(e))

    async def disconnect(self):
        """Cleanup (no-op for stateless client)."""
        pass

    async def query(self, promql: str) -> dict[str, Any] | None:
        """Execute instant PromQL query.

        Args:
            promql: PromQL query string

        Returns:
            Query result data or None on error
        """
        if not self._enabled:
            return None

        try:
            async with httpx.AsyncClient(
                base_url=f"{self._base_url}/api/v1",
                headers={"Content-Type": "application/json"},
                timeout=self._timeout,
            ) as client:
                response = await client.get("/query", params={"query": promql})
                response.raise_for_status()
                data = response.json()
                if data.get("status") == "success":
                    return _result_data(data)
                logger.warning("Prometheus answered without a success status")
                return None
        except httpx.TimeoutException:
            logger.warning("Prometheus query timeout")
            return None
        except Exception as e:
            logger.warning("Prometheus query error: %s", failure_reason(e))
            return None

    async def query_range(self, promql: str, start: datetime, end: datetime, step: str = "1h") -> dict[str, Any] | None:
        """Execute range PromQL query.

        Args:
            promql: PromQL query string
            start: Start timestamp
            end: End timestamp
            step: Query resolution step (e.g., "1h", "1d")

        Returns:
            Query result data or None on error
        """
        if not self._enabled:
            return None

        try:
            async with httpx.AsyncClient(
                base_url=f"{self._base_url}/api/v1",
                headers={"Content-Type": "application/json"},
                timeout=self._timeout,
            ) as client:
                response = await client.get(
                    "/query_range",
                    params={
                        "query": promql,
                        "start": _prometheus_timestamp(start),
                        "end": _prometheus_timestamp(end),
                        "step": step,
                    },
                )
                response.raise_for_status()
                data = response.json()
                if data.get("status") == "success":
                    return _result_data(data)
                return None
        except Exception as e:
            logger.warning("Prometheus range query error: %s", failure_reason(e))
            return None

    async def _query(self, promql: str) -> list[dict[str, Any]]:
        """Execute an instant query and return the raw Prometheus result vector.

        Older router code uses this thin wrapper directly. Keep it as a
        compatibility shim over query() so all Prometheus HTTP behavior remains
        centralized in one method.
        """
        data = await self.query(promql)
        if data is None:
            raise ConnectionError("Prometheus query failed")
        return cast(list[dict[str, Any]], data.get("result", []))

    async def _require(self, answer: Awaitable[dict[str, Any] | None]) -> dict[str, Any]:
        """Return the answer, or raise when Prometheus gave none: a caller must not read that as 0."""
        data = await answer
        if data is None:
            raise ConnectionError("Prometheus is unavailable")
        return data

    # ===== Specific Query Methods =====

    async def get_request_count(
        self,
        subscription_id: str | None = None,
        user_id: str | None = None,
        tenant_id: str | None = None,
        time_range: str = "24h",
    ) -> int:
        """Get total request count for given filters."""
        label_sets = self._mcp_call_label_sets(
            subscription_id=subscription_id,
            tenant_id=tenant_id,
        )
        query = self._sum_increase_query(MCP_TOOL_CALLS_METRIC, label_sets, time_range)
        result = await self._require(self.query(query))
        return self._extract_count(result)

    async def get_success_count(
        self,
        subscription_id: str | None = None,
        user_id: str | None = None,
        tenant_id: str | None = None,
        time_range: str = "24h",
    ) -> int:
        """Get successful request count."""
        label_sets = self._mcp_call_label_sets(
            subscription_id=subscription_id,
            tenant_id=tenant_id,
            status_selector='status="success"',
        )
        query = self._sum_increase_query(MCP_TOOL_CALLS_METRIC, label_sets, time_range)
        result = await self._require(self.query(query))
        return self._extract_count(result)

    async def get_error_count(
        self,
        subscription_id: str | None = None,
        user_id: str | None = None,
        tenant_id: str | None = None,
        time_range: str = "24h",
    ) -> int:
        """Get error request count."""
        label_sets = self._mcp_call_label_sets(
            subscription_id=subscription_id,
            tenant_id=tenant_id,
            status_selector='status=~"error|timeout"',
        )
        query = self._sum_increase_query(MCP_TOOL_CALLS_METRIC, label_sets, time_range)
        result = await self._require(self.query(query))
        return self._extract_count(result)

    async def get_avg_latency_ms(
        self,
        subscription_id: str | None = None,
        user_id: str | None = None,
        tenant_id: str | None = None,
        time_range: str = "24h",
    ) -> int:
        """Get average latency in milliseconds."""
        label_sets = self._mcp_call_label_sets(
            subscription_id=subscription_id,
            tenant_id=tenant_id,
        )
        sum_query = self._sum_rate_query(
            [MCP_TOOL_DURATION_METRIC, LEGACY_MCP_REQUEST_DURATION_METRIC],
            "sum",
            label_sets,
            time_range,
        )
        count_query = self._sum_rate_query(
            [MCP_TOOL_DURATION_METRIC, LEGACY_MCP_REQUEST_DURATION_METRIC],
            "count",
            label_sets,
            time_range,
        )
        query = (
            f"""
            (
                ({sum_query})
                /
                ({count_query})
            ) * 1000
        """.strip()
            .replace("\n", " ")
            .replace("  ", " ")
        )
        result = await self._require(self.query(query))
        value = self._extract_scalar(result, default=0)
        # Handle NaN from division by zero
        if value != value:  # NaN check
            return 0
        return value

    async def get_top_tools(
        self, user_id: str, tenant_id: str, limit: int = 5, time_range: str = "30d"
    ) -> list[dict[str, Any]]:
        """Get top tools by usage count."""
        legacy_labels = self._join_labels([self._label("tenant", tenant_id)])
        canonical_labels = self._join_labels([self._label("tenant_id", tenant_id)])
        query = (
            f"""
            topk({limit},
                {
                self._compat_or(
                    [
                        f'sum by (tool_name) (label_replace(increase({MCP_TOOL_CALLS_METRIC}{{{legacy_labels}}}[{time_range}]), "tool_name", "$1", "tool", "(.+)"))',
                        f"sum by (tool_name) (increase({MCP_TOOL_CALLS_METRIC}{{{canonical_labels}}}[{time_range}]))",
                    ],
                    default_zero=False,
                )
            }
            )
        """.strip()
            .replace("\n", " ")
            .replace("  ", " ")
        )
        result = await self._require(self.query(query))
        self._require_type(result, "vector")
        tools = self._extract_tool_stats(result)
        if result["result"] and not tools:
            raise ConnectionError("Prometheus answered without a usable tool count")
        return tools

    async def get_daily_calls(self, user_id: str, tenant_id: str, days: int = 7) -> list[dict[str, Any]]:
        """Get daily call counts for the last N days."""
        if days <= 0:
            return []

        end = datetime.utcnow()
        # Prometheus includes both endpoints in a range query.
        start = end - timedelta(days=days - 1)
        label_sets = self._mcp_call_label_sets(tenant_id=tenant_id)
        query = self._sum_increase_query(MCP_TOOL_CALLS_METRIC, label_sets, "1d")

        result = await self._require(self.query_range(query, start, end, step="1d"))
        self._require_type(result, "matrix")
        if result["result"] and not self._has_usable_point(result["result"]):
            raise ConnectionError("Prometheus answered without a usable daily count")
        return self._extract_daily_stats(result)

    async def get_tool_success_rate(self, tool_id: str, user_id: str, tenant_id: str, time_range: str = "30d") -> float:
        """Get success rate for a specific tool."""
        success_label_sets = self._mcp_call_label_sets(
            tenant_id=tenant_id,
            tool_name=tool_id,
            status_selector='status="success"',
        )
        total_label_sets = self._mcp_call_label_sets(
            tenant_id=tenant_id,
            tool_name=tool_id,
        )
        success_query = self._sum_increase_query(MCP_TOOL_CALLS_METRIC, success_label_sets, time_range)
        total_query = self._sum_increase_query(MCP_TOOL_CALLS_METRIC, total_label_sets, time_range)
        query = (
            f"""
            (
                ({success_query})
                /
                ({total_query})
            ) * 100
        """.strip()
            .replace("\n", " ")
            .replace("  ", " ")
        )
        result = await self._require(self.query(query))
        value = self._extract_scalar_float(result, default=100.0)
        # Handle NaN
        if value != value:
            return 100.0
        return round(value, 1)

    async def get_tool_avg_latency(self, tool_id: str, user_id: str, tenant_id: str, time_range: str = "30d") -> int:
        """Get average latency for a specific tool."""
        label_sets = self._mcp_call_label_sets(
            tenant_id=tenant_id,
            tool_name=tool_id,
        )
        sum_query = self._sum_rate_query(
            [MCP_TOOL_DURATION_METRIC, LEGACY_MCP_REQUEST_DURATION_METRIC],
            "sum",
            label_sets,
            time_range,
        )
        count_query = self._sum_rate_query(
            [MCP_TOOL_DURATION_METRIC, LEGACY_MCP_REQUEST_DURATION_METRIC],
            "count",
            label_sets,
            time_range,
        )
        query = (
            f"""
            (
                ({sum_query})
                /
                ({count_query})
            ) * 1000
        """.strip()
            .replace("\n", " ")
            .replace("  ", " ")
        )
        result = await self._require(self.query(query))
        value = self._extract_scalar(result, default=0)
        if value != value:  # NaN check
            return 0
        return value

    # ===== LLM Cost Query Methods (CAB-1487) =====

    async def get_llm_cost_total(
        self,
        tenant_id: str | None = None,
        time_range: str = "30d",
    ) -> float:
        """Get total LLM spend (USD) from gateway_llm_cost_total counter."""
        labels = f'tenant_id="{tenant_id}"' if tenant_id else ""
        query = f"sum(increase(gateway_llm_cost_total{{{labels}}}[{time_range}])) or vector(0)"
        result = await self.query(query)
        return self._extract_scalar_float(result, default=0.0)

    async def get_llm_cost_timeseries(
        self,
        tenant_id: str | None = None,
        days: int = 7,
        step: str = "1h",
    ) -> list[dict[str, Any]]:
        """Get LLM cost time-series (hourly buckets by default)."""
        end = datetime.utcnow()
        start = end - timedelta(days=days)
        labels = f'tenant_id="{tenant_id}"' if tenant_id else ""
        query = f"sum(increase(gateway_llm_cost_total{{{labels}}}[1h]))"
        result = await self.query_range(query, start, end, step=step)
        return self._extract_timeseries(result)

    async def get_llm_provider_breakdown(
        self,
        tenant_id: str | None = None,
        time_range: str = "30d",
    ) -> list[dict[str, Any]]:
        """Get LLM cost grouped by provider (and model)."""
        labels = f'tenant_id="{tenant_id}"' if tenant_id else ""
        query = f"sum by (provider, model) (increase(gateway_llm_cost_total{{{labels}}}[{time_range}]))"
        result = await self.query(query)
        return self._extract_provider_breakdown(result)

    async def get_llm_token_totals(
        self,
        tenant_id: str | None = None,
        time_range: str = "30d",
    ) -> dict[str, int]:
        """Get total input/output tokens from gateway counters."""
        labels = f'tenant_id="{tenant_id}"' if tenant_id else ""
        input_q = f"sum(increase(gateway_llm_input_tokens_total{{{labels}}}[{time_range}])) or vector(0)"
        output_q = f"sum(increase(gateway_llm_output_tokens_total{{{labels}}}[{time_range}])) or vector(0)"
        input_result, output_result = await self.query(input_q), await self.query(output_q)
        return {
            "input_tokens": self._extract_scalar(input_result, default=0),
            "output_tokens": self._extract_scalar(output_result, default=0),
        }

    async def get_llm_cache_savings(
        self,
        tenant_id: str | None = None,
        time_range: str = "30d",
    ) -> dict[str, float]:
        """Get cache read cost savings from Anthropic prompt caching."""
        labels = f'tenant_id="{tenant_id}"' if tenant_id else ""
        read_q = f"sum(increase(gateway_llm_cache_read_cost_total{{{labels}}}[{time_range}])) or vector(0)"
        write_q = f"sum(increase(gateway_llm_cache_write_cost_total{{{labels}}}[{time_range}])) or vector(0)"
        read_result, write_result = await self.query(read_q), await self.query(write_q)
        return {
            "cache_read_cost_usd": round(self._extract_scalar_float(read_result, default=0.0), 6),
            "cache_write_cost_usd": round(self._extract_scalar_float(write_result, default=0.0), 6),
        }

    async def get_llm_avg_cost_per_request(
        self,
        tenant_id: str | None = None,
        time_range: str = "30d",
    ) -> float:
        """Get average cost per LLM request."""
        labels = f'tenant_id="{tenant_id}"' if tenant_id else ""
        query = (
            f"(sum(increase(gateway_llm_cost_total{{{labels}}}[{time_range}])) / "
            f"sum(increase(gateway_llm_requests_total{{{labels}}}[{time_range}]))) or vector(0)"
        )
        result = await self.query(query)
        value = self._extract_scalar_float(result, default=0.0)
        if value != value:  # NaN from 0/0
            return 0.0
        return round(value, 6)

    async def get_llm_latency_by_provider(
        self,
        tenant_id: str | None = None,
        time_range: str = "30d",
    ) -> list[dict[str, Any]]:
        """Get average LLM latency grouped by provider."""
        labels = f'tenant_id="{tenant_id}"' if tenant_id else ""
        query = (
            f"sum by (provider) "
            f"(rate(gateway_llm_latency_seconds_sum{{{labels}}}[{time_range}])) / "
            f"sum by (provider) "
            f"(rate(gateway_llm_latency_seconds_count{{{labels}}}[{time_range}]))"
        )
        result = await self.query(query)
        entries = []
        if result and result.get("resultType") == "vector":
            for item in result.get("result", []):
                metric = item.get("metric", {})
                val = float(item.get("value", [0, 0])[1])
                if val != val:
                    val = 0.0
                entries.append(
                    {
                        "provider": metric.get("provider", "unknown"),
                        "avg_latency_seconds": round(val, 4),
                    }
                )
        return entries

    # ===== Helper Methods =====

    def _build_labels(
        self, subscription_id: str | None = None, user_id: str | None = None, tenant_id: str | None = None
    ) -> str:
        """Build PromQL label selector for legacy helper paths.

        Maps API field names to currently emitted gateway metric labels:
        - tenant_id -> tenant
        - user_id is not emitted by gateway, omitted from PromQL

        Do not add tenant fallback/default behavior here.
        """
        labels = []
        if subscription_id:
            labels.append(self._label("subscription_id", subscription_id))
        if tenant_id:
            labels.append(self._label("tenant", tenant_id))
        return ",".join(labels)

    def _validate_identifier(self, value: str, field_name: str) -> str:
        """Validate a Prometheus label value used by router-level metrics endpoints."""
        if not _IDENTIFIER_RE.fullmatch(value):
            raise ValueError(f"Invalid {field_name}: {value}")
        return value

    def _validate_time_range(self, value: str) -> str:
        """Validate compact Prometheus time ranges used by public usage endpoints."""
        if not _TIME_RANGE_RE.fullmatch(value):
            raise ValueError(f"Invalid time range: {value}")
        return value

    def _label(self, name: str, value: str) -> str:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'{name}="{escaped}"'

    def _join_labels(self, labels: list[str]) -> str:
        return ",".join(label for label in labels if label)

    def _dedupe(self, values: list[str]) -> list[str]:
        deduped: list[str] = []
        for value in values:
            if value not in deduped:
                deduped.append(value)
        return deduped

    def _compat_or(self, queries: list[str], default_zero: bool = True) -> str:
        parts = self._dedupe([query for query in queries if query])
        if default_zero:
            parts.append("vector(0)")
        return " or ".join(parts)

    def _mcp_call_label_sets(
        self,
        subscription_id: str | None = None,
        tenant_id: str | None = None,
        tool_name: str | None = None,
        status_selector: str | None = None,
    ) -> list[str]:
        legacy_labels: list[str] = []
        canonical_labels: list[str] = []

        if subscription_id:
            legacy_labels.append(self._label("subscription_id", subscription_id))
            canonical_labels.append(self._label("subscription_id", subscription_id))
        if tenant_id:
            legacy_labels.append(self._label("tenant", tenant_id))
            canonical_labels.append(self._label("tenant_id", tenant_id))
        if tool_name:
            legacy_labels.append(self._label("tool", tool_name))
            canonical_labels.append(self._label("tool_name", tool_name))
        if status_selector:
            legacy_labels.append(status_selector)
            canonical_labels.append(status_selector)

        return self._dedupe(
            [
                self._join_labels(legacy_labels),
                self._join_labels(canonical_labels),
            ]
        )

    def _sum_increase_query(self, metric: str, label_sets: list[str], time_range: str) -> str:
        return self._compat_or([f"sum(increase({metric}{{{labels}}}[{time_range}]))" for labels in label_sets])

    def _sum_rate_query(
        self,
        metric_bases: list[str],
        suffix: str,
        label_sets: list[str],
        time_range: str,
    ) -> str:
        return self._compat_or(
            [
                f"sum(rate({metric}_{suffix}{{{labels}}}[{time_range}]))"
                for metric in metric_bases
                for labels in label_sets
            ]
        )

    def _extract_count(self, result: dict[str, Any]) -> int:
        """Return a count: 0 without any series, and an error when the answer has no usable value."""
        self._require_type(result, "vector")
        samples = result["result"]
        if not samples:
            return 0
        try:
            value = float(samples[0]["value"][1])
        except (IndexError, KeyError, TypeError, ValueError):
            value = math.nan
        if not math.isfinite(value) or value < 0:
            raise ConnectionError("Prometheus answered without a usable count")
        return int(value)

    def _require_type(self, result: dict[str, Any], expected: str) -> None:
        """Refuse another result type: even empty, it does not mean "no calls"."""
        if result.get("resultType") != expected:
            raise ConnectionError(f"Prometheus did not answer with a {expected}")

    def _extract_scalar(self, result: dict | None, default: int = 0) -> int:
        """Extract scalar value from Prometheus result."""
        if not result:
            return default
        try:
            if result.get("resultType") == "vector":
                values = result.get("result", [])
                if values:
                    raw_value = float(values[0].get("value", [0, 0])[1])
                    if not math.isfinite(raw_value):
                        return default
                    return int(raw_value)
            return default
        except (IndexError, ValueError, TypeError):
            return default

    def _extract_scalar_float(self, result: dict | None, default: float = 0.0) -> float:
        """Extract scalar float value from Prometheus result."""
        if not result:
            return default
        try:
            if result.get("resultType") == "vector":
                values = result.get("result", [])
                if values:
                    raw_value = float(values[0].get("value", [0, 0])[1])
                    if not math.isfinite(raw_value):
                        return default
                    return raw_value
            return default
        except (IndexError, ValueError, TypeError):
            return default

    def _extract_tool_stats(self, result: dict | None) -> list[dict[str, Any]]:
        """Extract tool statistics from Prometheus result."""
        if not result:
            return []
        tools = []
        try:
            for item in result.get("result", []):
                metric = item.get("metric", {})
                value = float(item.get("value", [0, 0])[1])
                if not math.isfinite(value):
                    value = 0
                tool_name = metric.get("tool_name") or metric.get("tool") or "Unknown Tool"
                tools.append(
                    {
                        "tool_id": metric.get("tool_id") or tool_name,
                        "tool_name": tool_name,
                        "call_count": int(value),
                    }
                )
        except Exception as e:
            logger.warning(f"Error extracting tool stats: {e}")
        return tools

    def _extract_timeseries(self, result: dict | None) -> list[dict[str, Any]]:
        """Extract time-series points from Prometheus range result."""
        if not result:
            return []
        points: list[dict[str, Any]] = []
        try:
            for item in result.get("result", []):
                for timestamp, value in item.get("values", []):
                    raw = float(value)
                    if not math.isfinite(raw):
                        raw = 0.0
                    points.append(
                        {
                            "timestamp": datetime.utcfromtimestamp(timestamp).isoformat() + "Z",
                            "value": round(raw, 6),
                        }
                    )
        except Exception as e:
            logger.warning(f"Error extracting timeseries: {e}")
        return points

    def _extract_provider_breakdown(self, result: dict | None) -> list[dict[str, Any]]:
        """Extract provider/model breakdown from Prometheus vector result."""
        if not result:
            return []
        entries: list[dict[str, Any]] = []
        try:
            for item in result.get("result", []):
                metric = item.get("metric", {})
                raw = float(item.get("value", [0, 0])[1])
                if not math.isfinite(raw):
                    raw = 0.0
                entries.append(
                    {
                        "provider": metric.get("provider", "unknown"),
                        "model": metric.get("model", "unknown"),
                        "cost_usd": round(raw, 6),
                    }
                )
        except Exception as e:
            logger.warning(f"Error extracting provider breakdown: {e}")
        # Sort descending by cost
        entries.sort(key=lambda x: x["cost_usd"], reverse=True)
        return entries

    def _has_usable_point(self, series: list[Any]) -> bool:
        """Tell whether at least one point of a range answer has a date and a finite value."""
        for item in series:
            points = item.get("values") if isinstance(item, dict) else None
            for point in points if isinstance(points, list) else []:
                try:
                    timestamp, value = point
                    if _point_date(timestamp) and math.isfinite(float(value)):
                        return True
                except (TypeError, ValueError, OverflowError, OSError):
                    continue
        return False

    def _extract_daily_stats(self, result: dict | None) -> list[dict[str, Any]]:
        """Extract daily statistics from Prometheus range result."""
        if not result:
            return []
        daily = []
        for item in result.get("result", []):
            points = item.get("values") if isinstance(item, dict) else None
            for point in points if isinstance(points, list) else []:
                try:
                    timestamp, value = point
                    date = _point_date(timestamp)
                    raw_value = float(value)
                except (TypeError, ValueError, OverflowError, OSError):
                    logger.debug("Skipping malformed daily point")
                    continue
                daily.append({"date": date, "calls": int(raw_value) if math.isfinite(raw_value) else 0})
        return daily


# Global instance
prometheus_client = PrometheusClient()
