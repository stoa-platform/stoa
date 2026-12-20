# SPDX-License-Identifier: Apache-2.0
"""Summarize autonomy metrics for a rolling UTC window from a local event file.

The command wraps ``autonomy_metrics.aggregate_rolling_window`` without changing
its rules. It prints either a short text summary or sorted JSON. The same input,
reference time and window always produce byte-identical output.

Exit codes: 0 on success, 1 when the input cannot be read or parsed, and 2 when
an argument is invalid.
"""

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from typing import Any, TextIO

import autonomy_metrics as metrics

PROG = "autonomy_metrics_cli"
STDIN = "-"
EXIT_INPUT_ERROR = 1
EXIT_USAGE_ERROR = 2

_DECODER = json.JSONDecoder()


class InputError(ValueError):
    """Raised when event input is not one of the supported JSON layouts."""


def parse_events(text: str) -> list[Any]:
    """Return raw event rows from a JSON array, an ``events`` object or JSON Lines.

    Blank input yields no rows. A single-line object without an ``events`` key is
    a one-record JSON Lines file. Rows that are not objects are kept so the engine
    counts them as invalid events.
    """
    start = len(text) - len(text.lstrip())
    if start == len(text):
        return []
    try:
        document, end = _DECODER.raw_decode(text, start)
    except json.JSONDecodeError as exc:
        raise InputError(
            f"malformed JSON at line {exc.lineno} column {exc.colno}: {exc.msg}"
        ) from None
    except (ValueError, RecursionError) as exc:
        raise InputError(f"malformed JSON: {exc}") from None
    if text[end:].strip():
        return _parse_json_lines(text)
    if isinstance(document, list):
        return document
    if isinstance(document, dict):
        if "events" in document:
            events = document["events"]
            if not isinstance(events, list):
                raise InputError("the events field must be a JSON array")
            return events
        if "\n" not in text[start:end]:
            return [document]
    raise InputError("expected a JSON array, an object with an events array, or JSON Lines")


def _parse_json_lines(text: str) -> list[Any]:
    rows = []
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise InputError(
                f"malformed JSON on line {number} column {exc.colno}: {exc.msg}"
            ) from None
        except (ValueError, RecursionError) as exc:
            raise InputError(f"malformed JSON on line {number}: {exc}") from None
    return rows


def load_events(source: str | Path, *, stdin: TextIO | None = None) -> list[Any]:
    """Read UTF-8 event input from a file path, or from standard input for ``-``.

    Raises ``OSError`` when the file cannot be read and ``InputError`` when its
    content is not valid UTF-8 or not a supported JSON layout.
    """
    if str(source) == STDIN:
        stream = sys.stdin if stdin is None else stdin
        buffer = getattr(stream, "buffer", None)
        data: str | bytes = stream.read() if buffer is None else buffer.read()
    else:
        data = Path(source).read_bytes()
    if isinstance(data, bytes):
        try:
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise InputError(f"input is not valid UTF-8 at byte {exc.start}") from None
    return parse_events(data)


def _format_hours(hours: float) -> str:
    return str(int(hours)) if hours.is_integer() else repr(hours)


def _format_counts(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "none"


def format_text_summary(summary: metrics.WindowSummary) -> str:
    """Render a fixed-order, newline-terminated summary for people."""
    lines = [
        "Autonomy metrics summary",
        f"Window hours: {_format_hours(summary.window_hours)}",
        f"Reference time: {summary.window_end.isoformat()}",
        f"Window start: {summary.window_start.isoformat()}",
        f"Events: {summary.total_events} in window, {summary.invalid_events} invalid, "
        f"{summary.excluded_before_window} before window, "
        f"{summary.excluded_after_window} after window",
        "Autonomous actions: "
        f"{summary.autonomous_actions_success}/{summary.autonomous_actions_total} success",
        f"Agent wakeups: {summary.agent_wakeups_routine} routine, "
        f"{summary.agent_wakeups_alert} alert",
        f"Autonomy rate: {summary.autonomy_rate_pct:.2f}%",
        f"Reliability rate: {summary.reliability_rate_pct:.2f}%",
        f"Counts by type: {_format_counts(summary.counts_by_type)}",
        f"Counts by status: {_format_counts(summary.counts_by_status)}",
    ]
    return "\n".join(lines) + "\n"


def format_json_summary(summary: metrics.WindowSummary) -> str:
    """Render every engine field plus ``reference_time`` as sorted, indented JSON."""
    payload = summary.to_dict() | {"reference_time": summary.window_end.isoformat()}
    return json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n"


def _window_hours(value: str) -> float:
    try:
        hours = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a number of hours, got {value!r}") from None
    if not isfinite(hours) or hours <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive finite number, got {value!r}")
    return hours


def _reference_time(value: str) -> datetime:
    parsed = metrics.parse_utc_timestamp(value)
    if parsed is None:
        raise argparse.ArgumentTypeError(
            f"expected an ISO 8601 timestamp such as 2026-01-02T00:00:00Z, got {value!r}"
        )
    return parsed


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        """Report argument errors on one line, independent of terminal width."""
        self.exit(EXIT_USAGE_ERROR, f"{self.prog}: error: {message} (see --help)\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog=PROG,
        description="Summarize autonomy metrics for a rolling UTC window.",
        epilog=(
            "Input is a JSON array of events, a JSON object with an events array, "
            "or JSON Lines with one event per line. Exit codes: 0 success, "
            "1 unreadable or malformed input, 2 invalid argument."
        ),
    )
    parser.add_argument(
        "--input",
        required=True,
        metavar="PATH",
        help="event file to read, or - for standard input",
    )
    parser.add_argument(
        "--window-hours",
        type=_window_hours,
        default=24.0,
        metavar="HOURS",
        help="rolling window length in hours, greater than 0 (default: 24)",
    )
    parser.add_argument(
        "--reference-time",
        type=_reference_time,
        metavar="TIMESTAMP",
        help="window end as ISO 8601; naive values are UTC (default: current UTC time)",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )
    return parser


def _fail(message: str, code: int) -> int:
    print(f"{PROG}: error: {message}", file=sys.stderr)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command and return its exit code. Errors write only to stderr."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE_ERROR
    reference_time = args.reference_time or datetime.now(UTC)
    try:
        reference_time - timedelta(hours=args.window_hours)
    except OverflowError:
        return _fail("--window-hours reaches outside the supported date range", EXIT_USAGE_ERROR)
    try:
        events = load_events(args.input)
    except OSError as exc:
        return _fail(f"cannot read input {args.input!r}: {exc.strerror or exc}", EXIT_INPUT_ERROR)
    except InputError as exc:
        return _fail(str(exc), EXIT_INPUT_ERROR)
    summary = metrics.aggregate_rolling_window(
        events, reference_time=reference_time, window_hours=args.window_hours
    )
    render = format_json_summary if args.format == "json" else format_text_summary
    sys.stdout.write(render(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
