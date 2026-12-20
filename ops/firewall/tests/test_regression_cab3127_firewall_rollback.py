# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression test suite for CAB-3127 firewall rollback wrapper."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
FIREWALL_DIR = REPO_ROOT / "ops" / "firewall"
SCRIPT_PATH = FIREWALL_DIR / "apply-firewall.sh"
LIB_PATH = FIREWALL_DIR / "lib" / "rollback.sh"
EXAMPLES_DIR = FIREWALL_DIR / "examples"


def run_wrapper(
    args: list[str],
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute ops/firewall/apply-firewall.sh with the given arguments."""
    return subprocess.run(
        [str(SCRIPT_PATH), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


class TestFirewallRollbackWrapperCAB3127(unittest.TestCase):
    """Regression tests covering CAB-3127 firewall rollback preparation script."""

    def test_regression_cab3127_script_is_executable_and_uses_strict_bash(self) -> None:
        self.assertTrue(SCRIPT_PATH.is_file(), f"Missing script: {SCRIPT_PATH}")
        mode = SCRIPT_PATH.stat().st_mode
        self.assertTrue(
            bool(mode & stat.S_IXUSR),
            "ops/firewall/apply-firewall.sh must be executable",
        )
        content = SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertTrue(content.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("set -euo pipefail", content)

    def test_regression_cab3127_help_flags_exit_zero(self) -> None:
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                result = run_wrapper([flag])
                self.assertEqual(result.returncode, 0)
                self.assertIn("--dry-run", result.stdout)
                self.assertIn("--role", result.stdout)
                self.assertIn("--timeout-rollback", result.stdout)
                self.assertIn("--rules-file", result.stdout)
                self.assertIn("--output-dir", result.stdout)
                self.assertIn("--plan-file", result.stdout)

    def test_regression_cab3127_missing_required_args_and_unknown_flags(self) -> None:
        cases = [
            ("no_args", []),
            ("missing_role", ["--dry-run", "--timeout-rollback", "120"]),
            ("missing_timeout", ["--dry-run", "--role", "gateway"]),
            ("unknown_flag", ["--dry-run", "--role", "gateway", "--timeout-rollback", "120", "--bogus"]),
            ("positional_arg", ["--dry-run", "--role", "gateway", "--timeout-rollback", "120", "extra"]),
            ("missing_role_value", ["--role"]),
            ("missing_timeout_value", ["--role", "gateway", "--timeout-rollback"]),
            ("missing_rules_value", ["--role", "gateway", "--timeout-rollback", "120", "--rules-file"]),
        ]
        for label, argv in cases:
            with self.subTest(case=label):
                result = run_wrapper(argv)
                self.assertEqual(
                    result.returncode,
                    2,
                    f"{label}: expected exit 2, got {result.returncode} (stderr={result.stderr!r})",
                )
                self.assertIn("ERROR:", result.stderr)

    def test_regression_cab3127_invalid_role_rejected(self) -> None:
        invalid_roles = [
            "",
            "Gateway",
            "-gateway",
            "_gateway",
            "../gateway",
            "gateway/prod",
            "gate way",
            "gateway;id",
            "a" * 65,
        ]
        for bad_role in invalid_roles:
            with self.subTest(role=bad_role):
                result = run_wrapper(
                    ["--dry-run", "--role", bad_role, "--timeout-rollback", "120"]
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("ERROR:", result.stderr)

    def test_regression_cab3127_invalid_timeout_rejected_and_bounds_accepted(self) -> None:
        invalid_timeouts = ["", "0", "9", "3601", "-60", "+60", "abc", "12.5", "60s", "120 30"]
        for bad_timeout in invalid_timeouts:
            with self.subTest(timeout=bad_timeout):
                result = run_wrapper(
                    ["--dry-run", "--role", "gateway", "--timeout-rollback", bad_timeout]
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("ERROR:", result.stderr)

        with tempfile.TemporaryDirectory() as tmpdir:
            for valid_timeout in ("10", "3600"):
                with self.subTest(valid_timeout=valid_timeout):
                    plan_path = Path(tmpdir) / f"plan-{valid_timeout}.log"
                    result = run_wrapper(
                        [
                            "--dry-run",
                            "--role=gateway",
                            f"--timeout-rollback={valid_timeout}",
                            f"--plan-file={plan_path}",
                        ]
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f"--on-active={valid_timeout}s", result.stdout)
                    self.assertTrue(plan_path.is_file())

    def test_regression_cab3127_dry_run_displays_five_stages_in_exact_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "gateway",
                    "--timeout-rollback",
                    "120",
                    "--output-dir",
                    tmpdir,
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")

            stage_markers = [
                "Stage 1: Backup",
                "Stage 2: Apply",
                "Stage 3: Schedule rollback",
                "Stage 4: Validate",
                "Stage 5: Cancel rollback",
            ]
            positions = []
            for marker in stage_markers:
                idx = result.stdout.find(marker)
                self.assertNotEqual(idx, -1, f"Missing stage heading: {marker}")
                positions.append(idx)

            self.assertEqual(
                positions,
                sorted(positions),
                f"Stages are not in exact order: {positions}",
            )

            # Verify prepared commands appear inside their respective stage sections.
            stage1_text = result.stdout[positions[0] : positions[1]]
            stage2_text = result.stdout[positions[1] : positions[2]]
            stage3_text = result.stdout[positions[2] : positions[3]]
            stage4_text = result.stdout[positions[3] : positions[4]]
            stage5_text = result.stdout[positions[4] :]

            self.assertIn("nft list ruleset", stage1_text)
            self.assertIn("nft -c -f", stage2_text)
            self.assertIn("nft -f", stage2_text)
            self.assertIn("systemd-run", stage3_text)
            self.assertIn("--on-active=120s", stage3_text)
            self.assertIn("nft list ruleset >/dev/null", stage4_text)
            self.assertIn("systemctl stop", stage5_text)

    def test_regression_cab3127_rollback_plan_artifact_generation_and_contents(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "control-plane",
                    "--timeout-rollback",
                    "180",
                    "--output-dir",
                    tmpdir,
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            artifacts = list(Path(tmpdir).glob("rollback-plan-control-plane-*.log"))
            self.assertEqual(
                len(artifacts),
                1,
                f"Expected one rollback plan artifact in {tmpdir}, found: {artifacts}",
            )
            artifact_name = artifacts[0].name
            self.assertRegex(
                artifact_name,
                r"^rollback-plan-control-plane-[0-9]{8}T[0-9]{6}Z\.log$",
            )

            artifact_text = artifacts[0].read_text(encoding="utf-8")
            self.assertIn("role:             control-plane", artifact_text)
            self.assertIn("timeout_rollback: 180s", artifact_text)
            self.assertIn("mode:             dry-run", artifact_text)
            self.assertRegex(
                artifact_text,
                r"timestamp_utc:\s+[0-9]{8}T[0-9]{6}Z",
            )
            self.assertIn("Stage 1: Backup", artifact_text)
            self.assertIn("Stage 2: Apply", artifact_text)
            self.assertIn("Stage 3: Schedule rollback", artifact_text)
            self.assertIn("Stage 4: Validate", artifact_text)
            self.assertIn("Stage 5: Cancel rollback", artifact_text)
            self.assertIn("Rollback Restoration Instructions", artifact_text)
            self.assertIn("Manual immediate restoration:", artifact_text)
            self.assertIn("nft -f '/var/backups/stoa-firewall/control-plane-", artifact_text)

    def test_regression_cab3127_custom_rules_file_and_missing_rules_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            custom_rules = Path(tmpdir) / "custom edge rules.nft"
            custom_rules.write_text(
                "flush ruleset\ntable inet custom_edge {\n}\n",
                encoding="utf-8",
            )
            plan_file = Path(tmpdir) / "nested" / "custom-plan.log"

            ok_result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "edge_01",
                    "--timeout-rollback",
                    "90",
                    "--rules-file",
                    str(custom_rules),
                    "--plan-file",
                    str(plan_file),
                ]
            )
            self.assertEqual(ok_result.returncode, 0, ok_result.stderr)
            self.assertIn(f"nft -c -f '{custom_rules}'", ok_result.stdout)
            self.assertIn(f"nft -f '{custom_rules}'", ok_result.stdout)
            self.assertTrue(plan_file.is_file())
            self.assertIn(str(custom_rules), plan_file.read_text(encoding="utf-8"))

            missing_result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "gateway",
                    "--timeout-rollback",
                    "90",
                    "--rules-file",
                    str(Path(tmpdir) / "does-not-exist.nft"),
                ]
            )
            self.assertEqual(missing_result.returncode, 3)
            self.assertIn("ERROR:", missing_result.stderr)

            empty_rules = Path(tmpdir) / "empty.nft"
            empty_rules.write_text("", encoding="utf-8")
            empty_result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "gateway",
                    "--timeout-rollback",
                    "90",
                    "--rules-file",
                    str(empty_rules),
                ]
            )
            self.assertEqual(empty_result.returncode, 3)
            self.assertIn("ERROR:", empty_result.stderr)

            unknown_role_no_rules = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "unlisted-role",
                    "--timeout-rollback",
                    "90",
                ]
            )
            self.assertEqual(unknown_role_no_rules.returncode, 3)
            self.assertIn("ERROR:", unknown_role_no_rules.stderr)

    def test_regression_cab3127_output_write_error_returns_distinct_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            blocking_file = Path(tmpdir) / "not-a-directory"
            blocking_file.write_text("file", encoding="utf-8")

            bad_dir_result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "gateway",
                    "--timeout-rollback",
                    "120",
                    "--output-dir",
                    str(blocking_file),
                ]
            )
            self.assertEqual(bad_dir_result.returncode, 4)
            self.assertIn("ERROR:", bad_dir_result.stderr)

            plan_is_dir_result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "gateway",
                    "--timeout-rollback",
                    "120",
                    "--plan-file",
                    tmpdir,
                ]
            )
            self.assertEqual(plan_is_dir_result.returncode, 4)
            self.assertIn("ERROR:", plan_is_dir_result.stderr)

    def test_regression_cab3127_never_executes_live_firewall_ssh_or_scheduler(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            canary_bin = Path(tmpdir) / "canary-bin"
            canary_bin.mkdir()
            sentinel = Path(tmpdir) / "canary-triggered.txt"

            for tool in ("nft", "ssh", "at", "systemd-run", "systemctl", "crontab"):
                stub = canary_bin / tool
                stub.write_text(
                    "#!/usr/bin/env bash\n"
                    f"printf '%s\\n' '{tool}' >> '{sentinel}'\n"
                    "exit 99\n",
                    encoding="utf-8",
                )
                stub.chmod(0o755)

            env = os.environ.copy()
            env["PATH"] = f"{canary_bin}:{env.get('PATH', '')}"

            # Verify default (non-dry-run) mode stays strictly preparation-only.
            plan_prepare = Path(tmpdir) / "prepare-only.log"
            prepare_result = run_wrapper(
                [
                    "--role",
                    "gateway",
                    "--timeout-rollback",
                    "120",
                    "--plan-file",
                    str(plan_prepare),
                ],
                env=env,
            )
            self.assertEqual(prepare_result.returncode, 0, prepare_result.stderr)
            self.assertIn("Preparation-only mode", prepare_result.stdout)
            self.assertTrue(plan_prepare.is_file())
            self.assertIn(
                "mode:             prepare-only",
                plan_prepare.read_text(encoding="utf-8"),
            )

            # Verify --dry-run mode also never invokes any live command.
            plan_dry = Path(tmpdir) / "dry-run.log"
            dry_result = run_wrapper(
                [
                    "--dry-run",
                    "--role",
                    "gateway",
                    "--timeout-rollback",
                    "120",
                    "--plan-file",
                    str(plan_dry),
                ],
                env=env,
            )
            self.assertEqual(dry_result.returncode, 0, dry_result.stderr)
            self.assertFalse(
                sentinel.exists(),
                f"Live command was unexpectedly invoked: {sentinel.read_text() if sentinel.exists() else ''}",
            )

    def test_regression_cab3127_examples_use_only_rfc5737_ranges(self) -> None:
        self.assertTrue((EXAMPLES_DIR / "gateway.nft.example").is_file())
        self.assertTrue((EXAMPLES_DIR / "control-plane.nft.example").is_file())
        self.assertTrue((EXAMPLES_DIR / "README.md").is_file())

        ipv4_pattern = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
        allowed_prefixes = ("192.0.2.", "198.51.100.", "203.0.113.")

        for example_file in sorted(EXAMPLES_DIR.iterdir()):
            if not example_file.is_file():
                continue
            text = example_file.read_text(encoding="utf-8")
            for ip in ipv4_pattern.findall(text):
                self.assertTrue(
                    ip.startswith(allowed_prefixes),
                    f"Non-RFC-5737 IPv4 address {ip!r} found in {example_file}",
                )

    def test_regression_cab3127_shellcheck_passes_with_zero_warnings(self) -> None:
        shellcheck_bin = shutil.which("shellcheck")
        if shellcheck_bin is None:
            self.skipTest("shellcheck is not installed in PATH")

        result = subprocess.run(
            [shellcheck_bin, str(SCRIPT_PATH), str(LIB_PATH)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"shellcheck failed:\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertEqual(result.stdout.strip(), "")
        self.assertEqual(result.stderr.strip(), "")


if __name__ == "__main__":
    unittest.main()
