# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Out-of-range pages, malformed ids and unknown filter values give a 422, not a 500 or an unbounded query."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ID = "00000000-0000-4000-8000-000000000001"
APP = "/v1/applications"
FINDINGS = "/v1/security/acme/findings"


def test_regression_every_page_parameter_is_bounded(app_with_cpi_admin: FastAPI) -> None:
    unbounded = []
    for path, operations in app_with_cpi_admin.openapi()["paths"].items():
        for operation in operations.values():
            for parameter in operation.get("parameters", []):
                needed = {"page": {"minimum"}, "page_size": {"minimum", "maximum"}, "limit": {"minimum", "maximum"}}
                missing = needed.get(parameter["name"], set()) - set(parameter["schema"])
                if missing and "anyOf" not in parameter["schema"]:
                    unbounded.append((path, parameter["name"], missing))
    assert unbounded == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/v1/tenants/acme/deployments?page=0", None),
        ("GET", "/v1/tenants/acme/deployments?page_size=101", None),
        ("GET", f"/v1/tenants/acme/deployments/{ID}/logs?limit=1001", None),
        ("GET", f"/v1/tenants/acme/deployments/{ID}/logs?after_seq=-1", None),
        ("GET", "/v1/tenants/acme/workflows/instances?page_size=-1", None),
        ("GET", "/v1/oauth-clients/?page=0", None),
        ("GET", f"{APP}?status=unknown", None),
        ("GET", f"{APP}/not-an-id", None),
        ("PATCH", f"{APP}/not-an-id", {}),
        ("DELETE", f"{APP}/not-an-id", None),
        ("POST", f"{APP}/not-an-id/regenerate-secret", None),
        ("GET", "/v1/admin/deployments?sync_status=unknown", None),
        ("GET", "/v1/admin/policies?policy_type=unknown", None),
        ("GET", "/v1/tenants/acme/federation/accounts?status=unknown", None),
        ("GET", f"/v1/tenants/acme/federation/accounts/{ID}/sub-accounts?status=unknown", None),
        ("POST", f"{FINDINGS}/not-an-id/resolve", None),
        ("POST", f"{FINDINGS}/ingest", {"scan_id": "not-an-id", "scanner": "trivy", "findings": []}),
    ],
)
def test_regression_invalid_values_are_a_422(app_with_cpi_admin: FastAPI, method: str, path: str, body) -> None:
    client = TestClient(app_with_cpi_admin, raise_server_exceptions=False)
    assert client.request(method, path, json=body).status_code == 422
