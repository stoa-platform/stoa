# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""An identifier of another tenant finds nothing, and catalog-wide routes need a platform administrator."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth import User, get_current_user
from src.models.gateway_instance import GatewayInstance, GatewayInstanceStatus
from src.repositories.portal_application import PortalApplicationRepository
from src.services.diagnostic_service import DiagnosticService
from src.services.git_provider import get_git_provider
from src.services.security_scanner_service import security_scanner_service

ID = "00000000-0000-4000-8000-000000000001"
GIT = "/v1/tenants/acme/git"
GIT_ROUTES = [
    ("GET", f"{GIT}/merge-requests", None),
    ("POST", f"{GIT}/merge-requests", {"title": "t", "source_branch": "b"}),
    ("POST", f"{GIT}/merge-requests/1/merge", None),
    ("GET", f"{GIT}/branches", None),
    ("POST", f"{GIT}/branches", {"name": "b"}),
]


def _client(app: FastAPI, role: str, tenant_id: str | None = "acme") -> TestClient:
    user = User(id="u1", email="u1@acme.com", username="u1", roles=[role], tenant_id=tenant_id)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app, raise_server_exceptions=False)


def _db(result: object = None) -> AsyncMock:
    rows = MagicMock(rowcount=0)
    rows.scalar_one_or_none.return_value = result
    rows.scalars.return_value.all.return_value = []
    return AsyncMock(execute=AsyncMock(return_value=rows))


def _filters(db: AsyncMock) -> str:
    statement = db.execute.call_args.args[0]
    return str(statement.whereclause.compile(compile_kwargs={"literal_binds": True}))


@pytest.mark.parametrize("role", ["tenant-admin", "devops", "viewer"])
@pytest.mark.parametrize(("method", "path", "body"), GIT_ROUTES)
def test_regression_catalog_wide_git_routes(app_with_tenant_admin: FastAPI, role, method, path, body) -> None:
    git = AsyncMock(is_connected=MagicMock(return_value=True))
    app_with_tenant_admin.dependency_overrides[get_git_provider] = lambda: git
    assert _client(app_with_tenant_admin, role).request(method, path, json=body).status_code == 403


@pytest.mark.parametrize(
    ("owner", "visibility", "role", "status"),
    [
        ("globex", None, "tenant-admin", 404),
        (None, {"tenant_ids": ["globex"]}, "tenant-admin", 404),
        ("acme", None, "tenant-admin", 503),
        ("globex", None, "cpi-admin", 503),
    ],
)
def test_regression_gateway_tools_follow_visibility(
    app_with_tenant_admin: FastAPI, owner, visibility, role, status
) -> None:
    gateway = GatewayInstance(tenant_id=owner, visibility=visibility, status=GatewayInstanceStatus.OFFLINE)
    with patch("src.routers.gateway_instances.GatewayInstanceService") as service:
        service.return_value.get_by_id = AsyncMock(return_value=gateway)
        client = _client(app_with_tenant_admin, role)
        # A visible gateway is offline here, which the route reports with a 503.
        assert client.get(f"/v1/admin/gateways/{ID}/tools").status_code == status
        if status == 404:
            assert client.post(f"/v1/admin/gateways/{ID}/health").status_code == 404


async def test_regression_diagnostics_stay_in_the_tenant() -> None:
    db = _db(GatewayInstance(tenant_id="globex"))
    assert (await DiagnosticService(db).check_connectivity("acme", ID)).stages[0].error == "Gateway not found"
    await DiagnosticService(db).diagnose("acme", ID, request_id="req-1")
    assert "tenant_id = 'acme'" in _filters(db)


def test_regression_diagnostics_need_a_tenant(app_with_tenant_admin: FastAPI) -> None:
    client = _client(app_with_tenant_admin, "tenant-admin", None)
    assert client.get(f"/v1/admin/diagnostics/{ID}?request_id=req-1").status_code == 403


async def test_regression_finding_is_resolved_in_its_tenant() -> None:
    db = _db()
    assert await security_scanner_service.resolve_finding("acme", ID, db) is False
    assert "tenant_id = 'acme'" in _filters(db)


def test_regression_workflow_audit_of_another_tenant(app_with_tenant_admin: FastAPI) -> None:
    with patch("src.routers.workflows.WorkflowService") as service:
        service.return_value.get_instance = AsyncMock(return_value=None)
        response = _client(app_with_tenant_admin, "viewer").get(f"/v1/tenants/acme/workflows/audit/{ID}")
    assert response.status_code == 404
    service.return_value.get_audit_log.assert_not_called()


@pytest.mark.parametrize(("tenant_id", "in_filter"), [("acme", True), (None, False)])
async def test_regression_application_list_scope(tenant_id: str | None, in_filter: bool) -> None:
    db = _db()
    await PortalApplicationRepository(db).list_by_owner("u1", tenant_id=tenant_id)
    assert "owner_id = 'u1'" in _filters(db)
    assert ("tenant_id = 'acme'" in _filters(db)) is in_filter
