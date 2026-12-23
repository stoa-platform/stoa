# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The Console calls the webhook routes under /v1, with a User and not a dict."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.test_tenant_webhooks import _make_webhook


@pytest.mark.parametrize("prefix", ["", "/v1"])
def test_regression_webhooks_are_served_to_their_tenant_only(app_with_tenant_admin: FastAPI, prefix: str) -> None:
    client = TestClient(app_with_tenant_admin)
    with patch("src.routers.tenant_webhooks.WebhookService") as service:
        service.return_value.list_webhooks = AsyncMock(return_value=[_make_webhook()])
        response = client.get(f"{prefix}/tenants/acme/webhooks")
        assert (response.status_code, response.json()["total"]) == (200, 1)
        assert client.get(f"{prefix}/tenants/globex/webhooks").status_code == 403
    assert client.get(f"{prefix}/tenants/globex/webhooks/events").status_code == 403
