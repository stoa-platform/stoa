# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the portal plan listing in the OpenAPI snapshot (CAB-3032)."""

import json
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "openapi-snapshot.json"


def test_regression_cab_3032_portal_plans() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    path_item = snapshot["paths"]["/v1/portal/plans/{tenant_id}"]
    assert set(path_item) == {"get"}

    operation = path_item["get"]
    assert operation["operationId"] == "list_portal_plans"
    response = operation["responses"]["200"]["content"]["application/json"]
    assert response["schema"]["$ref"] == "#/components/schemas/PlanListResponse"

    schemas = snapshot["components"]["schemas"]
    plan_list = schemas["PlanListResponse"]
    assert "items" in plan_list["required"]
    items = plan_list["properties"]["items"]
    assert items["type"] == "array"
    assert items["items"]["$ref"] == "#/components/schemas/PlanResponse"
    assert "PlanResponse" in schemas
