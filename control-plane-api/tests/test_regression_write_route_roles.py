# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Role matrix of the tenant routes that change data or return a credential."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth import User, get_current_user
from src.routers import chat

ID = "00000000-0000-4000-8000-000000000001"
ADMINS = {"cpi-admin", "tenant-admin"}
WRITERS = ADMINS | {"devops"}
ROUTES = [
    ("GET", f"/v1/consumers/acme/{ID}/credentials", None, WRITERS),
    ("POST", f"/v1/consumers/acme/{ID}/token-exchange", {"subject_token": "x"}, WRITERS),
    ("PATCH", f"/v1/tenants/acme/deployments/{ID}/status", {"status": "success"}, WRITERS),
    ("POST", "/v1/security/acme/findings/ingest", None, WRITERS),
    ("POST", f"/v1/security/acme/findings/{ID}/resolve", None, WRITERS),
    ("POST", "/v1/security/acme/scans?scanner=trivy", None, WRITERS),
    ("PUT", "/v1/security/acme/baseline", None, WRITERS),
    ("POST", "/v1/tenants/acme/llm/providers", None, ADMINS),
    ("DELETE", f"/v1/tenants/acme/llm/providers/{ID}", None, ADMINS),
    ("POST", "/v1/tenants/acme/llm/budget", None, ADMINS),
    ("PUT", "/v1/tenants/acme/llm/budget", None, ADMINS),
    ("DELETE", "/v1/tenants/acme/chat/conversations", None, ADMINS),
    ("DELETE", "/v1/tenants/acme/chat/conversations/purge", None, ADMINS),
]


def _client(app: FastAPI, role: str, tenant_id: str | None = "acme") -> TestClient:
    user = User(id="u1", email="u1@acme.com", username="u1", roles=[role], tenant_id=tenant_id)
    app.dependency_overrides[get_current_user] = lambda: user
    if not any(getattr(route, "path", "").startswith(chat.router.prefix) for route in app.routes):
        # CHAT_ENABLED is off in the tests: serve the chat routes next to the application.
        overrides, main_app = app.dependency_overrides, app
        app = FastAPI()
        app.dependency_overrides = overrides
        app.include_router(chat.router)
        app.mount("", main_app)
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("role", ["cpi-admin", "tenant-admin", "devops", "viewer"])
@pytest.mark.parametrize(("method", "path", "body", "allowed"), ROUTES)
def test_regression_role_matrix(app_with_tenant_admin: FastAPI, role, method, path, body, allowed) -> None:
    status = _client(app_with_tenant_admin, role).request(method, path, json=body).status_code
    # The mocked database makes an accepted call end in many ways, but never in a 403.
    assert (status != 403) is (role in allowed)


@pytest.mark.parametrize(("method", "path", "body", "allowed"), ROUTES)
def test_regression_other_tenant_is_refused(app_with_tenant_admin: FastAPI, method, path, body, allowed) -> None:
    if body is None and method in {"POST", "PUT"} and "resolve" not in path and "scans" not in path:
        pytest.skip("needs a full body; the tenant check is covered by the router tests")
    client = _client(app_with_tenant_admin, "tenant-admin", "globex")
    assert client.request(method, path, json=body).status_code == 403


@pytest.mark.parametrize(
    ("role", "user_id", "status"),
    [("viewer", "u1", 400), ("tenant-admin", "u2", 400), ("viewer", "u2", 403), ("devops", "u2", 403)],
)
def test_regression_key_rotation_needs_owner_or_admin(
    app_with_tenant_admin: FastAPI, role: str, user_id: str, status: int
) -> None:
    subscription = MagicMock(tenant_id="acme", subscriber_id=user_id)
    subscription.status.value = "revoked"  # An authorised call stops here, with a 400.
    with patch("src.routers.subscriptions.SubscriptionRepository") as repo:
        repo.return_value.get_by_id = AsyncMock(return_value=subscription)
        client = _client(app_with_tenant_admin, role)
        assert client.post(f"/v1/subscriptions/{ID}/rotate-key", json={}).status_code == status
