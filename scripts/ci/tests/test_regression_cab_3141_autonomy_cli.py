# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the autonomy metrics command-line summary."""

import io
import json
import os
import subprocess
import sys
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random

import autonomy_metrics as metrics
import autonomy_metrics_cli as cli
import pytest

CI_DIR = Path(__file__).resolve().parent.parent
SCRIPT = CI_DIR / "autonomy_metrics_cli.py"
END = datetime(2026, 1, 2, tzinfo=UTC)
REFERENCE = "2026-01-02T00:00:00Z"


def _hours_ago(hours: float) -> str:
    return (END - timedelta(hours=hours)).isoformat()


ROWS = [
    {"event_type": "autonomous_action", "status": "success", "timestamp": _hours_ago(1)},
    {"event_type": "autonomous_action", "status": "failure", "timestamp": _hours_ago(12)},
    {"event_type": "autonomous_action", "status": "success", "timestamp": _hours_ago(30)},
    {"event_type": "agent_wakeup", "action": "routine", "timestamp": _hours_ago(2)},
    {"event_type": "agent_wakeup", "action": "alert", "timestamp": _hours_ago(8)},
    {"event_type": "alert_escalation", "timestamp": _hours_ago(20)},
    {"event_type": "job_execution", "exit_code": 0, "timestamp": _hours_ago(3)},
    {"event_type": "job_execution", "exit_code": 2, "timestamp": _hours_ago(18)},
    {"event_type": "job_execution", "status": "success", "timestamp": _hours_ago(5)},
    {"event_type": "job_execution", "status": "skipped", "timestamp": _hours_ago(0)},
    {"event_type": "autonomous_action", "status": "success", "timestamp": _hours_ago(-1)},
    {"event_type": "autonomous_action", "timestamp": "not-a-time"},
]
SHUFFLED = Random(3141).sample(ROWS, len(ROWS))

EXPECTED_TEXT = """\
Autonomy metrics summary
Window hours: 24
Reference time: 2026-01-02T00:00:00+00:00
Window start: 2026-01-01T00:00:00+00:00
Events: 9 in window, 1 invalid, 1 before window, 1 after window
Autonomous actions: 1/2 success
Agent wakeups: 1 routine, 2 alert
Autonomy rate: 40.00%
Reliability rate: 66.67%
Counts by type: agent_wakeup=2, alert_escalation=1, autonomous_action=2, job_execution=4
Counts by status: failure=1, skipped=1, success=2, unknown=5
"""


def _write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def _json_lines(rows) -> str:
    return "".join(json.dumps(row) + "\n" for row in rows)


def _run(*args: str, stdin: str = "", module: bool = False, cwd: Path | None = None):
    env = {**os.environ, "PYTHONPATH": str(CI_DIR)}
    command = [sys.executable, "-m", cli.PROG] if module else [sys.executable, str(SCRIPT)]
    return subprocess.run(
        [*command, *args],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        check=False,
    )


def _main(capsys, *args: str) -> tuple[int, str, str]:
    code = cli.main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


