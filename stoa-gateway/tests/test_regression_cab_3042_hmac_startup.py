# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""CAB-3042: require the gateway startup and API key cache regressions to run."""

import subprocess
from pathlib import Path

import pytest

GATEWAY = Path(__file__).resolve().parents[1]


def _require_passes(output: str, cases: tuple[str, ...]) -> None:
    lines = output.splitlines()
    for case in cases:
        assert f"test {case} ... ok" in lines, f"Missing passing case {case}\n{output}"


def _run_cargo(*args: str, cases: tuple[str, ...]) -> None:
    result = subprocess.run(
        ["cargo", "test", "--locked", *args, "--", "--format=pretty", "--color=never"],
        cwd=GATEWAY,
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
            "auth::api_key::tests::regression_rejected_keys_are_never_cached",
        ),
    )


@pytest.mark.parametrize("output", ["running 0 tests", "test required ... ignored"])
def test_regression_rejects_missing_or_ignored_case(output: str) -> None:
    with pytest.raises(AssertionError, match="Missing passing case required"):
        _require_passes(output, ("required",))
