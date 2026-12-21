# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for arithmetic counters in sidecar/demo.sh (CAB-3235).

Under ``set -euo pipefail``, bash post-increment ``((var++))`` evaluates to 0
on the first increment from 0 and exits with status 1, aborting the script.
Using ``var=$((var + 1))`` keeps the exit status 0.
"""

import re
import subprocess
from pathlib import Path

DEMO_SCRIPT = Path(__file__).resolve().parents[1] / "sidecar" / "demo.sh"


def _extract_bash_function(source: str, name: str) -> str:
    match = re.search(rf"^{re.escape(name)}\(\)\s*\{{.*?^\}}", source, re.MULTILINE | re.DOTALL)
    assert match is not None, f"Function {name}() not found in {DEMO_SCRIPT}"
    return match.group(0)


def _run_bash(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_regression_cab_3235_check_passed_counter_from_zero() -> None:
    check_fn = _extract_bash_function(DEMO_SCRIPT.read_text(encoding="utf-8"), "check")
    script = "\n".join(
        [
            "set -euo pipefail",
            "GREEN='' RED='' NC=''",
            "passed=0",
            "failed=0",
            check_fn,
            'check "Valid token -> 200 OK" "200" "200"',
            'printf "passed=%d failed=%d\\n" "$passed" "$failed"',
        ]
    )

    result = _run_bash(script)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "passed=1 failed=0" in result.stdout


def test_regression_cab_3235_check_failed_counter_from_zero() -> None:
    check_fn = _extract_bash_function(DEMO_SCRIPT.read_text(encoding="utf-8"), "check")
    script = "\n".join(
        [
            "set -euo pipefail",
            "GREEN='' RED='' NC=''",
            "passed=0",
            "failed=0",
            check_fn,
            'check "Valid token -> 200 OK" "200" "500"',
            'printf "passed=%d failed=%d\\n" "$passed" "$failed"',
        ]
    )

    result = _run_bash(script)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "passed=0 failed=1" in result.stdout


def test_regression_cab_3235_wait_for_service_retry_counter_from_zero() -> None:
    wait_fn = _extract_bash_function(DEMO_SCRIPT.read_text(encoding="utf-8"), "wait_for_service")
    script = "\n".join(
        [
            "set -euo pipefail",
            "GREEN='' RED='' NC=''",
            "attempts=0",
            "sleep() { :; }",
            "curl() {",
            "    attempts=$((attempts + 1))",
            '    [ "$attempts" -ge 2 ]',
            "}",
            wait_fn,
            'wait_for_service "stoa-gateway" "http://localhost:8081/health"',
            'printf "attempts=%d\\n" "$attempts"',
        ]
    )

    result = _run_bash(script)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "attempts=2" in result.stdout
