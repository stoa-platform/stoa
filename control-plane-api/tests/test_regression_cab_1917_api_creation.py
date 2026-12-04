"""
Regression tests for CAB-1917 — Fix API creation and deployment pipeline.

Covers:
1. Legacy deployment endpoint returns deprecation headers
2. promotion approval no longer auto-deploys directly
3. list_apis returns 503 on errors (not empty list)
4. OpenAPI spec validation rejects invalid specs
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers import apis

# ---------------------------------------------------------------------------
# 1. Legacy deploy endpoint — deprecation headers and OpenAPI metadata
# ---------------------------------------------------------------------------


class TestRegression_LegacyDeployDeprecation:
    """Cover legacy deploy deprecation in the HTTP response and OpenAPI schema."""

    def test_regression_cab_2880_deploy_returns_deprecation_headers(self, client_as_tenant_admin: TestClient) -> None:
        with patch("src.routers.api_gateway_assignments.DeploymentOrchestrationService") as mock_svc_cls:
            mock_svc = MagicMock()
            mock_svc.deploy_api_to_env = AsyncMock(return_value=[MagicMock(id="dep-1")])
            mock_svc_cls.return_value = mock_svc

            response = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis/test-api/deploy",
                json={"environment": "dev"},
            )

        assert response.status_code == 201
        assert response.headers["Deprecation"] == "true"
        assert response.headers["Sunset"] == "2026-06-01"
        assert response.headers["Link"] == '</v1/tenants/{tenant_id}/promotions>; rel="successor-version"'

    def test_regression_cab_2880_only_legacy_deploy_is_deprecated_in_openapi(self, app: FastAPI) -> None:
        paths = app.openapi()["paths"]
        deploy_path = "/v1/tenants/{tenant_id}/apis/{api_id}/deploy"

        assert paths[deploy_path]["post"]["deprecated"] is True
        assert paths[f"{deploy_path}/validate"]["post"].get("deprecated", False) is False


# ---------------------------------------------------------------------------
# 2. approval flow does not double-trigger deployment
# ---------------------------------------------------------------------------


class TestRegression_AutoDeployOnPromotion:
    """CAB-1917: approve_promotion() must not bypass ApiLifecycleService."""

    @pytest.mark.asyncio
    async def test_approve_does_not_call_auto_deploy(self):
        from uuid import uuid4

        from src.services.promotion_service import PromotionService

        mock_db = AsyncMock()
        svc = PromotionService(mock_db)

        # Set up a mock promotion in PENDING state
        mock_promotion = MagicMock()
        mock_promotion.id = uuid4()
        mock_promotion.status = "pending"
        mock_promotion.requested_by = "other-user"
        mock_promotion.target_environment = "staging"
        mock_promotion.api_id = "api-123"
        mock_promotion.source_environment = "dev"
        target_gateway_id = uuid4()
        mock_promotion.target_gateway_ids = [str(target_gateway_id)]

        svc.repo = MagicMock()
        svc.repo.get_by_id_and_tenant = AsyncMock(return_value=mock_promotion)
        svc.repo.update = AsyncMock(return_value=mock_promotion)

        mock_orch = MagicMock()
        mock_orch.auto_deploy_on_promotion = AsyncMock(return_value=["dep1"])

        with (
            patch("src.services.promotion_service.kafka_service") as mock_kafka,
            patch(
                "src.services.deployment_orchestration_service.DeploymentOrchestrationService",
                return_value=mock_orch,
            ),
            patch("src.services.promotion_service.notify_promotion_event", new_callable=AsyncMock),
        ):
            mock_kafka.publish = AsyncMock()
            # Also patch the lazy import inside approve_promotion
            with patch.dict(
                "sys.modules",
                {
                    "src.services.deployment_orchestration_service": MagicMock(
                        DeploymentOrchestrationService=MagicMock(return_value=mock_orch)
                    )
                },
            ):
                await svc.approve_promotion(
                    tenant_id="acme",
                    promotion_id=mock_promotion.id,
                    approved_by="admin",
                    user_id="user-1",
                )

            mock_orch.auto_deploy_on_promotion.assert_not_called()


class TestRegression_PromotionReplayCompletion:
    """CAB-1917: replayed lifecycle promotions must not stay promoting forever."""

    @pytest.mark.asyncio
    async def test_replayed_promoting_deployment_completes_when_already_synced(self):
        from datetime import UTC, datetime

        from src.models.gateway_deployment import DeploymentSyncStatus
        from src.models.promotion import PromotionStatus
        from tests.test_api_lifecycle_promotion import (
            _actor,
            _api,
            _deploy_sync_publish_source,
            _gateway,
            _promote_command,
            _service,
        )

        api = _api()
        dev_gateway = _gateway(environment="dev")
        staging_gateway = _gateway(environment="staging")
        service, repository, audit, _ = _service(api=api, gateways=[dev_gateway, staging_gateway])
        await _deploy_sync_publish_source(service, repository)

        first = await service.promote_to_environment(_promote_command(), _actor())
        target_deployment = repository.deployments[(api.id, staging_gateway.id)]
        target_deployment.sync_status = DeploymentSyncStatus.SYNCED
        target_deployment.synced_generation = target_deployment.desired_generation
        target_deployment.last_sync_success = datetime.now(UTC)

        second = await service.promote_to_environment(_promote_command(), _actor())

        stored_promotion = repository.promotions[first.promotion_id]
        assert second.result == "unchanged"
        assert second.promotion_id == first.promotion_id
        assert second.promotion_status == PromotionStatus.PROMOTED.value
        assert stored_promotion.target_deployment_id == target_deployment.id
        assert stored_promotion.completed_at is not None
        assert audit.events[-1]["details"]["promotion_status"] == PromotionStatus.PROMOTED.value


# ---------------------------------------------------------------------------
# 3. list_apis error handling
# ---------------------------------------------------------------------------


class TestRegression_ListApisErrorHandling:
    """CAB-1917: list_apis must return 503 when backend fails, not empty list."""

    def test_catalog_error_returns_503(self, client_as_tenant_admin):
        with patch("src.routers.apis.CatalogRepository") as mock_repo_cls:
            mock_repo = AsyncMock()
            mock_repo.get_portal_apis = AsyncMock(side_effect=ConnectionError("DB unreachable"))
            mock_repo_cls.return_value = mock_repo
            resp = client_as_tenant_admin.get("/v1/tenants/acme/apis")

        assert resp.status_code == 503
        assert "temporarily unavailable" in resp.json()["detail"]

    def test_catalog_error_does_not_return_200_empty(self, client_as_tenant_admin):
        with patch("src.routers.apis.CatalogRepository") as mock_repo_cls:
            mock_repo = AsyncMock()
            mock_repo.get_portal_apis = AsyncMock(side_effect=RuntimeError("timeout"))
            mock_repo_cls.return_value = mock_repo
            resp = client_as_tenant_admin.get("/v1/tenants/acme/apis")

        assert resp.status_code != 200


# ---------------------------------------------------------------------------
# 4. OpenAPI spec validation
# ---------------------------------------------------------------------------


class TestRegression_OpenAPISpecValidation:
    """CAB-1917: create_api must validate OpenAPI spec syntax."""

    def test_valid_openapi_30_accepted(self, client_as_tenant_admin):
        spec = '{"openapi": "3.0.3", "info": {"title": "Test", "version": "1.0"}, "paths": {}}'
        with (
            patch("src.routers.apis.git_service") as mock_git,
            patch("src.routers.apis.kafka_service") as mock_kafka,
        ):
            mock_git._project = True
            mock_git.list_apis = AsyncMock(return_value=[])
            mock_git.create_api = AsyncMock()
            mock_kafka.emit_api_created = AsyncMock()
            mock_kafka.emit_audit_event = AsyncMock()

            resp = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis",
                json={
                    "name": "test-api",
                    "display_name": "Test API",
                    "backend_url": "https://api.example.com",
                    "openapi_spec": spec,
                },
            )

        assert resp.status_code == 200

    def test_regression_cab_2856_unsupported_openapi_version_rejected(self, client_as_tenant_admin):
        spec = '{"openapi": "4.0.0", "info": {"title": "Test", "version": "1.0"}, "paths": {}}'
        with patch("src.routers.apis.git_service") as mock_git:
            mock_git._project = True
            mock_git.list_apis = AsyncMock(return_value=[])

            resp = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis",
                json={
                    "name": "test-api",
                    "display_name": "Test API",
                    "backend_url": "https://api.example.com",
                    "openapi_spec": spec,
                },
            )

        assert resp.status_code == 400
        detail = resp.json()["detail"]
        assert "Unsupported OpenAPI version" in detail
        assert "4.0.0" in detail

    def test_invalid_json_spec_rejected(self, client_as_tenant_admin):
        with patch("src.routers.apis.git_service") as mock_git:
            mock_git._project = True
            mock_git.list_apis = AsyncMock(return_value=[])

            resp = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis",
                json={
                    "name": "test-api",
                    "display_name": "Test API",
                    "backend_url": "https://api.example.com",
                    "openapi_spec": "{invalid json!!!",
                },
            )

        assert resp.status_code == 400
        assert "Invalid OpenAPI spec" in resp.json()["detail"]

    def test_create_rejects_yaml_sequence_without_side_effects(
        self, client_as_tenant_admin: TestClient, mock_db_session: AsyncMock
    ) -> None:
        with (
            patch("src.routers.apis.settings.GITOPS_CREATE_API_ENABLED", False),
            patch("src.routers.apis.kafka_service", autospec=True) as mock_kafka,
        ):
            response = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis",
                json={
                    "name": "test-api",
                    "display_name": "Test API",
                    "backend_url": "https://api.example.com",
                    "openapi_spec": "- openapi: 3.0.3\n- paths: {}\n",
                },
            )

        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid OpenAPI spec: must be a JSON/YAML object"
        assert not any(call.args[0].is_insert for call in mock_db_session.execute.call_args_list)
        mock_db_session.commit.assert_not_called()
        mock_kafka.emit_api_created.assert_not_called()
        mock_kafka.emit_audit_event.assert_not_called()

    def test_gitops_create_rejects_non_object_spec_before_building_git_client(
        self, client_as_tenant_admin: TestClient
    ) -> None:
        with (
            patch.object(apis.settings, "GITOPS_CREATE_API_ENABLED", True),
            patch.object(apis.settings, "GITOPS_ELIGIBLE_TENANTS", ["acme"]),
            patch.object(apis, "_create_api_gitops", wraps=apis._create_api_gitops) as gitops_create,
            patch.object(apis, "_build_catalog_git_client", autospec=True) as build_git_client,
        ):
            response = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis",
                json={
                    "name": "test-api",
                    "display_name": "Test API",
                    "backend_url": "https://api.example.com",
                    "openapi_spec": "- openapi: 3.0.3\n- paths: {}\n",
                },
            )

        gitops_create.assert_awaited_once()
        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid OpenAPI spec: must be a JSON/YAML object"
        build_git_client.assert_not_called()

    def test_spec_missing_version_rejected(self, client_as_tenant_admin):
        with patch("src.routers.apis.git_service") as mock_git:
            mock_git._project = True
            mock_git.list_apis = AsyncMock(return_value=[])

            resp = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis",
                json={
                    "name": "test-api",
                    "display_name": "Test API",
                    "backend_url": "https://api.example.com",
                    "openapi_spec": '{"info": {"title": "No version"}}',
                },
            )

        assert resp.status_code == 400
        assert "missing" in resp.json()["detail"].lower()

    def test_no_spec_still_accepted(self, client_as_tenant_admin):
        """No spec = no validation needed (spec is optional)."""
        with (
            patch("src.routers.apis.git_service") as mock_git,
            patch("src.routers.apis.kafka_service") as mock_kafka,
        ):
            mock_git._project = True
            mock_git.list_apis = AsyncMock(return_value=[])
            mock_git.create_api = AsyncMock()
            mock_kafka.emit_api_created = AsyncMock()
            mock_kafka.emit_audit_event = AsyncMock()

            resp = client_as_tenant_admin.post(
                "/v1/tenants/acme/apis",
                json={
                    "name": "test-api",
                    "display_name": "Test API",
                    "backend_url": "https://api.example.com",
                },
            )

        assert resp.status_code == 200
