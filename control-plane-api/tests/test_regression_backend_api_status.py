# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_regression_backend_api_invalid_status_returns_422(app_with_tenant_admin: FastAPI) -> None:
    with TestClient(app_with_tenant_admin, raise_server_exceptions=False) as client:
        assert client.get("/v1/tenants/other/backend-apis?status=unknown").status_code == 403
        assert client.get("/v1/tenants/acme/backend-apis?status=unknown").status_code == 422
        assert client.get("/v1/tenants/acme/backend-apis?status=").status_code == 200
