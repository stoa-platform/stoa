"""Regression tests for CAB-3273: exact Decimal threshold comparison in L3 latency regression."""

from __future__ import annotations

from scoring.l3_analyzer import analyze_stability


# regression for CAB-3273
def _make_entries(count: int, e2e_ms: float) -> list[dict]:
    """Build passing history entries for CUJ-01 at a fixed e2e latency."""
    return [
        {
            "demo_ready": True,
            "cujs": {"CUJ-01": {"status": "PASS", "e2e_ms": e2e_ms}},
        }
        for _ in range(count)
    ]


def test_regression_cab_3273_exact_15pct_latency_boundary_not_regression() -> None:
    # regression for CAB-3273: 14.0 -> 16.1 is exactly +15% (14.0 * 1.15 == 16.1),
    # which float division evaluates slightly above 15.0 and falsely flags as a regression.
    history = _make_entries(47, 14.0) + _make_entries(3, 16.1)
    result = analyze_stability(history)
    assert result.consecutive_l2_pass == 50
    assert result.regressions_detected == []
    assert result.demo_confidence == "HIGH"


def test_regression_cab_3273_above_15pct_latency_detects_regression() -> None:
    # regression for CAB-3273: 14.0 -> 16.2 exceeds +15% and must trigger a regression.
    history = _make_entries(47, 14.0) + _make_entries(3, 16.2)
    result = analyze_stability(history)
    assert result.consecutive_l2_pass == 50
    assert len(result.regressions_detected) == 1
    assert result.regressions_detected[0].startswith("CUJ-01: +16% latency")
    assert result.demo_confidence == "MEDIUM"


def test_regression_cab_3273_different_effective_window_sizes() -> None:
    # regression for CAB-3273: baseline window has 10 active entries at 14.0 ms,
    # recent window has 2 active entries at 16.1 ms and 1 empty entry (exact +15%).
    history = (
        _make_entries(47, 14.0)
        + _make_entries(2, 16.1)
        + [{"demo_ready": True, "cujs": {}}]
    )
    result = analyze_stability(history)
    assert result.regressions_detected == []
    assert result.demo_confidence == "HIGH"
