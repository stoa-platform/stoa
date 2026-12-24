"""The PostgreSQL audit trail does not depend on OpenSearch.

Mutating requests are written to ``audit_events`` whatever the state of
OpenSearch, once the request (and its own transaction) is finished.
"""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi import Depends, FastAPI, Request
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import OpenSearchAuditConfig, settings
from src.database import close_db, get_db
from src.main import app as real_app
from src.models.audit_chain import AuditChainHead
from src.models.audit_event import AuditEvent
from src.opensearch.audit_middleware import AuditMiddleware
from src.opensearch.opensearch_integration import OpenSearchService, setup_opensearch
from src.services.audit_service import AuditService

PATH = "/v1/tenants/acme/apis"
WRITE_PG_AUDIT = AuditMiddleware._write_pg_audit  # conftest replaces it while tests run


async def _send(app: FastAPI, method: str = "POST", path: str = PATH, **kwargs) -> Response:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://t") as client:
        return await asyncio.wait_for(client.request(method, path, **kwargs), timeout=10)


@pytest.fixture
async def dead_opensearch(monkeypatch):
    """OpenSearch configured on a port where nothing listens."""
    service = OpenSearchService(OpenSearchAuditConfig(host="http://127.0.0.1:9", verify_certs=False, timeout=1))
    monkeypatch.setattr(OpenSearchService, "_instance", service)
    yield service
    await service.disconnect()


@pytest.fixture
async def audit_db(monkeypatch, integration_db):
    """The real write, on an engine created in this test's event loop."""
    monkeypatch.setattr(AuditMiddleware, "_write_pg_audit", WRITE_PG_AUDIT)
    monkeypatch.setattr("src.database._engine", None)
    monkeypatch.setattr("src.database._async_session_local", None)
    yield integration_db
    await close_db()


@pytest.fixture
def calls(monkeypatch) -> list[tuple]:
    """Ordered record of what reaches each store."""
    seen: list[tuple] = []

    async def pg_write(_self, **fields):
        seen.append(("pg", fields))

    monkeypatch.setattr(AuditMiddleware, "_write_pg_audit", pg_write)
    return seen


def _build_app(audit_logger=None) -> FastAPI:
    app = FastAPI()

    @app.api_route(PATH, methods=["GET", "POST"])
    async def ok():
        return {"ok": True}

    @app.post("/v1/tenants/acme/boom")
    async def boom():
        raise RuntimeError("boom")

    app.add_middleware(AuditMiddleware, audit_logger=audit_logger)
    return app


def _logger(calls, error: Exception | None = None) -> MagicMock:
    async def log(event):
        calls.append(("opensearch", event))
        if error:
            raise error

    return MagicMock(log=log)


async def test_mutation_is_written_to_pg_when_opensearch_is_unreachable(dead_opensearch, calls):
    assert await setup_opensearch(FastAPI()) is False
    response = await _send(_build_app())

    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"]
    assert [store for store, _ in calls] == ["pg"]
    expected = {"method": "POST", "path": PATH, "status_code": 200, "outcome": "success"}
    assert expected.items() <= calls[0][1].items()


async def test_pg_is_written_before_opensearch_and_survives_its_failure(calls):
    response = await _send(_build_app(_logger(calls, error=ConnectionError("down"))))
    assert response.status_code == 200
    assert [store for store, _ in calls] == ["pg", "opensearch"]


async def test_mutation_that_raises_is_written_to_pg_as_a_500(dead_opensearch, calls):
    response = await _send(_build_app(), path="/v1/tenants/acme/boom")
    assert response.status_code == 500
    assert [store for store, _ in calls] == ["pg"]
    assert (calls[0][1]["status_code"], calls[0][1]["outcome"]) == (500, "error")


async def test_reads_go_to_opensearch_only(dead_opensearch, calls):
    assert (await _send(_build_app(), method="GET")).status_code == 200
    assert calls == []
    assert (await _send(_build_app(_logger(calls)), method="GET")).status_code == 200
    assert [store for store, _ in calls] == ["opensearch"]


async def test_audit_enabled_false_still_turns_both_stores_off(dead_opensearch, monkeypatch, calls):
    monkeypatch.setattr(settings.opensearch_audit, "audit_enabled", False)

    assert (await _send(_build_app())).status_code == 200
    assert calls == []


CORRELATION_ID_MAX = AuditEvent.__table__.c.correlation_id.type.length


@pytest.mark.parametrize(
    "value", ["bench-0a1b2c3d4e5f", "3f2b8c1e-5d4a-4e6f-9a7b-0c1d2e3f4a5b", "a" * CORRELATION_ID_MAX]
)
async def test_caller_correlation_id_is_kept(calls, value):
    response = await _send(_build_app(_logger(calls)), headers={"X-Correlation-ID": value})
    assert response.headers["X-Correlation-ID"] == value
    assert (calls[0][1]["correlation_id"], calls[1][1].correlation_id) == (value, value)


