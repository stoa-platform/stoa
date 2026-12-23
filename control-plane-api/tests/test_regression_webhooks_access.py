# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Webhook routes work under /v1 with a real user, and follow the role and tenant rules."""

from collections.abc import Callable
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth import User, get_current_user
from src.services.webhook_service import WebhookService
from tests.test_tenant_webhooks import _make_delivery, _make_webhook

BODY = {"name": "hook", "url": "https://example.com/hook", "events": ["subscription.created"]}
ID = "00000000-0000-4000-8000-000000000001"  # Fixed: pytest-xdist needs stable test names.
ONE = f"/{ID}"
READS = [("GET", ""), ("GET", ONE), ("GET", f"{ONE}/deliveries")]
WRITES = [
    ("POST", "", BODY, 201),
    ("PATCH", ONE, {"name": "new"}, 200),
    ("DELETE", ONE, None, 204),
    ("POST", f"{ONE}/deliveries/{ID}/retry", None, 200),
]
As = Callable[[str, str | None], TestClient]


@pytest.fixture
def as_user(app_with_tenant_admin: FastAPI) -> As:
    def client(role: str, tenant_id: str | None) -> TestClient:
        user = User(id="u1", email="u1@acme.com", username="u1", roles=[role], tenant_id=tenant_id)
        app_with_tenant_admin.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app_with_tenant_admin)

    return client


@pytest.fixture(autouse=True)
def service() -> MagicMock:
    webhook = _make_webhook()
    svc = MagicMock(
        list_webhooks=AsyncMock(return_value=[webhook]),
        get_delivery_history=AsyncMock(return_value=[]),
        delete_webhook=AsyncMock(),
        retry_delivery=AsyncMock(return_value=_make_delivery()),
        **{f"{name}_webhook": AsyncMock(return_value=webhook) for name in ("get", "create", "update")},
    )
    with patch("src.routers.tenant_webhooks.WebhookService", return_value=svc):
        yield svc


@pytest.mark.parametrize(("role", "tenant"), [("cpi-admin", None), ("tenant-admin", "acme")])
@pytest.mark.parametrize(("method", "path", "body", "status"), WRITES)
def test_regression_admins_change_webhooks(as_user: As, role, tenant, method, path, body, status) -> None:
    response = as_user(role, tenant).request(method, f"/v1/tenants/acme/webhooks{path}", json=body)
    assert response.status_code == status


@pytest.mark.parametrize("role", ["devops", "viewer"])
def test_regression_other_roles_only_read_webhooks(as_user: As, role: str) -> None:
    client = as_user(role, "acme")
    for method, path in READS:
        assert client.request(method, f"/v1/tenants/acme/webhooks{path}").status_code == 200
    for method, path, body, _ in [*WRITES, ("POST", f"{ONE}/test", {"event_type": "subscription.created"}, 0)]:
        assert client.request(method, f"/v1/tenants/acme/webhooks{path}", json=body).status_code == 403


@pytest.mark.parametrize("tenant", ["globex", None])
def test_regression_other_tenants_are_refused(as_user: As, tenant: str | None) -> None:
    client = as_user("tenant-admin", tenant)
    for method, path, body in [*((m, p, None) for m, p in READS), *((m, p, b) for m, p, b, _ in WRITES)]:
        assert client.request(method, f"/v1/tenants/acme/webhooks{path}", json=body).status_code == 403


def test_regression_webhook_of_another_tenant_is_not_found(as_user: As, service: MagicMock) -> None:
    service.get_webhook.return_value = _make_webhook(tenant_id="globex")
    client = as_user("tenant-admin", "acme")
    for method, path, body, _ in WRITES[1:]:
        assert client.request(method, f"/v1/tenants/acme/webhooks{path}", json=body).status_code == 404


async def test_regression_retry_is_bound_to_its_webhook() -> None:
    db = AsyncMock(execute=AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None))))
    webhook_id = uuid4()
    assert await WebhookService(db).retry_delivery(uuid4(), webhook_id) is None
    where = db.execute.call_args.args[0].whereclause
    assert where.compile().params["webhook_id_1"] == webhook_id
