# SPDX-License-Identifier: Apache-2.0
"""Regression tests for deterministic rolling windows."""

import json
from datetime import UTC, datetime, timedelta
from math import inf, nan
from random import Random

import autonomy_metrics as metrics
import pytest

END = datetime(2026, 1, 2, tzinfo=UTC)


def test_regression_cab_3140_repeatable_rates_and_counts():
    rows = [
        {"event_type": "AUTONOMOUS_ACTION", "status": " Success "},
        {"event_type": "autonomous_action", "status": "failure"},
        {"event_type": "agent_wakeup", "action": "routine"},
        {"event_type": "agent_wakeup", "action": "Alert"},
        {"event_type": "alert_escalation"},
        {"event_type": "job_execution", "exit_code": 0},
        {"event_type": "job_execution", "exit_code": 1, "status": "success"},
        {"event_type": "job_execution", "status": "success"},
        {"event_type": "job_execution", "status": "skipped"},
    ]
    events = [dict(row, timestamp=END) for row in rows] + [{}]
    result = metrics.aggregate_rolling_window(events, reference_time=END)
    assert (result.total_events, result.invalid_events) == (9, 1)
    assert (result.autonomous_actions_total, result.autonomous_actions_success) == (2, 1)
    assert (result.agent_wakeups_routine, result.agent_wakeups_alert) == (1, 2)
    assert (result.autonomy_rate_pct, result.reliability_rate_pct) == (40.0, 66.67)
    assert result.counts_by_type["job_execution"] == 4
    for counts in (result.counts_by_type, result.counts_by_status):
        assert list(counts) == sorted(counts)
        assert sum(counts.values()) == result.total_events
    for sample in (events, Random(42).sample(events, len(events))):
        repeat = metrics.aggregate_rolling_window(iter(sample), reference_time=END)
        assert repeat == result
        assert json.dumps(repeat.to_dict()) == json.dumps(result.to_dict())


def test_regression_cab_3140_inclusive_boundaries():
    start = END - timedelta(minutes=30)
    tick = timedelta(microseconds=1)
    times = [END + tick, END, start + tick, start, start - tick]
    rows = [{"timestamp": t} for t in times]
    end = datetime.fromisoformat("2026-01-02T03:00+03:00")
    window = {"reference_time": end, "window_hours": 0.5}
    events, _ = metrics.normalize_events(rows)
    inside, before, after = metrics.filter_events_in_window(events, **window)
    assert [e.timestamp for e in inside] == [start, start + tick, END]
    assert (before, after) == (1, 1)
    result = metrics.aggregate_rolling_window(rows, **window)
    assert (result.window_start, result.window_end) == (start, END)
    assert result.total_events == 3
    assert (result.excluded_before_window, result.excluded_after_window) == (1, 1)


def test_regression_cab_3140_tie_breakers():
    keys = [("b", "", ""), ("a", "y", ""), ("a", "x", "b"), ("a", "x", "a")]
    events, _ = metrics.normalize_events(
        {"timestamp": END, "event_id": i, "source": s, "action": a} for i, s, a in keys
    )
    inside, _, _ = metrics.filter_events_in_window(events, reference_time=END)
    assert [(e.event_id, e.source, e.action) for e in inside] == sorted(keys)


def test_regression_cab_3140_timestamp_formats():
    strings = ["2026-01-02T00:00:00Z", "2026-01-02T01:00+01:00", "2026-01-02T00:00"]
    for value in [*strings, END.replace(tzinfo=None), END.timestamp(), int(END.timestamp())]:
        parsed = metrics.parse_utc_timestamp(value)
        assert parsed == END and parsed.tzinfo is UTC


def test_regression_cab_3140_invalid_timestamps():
    bad = [None, "", "invalid", True, False, nan, inf, 10**400, "0001-01-01T00:00+01:00"]
    rows = [{"timestamp": 0.5}, {}] + [{"timestamp": value} for value in bad]
    events, errors = metrics.normalize_events(rows)
    assert events[0].timestamp.microsecond == 500000
    assert [e.raw_index for e in errors] == list(range(1, len(rows)))
    assert {e.reason for e in errors} == {"invalid_timestamp"}
    assert metrics.aggregate_rolling_window(rows, reference_time=END).invalid_events == len(errors)


def test_regression_cab_3140_empty_and_partial_data():
    row = {"timestamp": END, "event_type": "other", "status": None, "exit_code": True}
    for rows in ([], [row]):
        result = metrics.aggregate_rolling_window(rows, reference_time=END)
        assert result.total_events == len(rows)
        assert result.autonomy_rate_pct == result.reliability_rate_pct == 0.0
    assert result.counts_by_status == result.counts_by_type == {"unknown": 1}
    assert metrics.normalize_events([row])[0][0].exit_code is None
    kinds = ("autonomous_action", "job_execution")
    rows = [{"timestamp": END, "event_type": t, "status": "success"} for t in kinds]
    result = metrics.aggregate_rolling_window(rows, reference_time=END)
    assert result.autonomy_rate_pct == result.reliability_rate_pct == 100.0


@pytest.mark.parametrize("hours", [0, -0.5, nan, inf])
def test_regression_cab_3140_invalid_window(hours):
    for operation in (metrics.filter_events_in_window, metrics.aggregate_rolling_window):
        with pytest.raises(ValueError, match="window_hours"):
            operation([], reference_time=END, window_hours=hours)
