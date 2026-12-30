# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
import json
import unittest
from pathlib import Path

from tools.openapi.lint import findings, validate

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "control-plane-api/openapi-snapshot.json"


class Lint(unittest.TestCase):
    def test_regression_cab_3362_lint(self):
        spec = json.loads(SPEC.read_bytes())
        original = findings(spec)
        self.assertFalse(any("description" in name for name in original))
        op = spec["paths"]["/v1/roles"]["get"]
        del op["security"], op["description"], op["responses"]["401"]
        op["operationId"] = "BadName"
        errors = findings(spec) - original
        for rule in ("security-defined", "operation-description", "operation-4xx-response", "rule/operation-name"):
            self.assertIn(f"{rule} GET /v1/roles", errors)

    def test_regression_cab_3362_ratchet(self):
        for args in [({"new"}, {"new"}, {"old"}), (set(), {"old"}, {"old"}), ({"new"}, set(), set())]:
            with self.assertRaises(SystemExit):
                validate(*args)

    def test_regression_cab_3362_remote_ref(self):
        with self.assertRaisesRegex(ValueError, "local"):
            findings({"$ref": "https://example.invalid/contract"})

    def test_regression_cab_3362_explicit_anonymous(self):
        for security in ([], [{}], [{"HTTPBearer": []}, {}]):
            spec = json.loads(SPEC.read_bytes())
            spec["paths"]["/v1/roles"]["get"]["security"] = security
            with self.assertRaisesRegex(ValueError, "anonymous"):
                findings(spec)
