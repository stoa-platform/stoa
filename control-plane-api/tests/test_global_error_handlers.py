"""Unit tests for global exception handlers in src/main.py (#523).

Covers the structured error taxonomy registered on the Control Plane API FastAPI
app: 409 IntegrityError, 503 OperationalError, 502 httpx.HTTPError, 500 generic
Exception (without leaking exception messages), and 422 RequestValidationError
credential redaction on MCP server routes.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
import sqlalchemy.exc
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel

from src.main import (
    app as main_app,
    catch_all_error_handler,
    external_mcp_servers_admin_router,
    httpx_error_handler,
    integrity_error_handler,
    operational_error_handler,
    tenant_mcp_servers_router,
    validation_error_handler,
)


class _SamplePayload(BaseModel):
    name: str
    api_key: str


@pytest.fixture
def error_client() -> TestClient:
    """Minimal FastAPI app wired with the real global exception handlers from src.main."""
    test_app = FastAPI()
    test_app.add_exception_handler(RequestValidationError, validation_error_handler)
    test_app.add_exception_handler(sqlalchemy.exc.IntegrityError, integrity_error_handler)
    test_app.add_exception_handler(sqlalchemy.exc.OperationalError, operational_error_handler)
    test_app.add_exception_handler(httpx.HTTPError, httpx_error_handler)
    test_app.add_exception_handler(Exception, catch_all_error_handler)

    @test_app.get("/raise/integrity")
    async def raise_integrity() -> None:
        raise sqlalchemy.exc.IntegrityError(
            "INSERT INTO apis ...",
            {},
            Exception("duplicate key value violates unique constraint uq_secret_slug"),
        )

    @test_app.get("/raise/integrity-no-orig")
    async def raise_integrity_no_orig() -> None:
        raise sqlalchemy.exc.IntegrityError("INSERT INTO apis ...", {}, None)

    @test_app.get("/raise/operational")
    async def raise_operational() -> None:
        raise sqlalchemy.exc.OperationalError(
            "SELECT 1",
            {},
            Exception("connection refused to postgres://admin:db-secret@db.internal:5432/stoa"),
        )

    @test_app.get("/raise/httpx-connect")
    async def raise_httpx_connect() -> None:
        raise httpx.ConnectError("failed connecting to https://keycloak.internal/secret-path")

    @test_app.get("/raise/httpx-timeout")
    async def raise_httpx_timeout() -> None:
        raise httpx.ReadTimeout("timed out calling https://gateway.internal/admin?token=leaked")

    @test_app.get("/raise/httpx-status")
    async def raise_httpx_status() -> None:
        req = httpx.Request("GET", "https://upstream.internal/private")
        resp = httpx.Response(503, request=req)
        raise httpx.HTTPStatusError("upstream 503 with internal-token", request=req, response=resp)

    @test_app.get("/raise/runtime")
    async def raise_runtime() -> None:
        raise RuntimeError("sensitive-internal-secret-details")

    @test_app.get("/raise/value")
    async def raise_value() -> None:
        raise ValueError("unexpected-password-hash-xyz")

    @test_app.post(f"{external_mcp_servers_admin_router.prefix}/validate-test")
    async def mcp_admin_validate(payload: _SamplePayload) -> dict[str, str]:
        return {"name": payload.name}

    @test_app.post(f"{tenant_mcp_servers_router.prefix}/validate-test")
    async def mcp_tenant_validate(payload: _SamplePayload) -> dict[str, str]:
        return {"name": payload.name}

    @test_app.post("/v1/regular-validate-test")
    async def regular_validate(payload: _SamplePayload) -> dict[str, str]:
        return {"name": payload.name}

    return TestClient(test_app, raise_server_exceptions=False)


class TestGlobalExceptionHandlerRegistration:
    """Verify the global handlers are registered on the production FastAPI app."""

    def test_main_app_registers_expected_exception_handlers(self) -> None:
        handlers = main_app.exception_handlers
        assert handlers[RequestValidationError] is validation_error_handler
        assert handlers[sqlalchemy.exc.IntegrityError] is integrity_error_handler
        assert handlers[sqlalchemy.exc.OperationalError] is operational_error_handler
        assert handlers[httpx.HTTPError] is httpx_error_handler
        assert handlers[Exception] is catch_all_error_handler


class TestDatabaseErrorHandlers:
    """Tests for 409 IntegrityError and 503 OperationalError handlers."""

    def test_integrity_error_returns_409_without_leaking_db_details(self, error_client: TestClient) -> None:
        resp = error_client.get("/raise/integrity")
        assert resp.status_code == 409
        assert resp.json() == {"detail": "Conflict: a resource with this identifier already exists."}
        assert "uq_secret_slug" not in resp.text
        assert "INSERT INTO" not in resp.text

    def test_integrity_error_without_orig_returns_409(self, error_client: TestClient) -> None:
        resp = error_client.get("/raise/integrity-no-orig")
        assert resp.status_code == 409
        assert resp.json() == {"detail": "Conflict: a resource with this identifier already exists."}

    def test_operational_error_returns_503_without_leaking_connection_details(self, error_client: TestClient) -> None:
        resp = error_client.get("/raise/operational")
        assert resp.status_code == 503
        assert resp.json() == {"detail": "Database service unavailable. Please retry later."}
        assert "db-secret" not in resp.text
        assert "postgres://" not in resp.text


class TestUpstreamHttpxErrorHandler:
    """Tests for 502 httpx.HTTPError handler across HTTP client failure subclasses."""

    @pytest.mark.parametrize(
        ("path", "leaked_fragment"),
        [
            ("/raise/httpx-connect", "keycloak.internal"),
            ("/raise/httpx-timeout", "token=leaked"),
            ("/raise/httpx-status", "internal-token"),
        ],
    )
    def test_httpx_error_returns_502_without_leaking_upstream_details(
        self, error_client: TestClient, path: str, leaked_fragment: str
    ) -> None:
        resp = error_client.get(path)
        assert resp.status_code == 502
        assert resp.json() == {"detail": "An upstream service is unavailable."}
        assert leaked_fragment not in resp.text


class TestCatchAllErrorHandler:
    """Tests for 500 catch-all Exception handler."""

    @pytest.mark.parametrize(
        ("path", "secret_message"),
        [
            ("/raise/runtime", "sensitive-internal-secret-details"),
            ("/raise/value", "unexpected-password-hash-xyz"),
        ],
    )
    def test_unhandled_exception_returns_500_without_leaking_message(
        self, error_client: TestClient, path: str, secret_message: str
    ) -> None:
        resp = error_client.get(path)
        assert resp.status_code == 500
        assert resp.json() == {"detail": "Internal server error."}
        assert secret_message not in resp.text


class TestValidationErrorHandler:
    """Tests for 422 RequestValidationError handler and MCP credential redaction."""

    @pytest.mark.parametrize(
        "prefix",
        [external_mcp_servers_admin_router.prefix, tenant_mcp_servers_router.prefix],
    )
    def test_mcp_routes_redact_unvalidated_input_on_422(self, error_client: TestClient, prefix: str) -> None:
        # Missing required `name`, while `api_key` carries a secret that must not be echoed.
        dummy_secret = f"dummy-mcp-{uuid.uuid4().hex}"
        resp = error_client.post(f"{prefix}/validate-test", json={"api_key": dummy_secret})
        assert resp.status_code == 422
        body = resp.json()
        assert "detail" in body and len(body["detail"]) == 1
        assert set(body["detail"][0].keys()) == {"loc", "msg", "type"}
        assert dummy_secret not in resp.text

    def test_non_mcp_route_uses_default_validation_response(self, error_client: TestClient) -> None:
        dummy_value = f"val-{uuid.uuid4().hex}"
        resp = error_client.post("/v1/regular-validate-test", json={"api_key": dummy_value})
        assert resp.status_code == 422
        body = resp.json()
        assert "detail" in body and len(body["detail"]) == 1
        assert body["detail"][0]["loc"] == ["body", "name"]
