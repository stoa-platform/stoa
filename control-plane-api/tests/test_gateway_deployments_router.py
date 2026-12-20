"""Tests for gateway deployments router — /v1/admin/deployments"""

import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.dialects import sqlite
from sqlalchemy.sql import Select

SVC_PATH = "src.routers.gateway_deployments.GatewayDeploymentService"
ORCH_PATH = "src.routers.gateway_deployments.DeploymentOrchestrationService"
REPO_PATH = "src.routers.gateway_deployments.GatewayDeploymentRepository"


def _assert_catalog_entries(
    client: TestClient,
    session: AsyncMock,
    entries: list[tuple[str, str, str | None]],
    expected_names: list[str],
) -> None:
    def execute(statement: Select) -> SimpleNamespace:
        query = str(statement.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("CREATE TABLE api_catalog (id, api_name, tenant_id, version, status, deleted_at)")
            connection.executemany(
                "INSERT INTO api_catalog VALUES (?, ?, ?, ?, ?, ?)",
                [(str(uuid4()), name, "acme", "1.0.0", status, deleted_at) for name, status, deleted_at in entries],
            )
            rows = [SimpleNamespace(**row) for row in connection.execute(query)]
        return SimpleNamespace(all=lambda: rows)

    session.execute.side_effect = execute
    response = client.get("/v1/admin/deployments/catalog-entries")
    assert response.status_code == 200
    assert [entry["api_name"] for entry in response.json()] == expected_names


class TestCatalogEntries:
    def test_catalog_entries_include_ready_api(
        self, client_as_cpi_admin: TestClient, mock_db_session: AsyncMock
    ) -> None:
        _assert_catalog_entries(client_as_cpi_admin, mock_db_session, [("validated", "ready", None)], ["validated"])

    def test_catalog_entries_exclude_draft_and_archived(
        self, client_as_cpi_admin: TestClient, mock_db_session: AsyncMock
    ) -> None:
        entries = [("unvalidated", "draft", None), ("retired", "archived", None)]
        _assert_catalog_entries(client_as_cpi_admin, mock_db_session, entries, [])

    def test_catalog_entries_keep_legacy_active(
        self, client_as_cpi_admin: TestClient, mock_db_session: AsyncMock
    ) -> None:
        _assert_catalog_entries(client_as_cpi_admin, mock_db_session, [("legacy", "active", None)], ["legacy"])


def _mock_deployment(**overrides):
    """Build a mock deployment object matching GatewayDeploymentResponse schema."""
    dep = MagicMock()
    dep.id = overrides.get("id", uuid4())
    dep.api_catalog_id = overrides.get("api_catalog_id", uuid4())
    dep.gateway_instance_id = overrides.get("gateway_instance_id", uuid4())
    dep.desired_state = overrides.get("desired_state", {"spec": {}})
    dep.desired_at = overrides.get("desired_at", "2026-01-01T00:00:00")
    dep.actual_state = overrides.get("actual_state")
    dep.actual_at = overrides.get("actual_at")
    dep.sync_status = overrides.get("sync_status", "pending")
    dep.last_sync_attempt = overrides.get("last_sync_attempt")
    dep.last_sync_success = overrides.get("last_sync_success")
    dep.sync_error = overrides.get("sync_error")
    dep.sync_attempts = overrides.get("sync_attempts", 0)
    dep.gateway_resource_id = overrides.get("gateway_resource_id")
    dep.created_at = overrides.get("created_at", "2026-01-01T00:00:00")
    dep.updated_at = overrides.get("updated_at", "2026-01-01T00:00:00")
    return dep


class TestDeployAPI:
    def test_deploy_success(self, client_as_cpi_admin, mock_db_session):
        dep = _mock_deployment()
        with (
            patch(ORCH_PATH) as MockOrch,
            patch(SVC_PATH) as MockSvc,
        ):
            orch = MockOrch.return_value
            orch.preflight_api_to_gateways = AsyncMock(return_value=[MagicMock(deployable=True)])
            instance = MockSvc.return_value
            instance.deploy_api = AsyncMock(return_value=[dep])
            resp = client_as_cpi_admin.post(
                "/v1/admin/deployments",
                json={
                    "api_catalog_id": str(uuid4()),
                    "gateway_instance_ids": [str(uuid4())],
                },
            )

        assert resp.status_code == 201

    def test_deploy_not_found(self, client_as_cpi_admin, mock_db_session):
        with patch(ORCH_PATH) as MockOrch:
            orch = MockOrch.return_value
            orch.preflight_api_to_gateways = AsyncMock(side_effect=ValueError("API not found"))
            resp = client_as_cpi_admin.post(
                "/v1/admin/deployments",
                json={
                    "api_catalog_id": str(uuid4()),
                    "gateway_instance_ids": [str(uuid4())],
                },
            )

        assert resp.status_code == 404

    def test_deploy_forbidden_for_tenant_admin(self, client_as_tenant_admin):
        resp = client_as_tenant_admin.post(
            "/v1/admin/deployments",
            json={
                "api_catalog_id": str(uuid4()),
                "gateway_instance_ids": [str(uuid4())],
            },
        )
        assert resp.status_code == 403

    def test_deploy_preflight_failure_blocks_dispatch(self, client_as_cpi_admin, mock_db_session):
        gateway_id = uuid4()
        with (
            patch(ORCH_PATH) as MockOrch,
            patch(SVC_PATH) as MockSvc,
        ):
            orch = MockOrch.return_value
            orch.preflight_api_to_gateways = AsyncMock(
                return_value=[
                    MagicMock(
                        deployable=False,
                        as_dict=MagicMock(
                            return_value={
                                "gateway_id": str(gateway_id),
                                "gateway_name": "connect-webmethods-dev",
                                "target_gateway_type": "webmethods",
                                "deployable": False,
                                "errors": [
                                    {
                                        "gateway_id": str(gateway_id),
                                        "gateway_name": "connect-webmethods-dev",
                                        "target_gateway_type": "webmethods",
                                        "code": "openapi_operation_responses_missing",
                                        "message": "webMethods requires each OpenAPI operation to declare non-empty responses",
                                        "path": "openapi_spec.paths./query.get.responses",
                                    }
                                ],
                            }
                        ),
                    )
                ]
            )
            svc = MockSvc.return_value
            svc.deploy_api = AsyncMock()

            resp = client_as_cpi_admin.post(
                "/v1/admin/deployments",
                json={
                    "api_catalog_id": str(uuid4()),
                    "gateway_instance_ids": [str(gateway_id)],
                },
            )

        assert resp.status_code == 400
        assert resp.json()["detail"]["code"] == "deployment_preflight_failed"
        assert resp.json()["detail"]["targets"][0]["errors"][0]["code"] == "openapi_operation_responses_missing"
        svc.deploy_api.assert_not_awaited()


class TestListDeployments:
    def test_list_returns_paginated(self, client_as_cpi_admin, mock_db_session):
        dep = _mock_deployment()
        dep_dict = {
            "id": dep.id,
            "api_catalog_id": dep.api_catalog_id,
            "gateway_instance_id": dep.gateway_instance_id,
            "desired_state": dep.desired_state,
            "desired_at": dep.desired_at,
            "actual_state": dep.actual_state,
            "actual_at": dep.actual_at,
            "sync_status": dep.sync_status,
            "last_sync_attempt": dep.last_sync_attempt,
            "last_sync_success": dep.last_sync_success,
            "sync_error": dep.sync_error,
            "sync_attempts": dep.sync_attempts,
            "gateway_resource_id": dep.gateway_resource_id,
            "created_at": dep.created_at,
            "updated_at": dep.updated_at,
            "gateway_name": None,
            "gateway_display_name": None,
            "gateway_type": None,
            "gateway_environment": None,
        }
        with patch(REPO_PATH) as MockRepo:
            instance = MockRepo.return_value
            instance.list_all = AsyncMock(return_value=([dep_dict], 1))
            resp = client_as_cpi_admin.get("/v1/admin/deployments")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["page"] == 1

    def test_list_allowed_for_tenant_admin(self, client_as_tenant_admin, mock_db_session):
        with patch(REPO_PATH) as MockRepo:
            instance = MockRepo.return_value
            instance.list_all = AsyncMock(return_value=([], 0))
            resp = client_as_tenant_admin.get("/v1/admin/deployments")

        assert resp.status_code == 200

    def test_list_forbidden_for_viewer(self, client_as_no_tenant_user):
        resp = client_as_no_tenant_user.get("/v1/admin/deployments")
        assert resp.status_code == 403


class TestGetDeploymentStatus:
    def test_status_summary(self, client_as_cpi_admin, mock_db_session):
        counts = {"pending": 2, "synced": 5, "failed": 1}
        with patch(REPO_PATH) as MockRepo:
            instance = MockRepo.return_value
            instance.get_status_summary = AsyncMock(return_value=counts)
            resp = client_as_cpi_admin.get("/v1/admin/deployments/status")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 8


class TestConsoleDeploymentContract:
    def test_console_contract_separates_deployment_status_from_gateway_health(
        self,
        client_as_cpi_admin,
        mock_db_session,
    ):
        row = {
            "deployment_id": str(uuid4()),
            "api_catalog_id": str(uuid4()),
            "api_id": "fapi-banking",
            "api_name": "fapi-banking",
            "tenant_id": "banking-demo",
            "environment": "dev",
            "desired_state": {"api_name": "fapi-banking", "spec_hash": "abc123"},
            "desired_source": "db_shortcut",
            "git_sync_status": "missing_commit",
            "desired_commit_sha": None,
            "desired_git_path": "tenants/banking-demo/apis/fapi-banking",
            "gateway_target": {
                "id": str(uuid4()),
                "name": "connect-webmethods-dev",
                "display_name": "STOA Gateway (connect)",
                "environment": "dev",
                "deployment_mode": "connect",
                "target_gateway_type": "webmethods",
                "topology": "remote-agent",
                "source": "self_register",
            },
            "deployment_status": "synced",
            "gateway_health": "offline",
            "last_ack": "2026-01-01T00:00:00Z",
            "promotion_state": None,
            "sync_error": None,
        }
        with patch(REPO_PATH) as MockRepo:
            instance = MockRepo.return_value
            instance.list_console_contract = AsyncMock(return_value=([row], 1))
            resp = client_as_cpi_admin.get("/v1/admin/deployments/console")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        item = body["items"][0]
        assert item["deployment_status"] == "synced"
        assert item["gateway_health"] == "offline"
        assert item["desired_source"] == "db_shortcut"
        assert item["git_sync_status"] == "missing_commit"
        assert item["gateway_target"]["deployment_mode"] == "connect"
        assert item["gateway_target"]["target_gateway_type"] == "webmethods"
        assert item["gateway_target"]["topology"] == "remote-agent"

    def test_console_contract_forbidden_for_viewer(self, client_as_no_tenant_user):
        resp = client_as_no_tenant_user.get("/v1/admin/deployments/console")
        assert resp.status_code == 403


class TestGetSingleDeployment:
    def test_get_success(self, client_as_cpi_admin, mock_db_session):
        dep = _mock_deployment()
        # Endpoint now uses a direct SELECT with JOIN — mock db.execute result
        mock_row = MagicMock()
        mock_row.GatewayDeployment = dep
        mock_row.gateway_name = "stoa-dev"
        mock_row.gateway_display_name = "STOA Dev"
        mock_row.gateway_type = "stoa_edge_mcp"
        mock_row.gateway_environment = "dev"

        mock_result = MagicMock()
        mock_result.one_or_none.return_value = mock_row
        mock_db_session.execute = AsyncMock(return_value=mock_result)

        resp = client_as_cpi_admin.get(f"/v1/admin/deployments/{uuid4()}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["gateway_name"] == "stoa-dev"
        assert body["gateway_type"] == "stoa_edge_mcp"
        assert body["gateway_environment"] == "dev"

    def test_get_not_found(self, client_as_cpi_admin, mock_db_session):
        mock_result = MagicMock()
        mock_result.one_or_none.return_value = None
        mock_db_session.execute = AsyncMock(return_value=mock_result)

        resp = client_as_cpi_admin.get(f"/v1/admin/deployments/{uuid4()}")
        assert resp.status_code == 404


class TestUndeploy:
    def test_undeploy_success(self, client_as_cpi_admin, mock_db_session):
        with patch(SVC_PATH) as MockSvc:
            instance = MockSvc.return_value
            instance.undeploy = AsyncMock(return_value=None)
            resp = client_as_cpi_admin.delete(f"/v1/admin/deployments/{uuid4()}")

        assert resp.status_code == 204

    def test_undeploy_not_found(self, client_as_cpi_admin, mock_db_session):
        with patch(SVC_PATH) as MockSvc:
            instance = MockSvc.return_value
            instance.undeploy = AsyncMock(side_effect=ValueError("Not found"))
            resp = client_as_cpi_admin.delete(f"/v1/admin/deployments/{uuid4()}")

        assert resp.status_code == 404


class TestForceSync:
    def test_force_sync_success(self, client_as_cpi_admin, mock_db_session):
        dep = _mock_deployment()
        with patch(SVC_PATH) as MockSvc:
            instance = MockSvc.return_value
            instance.force_sync = AsyncMock(return_value=dep)
            resp = client_as_cpi_admin.post(f"/v1/admin/deployments/{uuid4()}/sync")

        assert resp.status_code == 200
