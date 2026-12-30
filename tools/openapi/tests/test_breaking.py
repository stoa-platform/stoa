# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.openapi.breaking import compare, enforce
from tools.openapi.lint import SPEC, findings


def mutations(spec):
    schemas = spec["components"]["schemas"]
    role = spec["paths"]["/v1/roles"]["get"]
    tenant = schemas["TenantResponse"]
    create = schemas["TenantCreate"]
    return {
        "path": lambda: spec["paths"].pop("/v1/roles"),
        "response": lambda: (tenant["properties"].pop("id"), tenant["required"].remove("id")),
        "request": lambda: (
            create["properties"].update(region={"type": "string"}),
            create["required"].append("region"),
        ),
        "type": lambda: tenant["properties"]["id"].update(type="integer"),
        "enum": lambda: schemas["AISessionIngestRequest"]["properties"]["status"]["enum"].pop(),
        "security": lambda: role.pop("security"),
        "operationId": lambda: role.update(operationId="renamed_roles"),
        "compatible": lambda: create["properties"].update(region={"type": "string"}),
        "const": lambda: schemas["GatewayInstanceMetricsResponse"]["properties"]["target_gateway_type"]["anyOf"][
            0
        ].update(const="other"),
        "nullable": lambda: tenant["properties"]["id"].update(type=["string", "null"]),
        "unevaluated": lambda: create.update(unevaluatedProperties=False),
    }


class Breaking(unittest.TestCase):
    def test_regression_cab_3362_changes(self):
        old = json.loads(Path(SPEC).read_bytes())
        baseline = findings(old)
        for name in mutations(old):
            with self.subTest(name=name):
                new = copy.deepcopy(old)
                mutations(new)[name]()
                changes = compare(old, new)
                lint = findings(new) - baseline
                expected = {
                    "path": ["api-path-removed-without-deprecation"],
                    "response": ["response-required-property-removed"] * 4,
                    "request": ["new-required-request-property"],
                    "type": ["response-property-type-changed"] * 4,
                    "enum": ["request-property-enum-value-removed"],
                    "security": [],
                    "operationId": ["operation-id"],
                    "compatible": [],
                    "const": ["response-property-const-changed"],
                    "nullable": ["response-property-became-nullable"] * 4,
                    "unevaluated": ["request-body-unevaluated-properties-narrowed"],
                }
                self.assertEqual(sorted(entry.split()[0] for entry in changes), expected[name])
                self.assertEqual(lint, {"security-defined GET /v1/roles"} if name == "security" else set())

    def test_regression_cab_3362_missing_binary(self):
        with (
            patch("shutil.which", return_value=None),
            self.assertRaisesRegex(SystemExit, "docs/openapi-checks.md"),
        ):
            compare({}, {})

    def test_regression_cab_3362_history(self):
        log = Path("tools/openapi/breaking.txt").read_text(encoding="utf-8")
        enforce(set(), log, log)
        enforce(set(), "", log)
        old = "change | original"
        enforce(set(), "change | typo corrected", old)
        for edited in (old, old + "\n" + old, "change | edited"):
            with self.assertRaises(SystemExit):
                enforce({"change"}, edited, old)
        with self.assertRaises(SystemExit):
            enforce({"new"}, "new | overwritten", old)
        enforce({"change"}, old + "\nchange | new migration", old)

    def test_regression_cab_3362_review(self):
        for log in ["", "wrong | obsolete", "change | ", "change | why\nchange | duplicate"]:
            with self.assertRaises(SystemExit):
                enforce({"change"}, log)
        enforce({"change"}, "change | The old endpoint is retired.")
        with self.assertRaises(SystemExit):
            enforce(set(), "change | obsolete")
