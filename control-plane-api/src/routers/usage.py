"""
Usage API Router - CAB-280 / CAB-840
Endpoints pour le Dashboard Usage Consumer (Portal)

Routes:
- GET /v1/usage/me - Résumé de mon usage
- GET /v1/usage/me/calls - Mes derniers appels
- GET /v1/usage/me/subscriptions - Mes subscriptions actives

Data Sources (CAB-840):
- Prometheus: Metrics (request counts, latencies, success rates)
- Loki: Logs (call history, activity feed)
- PostgreSQL: Subscription data, tool counts
"""

import logging
import math
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..auth import User, get_current_user
from ..auth.rbac import decide_tenant_access
from ..database import get_db
from ..repositories.subscription import SubscriptionRepository
from ..schemas.usage import (
    ActiveSubscription,
    CallStatus,
    DashboardActivityResponse,
    DashboardStats,
    UsageCallsResponse,
    UsageSummary,
)
from ..services.cache_service import TTLCache
from ..services.metrics_service import metrics_service
from ..services.prometheus_client import PrometheusClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/usage", tags=["Usage"])

# Also create dashboard router
dashboard_router = APIRouter(prefix="/v1/dashboard", tags=["Dashboard"])

# CAB-691: In-memory cache for dashboard stats (30s TTL)
_dashboard_cache = TTLCache(default_ttl_seconds=30, max_size=100)


def _usage_tenant(user: User) -> str:
    """Personal usage endpoints always require a concrete authenticated tenant."""
    tenant_id = decide_tenant_access(user, user.tenant_id, mode="resource")
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Authenticated tenant is required")
    return tenant_id


# ============================================================
# GET /v1/usage/me - Résumé complet de mon usage
# ============================================================


@router.get(
    "/me", response_model=UsageSummary, responses={503: {"description": "Usage metrics temporarily unavailable"}}
)
async def get_my_usage_summary(current_user: User = Depends(get_current_user), db=Depends(get_db)) -> UsageSummary:
    """
    Retourne le résumé d'usage pour l'utilisateur connecté.

    Inclut:
    - Stats aujourd'hui / cette semaine / ce mois
    - Top 5 des tools les plus utilisés
    - Evolution des appels sur 7 jours

    Data Sources (CAB-840):
    - Prometheus for metrics
    - Returns 503 if Prometheus unavailable
    """
    is_admin = bool({"cpi-admin", "tenant-admin"} & set(current_user.roles))
    user_id = "" if is_admin else current_user.id
    tenant_id = _usage_tenant(current_user)

    logger.info(f"Fetching usage summary for user={user_id or 'ALL'} tenant={tenant_id}")

    try:
        ids = await SubscriptionRepository(db).usage_ids(tenant_id, None if is_admin else current_user.id)
        return await metrics_service.get_usage_summary(user_id, tenant_id, ids)
    except Exception as e:
        logger.error(f"Failed to fetch usage summary: {e}")
        raise HTTPException(status_code=503, detail="Usage metrics temporarily unavailable")


# ============================================================
# GET /v1/usage/me/calls - Mes derniers appels
# ============================================================


@router.get(
    "/me/calls",
    response_model=UsageCallsResponse,
    responses={503: {"description": "Call history temporarily unavailable"}},
)
async def get_my_calls(
    limit: int = Query(default=20, ge=1, le=100, description="Number of calls to return"),
    offset: int = Query(default=0, ge=0, description="Offset for pagination"),
    status: CallStatus | None = Query(default=None, description="Filter by call status"),
    tool_id: str | None = Query(default=None, description="Filter by tool ID"),
    from_date: datetime | None = Query(default=None, description="Start date filter"),
    to_date: datetime | None = Query(default=None, description="End date filter"),
    current_user: User = Depends(get_current_user),
) -> UsageCallsResponse:
    """
    Retourne la liste paginée des derniers appels MCP de l'utilisateur.

    Filtres disponibles:
    - status: success, error, timeout
    - tool_id: filtrer par tool
    - from_date / to_date: période

    Data Sources (CAB-840):
    - Loki for call logs
    - Returns 503 if Loki unavailable
    """
    is_admin = bool({"cpi-admin", "tenant-admin"} & set(current_user.roles))
    user_id = "" if is_admin else current_user.id
    tenant_id = _usage_tenant(current_user)

    logger.info(f"Fetching calls for user={user_id or 'ALL'} limit={limit} offset={offset} status={status}")

    try:
        return await metrics_service.get_user_calls(
            user_id=user_id,
            tenant_id=tenant_id,
            limit=limit,
            offset=offset,
            status=status,
            tool_id=tool_id,
            from_date=from_date,
            to_date=to_date,
        )
    except Exception as e:
        logger.error(f"Failed to fetch calls: {e}")
        raise HTTPException(status_code=503, detail="Call history temporarily unavailable")


