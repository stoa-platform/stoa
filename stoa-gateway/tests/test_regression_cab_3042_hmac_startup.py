# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Require the gateway startup and API key cache regressions to run."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

GATEWAY = Path(__file__).resolve().parents[1]


def _require_passes(output: str, cases: tuple[str, ...]) -> None:
    lines = output.splitlines()
    for case in cases:
        assert f"test {case} ... ok" in lines, f"Missing passing case {case}\n{output}"


def _cargo_path() -> str:
    # Non-interactive runners may not load rustup's shell setup.
    cargo_home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
    return os.pathsep.join((os.environ.get("PATH") or os.defpath, str(cargo_home / "bin")))


def _cargo_env() -> dict[str, str]:
    optional = ("HOME", "CARGO_HOME", "RUSTUP_HOME", "CARGO_TARGET_DIR")
    env = {name: os.environ[name] for name in optional if name in os.environ}
    env["PATH"] = _cargo_path()
    return env


def _run_cargo(*args: str, cases: tuple[str, ...]) -> None:
    env = _cargo_env()
    cargo = shutil.which("cargo", path=env["PATH"])
    if cargo is None:
        pytest.fail("Cargo is required but was not found on PATH or in CARGO_HOME/bin")
    result = subprocess.run(
        [cargo, "test", "--locked", *args, "--", "--format=pretty", "--color=never"],
        cwd=GATEWAY,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    _require_passes(result.stdout, cases)


def test_regression_hmac_startup_fails_before_serving() -> None:
    _run_cargo(
        "--bin",
        "stoa-gateway",
        "hmac_startup",
        cases=(
            "tests::hmac_startup_failure_stops_before_serving",
            "tests::hmac_startup_success_continues_once",
            "tests::regression_config_checks_precede_hmac_startup",
            "tests::regression_healthcheck_bypasses_hmac_startup",
        ),
    )
    _run_cargo(
        "--lib",
        "auth::api_key",
        cases=(
            "auth::api_key::tests::hmac_startup_initializes_once",
            "auth::api_key::tests::hmac_startup_library_failure",
            "auth::api_key::tests::regression_positive_cache_hit_and_invalidation",
            "auth::api_key::tests::regression_unauthorized_is_negatively_cached",
            "auth::api_key::tests::regression_explicit_false_is_negatively_cached",
            "auth::api_key::tests::regression_invalidation_without_hmac_clears_both_caches",
        ),
    )


@pytest.mark.parametrize("output", ["running 0 tests", "test required ... ignored"])
def test_regression_rejects_missing_or_ignored_case(output: str) -> None:
    with pytest.raises(AssertionError, match="Missing passing case required"):
        _require_passes(output, ("required",))


def test_regression_cargo_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNRELATED_SETTING", "ignored")
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)
    assert _cargo_env().keys() <= {"PATH", "HOME", "CARGO_HOME", "RUSTUP_HOME"}
    monkeypatch.setenv("CARGO_TARGET_DIR", "target")
    assert _cargo_env()["CARGO_TARGET_DIR"] == "target"


def test_regression_cargo_path_without_shell_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(GATEWAY))
    monkeypatch.delenv("CARGO_HOME", raising=False)
    assert str(Path.home() / ".cargo" / "bin") in _cargo_path().split(os.pathsep)

    monkeypatch.setenv("CARGO_HOME", str(GATEWAY / "custom"))
    assert _cargo_path().split(os.pathsep) == [str(GATEWAY), str(GATEWAY / "custom" / "bin")]
