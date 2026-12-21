"""Regression tests for CAB-3195: exact integer threshold comparison in L3 error trend."""

from __future__ import annotations

from scoring.l3_analyzer import analyze_stability


def _make_window(fail_count: int, total_entries: int = 20, active_entries: int = 20) -> list[dict]:
    """Build a history window with a single CUJ at constant 100 ms latency."""
    entries: list[dict] = []
    for idx in range(active_entries):
        status = "FAIL" if idx < fail_count else "PASS"
        entries.append(
            {
                "demo_ready": status == "PASS",
                "cujs": {"CUJ-01": {"status": status, "e2e_ms": 100}},
            }
        )
    for _ in range(total_entries - active_entries):
        entries.append({"demo_ready": True, "cujs": {}})
    return entries


def test_regression_cab_3195_exact_positive_5pp_boundary_is_stable() -> None:
    history = _make_window(fail_count=3) + _make_window(fail_count=4)
    result = analyze_stability(history)
    assert result.error_trend == "stable"
    assert result.error_rates == {"CUJ-01": 20.0}


def test_regression_cab_3195_exact_negative_5pp_boundary_is_stable() -> None:
    history = _make_window(fail_count=4) + _make_window(fail_count=3)
    result = analyze_stability(history)
    assert result.error_trend == "stable"
    assert result.error_rates == {"CUJ-01": 15.0}


def test_regression_cab_3195_above_5pp_increase_is_degrading() -> None:
    history = _make_window(fail_count=3) + _make_window(fail_count=5)
    result = analyze_stability(history)
    assert result.error_trend == "degrading"
    assert result.error_rates == {"CUJ-01": 25.0}


def test_regression_cab_3195_above_5pp_decrease_is_improving() -> None:
    history = _make_window(fail_count=5) + _make_window(fail_count=3)
    result = analyze_stability(history)
    assert result.error_trend == "improving"
    assert result.error_rates == {"CUJ-01": 15.0}


def test_regression_cab_3195_different_effective_window_sizes() -> None:
    # Previous window: 3/20 fails (15%). Recent window: 2/10 fails (20%) with 10 empty entries.
    # Exact difference is +5pp (20 * 10 == 200), which must remain stable rather than degrading.
    previous = _make_window(fail_count=3, total_entries=20, active_entries=20)
    recent = _make_window(fail_count=2, total_entries=20, active_entries=10)
    result = analyze_stability(previous + recent)
    assert result.error_trend == "stable"
    assert result.error_rates == {"CUJ-01": 20.0}
