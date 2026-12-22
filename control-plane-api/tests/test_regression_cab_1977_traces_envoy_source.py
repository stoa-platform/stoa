# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Source filtering on tenant-scoped pipeline traces (CAB-3291, CAB-1977)."""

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


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type: object, _compiler: object, **_kw: object) -> str:
    return "JSON"


@pytest.fixture
async def traces_client(mock_user_viewer: User) -> AsyncIterator[AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(PipelineTraceDB.__table__.create)

    async with AsyncSession(engine) as session:
        running = TraceStatusDB.IN_PROGRESS
        rows = [
            ("live", "acme", "envoy", running, "prod"),
            ("done", "acme", "envoy", TraceStatusDB.SUCCESS, "prod"),
            ("dev", "acme", "envoy", running, "dev"),
            ("other", "acme", "gitlab", running, "prod"),
            ("foreign", "other-tenant", "envoy", running, "prod"),
        ]
        for minute, (trace_id, tenant, source, status, environment) in enumerate(rows):
            session.add(
                PipelineTraceDB(
                    id=trace_id,
                    tenant_id=tenant,
                    trigger_type="pipeline",
                    trigger_source=source,
                    status=status,
                    environment=environment,
                    created_at=datetime(2026, 1, 1, 0, minute, tzinfo=UTC),
                )
            )
        await session.commit()

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user] = lambda: mock_user_viewer
        app.dependency_overrides[get_db] = lambda: session
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    await engine.dispose()


@pytest.mark.parametrize(
    ("path", "counter", "expected"),
    [
        ("?source=envoy", "total", ["dev", "done", "live"]),
        ("?source=envoy&status=in_progress&environment=prod&limit=1", "total", ["live"]),
        ("/live?source=envoy", "count", ["dev", "live"]),
        ("", "total", ["other", "dev", "done", "live"]),
        ("/live", "count", ["other", "dev", "live"]),
    ],
)
async def test_regression_cab_1977_traces_envoy_source_tenant(
    traces_client: AsyncClient, path: str, counter: str, expected: list[str]
) -> None:
    response = await traces_client.get(f"/v1/traces{path}")
    assert response.status_code == 200
    body = response.json()
    assert [trace["id"] for trace in body["traces"]] == expected
    assert body[counter] == len(expected)


@pytest.mark.parametrize("path", ["/v1/traces", "/v1/traces/live"])
async def test_regression_cab_1977_traces_envoy_source_unknown(traces_client: AsyncClient, path: str) -> None:
    response = await traces_client.get(path, params={"source": "unknown"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "source"]


@pytest.mark.parametrize("path", ["/v1/traces", "/v1/traces/live"])
async def test_regression_cab_1977_traces_envoy_source_admin(
    traces_client: AsyncClient, mock_user_viewer: User, path: str
) -> None:
    mock_user_viewer.roles = ["cpi-admin"]
    response = await traces_client.get(path, params={"source": "envoy"})
    assert response.status_code == 200
    traces = response.json()["traces"]
    assert {trace["tenant_id"] for trace in traces} == {"acme", "other-tenant"}
    assert {trace["trigger_source"] for trace in traces} == {"envoy"}


@pytest.mark.parametrize("path", ["/v1/traces", "/v1/traces/live"])
@pytest.mark.parametrize("params", [{}, {"source": "envoy"}], ids=["no-source", "envoy"])
async def test_regression_cab_3291_traces_require_tenant(
    traces_client: AsyncClient, mock_user_viewer: User, path: str, params: dict[str, str]
) -> None:
    mock_user_viewer.tenant_id = None
    response = await traces_client.get(path, params=params)
    assert response.status_code == 403
    assert response.json()["detail"] == "Authenticated tenant is required"
