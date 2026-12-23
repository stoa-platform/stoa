# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Webhook routes read the caller as a User, not a dict."""

from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.test_tenant_webhooks import _make_webhook


def test_regression_webhooks_are_served_to_their_tenant_only(app_with_tenant_admin: FastAPI) -> None:
    client = TestClient(app_with_tenant_admin)
    with patch("src.routers.tenant_webhooks.WebhookService") as service:
        service.return_value.list_webhooks = AsyncMock(return_value=[_make_webhook()])
        response = client.get("/tenants/acme/webhooks")
        assert (response.status_code, response.json()["total"]) == (200, 1)
        assert client.get("/tenants/globex/webhooks").status_code == 403
    assert client.get("/tenants/globex/webhooks/events").status_code == 403


def test_regression_only_administrators_change_webhooks(app_with_viewer: FastAPI) -> None:
    path = "/tenants/acme/webhooks/00000000-0000-4000-8000-000000000001"
    assert TestClient(app_with_viewer).delete(path).status_code == 403
