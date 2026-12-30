# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.openapi import lint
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
        for rule in (
            "security-defined",
            "operation-description",
            "operation-4xx-response",
            "rule/operation-name",
        ):
            self.assertIn(f"{rule} GET /v1/roles", errors)

    def test_regression_cab_3362_ratchet(self):
        for args in [
            ({"new"}, {"new"}, {"old"}),
            (set(), {"old"}, {"old"}),
            ({"new"}, set(), set()),
        ]:
            with self.assertRaises(SystemExit):
                validate(*args)

    def test_regression_cab_3362_remote_ref(self):
        with self.assertRaisesRegex(ValueError, "local"):
            findings({"$ref": "https://example.invalid/contract"})

    def test_regression_cab_3362_public(self):
        key = "security-defined GET /v1/roles"
        for security in ([], {}, [{}], [{"HTTPBearer": []}, {}]):
            spec = json.loads(SPEC.read_bytes())
            spec["paths"]["/v1/roles"]["get"]["security"] = security
            errors = findings(spec)
            self.assertIn(key, errors)
        declared = lint.entries(key + " # public: login page")
        validate({key}, declared, set())
        with self.assertRaises(SystemExit):
            validate({key}, lint.entries(key), declared)
        with self.assertRaises(SystemExit):
            validate(
                {"operation-description GET /x"},
                lint.entries("operation-description GET /x # public: no"),
                set(),
            )
        for line in (
            key,
            key + " # public:   ",
            "operation-description GET /v1/roles # public: no",
        ):
            with self.assertRaises(SystemExit):
                validate({key}, lint.entries(line), set())

    def test_regression_cab_3362_root_webhooks(self):
        for security in ([], [{}], {}):
            spec = json.loads(SPEC.read_bytes())
            spec["security"] = security
            op = spec["paths"]["/v1/roles"]["get"]
            del op["security"]
            spec["paths"]["/v1/roles"].update(description="security", parameters=[])
            spec["webhooks"] = {"event": {"post": dict(op, operationId="event", security=[])}}
            issues = findings(spec)
            self.assertIn("security-defined GET /v1/roles", issues)
            self.assertIn("security-defined POST webhooks/event", issues)
        spec["security"] = [{"Unknown": []}]
        self.assertTrue(any("Unknown" in e for e in findings(spec)))

    def test_regression_cab_3362_structure(self):
        spec = json.loads(SPEC.read_bytes())
        spec["paths"]["/v1/roles"]["get"]["badField"] = 1
        self.assertTrue(any(e.startswith("struct ") for e in findings(spec)))
        for paths in ({}, {"/x": {"description": "no methods"}}):
            spec["paths"] = paths
            with self.assertRaisesRegex(ValueError, "operation"):
                findings(spec)

    def test_regression_cab_3362_pointers(self):
        spec = json.loads(SPEC.read_bytes())
        op = spec["paths"]["/v1/roles"]["get"]
        for code in ("418", "419"):
            op["responses"][code] = {"$ref": "#/components/responses/missing" + code}
        errors = [e for e in findings(spec) if e.startswith("no-unresolved-refs")]
        self.assertEqual(len(errors), 2)
        for location in ([], [{}], [{"pointer": "#/info"}]):
            problem = {"location": location, "ruleId": "struct", "message": "bad document"}
            result = {"problems": [problem], "totals": {"errors": 1, "ignored": 0}}
            with patch.object(lint.subprocess, "run") as run:
                run.return_value.returncode = 1
                run.return_value.stdout = json.dumps(result)
                self.assertIn("bad document", str(findings(spec)))

    def test_regression_cab_3362_messages(self):
        with self.assertRaises(SystemExit) as exc:
            validate({"a"}, {"b"}, set())
        for label in (
            "New findings",
            "Rejected additions",
            "Stale entries",
            "docs/openapi-checks.md",
        ):
            self.assertIn(label, str(exc.exception))

    def test_regression_cab_3362_cli_help(self):
        import subprocess
        import sys
        import tempfile

        with tempfile.TemporaryDirectory() as cwd:
            for script in ("lint", "breaking"):
                result = subprocess.run(
                    [sys.executable, "-m", f"tools.openapi.{script}"],
                    cwd=cwd,
                    env={"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT)},
                    capture_output=True,
                    encoding="utf-8",
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("docs/openapi-checks.md", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_regression_cab_3362_debt(self):
        actual = findings(json.loads(SPEC.read_bytes()))
        debt = lint.entries((ROOT / lint.DEBT).read_text(encoding="utf-8"))
        self.assertEqual(actual, set(debt))
        validate(actual, debt, debt)
        with self.assertRaisesRegex(SystemExit, "Stale entries"):
            validate(set(), debt, debt)
        validate(set(), {}, debt)

    def test_regression_cab_3362_entries(self):
        key = "security-defined GET /a"
        self.assertEqual(lint.entries(f"\n{key}\n  "), {key: ""})
        for text in (f"{key}\n{key}", key + " # public:   "):
            with self.assertRaises(SystemExit):
                lint.entries(text)
        for text in ("operation-description GET /a", "operation-4xx-response GET /a"):
            for actual, allowed in (({text}, {}), ({text}, {text: ""})):
                with self.assertRaises(SystemExit) as exc:
                    validate(actual, allowed, {})
                self.assertNotIn("public", str(exc.exception))

    def test_regression_cab_3362_bad_types(self):
        for invalid in (
            {"$ref": 42},
            {"components": None},
            {"components": {"securitySchemes": None}},
        ):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValueError, "references|components"),
            ):
                findings(invalid)

    def test_regression_cab_3362_struct_security(self):
        spec = json.loads(SPEC.read_bytes())
        spec["paths"]["/v1/roles"]["get"]["security"] = {}
        self.assertTrue(any(error.startswith("struct ") and "security" in error for error in findings(spec)))

    def test_regression_cab_3362_installed(self):
        tools = ROOT / "tools/openapi"
        package = json.loads((tools / "node_modules/@redocly/cli/package.json").read_bytes())
        locked = json.loads((tools / "package-lock.json").read_bytes())["packages"]
        self.assertEqual(set(locked), {"", "node_modules/@redocly/cli"})
        self.assertEqual(locked["node_modules/@redocly/cli"]["version"], package["version"])
        for field in ("dependencies", "optionalDependencies", "peerDependencies"):
            self.assertFalse(package.get(field))

    def test_regression_cab_3362_base(self):
        with patch.object(lint, "git", side_effect=["head", "head", "m0\n"]) as git:
            self.assertEqual(lint.base_for("head"), "m0")
            git.assert_called_with("merge-base", "origin/main", "HEAD")
        with patch.object(lint, "git", side_effect=["old", "head"]), self.assertRaises(ValueError):
            lint.base_for("old")

    def test_regression_cab_3362_lint_timeout(self):
        with patch.object(lint.subprocess, "run") as run:
            run.return_value.stdout = ""
            with self.assertRaises(ValueError):
                findings(json.loads(SPEC.read_bytes()))
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
