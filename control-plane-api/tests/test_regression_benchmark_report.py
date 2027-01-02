import csv

import pytest
from benchmarks import config
from benchmarks.report import generate_report


def create_report(tmp_path, name, **metrics):
    """Create a temporary CSV and generate a benchmark report."""
    csv_file = tmp_path / "bench_stats.csv"

    row = {
        "Name": name,
        "Request Count": "100",
        "95%": "40",
    }
    row.update(metrics)

    with csv_file.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)

    return generate_report(str(tmp_path / "bench"))


def test_endpoint_with_pipe(tmp_path):
    report = create_report(tmp_path, "health|check")

    assert r"| health\|check | 100 |" in report
    assert r"| health\|check | 40ms | 50ms | PASS |" in report


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\r"])
def test_endpoint_with_newline(tmp_path, line_break):
    report = create_report(tmp_path, f"health{line_break}check")

    assert "| health check | 100 |" in report
    assert "| health check | 40ms | 50ms | PASS |" in report


def test_normal_endpoint_unchanged(tmp_path):
    report = create_report(tmp_path, "health")

    assert "| health | 100 |" in report
    assert "| health | 40ms | 50ms | PASS |" in report


def test_threshold_uses_original_name(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "THRESHOLDS", {"health|check": 50})

    report = create_report(tmp_path, "health|check", **{"95%": "70"})

    assert r"| health\|check | 100 |" in report
    assert r"| health\|check | 70ms | 50ms | FAIL |" in report


def test_missing_csv_file(tmp_path, capsys):
    csv_prefix = tmp_path / "missing"

    with pytest.raises(SystemExit) as exc_info:
        generate_report(str(csv_prefix))

    assert exc_info.value.code == 1

    captured = capsys.readouterr()

    assert "Error:" in captured.err
    assert "missing_stats.csv" in captured.err
    assert "not found" in captured.err


def test_metric_values_unchanged(tmp_path):
    metrics = {
        "Failure Count": "2",
        "Median Response Time": "20",
        "99%": "80",
        "Average Response Time": "25",
        "Requests/s": "10.5",
    }

    report = create_report(tmp_path, "health|check", **metrics)

    assert r"| health\|check | 100 | 2 | 20ms | 40ms | 80ms | 25ms | 10.5 |" in report
    assert r"| health\|check | 40ms | 50ms | PASS |" in report
