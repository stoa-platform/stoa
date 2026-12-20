# SPDX-License-Identifier: Apache-2.0
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "check_image_pinning.py"
findings = runpy.run_path(str(GUARD))["findings"]
FRONTEND = "docker/dockerfile:1"
DIGEST = "@sha256:" + "ab012345" * 8


class DockerfileSyntaxPinningTests(unittest.TestCase):
    def test_pinned_frontend(self):
        for frontend in (FRONTEND, "docker/dockerfile"):
            with self.subTest(frontend=frontend):
                source = f"# syntax={frontend}{DIGEST}\nFROM scratch\n"
                self.assertEqual(findings("Dockerfile.agent", source), [])

    def test_each_unpinned_directive_is_reported(self):
        source = f"# syntax={FRONTEND}\n# syntax=docker/dockerfile\n# syntax=\n"
        self.assertEqual(
            findings("Dockerfile", source),
            [(1, "syntax-unpinned"), (2, "syntax-unpinned"), (3, "syntax-unpinned")],
        )

    def test_malformed_digest(self):
        for suffix in (DIGEST[:-1], DIGEST + "0", DIGEST[:-1] + "g", "@invalid" + DIGEST):
            with self.subTest(suffix=suffix):
                source = f"# syntax={FRONTEND}{suffix}\n"
                self.assertEqual(findings("build.Dockerfile", source), [(1, "syntax-unpinned")])


class PinningCommandTests(unittest.TestCase):
    def scan(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, "-B", str(GUARD), *args], cwd=cwd, capture_output=True, text=True
        )

    def test_default_scan_reads_working_copy_and_new_dockerfiles(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            tracked = Path(root) / "Dockerfile"
            tracked.write_text(f"# syntax={FRONTEND}{DIGEST}\n")
            subprocess.run(["git", "add", tracked.name], cwd=root, check=True)
            tracked.write_text(f"# syntax={FRONTEND}\n")
            (Path(root) / "Dockerfile.agent").write_text("# syntax=\n")
            result = self.scan(cwd=root)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(
                result.stdout, "Dockerfile.agent:1:syntax-unpinned\nDockerfile:1:syntax-unpinned\n"
            )

    def test_partial_commit_range_is_an_error(self):
        for flag in ("--base", "--head"):
            with self.subTest(flag=flag):
                self.assertEqual(self.scan(flag, "a" * 40).returncode, 2)
