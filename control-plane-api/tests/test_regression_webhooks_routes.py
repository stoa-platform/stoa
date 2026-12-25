# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Webhook routes read the caller as a User, not a dict."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth import User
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


@pytest.mark.parametrize(
    ("role", "visible"), [("viewer", False), ("devops", False), ("tenant-admin", True), ("cpi-admin", True)]
)
def test_regression_webhook_settings_are_shown_to_administrators(
    app_with_viewer: FastAPI, mock_user_viewer: User, role: str, visible: bool
) -> None:
    mock_user_viewer.roles = [role]
    url, headers = "https://user:sample@hooks.example.com:8443/services/sample?key=sample", {"X-Sample": "sample"}
    webhook = _make_webhook(url=url)
    webhook.headers = headers
    client = TestClient(app_with_viewer)
    with patch("src.routers.tenant_webhooks.WebhookService") as service:
        service.return_value.list_webhooks = AsyncMock(return_value=[webhook])
        service.return_value.get_webhook = AsyncMock(return_value=webhook)
        listed = client.get("/tenants/acme/webhooks").json()["items"][0]
        single = client.get(f"/tenants/acme/webhooks/{webhook.id}").json()

    for body in (listed, single):
        if visible:
            assert (body["url"], body["headers"]) == (url, headers)
        else:
            assert (body["url"], body["headers"]) == ("https://hooks.example.com:8443/***", {"X-Sample": "***"})
            assert "sample" not in f"{body['url']}{body['headers']}"
