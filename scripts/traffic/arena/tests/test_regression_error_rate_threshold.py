"""Regression tests for CAB-3188 — exact Decimal error-rate threshold comparison."""

import json
import sys
from pathlib import Path

import pytest

# Add parent dir to path so we can import compare_results
sys.path.insert(0, str(Path(__file__).parent.parent))

import compare_results  # noqa: E402


def _write_k6_summary(path: Path, p95_ms: float, check_rate: float = 1.0) -> None:
    """Write a minimal k6 JSON summary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "metrics": {
            "http_req_duration": {
                "values": {
                    "p(95)": p95_ms,
                    "p(50)": p95_ms * 0.7,
                    "avg": p95_ms * 0.6,
                    "min": p95_ms * 0.1,
                    "max": p95_ms * 1.5,
                }
            },
            "checks": {"values": {"rate": check_rate, "passes": 95, "fails": 5}},
        }
    }
    path.write_text(json.dumps(data))


def test_regression_cab_3188_extract_error_rate_exact_boundary(tmp_path: Path) -> None:
    f_exact = tmp_path / "exact.json"
    _write_k6_summary(f_exact, 100.0, check_rate=0.95)
    err = compare_results.extract_error_rate(f_exact)
    assert isinstance(err, float)
    assert err == 0.05

    f_above = tmp_path / "above.json"
    _write_k6_summary(f_above, 100.0, check_rate=0.949999)
    err_above = compare_results.extract_error_rate(f_above)
    assert isinstance(err_above, float)
    assert err_above == 0.050001

    f_below = tmp_path / "below.json"
    _write_k6_summary(f_below, 100.0, check_rate=0.950001)
    err_below = compare_results.extract_error_rate(f_below)
    assert isinstance(err_below, float)
    assert err_below == 0.049999


def test_regression_cab_3188_rate_095_stable_latency_pass(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline"
    pr = tmp_path / "pr"
    _write_k6_summary(baseline / "health.json", 100.0, check_rate=1.0)
    _write_k6_summary(pr / "health.json", 100.0, check_rate=0.95)

    result = compare_results.compare_scenario("health", baseline, pr)
    assert result["verdict"] == "PASS"
    assert result["error_rate"] == 0.05
    assert result["reason"] == "Within acceptable range"


def test_regression_cab_3188_rate_095_with_7pct_regression_warn(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline"
    pr = tmp_path / "pr"
    _write_k6_summary(baseline / "sequential.json", 100.0, check_rate=1.0)
    _write_k6_summary(pr / "sequential.json", 107.0, check_rate=0.95)

    result = compare_results.compare_scenario("sequential", baseline, pr)
    assert result["verdict"] == "WARN"
    assert "error rate" not in result["reason"].lower()
    assert "warning threshold" in result["reason"].lower()


def test_regression_cab_3188_rate_095_with_15pct_regression_fail(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline"
    pr = tmp_path / "pr"
    _write_k6_summary(baseline / "burst_50.json", 100.0, check_rate=1.0)
    _write_k6_summary(pr / "burst_50.json", 115.0, check_rate=0.95)

    result = compare_results.compare_scenario("burst_50", baseline, pr)
    assert result["verdict"] == "FAIL"
    assert "error rate" not in result["reason"].lower()
    assert "p95 regression" in result["reason"].lower()


def test_regression_cab_3188_rate_0949999_fail(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline"
    pr = tmp_path / "pr"
    _write_k6_summary(baseline / "health.json", 100.0, check_rate=1.0)
    _write_k6_summary(pr / "health.json", 100.0, check_rate=0.949999)

    result = compare_results.compare_scenario("health", baseline, pr)
    assert result["verdict"] == "FAIL"
    assert "error rate" in result["reason"].lower()


def test_regression_cab_3188_rate_0950001_stable_pass(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline"
    pr = tmp_path / "pr"
    _write_k6_summary(baseline / "health.json", 100.0, check_rate=1.0)
    _write_k6_summary(pr / "health.json", 100.0, check_rate=0.950001)

    result = compare_results.compare_scenario("health", baseline, pr)
    assert result["verdict"] == "PASS"


def test_regression_cab_3188_main_exit_code_zero_at_095_stable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = tmp_path / "baseline"
    pr = tmp_path / "pr"
    for scenario in compare_results.SCENARIOS:
        _write_k6_summary(baseline / f"{scenario}.json", 100.0, check_rate=1.0)
        _write_k6_summary(pr / f"{scenario}.json", 100.0, check_rate=0.95)

    monkeypatch.setattr(sys, "argv", ["compare_results.py", str(baseline), str(pr)])
    exit_code = compare_results.main()
    assert exit_code == 0

    report = json.loads((pr / "regression-report.json").read_text())
    assert report["overall_verdict"] == "PASS"
    assert report["thresholds"] == {"warn_pct": 5, "fail_pct": 10}
    assert all(s["verdict"] == "PASS" for s in report["scenarios"])


def test_regression_cab_3188_main_exit_code_one_at_0949999(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = tmp_path / "baseline"
    pr = tmp_path / "pr"
    for scenario in compare_results.SCENARIOS:
        _write_k6_summary(baseline / f"{scenario}.json", 100.0, check_rate=1.0)
        _write_k6_summary(pr / f"{scenario}.json", 100.0, check_rate=0.949999)

    monkeypatch.setattr(sys, "argv", ["compare_results.py", str(baseline), str(pr)])
    exit_code = compare_results.main()
    assert exit_code == 1

    report = json.loads((pr / "regression-report.json").read_text())
    assert report["overall_verdict"] == "FAIL"
