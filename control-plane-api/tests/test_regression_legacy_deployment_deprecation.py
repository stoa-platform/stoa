# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.schemas.deployment import DeploymentResponse
from src.services.deployment_service import LifecycleDeploymentPathError
from src.services.git_provider import get_git_provider
from tests.test_deployments_router import _VALID_DEPLOY_PAYLOAD, DEPLOY_SVC_PATH, _mock_deployment


def test_regression_legacy_create_deployment_is_deprecated_in_openapi(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    legacy_path = "/v1/tenants/{tenant_id}/deployments"
    assert paths[legacy_path]["post"]["deprecated"] is True
    assert paths[f"{legacy_path}/{{deployment_id}}/rollback"]["post"]["deprecated"] is True


def test_regression_legacy_create_deployment_sends_deprecation_headers(app_with_tenant_admin: FastAPI) -> None:
    app_with_tenant_admin.dependency_overrides[get_git_provider] = lambda: Mock(get_api=AsyncMock(return_value=None))
    deployment = _mock_deployment()
    with patch(DEPLOY_SVC_PATH) as service:
        service.return_value.create_deployment = AsyncMock(return_value=deployment)
        response = TestClient(app_with_tenant_admin).post("/v1/tenants/acme/deployments", json=_VALID_DEPLOY_PAYLOAD)
    assert response.status_code == 201
    assert response.json() == DeploymentResponse.model_validate(deployment).model_dump(mode="json")
    assert response.headers["Deprecation"] == "true"
    assert response.headers["Link"] == '</v1/tenants/acme/apis/api-1/lifecycle/deployments>; rel="successor-version"'


def test_regression_legacy_rollback_lifecycle_rejection_stays_409(app_with_tenant_admin: FastAPI) -> None:
    # The rejection must not depend on any extra service call (a plain mock is not awaitable).
    error = LifecycleDeploymentPathError("Use POST /v1/tenants/{tenant_id}/apis/{api_id}/lifecycle/deployments")
    with patch(DEPLOY_SVC_PATH) as service:
        service.return_value.rollback_deployment = AsyncMock(side_effect=error)
        response = TestClient(app_with_tenant_admin).post(f"/v1/tenants/acme/deployments/{uuid4()}/rollback", json={})
    assert response.status_code == 409
    assert "lifecycle/deployments" in response.json()["detail"]
    assert response.headers["Deprecation"] == "true"