# ============================================================
# GET /v1/usage/me/subscriptions - Mes subscriptions actives
# ============================================================


@router.get("/me/subscriptions", response_model=list[ActiveSubscription])
async def get_my_active_subscriptions(
    current_user: User = Depends(get_current_user), db=Depends(get_db)
) -> list[ActiveSubscription]:
    """
    Retourne la liste des subscriptions actives de l'utilisateur.

    Data Sources (CAB-840):
    - PostgreSQL for subscription data
    - Prometheus for usage counts (with DB fallback)
    """
    is_admin = bool({"cpi-admin", "tenant-admin"} & set(current_user.roles))
    user_id = "" if is_admin else current_user.id
    tenant_id = _usage_tenant(current_user)

    logger.info(f"Fetching active subscriptions for user={user_id or 'ALL'}")

    try:
        return await metrics_service.get_active_subscriptions(user_id, db, tenant_id=tenant_id)
    except Exception as e:
        logger.error(f"Failed to fetch subscriptions: {e}")
        raise HTTPException(status_code=503, detail="Subscription data temporarily unavailable")


# ============================================================
# Dashboard Endpoints (CAB-299)
# ============================================================


@dashboard_router.get(
    "/stats",
    response_model=DashboardStats,
    responses={503: {"description": "Dashboard stats temporarily unavailable"}},
)
async def get_dashboard_stats(current_user: User = Depends(get_current_user), db=Depends(get_db)) -> DashboardStats:
    """
    Retourne les statistiques agrégées pour la home page du Portal.

    Inclut:
    - Nombre de tools disponibles
    - Nombre de subscriptions actives
    - Nombre d'appels API cette semaine
    - Tendances (% change)

    Data Sources (CAB-840):
    - PostgreSQL for tool/subscription counts
    - Prometheus for API call metrics and trends (null if unavailable)
    """
    user_id = current_user.id
    tenant_id = _usage_tenant(current_user)

    logger.info(f"Fetching dashboard stats for user={user_id} tenant={tenant_id}")

    # CAB-691: Check cache first (keyed per tenant and user)
    cache_key = f"dashboard_stats:{tenant_id}:{user_id}"
    cached = await _dashboard_cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        result = await metrics_service.get_dashboard_stats(user_id, tenant_id, db)
        await _dashboard_cache.set(cache_key, result, ttl_seconds=30)
        return result
    except Exception as e:
        logger.error(f"Failed to fetch dashboard stats: {e}")
        raise HTTPException(status_code=503, detail="Dashboard stats temporarily unavailable")


@dashboard_router.get(
    "/activity",
    response_model=DashboardActivityResponse,
    responses={503: {"description": "Activity feed temporarily unavailable"}},
)
async def get_dashboard_activity(
    limit: int = Query(default=5, ge=1, le=20, description="Number of activities to return"),
    current_user: User = Depends(get_current_user),
) -> DashboardActivityResponse:
    """
    Retourne l'activité récente pour la home page du Portal.

    Data Sources (CAB-840):
    - Loki for activity logs
    - Returns 503 if Loki unavailable
    """
    user_id = current_user.id
    tenant_id = _usage_tenant(current_user)

    logger.info(f"Fetching dashboard activity for user={user_id} limit={limit}")

    try:
        activity = await metrics_service.get_dashboard_activity(user_id, tenant_id, limit)
        return DashboardActivityResponse(activity=activity)
    except Exception as e:
        logger.error(f"Failed to fetch dashboard activity: {e}")
        raise HTTPException(status_code=503, detail="Activity feed temporarily unavailable")


class TokenUsageResponse(BaseModel):
    """Token usage per tenant."""

    tenant_id: str
    time_range: str
    total_tokens: int = 0
    by_tool: dict[str, int] = {}


class TokenUsageCompareResponse(BaseModel):
    """Token usage comparison."""

    tenant_id: str
    time_range: str
    total_before: int = 0
    total_after: int = 0
    total_saved: int = 0
    by_tool: dict[str, dict] = {}


def _prometheus_sample_value(item: dict) -> float:
    value = float(item.get("value", [0, "0"])[1])
    return value if math.isfinite(value) else 0.0


