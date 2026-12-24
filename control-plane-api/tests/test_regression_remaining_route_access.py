# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Access rules of the telemetry, OAuth client and trace routes."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.auth import User, get_current_user
from src.routers.telemetry import settings
from src.routers.traces import get_service

INGEST = "/internal/telemetry/ingest"
ENTRIES = {"entries": [{"gateway_type": "kong"}]}
TRACE_PATHS = [
    "/v1/traces/t1",
    "/v1/traces/t1/timeline",
    "/v1/traces/stats/ai-sessions",
    "/v1/traces/export/ai-sessions",
]


def _client(app: FastAPI, role: str | None, tenant_id: str | None = "acme") -> TestClient:
    if role:
        user = User(id="u1", email="u1@example.com", username="u1", roles=[role], tenant_id=tenant_id)
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_overrides(app: FastAPI):
    yield
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("configured", "presented", "status"),
    [("", None, 401), ("", "", 401), ("sample", None, 401), ("sample", "other", 401), ("sample", "sample", 200)],
)
def test_regression_telemetry_needs_the_internal_key(app, monkeypatch, configured, presented, status) -> None:
    monkeypatch.setattr(settings, "TELEMETRY_INTERNAL_API_KEY", SecretStr(configured))
    headers = {} if presented is None else {"X-Internal-Api-Key": presented}
    client = _client(app, None)
    with patch("src.routers.telemetry.telemetry_collector.ingest", new=AsyncMock(return_value=True)) as ingest:
        assert client.post(INGEST, json=ENTRIES, headers=headers).status_code == status
        assert ingest.called is (status == 200)
    assert client.get("/internal/telemetry/status", headers=headers).status_code == status


@pytest.mark.parametrize(("role", "status"), [(None, 401), ("viewer", 403), ("devops", 403)])
def test_regression_oauth_client_changes_need_an_administrator(app, role, status) -> None:
    client = _client(app, role)
    with patch("src.routers.oauth_clients.IdentityGovernanceService") as service:
        assert client.post("/v1/oauth-clients/", json={"client_name": "sample"}).status_code == status
        assert client.delete("/v1/oauth-clients/c1").status_code == status
    service.assert_not_called()


@pytest.mark.parametrize("path", TRACE_PATHS)
@pytest.mark.parametrize(("role", "status"), [(None, 401), ("viewer", 403), ("tenant-admin", 403)])
def test_regression_trace_reads_need_a_tenant(app, path, role, status) -> None:
    service = AsyncMock()
    app.dependency_overrides[get_service] = lambda: service
    assert _client(app, role, tenant_id=None).get(path).status_code == status
    assert service.mock_calls == []


def test_regression_deployment_status_is_checked(app) -> None:
    body = {"api_name": "pets", "tenant_id": "acme", "status": "unknown"}
    assert _client(app, "devops").post("/v1/events/deployment-result", json=body).status_code == 422
