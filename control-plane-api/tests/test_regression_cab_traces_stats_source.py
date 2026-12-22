# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Source filtering on tenant-scoped pipeline trace statistics (CAB-3294, CAB-1977)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles

from src.auth.dependencies import User, get_current_user
from src.database import get_db
from src.models.traces_db import PipelineTraceDB, TraceStatusDB
from src.routers.traces import router

_SUCCESS = TraceStatusDB.SUCCESS
_FAILED = TraceStatusDB.FAILED
_RUNNING = TraceStatusDB.IN_PROGRESS

# (trace_id, tenant_id, trigger_source, status, total_duration_ms)
_ROWS = [
    ("e1", "acme", "envoy", _SUCCESS, 100),
    ("e2", "acme", "envoy", _FAILED, 300),
    ("e3", "acme", "envoy", _RUNNING, None),
    ("g1", "acme", "gitlab", _SUCCESS, 1000),
    ("g2", "acme", "gitlab", _SUCCESS, 2000),
    ("f1", "other-tenant", "envoy", _SUCCESS, 5000),
    ("f2", "other-tenant", "envoy", _SUCCESS, 7000),
    ("f3", "other-tenant", "gitlab", _SUCCESS, 9000),
]


def _stats(total: int, avg_duration_ms: int, success_rate: float, **by_status: int) -> dict:
    return {
        "total": total,
        "by_status": {status.value: by_status.get(status.value, 0) for status in TraceStatusDB},
        "avg_duration_ms": avg_duration_ms,
        "success_rate": success_rate,
    }


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type: object, _compiler: object, **_kw: object) -> str:
    return "JSON"


@pytest.fixture
async def app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


@pytest.fixture
async def stats_client(app: FastAPI, mock_user_viewer: User) -> AsyncIterator[AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(PipelineTraceDB.__table__.create)

    async with AsyncSession(engine) as session:
        for minute, (trace_id, tenant, source, status, duration) in enumerate(_ROWS):
            session.add(
                PipelineTraceDB(
                    id=trace_id,
                    tenant_id=tenant,
                    trigger_type="pipeline",
                    trigger_source=source,
                    status=status,
                    environment="prod",
                    total_duration_ms=duration,
                    created_at=datetime(2026, 1, 1, 0, minute, tzinfo=UTC),
                )
            )
        await session.commit()

        app.dependency_overrides[get_current_user] = lambda: mock_user_viewer
        app.dependency_overrides[get_db] = lambda: session
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    await engine.dispose()


async def test_regression_cab_3294_stats_envoy_source_counts_only_envoy(stats_client: AsyncClient) -> None:
    response = await stats_client.get("/v1/traces/stats", params={"source": "envoy"})

    assert response.status_code == 200
    # e1 + e2 + e3 only: gitlab traces and the other tenant's traces are excluded.
    assert response.json() == _stats(3, 200, 50.0, success=1, failed=1, in_progress=1)


async def test_regression_cab_3294_stats_without_source_unchanged(stats_client: AsyncClient) -> None:
    response = await stats_client.get("/v1/traces/stats")

    assert response.status_code == 200
    # Every source of the caller's tenant: e1, e2, e3, g1, g2.
    assert response.json() == _stats(5, 850, 75.0, success=3, failed=1, in_progress=1)


@pytest.mark.parametrize("source", ["unknown", "ENVOY", "gitlab"])
async def test_regression_cab_3294_stats_unknown_source_rejected(stats_client: AsyncClient, source: str) -> None:
    response = await stats_client.get("/v1/traces/stats", params={"source": source})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "source"]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"source": "envoy"}, _stats(2, 6000, 100.0, success=2)),
        ({}, _stats(3, 7000, 100.0, success=3)),
    ],
    ids=["envoy", "no-source"],
)
async def test_regression_cab_3294_stats_tenant_isolation(
    stats_client: AsyncClient, mock_user_viewer: User, params: dict[str, str], expected: dict
) -> None:
    mock_user_viewer.tenant_id = "other-tenant"

    response = await stats_client.get("/v1/traces/stats", params=params)

    assert response.status_code == 200
    # Only f1, f2 (and f3 without source): none of the acme traces leak into the other tenant's stats.
    assert response.json() == expected


@pytest.mark.parametrize("params", [{}, {"source": "envoy"}], ids=["no-source", "envoy"])
async def test_regression_cab_3294_stats_require_tenant(
    stats_client: AsyncClient, mock_user_viewer: User, params: dict[str, str]
) -> None:
    mock_user_viewer.tenant_id = None

    response = await stats_client.get("/v1/traces/stats", params=params)

    assert response.status_code == 403
    assert response.json()["detail"] == "Authenticated tenant is required"


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"source": "envoy"}, _stats(5, 3100, 75.0, success=3, failed=1, in_progress=1)),
        ({}, _stats(8, 3485, 85.7, success=6, failed=1, in_progress=1)),
    ],
    ids=["envoy", "no-source"],
)
async def test_regression_cab_3294_stats_cpi_admin_all_tenants(
    stats_client: AsyncClient, mock_user_viewer: User, params: dict[str, str], expected: dict
) -> None:
    mock_user_viewer.roles = ["cpi-admin"]
    mock_user_viewer.tenant_id = None

    response = await stats_client.get("/v1/traces/stats", params=params)

    assert response.status_code == 200
    assert response.json() == expected


async def test_regression_cab_3294_stats_source_param_matches_list(app: FastAPI) -> None:
    paths = app.openapi()["paths"]

    def source_param(path: str) -> dict:
        return next(p for p in paths[path]["get"]["parameters"] if p["name"] == "source")

    stats_param = source_param("/v1/traces/stats")
    assert stats_param == source_param("/v1/traces")
    assert stats_param["required"] is False
    assert stats_param["description"] == "Filter by trace trigger source"
