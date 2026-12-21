# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Regression test suite for CAB-3231 timeout arithmetic overflow in rollback.sh."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FIREWALL_DIR = REPO_ROOT / "ops" / "firewall"
LIB_PATH = FIREWALL_DIR / "lib" / "rollback.sh"


def run_fw_validate_timeout(raw_timeout: str) -> subprocess.CompletedProcess[str]:
    """Source ops/firewall/lib/rollback.sh in bash and call fw_validate_timeout."""
    return subprocess.run(
        [
            "bash",
            "-c",
            'set -euo pipefail; source "$1"; fw_validate_timeout "$2"',
            "_",
            str(LIB_PATH),
            raw_timeout,
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


def test_regression_cab_3231_overflow_timeout_rejected() -> None:
    result = run_fw_validate_timeout("18446744073709551736")
    assert result.returncode == 2
    assert "must be between" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize(
    "raw_timeout",
    [
        "18446744073709551736",
        "00018446744073709551736",
        "18446744073709551626",
        "99999999999999999999999999",
        "10000",
        "0000000000",
        "0000000009",
        "0000003601",
    ],
)
def test_regression_cab_3231_large_and_out_of_range_timeouts_rejected(
    raw_timeout: str,
) -> None:
    result = run_fw_validate_timeout(raw_timeout)
    assert result.returncode == 2
    assert "must be between" in result.stderr
    assert result.stdout == ""


def test_regression_cab_3231_leading_zeros_valid_timeout_accepted() -> None:
    result = run_fw_validate_timeout("0000000120")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == ""


@pytest.mark.parametrize("raw_timeout", ["0000000010", "0000000120", "0000003600"])
def test_regression_cab_3231_leading_zeros_boundary_values_accepted(
    raw_timeout: str,
) -> None:
    result = run_fw_validate_timeout(raw_timeout)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == ""
