# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Tenant-scoped trace CSV export and formula protection (CAB-3298, CAB-1977)."""

import csv
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles

from src.auth.dependencies import User, get_current_user
from src.database import get_db
from src.models.traces_db import PipelineTraceDB, TraceStatusDB
from src.routers.traces import router
from src.services.trace_service import TraceService

EXPORT = "/v1/traces/export"
HEADER = "trace_id,created_at,status,trigger_source,environment,total_duration_ms"


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type: object, _compiler: object, **_kw: object) -> str:
    return "JSON"


@pytest.fixture
async def trace_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(PipelineTraceDB.__table__.create)

    async with AsyncSession(engine) as session:
        rows = [
            ("first", "acme", "envoy", "prod", 42),
            ("second", "acme", "envoy", "prod", 0),
            ("dev", "acme", "envoy", "dev", 5),
            ("other", "acme", "gitlab", None, None),
            ("foreign", "other-tenant", "envoy", "prod", 7),
        ]
        for minute, (trace_id, tenant, source, environment, duration) in enumerate(rows):
            session.add(
                PipelineTraceDB(
                    id=trace_id,
                    tenant_id=tenant,
                    trigger_type="pipeline",
                    trigger_source=source,
                    environment=environment,
                    total_duration_ms=duration,
                    status=TraceStatusDB.SUCCESS,
                    created_at=datetime(2026, 12, 22, 10, minute, tzinfo=UTC),
                )
            )
        await session.commit()
        yield session
    await engine.dispose()


@pytest.fixture
async def traces_client(mock_user_viewer: User, trace_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: mock_user_viewer
    app.dependency_overrides[get_db] = lambda: trace_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_export_download_for_viewer(traces_client: AsyncClient) -> None:
    response = await traces_client.get(EXPORT)
    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == "text/csv"
    assert response.headers["content-disposition"] == 'attachment; filename="traces.csv"'
    # SQLite returns naive datetimes even for timezone-aware columns.
    assert response.text.splitlines() == [
        HEADER,
        "other,2026-12-22T10:03:00,success,gitlab,,",
        "dev,2026-12-22T10:02:00,success,envoy,dev,5",
        "second,2026-12-22T10:01:00,success,envoy,prod,0",
        "first,2026-12-22T10:00:00,success,envoy,prod,42",
    ]


async def test_empty_export(traces_client: AsyncClient) -> None:
    response = await traces_client.get(EXPORT, params={"environment": "missing"})
    assert response.status_code == 200
    assert response.text.splitlines() == [HEADER]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("source=envoy&limit=1", ["dev"]),
        ("source=envoy&environment=prod&limit=1", ["second"]),
        ("source=envoy&environment=prod", ["second", "first"]),
        ("environment=prod&limit=200", ["second", "first"]),
    ],
)
async def test_filters_before_limit(traces_client: AsyncClient, query: str, expected: list[str]) -> None:
    response = await traces_client.get(f"{EXPORT}?{query}")
    assert response.status_code == 200
    assert [row["trace_id"] for row in csv.DictReader(io.StringIO(response.text))] == expected


@pytest.mark.parametrize("query", ["", "?source=envoy"])
async def test_missing_tenant(traces_client: AsyncClient, mock_user_viewer: User, query: str) -> None:
    mock_user_viewer.tenant_id = None
    response = await traces_client.get(EXPORT + query)
    assert response.status_code == 403
    assert response.json()["detail"] == "Authenticated tenant is required"


async def test_admin_sees_all_tenants(traces_client: AsyncClient, mock_user_viewer: User) -> None:
    mock_user_viewer.roles = ["cpi-admin"]
    mock_user_viewer.tenant_id = None
    response = await traces_client.get(EXPORT, params={"source": "envoy"})
    assert response.status_code == 200
    assert [row["trace_id"] for row in csv.DictReader(io.StringIO(response.text))] == [
        "foreign",
        "dev",
        "second",
        "first",
    ]


def test_unauthenticated_export(client: TestClient) -> None:
    assert client.get(EXPORT).status_code in (401, 403)


async def test_no_read_role(traces_client: AsyncClient, mock_user_viewer: User) -> None:
    mock_user_viewer.roles = []
    assert (await traces_client.get(EXPORT)).status_code == 403


@pytest.mark.parametrize("query", ["source=gitlab", "limit=0", "limit=201"])
async def test_invalid_export_query(traces_client: AsyncClient, query: str) -> None:
    response = await traces_client.get(f"{EXPORT}?{query}")
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", query.split("=")[0]]


@pytest.mark.parametrize(
    "payload",
    ["=1", "+1", "-1", "@sum", "\ttext", "\rtext", "  =CMD()", "\x01+1+1", "\x00 \x1f@sum", " \ttext", "\x02\rtext"],
)
async def test_export_neutralizes_formulas(
    traces_client: AsyncClient, trace_session: AsyncSession, payload: str
) -> None:
    trace_session.add(
        PipelineTraceDB(
            id=payload,
            tenant_id="acme",
            trigger_type="pipeline",
            trigger_source=payload,
            environment=payload,
            created_at=datetime(2026, 12, 22, 11, tzinfo=UTC),
        )
    )
    await trace_session.commit()
    response = await traces_client.get(EXPORT, params={"limit": 1})
    assert response.status_code == 200
    row = next(csv.DictReader(io.StringIO(response.text, newline="")))
    for field in ("trace_id", "trigger_source", "environment"):
        assert row[field] == "'" + payload


def test_export_preserves_normal_text_and_utc_offset() -> None:
    trace = PipelineTraceDB(
        id="trace",
        created_at=datetime(2026, 12, 22, 10, tzinfo=UTC),
        status=TraceStatusDB.SUCCESS,
        trigger_source="envoy",
        environment='prod, "east"',
        total_duration_ms=0,
    )
    rows = list(csv.reader(io.StringIO(TraceService.export_traces_csv([trace]))))
    assert rows[1] == ["trace", "2026-12-22T10:00:00+00:00", "success", "envoy", 'prod, "east"', "0"]
