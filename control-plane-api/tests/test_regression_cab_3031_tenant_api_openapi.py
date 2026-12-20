# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the tenant API OpenAPI snapshot (CAB-3031)."""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"


def test_regression_cab_3031_tenant_api_openapi() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    path_item = snapshot["paths"]["/v1/tenants/{tenant_id}/apis/{api_id}/openapi"]
    assert set(path_item) == {"get"}

    operation = path_item["get"]
    assert operation["operationId"] == "get_api_openapi_spec"
    response = operation["responses"]["200"]["content"]["application/json"]
    assert response["schema"]["$ref"] == "#/components/schemas/APIOpenAPISpecResponse"

    schema = snapshot["components"]["schemas"]["APIOpenAPISpecResponse"]
    assert sorted(schema["required"]) == ["git_path", "source", "spec"]
