# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for legacy deployment route deprecation."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.schemas.deployment import DeploymentResponse
from src.services.deployment_service import LifecycleDeploymentPathError
from src.services.git_provider import get_git_provider

DEPLOY_SVC_PATH = "src.routers.deployments.DeploymentService"


def _mock_deployment() -> MagicMock:
    """Build a deployment mock with the fields used by DeploymentResponse."""
    now = datetime.utcnow()
    return MagicMock(
        id=uuid4(),
        tenant_id="acme",
        api_id="api-1",
        api_name="Test API",
        environment="staging",
        version="1.0.0",
        status="pending",
        deployed_by="admin@acme.com",
        created_at=now,
        updated_at=now,
        completed_at=None,
        error_message=None,
        rollback_of=None,
        rollback_version=None,
        gateway_id=None,
        spec_hash=None,
        commit_sha=None,
        attempt_count=0,
    )


_VALID_DEPLOY_PAYLOAD = {
    "api_id": "api-1",
    "api_name": "Test API",
    "environment": "staging",
    "version": "1.0.0",
}


def test_regression_legacy_create_deployment_is_deprecated_in_openapi(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    legacy_path = "/v1/tenants/{tenant_id}/deployments"
    assert paths[legacy_path]["post"]["deprecated"] is True
    assert paths[f"{legacy_path}/{{deployment_id}}/rollback"]["post"]["deprecated"] is True


@pytest.mark.parametrize(
    "operation, status", [("create", 201), ("create", 409), ("rollback", 201), ("rollback", 409), ("rollback", 404)]
)
def test_regression_legacy_create_deployment_sends_deprecation_headers(
    app_with_tenant_admin: FastAPI, operation: str, status: int
) -> None:
    mock_git = MagicMock(get_api=AsyncMock(return_value=None))
    app_with_tenant_admin.dependency_overrides[get_git_provider] = lambda: mock_git
    deployment = _mock_deployment()
    errors = {409: LifecycleDeploymentPathError("Use lifecycle deployment"), 404: ValueError("Deployment not found")}
    service = MagicMock(get_deployment=AsyncMock(return_value=deployment))
    setattr(service, f"{operation}_deployment", AsyncMock(return_value=deployment, side_effect=errors.get(status)))
    path = "/v1/tenants/acme/deployments"
    suffix, payload = ("", _VALID_DEPLOY_PAYLOAD) if operation == "create" else (f"/{deployment.id}/rollback", {})
    with patch(DEPLOY_SVC_PATH, return_value=service):
        response = TestClient(app_with_tenant_admin).post(path + suffix, json=payload)
    assert response.status_code == status
    assert response.headers["Deprecation"] == "true"
    if status == 201:
        assert response.json() == DeploymentResponse.model_validate(deployment).model_dump(mode="json")
    else:
        assert response.json() == {"detail": str(errors[status])}
    expected_link = '</v1/tenants/acme/apis/api-1/lifecycle/deployments>; rel="successor-version"'
    assert response.headers.get("Link") == (None if status == 404 else expected_link)