@pytest.mark.parametrize("value", [None, "", "a" * (CORRELATION_ID_MAX + 1), "two words", b"caf\xe9", b"a\x00b"])
async def test_other_correlation_ids_are_replaced_by_a_uuid(calls, value):
    headers = {} if value is None else {"X-Correlation-ID": value}
    response = await _send(_build_app(_logger(calls)), headers=headers)
    generated = response.headers["X-Correlation-ID"]
    assert str(UUID(generated)) == generated
    assert (calls[0][1]["correlation_id"], calls[1][1].correlation_id) == (generated, generated)


TENANTS = "/v1/tenants/"
PATH_MAX, RESOURCE_ID_MAX = (AuditEvent.__table__.c[name].type.length for name in ("path", "resource_id"))
SEGMENTS = {
    "id_at_the_limit": "a" * RESOURCE_ID_MAX,
    "id_over_the_limit": "a" * (RESOURCE_ID_MAX + 1),
    "path_at_the_limit": "a" * (PATH_MAX - len(TENANTS)),
    "path_over_the_limit": "a" * (PATH_MAX - len(TENANTS) + 1),
    "nul": "a%00b",
    "many_nuls": "%00" * PATH_MAX,
}


@pytest.mark.parametrize("segment", SEGMENTS.values(), ids=SEGMENTS)
async def test_path_and_resource_id_fit_their_columns(calls, segment):
    await _send(_build_app(), path=TENANTS + segment)
    assert calls[0][1]["path"] == (TENANTS + segment)[:PATH_MAX]
    assert calls[0][1]["resource_id"] == segment[:RESOURCE_ID_MAX]


@pytest.mark.integration
async def test_unreachable_opensearch_leaves_a_row_in_audit_events(dead_opensearch, audit_db):
    assert await setup_opensearch(FastAPI()) is False
    correlation_id = str(uuid4())

    response = await _send(real_app, path="/v1/tenants", json={}, headers={"X-Correlation-ID": correlation_id})

    assert response.status_code in (401, 403)
    query = select(AuditEvent).where(AuditEvent.correlation_id == correlation_id)
    row = (await audit_db.execute(query)).scalar_one()
    assert (row.method, row.path, row.status_code) == ("POST", "/v1/tenants", response.status_code)
    assert (row.tenant_id, row.outcome, row.actor_type) == ("platform", "failure", "anonymous")
    assert row.row_hash


@pytest.mark.integration
async def test_route_that_audits_the_same_tenant_does_not_block(dead_opensearch, audit_db):
    tenant_id = f"tenant-{uuid4()}"
    app = FastAPI()

    @app.post(PATH)
    async def route(request: Request, db: AsyncSession = Depends(get_db)):
        request.state.user = {"sub": "u-1", "email": "a@example.test", "tenant_id": tenant_id}
        await AuditService(db).record_event(
            tenant_id=tenant_id, action="route", method="POST", path=PATH, resource_type="api"
        )
        return {"ok": True}

    app.add_middleware(AuditMiddleware)

    assert (await _send(app)).status_code == 200
    query = select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.created_at)
    rows = (await audit_db.execute(query)).scalars().all()
    assert [row.action for row in rows] == ["route", "tenant.created"]
    head = await audit_db.scalar(select(AuditChainHead).where(AuditChainHead.tenant_id == tenant_id))
    assert head.last_event_id == rows[-1].id


@pytest.mark.integration
@pytest.mark.parametrize("length", [CORRELATION_ID_MAX, CORRELATION_ID_MAX + 1, 4096])
async def test_response_correlation_id_finds_the_row(dead_opensearch, audit_db, length):
    sent = (uuid4().hex * 128)[:length]
    response = await _send(real_app, path="/v1/tenants", json={}, headers={"X-Correlation-ID": sent})

    query = select(AuditEvent).where(AuditEvent.correlation_id == response.headers["X-Correlation-ID"])
    row = (await audit_db.execute(query)).scalar_one()
    assert (row.path, row.status_code) == ("/v1/tenants", response.status_code)


@pytest.mark.integration
@pytest.mark.parametrize("segment", SEGMENTS.values(), ids=SEGMENTS)
async def test_every_path_leaves_a_row(dead_opensearch, audit_db, segment):
    response = await _send(real_app, path=TENANTS + segment)

    query = select(AuditEvent).where(AuditEvent.correlation_id == response.headers["X-Correlation-ID"])
    row = (await audit_db.execute(query)).scalar_one()
    assert (row.path, row.resource_id) == ((TENANTS + segment)[:PATH_MAX], segment[:RESOURCE_ID_MAX])
    assert (row.status_code, bool(row.row_hash)) == (response.status_code, True)
