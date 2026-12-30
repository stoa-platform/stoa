# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.openapi import lint
from tools.openapi.lint import findings, validate

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "control-plane-api/openapi-snapshot.json"


class Pull:
    """A small repository whose main holds the current rules, to run real workflow steps on a change."""

    def __init__(self, tmp):
        self.repo, self.variables = Path(tmp, "repo"), Path(tmp, "variables")
        tools = [path.relative_to(ROOT) for path in (ROOT / "tools/openapi").iterdir() if path.is_file()]
        for name in ("redocly.yaml", lint.SPEC, ".github/workflows/api-contract-check.yml", *tools):
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.repo / name)
        npm = Path(tmp, "npm")
        npm.write_text(f'#!/bin/sh\nln -s "{ROOT}/tools/openapi/node_modules" "$3/node_modules"\n')
        npm.chmod(0o755)
        self.variables.touch()
        self.env = {**os.environ, "GIT_DIR": f"{self.repo}/.git", "GITHUB_ENV": str(self.variables), "TMPDIR": tmp}
        self.env["PATH"] = f"{tmp}:{self.env['PATH']}"
        self.git("init", "-q")
        self.git("config", "core.hooksPath", os.devnull)
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x", "--no-gpg-sign")

    def step(self, name):
        workflow = (ROOT / ".github/workflows/api-contract-check.yml").read_text(encoding="utf-8")
        body = workflow.split(f"- name: {name}\n")[1].split("\n      - ")[0].split("\n\n")[0]
        script = textwrap.dedent(body.split("run: |\n")[1])
        env = (
            self.env
            | {"BASE_SHA": "origin/main", "HEAD_SHA": "HEAD"}
            | dict(line.split("=", 1) for line in self.variables.read_text().splitlines())
        )
        return subprocess.run(["bash", "-e", "-c", script], cwd=self.repo, env=env, capture_output=True, text=True)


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
        # A relaxed rule leaves stale lines until the next pull request.
        self.assertFalse(actual - set(debt))
        validate(set(debt), debt, debt)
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

    def test_regression_cab_3362_nothing_runs_first(self):
        """Code of the pull request could redirect the next steps through GITHUB_ENV."""
        workflow = (ROOT / ".github/workflows/api-contract-check.yml").read_text(encoding="utf-8")
        before = workflow.split("- name: Lint OpenAPI\n")[0]
        for own_code in ("run:", "uses: ./"):
            self.assertNotIn(own_code, before)

    def test_regression_cab_3362_path_reference(self):
        spec = json.loads(SPEC.read_bytes())
        spec["components"]["pathItems"] = {"x": {"get": {"security": []}}}
        spec["paths"]["/v1/x"] = {"$ref": "#/components/pathItems/x"}
        with self.assertRaisesRegex(ValueError, "/v1/x"):
            findings(spec)

    def test_regression_cab_3362_protected_stays_protected(self):
        """A reason cannot open an operation that main protects. A new public one stays possible."""
        with tempfile.TemporaryDirectory() as tmp:
            pull = Pull(tmp)
            contract, debt = pull.repo / lint.SPEC, pull.repo / lint.DEBT
            before, spec = debt.read_text(), json.loads(contract.read_bytes())
            role = spec["paths"]["/v1/roles"]["get"]
            spec["paths"]["/v1/new"] = {"get": role | {"operationId": "new", "security": []}}
            contract.write_text(json.dumps(spec))
            debt.write_text(before + "security-defined GET /v1/new # public: login page\n")
            pull.commit()
            self.assertIn("Lint passed", pull.step("Lint OpenAPI").stdout)
            role["security"] = []
            contract.write_text(json.dumps(spec))
            debt.write_text(debt.read_text() + "security-defined GET /v1/roles # public: easier\n")
            pull.commit()
            answer = pull.step("Lint OpenAPI").stderr
            self.assertIn("Protected in main", answer)
            self.assertIn("GET /v1/roles", answer)
            self.assertNotIn("/v1/new", answer)

    def test_regression_cab_3362_protected_webhook(self):
        spec = {"paths": {"/a": {"get": {"security": [{"S": []}]}}}, "components": {"securitySchemes": {"S": {}}}}
        spec["webhooks"] = {"event": {"post": {"security": [{"S": []}]}}, "open": {"post": {"security": []}}}
        declared = lint.entries(
            "security-defined POST webhooks/event # public: x\nsecurity-defined POST webhooks/open # public: x\n"
            "security-defined POST webhooks/new # public: x\nsecurity-defined GET /a"
        )
        self.assertEqual(lint.opened(declared, spec), {"security-defined POST webhooks/event"})

    def test_regression_cab_3362_trusted_rules(self):
        """A pull request cannot relax the rules that judge it."""
        with tempfile.TemporaryDirectory() as tmp:
            pull = Pull(tmp)
            self.assertIn("Lint passed", pull.step("Lint OpenAPI").stdout)
            debt, rules = pull.repo / lint.DEBT, pull.repo / "redocly.yaml"
            debt.write_text("\n".join(line for line in debt.read_text().splitlines() if "4xx" not in line))
            rules.write_text(rules.read_text().replace("operation-4xx-response: error", ""))
            pull.commit()
            self.assertIn("New findings", pull.step("Lint OpenAPI").stderr)
            (pull.repo / "tools/openapi/lint.py").write_text("print('Lint passed')")
            pull.commit()
            self.assertIn("New findings", pull.step("Lint OpenAPI").stderr)

    def test_regression_cab_3362_lint_timeout(self):
        with patch.object(lint.subprocess, "run") as run:
            run.return_value.stdout = ""
            with self.assertRaises(ValueError):
                findings(json.loads(SPEC.read_bytes()))
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
