"""Regression tests for CAB-3207: L2 demo readiness requires all DEMO_BLOCKERS to pass."""

from __future__ import annotations

import json
from pathlib import Path

from scoring.l2_reporter import aggregate_results


def _write_cuj(
    results_dir: Path,
    cuj_id: str,
    status: str,
    sub_tests: dict | None = None,
    e2e_ms: float = 500.0,
) -> None:
    filename = f"cuj_{cuj_id.lower().replace('-', '_')}.json"
    (results_dir / filename).write_text(
        json.dumps(
            {
                "cuj_id": cuj_id,
                "status": status,
                "e2e_ms": e2e_ms,
                "sub_tests": {} if sub_tests is None else sub_tests,
            }
        )
    )


def test_regression_cab_3207_lone_optional_failure_is_insufficient(tmp_path: Path) -> None:
    """A lone failing optional CUJ (CUJ-03) with missing blockers must not be demo_ready."""
    _write_cuj(
        tmp_path,
        "CUJ-03",
        "FAIL",
        sub_tests={"obs_check": {"status": "FAIL", "latency_ms": 120.0}},
    )

    result = aggregate_results(tmp_path)

    assert result["demo_ready"] is False
    assert result["demo_note"].startswith("INSUFFICIENT")


def test_regression_cab_3207_three_passing_without_cuj05_is_insufficient(
    tmp_path: Path,
) -> None:
    """Three passing CUJs (CUJ-01/02/03) missing blocker CUJ-05 must not be GO."""
    for cid in ("CUJ-01", "CUJ-02", "CUJ-03"):
        _write_cuj(tmp_path, cid, "PASS")

    result = aggregate_results(tmp_path)

    assert result["demo_ready"] is False
    assert result["demo_note"].startswith("INSUFFICIENT")
    assert "CUJ-05" in result["demo_note"]


def test_regression_cab_3207_all_blockers_pass_is_go(tmp_path: Path) -> None:
    """Passing all three DEMO_BLOCKERS (CUJ-01, CUJ-02, CUJ-05) yields GO."""
    for cid in ("CUJ-01", "CUJ-02", "CUJ-05"):
        _write_cuj(tmp_path, cid, "PASS")

    result = aggregate_results(tmp_path)

    assert result["demo_ready"] is True
    assert result["demo_note"] == "GO"


def test_regression_cab_3207_all_blockers_pass_plus_cuj03_fail_is_degraded(
    tmp_path: Path,
) -> None:
    """All blockers passing plus a failing optional CUJ (CUJ-03) yields DEGRADED."""
    for cid in ("CUJ-01", "CUJ-02", "CUJ-05"):
        _write_cuj(tmp_path, cid, "PASS")
    _write_cuj(
        tmp_path,
        "CUJ-03",
        "FAIL",
        sub_tests={"obs_check": {"status": "FAIL", "latency_ms": 250.0}},
    )

    result = aggregate_results(tmp_path)

    assert result["demo_ready"] is True
    assert result["demo_note"].startswith("DEGRADED")


def test_regression_cab_3207_blocker_real_fail_plus_cuj03_fail_is_blocked(
    tmp_path: Path,
) -> None:
    """A real blocker failure (non-PASS with sub_tests) takes priority over missing/optional."""
    _write_cuj(
        tmp_path,
        "CUJ-01",
        "FAIL",
        sub_tests={"discovery": {"status": "FAIL", "latency_ms": 300.0}},
    )
    _write_cuj(
        tmp_path,
        "CUJ-03",
        "FAIL",
        sub_tests={"obs_check": {"status": "FAIL", "latency_ms": 200.0}},
    )

    result = aggregate_results(tmp_path)

    assert result["demo_ready"] is False
    assert result["demo_note"].startswith("BLOCKED")


def test_regression_cab_3207_blocker_fail_without_subtests_is_insufficient(
    tmp_path: Path,
) -> None:
    """A blocker failing without sub_tests is not a real failure, but blocks DEGRADED/GO."""
    _write_cuj(tmp_path, "CUJ-01", "FAIL", sub_tests={})
    _write_cuj(tmp_path, "CUJ-02", "PASS")
    _write_cuj(tmp_path, "CUJ-05", "PASS")
    _write_cuj(tmp_path, "CUJ-03", "FAIL", sub_tests={"obs_check": {"status": "FAIL"}})

    result = aggregate_results(tmp_path)

    assert result["demo_ready"] is False
    assert result["demo_note"].startswith("INSUFFICIENT")
