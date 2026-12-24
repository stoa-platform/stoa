"""
Business Analytics API Router - CAB-Observability

Endpoints for the Business Dashboard (Console UI).
Provides business metrics combining database and Prometheus data.

Routes:
- GET /v1/business/metrics - Business analytics metrics
- GET /v1/business/top-apis - Top APIs by usage
"""

import logging
import math
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import User
from ..auth.rbac import require_role
from ..database import get_db
from ..models.tenant import Tenant, TenantStatus
from ..schemas.error_detail import unavailable as unavailable_response
from ..services.prometheus_client import prometheus_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/business", tags=["Business Analytics"])


class BusinessMetrics(BaseModel):
    """Business dashboard metrics response."""

    active_tenants: int | None  # Count of active tenants
    new_tenants_30d: int | None  # New tenants in last 30 days
    tenant_growth: float | None  # Growth percentage
    apdex_score: float | None  # Platform APDEX score (0-1)
    total_tokens: int | None  # Total tokens consumed
    total_calls: int | None  # Total API calls


class TopAPI(BaseModel):
    """Top API/tool by usage."""

    tool_name: str  # Internal tool name
    display_name: str  # Human-readable name
    calls: int  # Number of calls


def _sample_value(sample: object) -> float | None:
    """Return the value of a Prometheus sample, or None when it is missing, malformed or not finite."""
    value = sample.get("value") if isinstance(sample, dict) else None
    # float() accepts a boolean, but true is not a count of 1.
    if not isinstance(value, list | tuple) or len(value) < 2 or isinstance(value[1], bool):
        return None
    try:
        number = float(value[1])
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _extract_scalar(result: dict | None, default: float | None = None) -> float | None:
    """Extract scalar value from Prometheus result, or the default when it has none."""
    if not result:
        return default
    try:
        if result.get("resultType") == "vector":
            values = result.get("result", [])
            if values:
                raw_value = _sample_value(values[0])
                return default if raw_value is None else raw_value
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
        logger.warning("Business metric unavailable (%s)", type(e).__name__)
        return None


def _humanize_tool_name(tool_name: str) -> str:
    """Convert tool_name to a human-readable display name."""
    # Remove common prefixes
    name = tool_name
    for prefix in ["mcp_", "stoa_", "api_"]:
        if name.lower().startswith(prefix):
            name = name[len(prefix) :]

    # Convert snake_case to Title Case
    return " ".join(word.capitalize() for word in name.split("_"))


@router.get("/metrics", response_model=BusinessMetrics)
async def get_business_metrics(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(["cpi-admin", "admin"])),
) -> BusinessMetrics:
    """
    Get business analytics metrics.

    Requires cpi-admin or admin role.

    Returns:
    - active_tenants: Number of active tenants in the platform
    - new_tenants_30d: Tenants created in the last 30 days
    - tenant_growth: Growth rate percentage
    - apdex_score: Platform APDEX score (from Prometheus)
    - total_tokens: Total tokens consumed (from Prometheus)
    - total_calls: Total API calls (from Prometheus)

    A metric is null when its source is unreachable or has no data for it.
    """
    logger.info(f"Fetching business metrics for user={current_user.id}")

    active_tenants: int | None
    new_tenants: int | None
    tenant_growth: float | None
    try:
        # Get tenant counts from database
        active_result = await db.execute(
            select(func.count(Tenant.id)).where(Tenant.status == TenantStatus.ACTIVE.value)
        )
        active_tenants = active_result.scalar_one() or 0

        # New tenants in last 30 days
        thirty_days_ago = datetime.utcnow() - timedelta(days=30)
        new_result = await db.execute(select(func.count(Tenant.id)).where(Tenant.created_at >= thirty_days_ago))
        new_tenants = new_result.scalar_one() or 0

        # Calculate growth (new / (active - new) * 100)
        previous_count = active_tenants - new_tenants
        tenant_growth = round((new_tenants / previous_count) * 100, 1) if previous_count > 0 else 0.0

    except Exception as e:
        logger.error("Database query failed (%s)", type(e).__name__)
        active_tenants = new_tenants = tenant_growth = None

    # A metric that Prometheus does not have stays unknown: no stand-in value.
    apdex_score = await _query_scalar("slo:apdex:platform_score")
    total_tokens = await _query_scalar("sum(stoa_mcp_gateway_tokens_total)")
    total_calls = await _query_scalar("sum(stoa_mcp_gateway_http_requests_total)")

    return BusinessMetrics(
        active_tenants=active_tenants,
        new_tenants_30d=new_tenants,
        tenant_growth=tenant_growth,
        apdex_score=None if apdex_score is None else round(apdex_score, 3),
        total_tokens=None if total_tokens is None else int(total_tokens),
        total_calls=None if total_calls is None else int(total_calls),
    )


@router.get(
    "/top-apis",
    response_model=list[TopAPI],
    responses=unavailable_response("Usage metrics are unavailable"),
)
async def get_top_apis(
    limit: int = Query(default=10, ge=1, le=50, description="Number of top APIs"),
    current_user: User = Depends(require_role(["cpi-admin", "admin"])),
) -> list[TopAPI]:
    """
    Get top APIs/tools by usage.

    Requires cpi-admin or admin role.

    Returns top N tools by invocation count over the last 30 days, or 503 when
    Prometheus is unavailable or gives no usable answer. An empty list means that
    no tool was called.
    """
    logger.info(f"Fetching top {limit} APIs for user={current_user.id}")

    unavailable = HTTPException(status_code=503, detail="Usage metrics are unavailable")
    if not prometheus_client.is_enabled:
        raise unavailable

    try:
        # Query top tools by invocation count
        # Uses stoa_mcp_tools_calls_total with label "tool" (gateway metrics.rs)
        result = await prometheus_client.query(
            f"topk({limit}, sum by (tool) (increase(stoa_mcp_tools_calls_total[30d])))"
        )
        # Another result type has another sample format: an empty one does not mean "no calls".
        samples = result.get("result") if result and result.get("resultType") == "vector" else None
        if not isinstance(samples, list):
            raise unavailable

        apis = []
        for item in samples:
            raw_value = _sample_value(item)
            if raw_value is None or raw_value < 0 or not isinstance(item.get("metric"), dict):
                continue

            tool_name = item["metric"].get("tool")
            if not isinstance(tool_name, str) or not tool_name.strip():
                continue

            apis.append(
                TopAPI(
                    tool_name=tool_name,
                    display_name=_humanize_tool_name(tool_name),
                    calls=int(raw_value),
                )
            )
        if samples and not apis:
            logger.warning("Top APIs unavailable: no usable sample out of %d", len(samples))
            raise unavailable
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to fetch top APIs (%s)", type(e).__name__)
        raise unavailable from e

    # Sort by calls descending (topk should already do this, but ensure order)
    apis.sort(key=lambda x: x.calls, reverse=True)
    return apis[:limit]
