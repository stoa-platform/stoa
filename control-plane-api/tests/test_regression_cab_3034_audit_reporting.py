# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for audit reporting in the OpenAPI snapshot (CAB-3034)."""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"


def test_regression_cab_3034_audit_reporting() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    for path, operation_id, response_model in (
        ("/v1/audit/{tenant_id}/stats", "get_audit_stats", "AuditStatsResponse"),
        ("/v1/audit/{tenant_id}/actions", "get_audit_actions", "AuditActionsResponse"),
    ):
        path_item = snapshot["paths"][path]
        assert set(path_item) == {"get"}
        operation = path_item["get"]
        assert operation["operationId"] == operation_id
        response = operation["responses"]["200"]["content"]["application/json"]
        assert response["schema"]["$ref"] == f"#/components/schemas/{response_model}"

    schemas = snapshot["components"]["schemas"]
    assert set(schemas["AuditActionCount"]["required"]) == {"action", "count"}
    assert set(schemas["AuditActionsResponse"]["required"]) == {"actions", "window_start", "window_end"}
    assert set(schemas["AuditStatsResponse"]["required"]) == {
        "total_events",
        "success_count",
        "failed_count",
        "unique_actors",
        "by_action",
        "by_status",
        "window_start",
        "window_end",
    }

    actions = schemas["AuditActionsResponse"]["properties"]["actions"]
    assert actions["type"] == "array"
    assert actions["items"]["$ref"] == "#/components/schemas/AuditActionCount"
