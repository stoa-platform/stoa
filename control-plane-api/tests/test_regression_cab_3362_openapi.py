# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise the drift assertions with independent changes to the contract."""

import json

import pytest

from tests import test_openapi_contract as contract_tests


@pytest.mark.parametrize("change", ["add", "remove", "rename"])
def test_regression_cab_3362_drift_diagnostics(change, monkeypatch):
    contract = json.loads(contract_tests.SNAPSHOT_PATH.read_text(encoding="utf-8"))
    checks = contract_tests.TestOpenAPIContract()
    monkeypatch.setattr(checks, "_get_live_schema", lambda: contract)
    check = checks.test_openapi_paths_match_snapshot
    if change == "add":
        contract["paths"]["/unexpected"] = {}
        message = "Added: .*unexpected"
    elif change == "remove":
        del contract["paths"]["/v1/docs/search"]
        message = "Removed: .*docs/search"
    else:
        schemas = contract["components"]["schemas"]
        schemas["Renamed"] = schemas.pop("TenantResponse")
        check = checks.test_openapi_schemas_match_snapshot
        message = r"Added: .*Renamed.*\n.*Removed: .*TenantResponse"
    with pytest.raises(AssertionError, match=message):
        check()


def test_regression_cab_3362_package_release(tmp_path):
    import shutil
    import subprocess
    import sys

    root = contract_tests.SNAPSHOT_PATH.parent
    shutil.copytree(root / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(root / "generate_openapi.py", tmp_path / "generate_openapi.py")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.28.0"\n', encoding="utf-8")
    output = tmp_path / "release.json"
    subprocess.run(  # noqa: S603 - fixed command in a private test directory
        [sys.executable, "-I", "generate_openapi.py", "--output", str(output)], cwd=tmp_path, check=True
    )
    assert output.read_bytes() == contract_tests.SNAPSHOT_PATH.read_bytes()


def test_regression_cab_3362_drift_help(monkeypatch):
    checks = contract_tests.TestOpenAPIContract()
    monkeypatch.setattr(checks, "_get_live_schema", lambda: {})
    with pytest.raises(AssertionError, match=r"python -I generate_openapi.py.*npm run generate:api-types"):
        checks.test_regression_cab_3362_public_contract()


def test_regression_cab_3362_examples():
    import re

    schemas = contract_tests.SNAPSHOT_PATH.parent / "src/schemas"
    examples = []
    for path in schemas.glob("*.py"):
        examples.extend(
            re.findall(
                r'"(?:(?:new_)?api_key|header_value|secret|bearer_token|subject_token|credential_value)": "([^"]+)"',
                path.read_text(encoding="utf-8"),
            )
        )
    assert len(examples) >= 9
    assert all(value == "<YOUR_API_KEY>" or value.endswith("EXAMPLE_ONLY") for value in examples)
