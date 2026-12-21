# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
# regression for CAB-3263

"""Regression tests for CAB-3263: cross-version bash quoting in fw_shell_quote."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

LIB_PATH = Path(__file__).resolve().parents[1] / "lib" / "rollback.sh"
PAYLOAD = "a'b;touch X"
EXPECTED_QUOTED = "'a'\\''b;touch X'"


def _assert_fw_shell_quote(
    bash_bin: str,
    tmp_path: Path,
    *,
    extra_env: dict[str, str] | None = None,
) -> None:
    env = os.environ.copy()
    env.pop("BASH_COMPAT", None)
    if extra_env:
        env.update(extra_env)

    quote_result = subprocess.run(
        [bash_bin, "-c", 'source "$1" && fw_shell_quote "$2"', "_", str(LIB_PATH), PAYLOAD],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert quote_result.returncode == 0, quote_result.stderr
    assert quote_result.stdout == EXPECTED_QUOTED

    eval_result = subprocess.run(
        ["bash", "-c", f"printf %s {quote_result.stdout}"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert eval_result.returncode == 0, eval_result.stderr
    assert eval_result.stdout == PAYLOAD
    assert not (tmp_path / "X").exists()


def test_regression_cab_3263_fw_shell_quote_default_bash(tmp_path: Path) -> None:
    _assert_fw_shell_quote("bash", tmp_path)


def test_regression_cab_3263_fw_shell_quote_bash_compat_40(tmp_path: Path) -> None:
    _assert_fw_shell_quote("bash", tmp_path, extra_env={"BASH_COMPAT": "40"})


def test_regression_cab_3263_fw_shell_quote_bin_bash(tmp_path: Path) -> None:
    if not Path("/bin/bash").is_file():
        pytest.skip("/bin/bash is not available on this host")
    _assert_fw_shell_quote("/bin/bash", tmp_path)
