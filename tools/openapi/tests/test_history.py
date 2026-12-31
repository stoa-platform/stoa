# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise real git merge bases, oasdiff and the CLI without modifying the checkout."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.openapi.breaking import compare
from tools.openapi.lint import SPEC


class History(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, encoding="utf-8").strip()

    def commit(self, title):
        self.spec.write_text(json.dumps(self.current), encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "--allow-empty", "-m", title)
        return self.git("rev-parse", "HEAD")

    def main(self):
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "contract@example.invalid")
        self.git("config", "user.name", "Contract Test")
        self.git("config", "commit.gpgsign", "false")
        self.spec = self.repo / SPEC
        self.log = self.repo / "tools/openapi/breaking.txt"
        self.spec.parent.mkdir()
        self.log.parent.mkdir(parents=True)
        self.log.write_text("", encoding="utf-8")
        self.current = {
            "openapi": "3.1.0",
            "info": {"version": "2.0.0", "title": "Test"},
            "paths": {
                f"/{n}": {"get": {"operationId": n, "responses": {"200": {"description": "OK"}}}}
                for n in ("one", "two")
            },
        }
        self.m0 = self.commit("M0")
        self.main()
        old = copy.deepcopy(self.current)
        self.removed = self.current["paths"].pop("/two")
        (self.key,) = compare(old, self.current)
        self.log.write_text(self.key + " | retire two\n", encoding="utf-8")
        self.g1 = self.commit("G1")

    def check(self, expected, rev="HEAD"):
        result = subprocess.run(
            [sys.executable, "-m", "tools.openapi.breaking", rev],
            cwd=self.repo,
            capture_output=True,
            env={"PATH": os.environ["PATH"], "PYTHONPATH": str(Path(__file__).resolve().parents[3])},
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0 if expected.startswith("Matched") else 1, result)
        self.assertIn(expected, result.stdout + result.stderr)

    def test_regression_cab_3362_next_pr(self):
        self.check("Matched 1")
        self.main()
        self.commit("unrelated")
        self.check("Matched 0")
        (self.spec.parent / "pyproject.toml").write_text('[project]\nversion = "1.28.0"\n', encoding="utf-8")
        self.commit("release")
        self.check("Matched 0")
        self.check("checked-out HEAD", self.m0)

    def test_regression_cab_3362_queue(self):
        self.current["paths"]["/one"]["get"]["description"] = "G2 API edit"
        self.commit("G2")
        self.check("Matched 1")
        self.log.write_text("", encoding="utf-8")
        self.commit("lose G1 approval")
        self.check("Unreviewed:")

    def test_regression_cab_3362_stack(self):
        self.git("switch", "-c", "stack")
        self.current["paths"]["/one"]["get"]["operationId"] = "renamed"
        self.commit("second change")
        self.check("Unreviewed: operation-id")
        with self.log.open("a", encoding="utf-8") as log:
            log.write("operation-id GET /one one -> renamed | client migration\n")
        self.commit("review")
        self.check("Matched 2")

    def test_regression_cab_3362_repeat(self):
        self.current["paths"]["/two"] = self.removed
        self.commit("restore")
        self.main()
        del self.current["paths"]["/two"]
        self.commit("remove again")
        self.check("Unreviewed:")
        with self.log.open("a", encoding="utf-8") as log:
            log.write(self.key + " | second retirement\n")
        self.commit("review again")
        self.check("Matched 1")
