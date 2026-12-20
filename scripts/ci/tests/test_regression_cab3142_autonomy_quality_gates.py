# SPDX-License-Identifier: Apache-2.0
"""Regression checks for autonomy metrics and agreement between CLI formats."""

import json
import subprocess
import sys
from datetime import UTC, datetime

import autonomy_metrics as metrics
import autonomy_metrics_cli as cli
import pytest

END = datetime(2026, 1, 2, tzinfo=UTC)
OUTSIDE = [
    {"timestamp": "2025-12-31T23:59:59Z", "event_type": "autonomous_action"},
    {"timestamp": "2026-01-02T00:00:01Z", "event_type": "job_execution", "exit_code": 0},
]
MIXED = [
    dict(row, timestamp=END.isoformat())
    for row in [
        {"event_type": "autonomous_action", "status": "success"},
        {"event_type": "autonomous_action", "status": "failure"},
        {"event_type": "agent_wakeup", "action": "routine"},
        {"event_type": "agent_wakeup", "action": "alert"},
        {"event_type": "agent_wakeup", "action": "escalation"},
        {"event_type": "alert_escalation"},
        {"event_type": "job_execution", "status": "failure", "exit_code": 0},
        {"event_type": "job_execution", "status": "failure"},
        {"event_type": "job_execution", "status": "success"},
        {"event_type": "job_execution", "status": "skipped"},
    ]
]


@pytest.mark.parametrize("rows, before, after", [([], 0, 0), (OUTSIDE, 1, 1)])
def test_regression_cab3142_empty_window(rows, before, after):
    summary = metrics.aggregate_rolling_window(rows, reference_time=END)
    assert (summary.excluded_before_window, summary.excluded_after_window) == (before, after)
    assert summary.total_events == summary.invalid_events == 0
    assert summary.counts_by_type == summary.counts_by_status == {}
    assert summary.autonomous_actions_total == summary.autonomous_actions_success == 0
    assert summary.agent_wakeups_routine == summary.agent_wakeups_alert == 0
    assert summary.autonomy_rate_pct == summary.reliability_rate_pct == 0.0


def test_regression_cab3142_partial_rows():
    rows = [
        {"timestamp": END.isoformat()},
        {"status": "success"},
        {"timestamp": "invalid"},
        {"timestamp": END.isoformat(), "event_type": "job_execution"},
        None,
        3,
        [],
        "event",
    ]
    parsed = cli.parse_events(json.dumps(rows))
    _, invalid = metrics.normalize_events(parsed)
    assert [record.raw_index for record in invalid] == [1, 2, 4, 5, 6, 7]
    summary = metrics.aggregate_rolling_window(parsed, reference_time=END)
    assert (summary.total_events, summary.invalid_events) == (2, 6)
    assert summary.counts_by_type == {"unknown": 1, "job_execution": 1}
    assert summary.counts_by_status == {"unknown": 2}
    assert summary.autonomy_rate_pct == summary.reliability_rate_pct == 0.0


def test_regression_cab3142_mixed_outcomes():
    summary = metrics.aggregate_rolling_window(MIXED, reference_time=END)
    assert (summary.total_events, summary.invalid_events) == (10, 0)
    assert summary.counts_by_type == {
        "autonomous_action": 2,
        "agent_wakeup": 3,
        "alert_escalation": 1,
        "job_execution": 4,
    }
    assert summary.counts_by_status == {"success": 2, "failure": 3, "skipped": 1, "unknown": 4}
    assert (summary.autonomous_actions_success, summary.autonomous_actions_total) == (1, 2)
    assert (summary.agent_wakeups_routine, summary.agent_wakeups_alert) == (1, 3)
    assert summary.autonomy_rate_pct == 33.33
    # Exit code zero overrides failure for reliability. The skipped job has no outcome.
    assert summary.reliability_rate_pct == 66.67


@pytest.mark.parametrize(
    "part, total, expected",
    [(0, 0, 0.0), (0, 3, 0.0), (1, 3, 33.33), (2, 3, 66.67), (1, 32, 3.12), (3, 3, 100.0)],
)
def test_regression_cab3142_percentage_bounds_and_rounding(part, total, expected):
    """Both rates use round(100 * part / total, 2), with zero for an empty denominator."""
    rows = []
    for index in range(total):
        kind = "autonomous_action" if index < part else "agent_wakeup"
        status = "success" if index < part else "failure"
        rows.append({"timestamp": END, "event_type": kind})
        rows.append({"timestamp": END, "event_type": "job_execution", "status": status})
    summary = metrics.aggregate_rolling_window(rows, reference_time=END)
    for rate in (summary.autonomy_rate_pct, summary.reliability_rate_pct):
        assert 0.0 <= rate <= 100.0
        assert rate == expected


def _run_cli(data: bytes, output_format: str) -> bytes:
    args = ["--input", "-", "--reference-time", END.isoformat(), "--format", output_format]
    result = subprocess.run(
        [sys.executable, cli.__file__, *args], input=data, capture_output=True, check=True
    )
    assert result.stderr == b""
    return result.stdout


def test_regression_cab3142_cli_formats_agree_and_repeat():
    data = json.dumps([*MIXED, *OUTSIDE, None, {}]).encode()
    text_output = _run_cli(data, "text")
    json_output = _run_cli(data, "json")
    assert _run_cli(data, "text") == text_output
    assert _run_cli(data, "json") == json_output

    payload = json.loads(json_output)
    assert (payload["total_events"], payload["invalid_events"]) == (10, 2)
    assert (payload["autonomy_rate_pct"], payload["reliability_rate_pct"]) == (33.33, 66.67)
    lines = dict(line.split(": ", 1) for line in text_output.decode().splitlines() if ": " in line)
    assert lines["Events"] == (
        f"{payload['total_events']} in window, {payload['invalid_events']} invalid, "
        f"{payload['excluded_before_window']} before window, "
        f"{payload['excluded_after_window']} after window"
    )
    assert lines["Autonomous actions"] == (
        f"{payload['autonomous_actions_success']}/{payload['autonomous_actions_total']} success"
    )
    assert lines["Agent wakeups"] == (
        f"{payload['agent_wakeups_routine']} routine, {payload['agent_wakeups_alert']} alert"
    )
    assert lines["Autonomy rate"] == f"{payload['autonomy_rate_pct']:.2f}%"
    assert lines["Reliability rate"] == f"{payload['reliability_rate_pct']:.2f}%"
    for key in ("type", "status"):
        counts = payload[f"counts_by_{key}"]
        assert lines[f"Counts by {key}"] == ", ".join(f"{k}={v}" for k, v in counts.items())