# ============================================================
# GET /v1/usage/tokens - Token consumption (CAB-881)
# ============================================================


@router.get("/tokens", response_model=TokenUsageResponse)
async def get_token_usage(
    time_range: str = Query(default="24h", description="Time range: 1h, 6h, 24h, 7d, 30d"),
    current_user: User = Depends(get_current_user),
):
    """Return token consumption for the authenticated tenant.

    Queries Prometheus for stoa_mcp_gateway_tokens_by_tenant metrics.
    Used by `stoactl token-usage`.

    CAB-881: Tenant-scoped — only returns data for the caller's tenant.
    """
    tenant_id = _usage_tenant(current_user)

    logger.info(f"Fetching token usage for tenant={tenant_id} range={time_range}")

    prom = PrometheusClient()
    if not prom.is_enabled:
        raise HTTPException(status_code=503, detail="Prometheus not available")

    try:
        tenant_id = prom._validate_identifier(tenant_id, "tenant_id")
        time_range = prom._validate_time_range(time_range)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Query total tokens by tool for this tenant
    prefix = "stoa_mcp_gateway"
    query = f'sum by (tool_name) (increase({prefix}_tokens_by_tenant{{tenant_id="{tenant_id}"}}[{time_range}]))'

    try:
        result = await prom._query(query)
    except Exception as e:
        logger.error(f"Prometheus query failed: {e}")
        raise HTTPException(status_code=503, detail="Metrics temporarily unavailable")

    # Parse Prometheus result into structured response
    tools = {}
    total_tokens = 0
    for item in result:
        tool_name = item.get("metric", {}).get("tool_name", "unknown")
        count = int(_prometheus_sample_value(item))
        tools[tool_name] = count
        total_tokens += count

    return {
        "tenant_id": tenant_id,
        "time_range": time_range,
        "total_tokens": total_tokens,
        "by_tool": tools,
    }


# ============================================================
# GET /v1/usage/tokens/compare - Before/after optimization (CAB-881)
# ============================================================


@router.get("/tokens/compare", response_model=TokenUsageCompareResponse)
async def get_token_usage_compare(
    time_range: str = Query(default="24h", description="Time range: 1h, 6h, 24h, 7d, 30d"),
    current_user: User = Depends(get_current_user),
):
    """Compare token consumption before and after transformation.

    Uses the transformer_reduction_ratio metric to compute savings.
    Used by `stoactl token-usage --compare`.
    """
    tenant_id = _usage_tenant(current_user)

    prom = PrometheusClient()
    if not prom.is_enabled:
        raise HTTPException(status_code=503, detail="Prometheus not available")

    try:
        tenant_id = prom._validate_identifier(tenant_id, "tenant_id")
        time_range = prom._validate_time_range(time_range)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    prefix = "stoa_mcp_gateway"

    # Total tokens (after transformation — what was actually sent)
    query_after = f'sum by (tool_name) (increase({prefix}_tokens_by_tenant{{tenant_id="{tenant_id}"}}[{time_range}]))'
    # Avg reduction ratio per tool
    query_ratio = f"avg by (tool_name) ({prefix}_transformer_reduction_ratio{{}})"

    try:
        result_after = await prom._query(query_after)
        result_ratio = await prom._query(query_ratio)
    except Exception as e:
        logger.error(f"Prometheus query failed: {e}")
        raise HTTPException(status_code=503, detail="Metrics temporarily unavailable")

    # Build ratio lookup
    ratios = {}
    for item in result_ratio:
        tool_name = item.get("metric", {}).get("tool_name", "unknown")
        ratios[tool_name] = _prometheus_sample_value(item)

    # Calculate before/after per tool
    tools = {}
    total_after = 0
    total_before = 0
    for item in result_after:
        tool_name = item.get("metric", {}).get("tool_name", "unknown")
        after = int(_prometheus_sample_value(item))
        ratio = ratios.get(tool_name, 0.0)
        # before = after / (1 - ratio), if ratio > 0
        before = int(after / (1 - ratio)) if ratio < 1.0 and ratio > 0 else after
        tools[tool_name] = {
            "before": before,
            "after": after,
            "saved": before - after,
            "reduction_pct": f"{ratio * 100:.1f}%",
        }
        total_after += after
        total_before += before

    return {
        "tenant_id": tenant_id,
        "time_range": time_range,
        "total_before": total_before,
        "total_after": total_after,
        "total_saved": total_before - total_after,
        "by_tool": tools,
    }