@pytest.mark.parametrize("module", [True, False], ids=["module", "script"])
def test_regression_cab_3141_help_exits_zero(module, tmp_path):
    result = _run("--help", module=module, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    for option in ("--input", "--window-hours", "--reference-time", "--format"):
        assert option in result.stdout


@pytest.mark.parametrize(
    "window_args, hours, expected",
    [
        ([], 24, (9, 1, 1, 2, 1, 2, 40.0, 66.67)),
        (["--window-hours", "24"], 24, (9, 1, 1, 2, 1, 2, 40.0, 66.67)),
        (["--window-hours", "6"], 6, (5, 5, 1, 1, 1, 0, 50.0, 100.0)),
    ],
)
def test_regression_cab_3141_window_hours_matches_engine(tmp_path, window_args, hours, expected):
    path = _write(tmp_path, "events.json", json.dumps(ROWS))
    args = ["--input", str(path), "--reference-time", REFERENCE, "--format", "json"]
    result = _run(*args, *window_args)
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    engine = metrics.aggregate_rolling_window(ROWS, reference_time=END, window_hours=hours)
    assert payload == engine.to_dict() | {"reference_time": END.isoformat()}
    assert payload["window_hours"] == hours
    observed = tuple(
        payload[key]
        for key in (
            "total_events",
            "excluded_before_window",
            "autonomous_actions_success",
            "autonomous_actions_total",
            "agent_wakeups_routine",
            "agent_wakeups_alert",
            "autonomy_rate_pct",
            "reliability_rate_pct",
        )
    )
    assert observed == expected


def test_regression_cab_3141_text_is_concise_and_stable(tmp_path, capsys):
    assert SHUFFLED != ROWS
    outputs = []
    for name, rows in (("ordered.json", ROWS), ("shuffled.json", SHUFFLED)):
        path = _write(tmp_path, name, json.dumps(rows))
        for _ in range(2):
            code, out, err = _main(capsys, "--input", str(path), "--reference-time", REFERENCE)
            assert (code, err) == (0, "")
            outputs.append(out)
    assert outputs == [EXPECTED_TEXT] * 4
    assert len(EXPECTED_TEXT.splitlines()) <= 12
    summary = metrics.aggregate_rolling_window(SHUFFLED, reference_time=END)
    assert cli.format_text_summary(summary) == EXPECTED_TEXT


def test_regression_cab_3141_json_is_sorted_complete_and_stable(tmp_path):
    outputs = []
    for name, rows in (("ordered.json", ROWS), ("shuffled.json", SHUFFLED)):
        path = _write(tmp_path, name, json.dumps(rows))
        for _ in range(2):
            args = ["--input", str(path), "--reference-time", REFERENCE, "--format", "json"]
            result = _run(*args)
            assert (result.returncode, result.stderr) == (0, "")
            outputs.append(result.stdout)
    assert len(set(outputs)) == 1

    output = outputs[0]
    payload = json.loads(output)
    assert output == json.dumps(payload, sort_keys=True, indent=2) + "\n"
    assert list(payload) == sorted(payload)
    engine_fields = {field.name for field in fields(metrics.WindowSummary)}
    assert set(payload) == engine_fields | {"reference_time"}
    assert payload["reference_time"] == payload["window_end"] == "2026-01-02T00:00:00+00:00"
    summary = metrics.aggregate_rolling_window(ROWS, reference_time=END)
    assert cli.format_json_summary(summary) == output


@pytest.mark.parametrize(
    "content",
    [
        json.dumps(ROWS),
        json.dumps(ROWS, indent=2),
        json.dumps({"generated": "fixture", "events": ROWS}, indent=2),
        "\n" + _json_lines(ROWS).replace("\n", "\r\n\n"),
    ],
    ids=["array", "pretty-array", "events-object", "json-lines"],
)
def test_regression_cab_3141_input_layouts(tmp_path, capsys, monkeypatch, content):
    common = ["--reference-time", REFERENCE, "--format", "json"]
    path = _write(tmp_path, "events.input", content)
    expected = cli.format_json_summary(metrics.aggregate_rolling_window(ROWS, reference_time=END))
    assert cli.load_events(path) == ROWS
    assert _main(capsys, "--input", str(path), *common) == (0, expected, "")

    monkeypatch.setattr(sys, "stdin", io.StringIO(content))
    assert _main(capsys, "--input", "-", *common) == (0, expected, "")
    result = _run("--input", "-", *common, stdin=content)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


def test_regression_cab_3141_edge_layouts():
    record = {"event_type": "job_execution", "timestamp": REFERENCE}
    assert cli.parse_events(" \n\t") == []
    assert cli.parse_events(json.dumps(record) + "\n") == [record]
    assert cli.parse_events('[{"a": 1}, null, 3]') == [{"a": 1}, None, 3]
    assert cli.load_events("-", stdin=io.TextIOWrapper(io.BytesIO(b"\xef\xbb\xbf[]"))) == []
    summary = metrics.aggregate_rolling_window([], reference_time=END, window_hours=0.5)
    text = cli.format_text_summary(summary)
    assert "Window hours: 0.5\n" in text
    assert "Counts by type: none\nCounts by status: none\n" in text
    unsorted = replace(summary, counts_by_type={"b": 1, "a": 2})
    assert "Counts by type: a=2, b=1\n" in cli.format_text_summary(unsorted)
    assert '"a": 2,\n    "b": 1' in cli.format_json_summary(unsorted)


def test_regression_cab_3141_default_reference_time_is_now(tmp_path, capsys):
    path = _write(tmp_path, "events.jsonl", _json_lines(ROWS))
    before = datetime.now(UTC)
    code, out, err = _main(capsys, "--input", str(path), "--format", "json")
    after = datetime.now(UTC)
    assert (code, err) == (0, "")
    payload = json.loads(out)
    reference = datetime.fromisoformat(payload["reference_time"])
    assert before <= reference <= after
    assert reference.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "args, content, code",
    [
        (["--window-hours", "0"], b"[]", 2),
        (["--window-hours", "-1"], b"[]", 2),
        (["--window-hours=-0.5"], b"[]", 2),
        (["--window-hours", "nan"], b"[]", 2),
        (["--window-hours", "inf"], b"[]", 2),
        (["--window-hours", "six"], b"[]", 2),
        (["--window-hours", "1e8"], b"[]", 2),
        (["--reference-time", "yesterday"], b"[]", 2),
        (["--format", "yaml"], b"[]", 2),
        ([], b'[{"timestamp": "2026-01-01T00:00:00Z"},', 1),
        ([], b'{"timestamp": 1}\n{"timestamp": 2\n', 1),
        ([], b'{"events": {"timestamp": 1}}', 1),
        ([], b'{\n  "timestamp": "2026-01-01T00:00:00Z"\n}', 1),
        ([], b"42", 1),
        ([], b"[\xff]", 1),
    ],
)
def test_regression_cab_3141_rejects_invalid_input(tmp_path, capsys, args, content, code):
    path = tmp_path / "events.json"
    path.write_bytes(content)
    argv = ["--input", str(path), "--reference-time", REFERENCE, *args]
    result = _run(*argv)
    assert (result.returncode, result.stdout) == (code, "")
    assert result.stderr.startswith(f"{cli.PROG}: error: ")
    assert len(result.stderr.splitlines()) == 1
    assert _main(capsys, *argv) == (code, "", result.stderr)


def test_regression_cab_3141_rejects_unreadable_input(tmp_path, capsys):
    for target in (tmp_path / "missing.json", tmp_path):
        result = _run("--input", str(target), "--reference-time", REFERENCE)
        assert (result.returncode, result.stdout) == (1, "")
        assert result.stderr.startswith(f"{cli.PROG}: error: cannot read input")
        assert _main(capsys, "--input", str(target)) == (1, "", result.stderr)
    result = _run("--reference-time", REFERENCE)
    assert (result.returncode, result.stdout) == (2, "")
    assert "--input" in result.stderr
