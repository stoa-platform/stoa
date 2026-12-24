"""Authenticated Prometheus metrics proxy (CAB-2029).

Replaces the unauthenticated nginx /prometheus/ pass-through with JWT-validated
endpoints that inject tenant_id filtering into PromQL queries.

- cpi-admin: queries run unmodified (sees all tenants)
- tenant-admin/devops/viewer: tenant_id label injected into every PromQL query
"""

from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth.dependencies import User
from ..auth.rbac import decide_tenant_access, require_role
from ..services.prometheus_client import PrometheusClient
from ..services.promql_scope import scope_to_tenant

router = APIRouter(prefix="/v1/metrics", tags=["Metrics"])

_READ_ROLES = ["cpi-admin", "tenant-admin", "devops", "viewer"]

# Singleton — shares config from settings
_prometheus = PrometheusClient()


def _scoped_query(promql: str, user: User) -> str:
    """Return the query as is for a cpi-admin, and limited to the caller's tenant for everyone else."""
    if "cpi-admin" in user.roles:
        return promql
    tenant_id = decide_tenant_access(user, mode="filter")
    try:
        return scope_to_tenant(promql, str(tenant_id))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/query")
async def prometheus_query(
    query: str = Query(..., description="PromQL instant query"),
    user: User = Depends(require_role(_READ_ROLES)),
):
    """Execute an authenticated Prometheus instant query.

    Tenant isolation: non-admin users have tenant_id injected into the PromQL.
    """
    promql = _scoped_query(query, user)

    result = await _prometheus.query(promql)
    if result is None:
        raise HTTPException(status_code=503, detail="Metrics source is unavailable")

    return {"status": "success", "data": result}


@router.get("/query_range")
async def prometheus_query_range(
    query: str = Query(..., description="PromQL range query"),
    start: float = Query(..., description="Start timestamp (epoch seconds)"),
    end: float = Query(..., description="End timestamp (epoch seconds)"),
    step: str = Query("60s", description="Query resolution step"),
    user: User = Depends(require_role(_READ_ROLES)),
):
    """Execute an authenticated Prometheus range query.

    Tenant isolation: non-admin users have tenant_id injected into the PromQL.
    """
    from datetime import UTC, datetime

    promql = _scoped_query(query, user)

    start_dt = datetime.fromtimestamp(start, tz=UTC)
    end_dt = datetime.fromtimestamp(end, tz=UTC)

    result = await _prometheus.query_range(promql, start_dt, end_dt, step)
    if result is None:
        raise HTTPException(status_code=503, detail="Metrics source is unavailable")

    return {"status": "success", "data": result}
