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
