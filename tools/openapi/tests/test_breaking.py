# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
import copy
import json
import unittest
from pathlib import Path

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
        "const": lambda: schemas["GatewayInstanceMetricsResponse"]["properties"][
            "target_gateway_type"
        ]["anyOf"][0].update(const="other"),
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
                print(name, sorted({entry.split()[0] for entry in changes}), sorted(lint))
                if name == "compatible":
                    self.assertFalse(changes or lint)
                elif name in (
                    "path",
                    "response",
                    "request",
                    "type",
                    "enum",
                    "security",
                    "operationId",
                ):
                    self.assertTrue(changes or lint)

    def test_regression_cab_3362_review(self):
        for log in ["", "wrong | obsolete", "change | ", "change | why\nchange | duplicate"]:
            with self.assertRaises(SystemExit):
                enforce({"change"}, log)
        enforce({"change"}, "change | The old endpoint is retired.")
        with self.assertRaises(SystemExit):
            enforce(set(), "change | obsolete")
