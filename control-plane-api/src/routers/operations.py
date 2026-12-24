"""
Operations Dashboard API Router - CAB-Observability

Endpoints for the Operations Dashboard (Console UI).
Provides real-time platform health metrics from Prometheus.

Routes:
- GET /v1/operations/metrics - Platform operations metrics
"""

import logging
import math

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..auth import User
from ..auth.rbac import require_role
from ..services.prometheus_client import prometheus_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/operations", tags=["Operations"])


class OperationsMetrics(BaseModel):
    """Operations dashboard metrics response."""

    error_rate: float | None  # percentage (e.g., 0.02 = 0.02%)
    p95_latency_ms: float | None  # milliseconds
    requests_per_minute: float | None  # RPS * 60
    active_alerts: int | None  # Alertmanager firing count
    uptime: float | None  # percentage (e.g., 99.95)


def _extract_scalar(result: dict | None, default: float | None = None) -> float | None:
    """Extract scalar value from Prometheus result, or the default when it has none."""
    if not result:
        return default
    try:
        if result.get("resultType") == "vector":
            values = result.get("result", [])
            if values:
                sample = values[0].get("value")
                if sample is None:
                    return default
                raw_value = float(sample[1])
                if not math.isfinite(raw_value):
                    return default
                return raw_value
        return default
    except (IndexError, ValueError, TypeError):
        return default


async def _query_scalar(promql: str) -> float | None:
    """Return the value of a query, or None when Prometheus cannot answer it."""
    if not prometheus_client.is_enabled:
        return None
    try:
        return _extract_scalar(await prometheus_client.query(promql))
    except Exception as e:
        logger.warning("Operations metric unavailable (%s)", type(e).__name__)
        return None


@router.get("/metrics", response_model=OperationsMetrics)
async def get_operations_metrics(
    current_user: User = Depends(require_role(["cpi-admin", "devops", "admin"])),
) -> OperationsMetrics:
    """
    Get real-time operations metrics from Prometheus.

    Requires admin, cpi-admin, or devops role.

    Returns platform-wide metrics:
    - error_rate: 5-minute error rate percentage
    - p95_latency_ms: 95th percentile latency
    - requests_per_minute: Current request rate
    - active_alerts: Number of firing alerts
    - uptime: Platform availability percentage

    A metric is null when Prometheus is unreachable or has no data for it.
    """
    logger.info(f"Fetching operations metrics for user={current_user.id}")

    # Recording rules aligned with stoa-slo.yaml definitions. A missing rule gives an
    # empty result, so it stays unknown instead of looking like a healthy value.
    error_rate = await _query_scalar("1 - slo:api_availability:ratio")
    p95_latency = await _query_scalar("slo:api_latency_p95:seconds")
    rpm = await _query_scalar("business:api_calls:hourly_rate / 60")
    uptime = await _query_scalar("slo:api_availability:ratio")
    # No firing alert gives an empty result too: here it does mean 0.
    alerts = await _query_scalar('count(ALERTS{alertstate="firing"}) or vector(0)')

    return OperationsMetrics(
        error_rate=None if error_rate is None else round(error_rate * 100, 3),
        p95_latency_ms=None if p95_latency is None else round(p95_latency * 1000, 1),
        requests_per_minute=None if rpm is None else round(rpm, 1),
        active_alerts=None if alerts is None else int(alerts),
        uptime=None if uptime is None else round(uptime * 100, 3),
    )
