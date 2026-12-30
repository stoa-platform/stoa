# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for the public plan contract in both OpenAPI snapshots."""

import json
from pathlib import Path

import pytest

from src.main import app

ROOT = Path(__file__).resolve().parents[2]
ROUTE = "/v1/portal/plans/{tenant_id}"
PUBLIC_FIELDS = {
    "id",
    "slug",
    "name",
    "description",
    "tenant_id",
    "rate_limit_per_second",
    "rate_limit_per_minute",
    "daily_request_limit",
    "monthly_request_limit",
    "burst_limit",
    "requires_approval",
    "status",
    "created_at",
    "updated_at",
}


@pytest.mark.parametrize(
    "snapshot_path", ["control-plane-api/openapi-snapshot.json", "apis/control-plane-api/openapi.json"]
)
def test_regression_portal_plans_contract(snapshot_path: str) -> None:
    snapshot = json.loads((ROOT / snapshot_path).read_text(encoding="utf-8"))
    live = app.openapi()
    path_item = snapshot["paths"][ROUTE]
    assert set(path_item) == {"get"}

    operation = path_item["get"]
    assert operation == live["paths"][ROUTE]["get"]
    assert operation["operationId"] == "list_portal_plans"
    response = operation["responses"]["200"]["content"]["application/json"]
    assert response["schema"]["$ref"] == "#/components/schemas/PortalPlanListResponse"

    schemas = snapshot["components"]["schemas"]
    plan_list = schemas["PortalPlanListResponse"]
    assert "items" in plan_list["required"]
    items = plan_list["properties"]["items"]
    assert items["type"] == "array"
    assert items["items"]["$ref"] == "#/components/schemas/PortalPlanResponse"

    plan = schemas["PortalPlanResponse"]
    assert set(plan["properties"]) == PUBLIC_FIELDS
    assert set(plan["required"]) == PUBLIC_FIELDS
    for name in ("PortalPlanListResponse", "PortalPlanResponse"):
        assert schemas[name] == live["components"]["schemas"][name]
        assert {"auto_approve_roles", "created_by", "pricing_metadata"}.isdisjoint(schemas[name]["properties"])


def test_regression_cab_3362_docs_download(tmp_path):
    import subprocess
    import sys

    generated = tmp_path / "download.json"
    subprocess.run(  # noqa: S603 - fixed local Python command
        [sys.executable, "-I", "generate_openapi.py", "--download-only", str(generated)],
        cwd=ROOT / "control-plane-api",
        check=True,
    )
    assert generated.read_bytes() == (ROOT / "apis/control-plane-api/openapi.json").read_bytes()
    assert all("/internal/" not in path for path in json.loads(generated.read_bytes())["paths"])


def test_regression_cab_3362_docs_scope():
    spec = json.loads((ROOT / "apis/control-plane-api/openapi.json").read_text(encoding="utf-8"))
    used = {tag for item in spec["paths"].values() for op in item.values() for tag in op.get("tags", [])}
    declared = {tag["name"] for tag in spec["tags"]}
    assert declared <= used
    assert not any("internal" in tag.lower() for tag in declared | used)
    assert not any("internal" in path.lower().split("/") for path in spec["paths"])
    assert "post" in spec["paths"]["/v1/subscriptions/validate-key"]


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        ("\n/x get\n  ", ""),
        ("/x get\n/x get", "duplicate path /x"),
        ("/x", "missing method for /x"),
        ("/gone get", "unknown operation GET /gone"),
        ("/x post", "unknown operation POST /x"),
        ("/x get", "not allowed with argument"),
    ],
)
def test_regression_cab_3362_download_validation(tmp_path, lines, message):
    import shutil
    import subprocess
    import sys

    root = tmp_path / "api"
    (root / "src").mkdir(parents=True)
    (tmp_path / "apis/control-plane-api").mkdir(parents=True)
    shutil.copyfile(ROOT / "control-plane-api/generate_openapi.py", root / "generate_openapi.py")
    (root / "src/main.py").write_text(
        "import sys\napp = sys.modules[__name__]\ndef openapi(): return {'paths': {'/x': {'get': {}}}, 'components': {}}",
        encoding="utf-8",
    )
    (root / "docs-operations.txt").write_text(lines, encoding="utf-8")
    snapshot = root / "openapi-snapshot.json"
    snapshot.write_bytes(b"{}")
    download = tmp_path / "apis/control-plane-api/openapi.json"
    args = ["--output", "x", "--download-only", "y"] if message.startswith("not allowed") else []
    run = subprocess.run(  # noqa: S603 - fixed generator and test inputs
        [sys.executable, "-I", "generate_openapi.py", *args], cwd=root, capture_output=True, encoding="utf-8"
    )
    if message:
        assert run.returncode and message in run.stderr and "Traceback" not in run.stderr
        assert snapshot.read_bytes() == b"{}" and not download.exists()
    else:
        assert run.returncode == 0
        assert "/x" in json.loads(download.read_bytes())["paths"]


def test_regression_cab_3362_download_credentials():
    spec = json.loads((ROOT / "apis/control-plane-api/openapi.json").read_bytes())
    schemas = spec["components"]["schemas"]
    assert schemas["ServiceAccountCreated"]["example"]["client_secret"] == "<YOUR_CLIENT_SECRET>"
    assert schemas["KeyRotationResponse"]["example"]["new_api_key"] == "<YOUR_API_KEY>"
