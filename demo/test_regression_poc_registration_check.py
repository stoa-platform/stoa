# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

# regression for CAB-3269

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

FAKE_SSH_SCRIPT = """#!/bin/sh
args="$*"
case "${args}" in
  *"8090/health"*)
    printf '%s' "${FAKE_HEALTH:-}"
    ;;
  *"5555/rest/apigateway/health"*)
    printf '%s\\n' '{"status":"ok"}'
    ;;
  *"apigateway/apis"*)
    printf '%s\\n' '{"apiResponse":[]}'
    ;;
  *)
    ;;
esac
"""


@unittest.skipUnless(
    shutil.which("bash") and shutil.which("jq"),
    "requires bash and jq",
)
class TestPocRegistrationCheckRegression(unittest.TestCase):
    def _run_poc_script(self, fake_health: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_ssh = Path(tmpdir) / "ssh"
            fake_ssh.write_text(FAKE_SSH_SCRIPT, encoding="utf-8")
            fake_ssh.chmod(fake_ssh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

            env = os.environ.copy()
            env["PATH"] = f"{tmpdir}{os.pathsep}{env.get('PATH', '')}"
            env["VPS_WEBMETHODS_IP"] = "203.0.113.10"
            env["SSH_KEY"] = "/dev/null"
            env["FAKE_HEALTH"] = fake_health

            return subprocess.run(
                ["bash", "demo/poc-31-mars.sh"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )

    def test_regression_cab_3269_empty_health_rejected(self) -> None:
        result = self._run_poc_script("")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Agent registered", result.stdout)

    def test_regression_cab_3269_empty_object_rejected(self) -> None:
        result = self._run_poc_script("{}")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Agent registered", result.stdout)

    def test_regression_cab_3269_unregistered_rejected(self) -> None:
        result = self._run_poc_script('{"gateway_id": "unregistered"}')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Agent registered", result.stdout)

    def test_regression_cab_3269_valid_gateway_id_passes(self) -> None:
        result = self._run_poc_script('{"gateway_id": "gw-1"}')
        self.assertIn(
            "Agent registered with Control Plane (gateway_id: gw-1)",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
