# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the signed tool policy in the OpenAPI snapshot (CAB-3033)."""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"


def test_regression_cab_3033_tool_permissions() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    path_item = snapshot["paths"]["/v1/tenants/{tenant_id}/tool-permissions/artifact"]
    assert set(path_item) == {"get"}

    operation = path_item["get"]
    assert operation["operationId"] == "get_policy_artifact"
    assert operation["summary"] == "Read a complete signed tool policy"
    assert operation["tags"] == ["Tenant Tool Permissions"]
    assert "requestBody" not in operation

    parameters = {param["name"]: param for param in operation["parameters"]}
    assert set(parameters) == {"tenant_id", "reissue", "if-none-match"}
    tenant = parameters["tenant_id"]
    assert tenant["in"] == "path"
    assert tenant["required"] is True
    assert tenant["schema"]["type"] == "string"

    reissue = parameters["reissue"]
    assert reissue["in"] == "query"
    assert reissue["required"] is False
    assert reissue["schema"]["type"] == "boolean"
    assert reissue["schema"]["default"] is False

    validator = parameters["if-none-match"]
    assert validator["in"] == "header"
    assert validator["required"] is False
    assert validator["schema"]["anyOf"] == [{"type": "string"}, {"type": "null"}]

    responses = operation["responses"]
    assert set(responses) == {"200", "304", "422"}
    assert responses["200"]["content"] == {"application/jose": {"schema": {"type": "string"}}}
    assert responses["304"]["description"] == "The complete signed artifact is unchanged"
    assert "content" not in responses["304"]
    validation = responses["422"]["content"]["application/json"]["schema"]
    assert validation["$ref"] == "#/components/schemas/HTTPValidationError"
    assert "HTTPValidationError" in snapshot["components"]["schemas"]
