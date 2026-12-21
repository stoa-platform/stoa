"""Regression tests for CAB-3248."""

from __future__ import annotations

from prometheus_client.parser import text_string_to_metric_families
from scoring.push_metrics import MetricsPusher


def test_regression_cab_3248_help_text_escapes_newline_and_backslash() -> None:
    """Newlines and backslashes in HELP text must be escaped onto a single HELP line."""
    pusher = MetricsPusher()
    pusher.add_gauge("m", 1, help_text="a\nb\\c")

    rendered = pusher.render()
    lines = rendered.splitlines()

    assert lines.count("# HELP m a\\nb\\\\c") == 1
    assert all(line != "b\\c" for line in lines)
    assert all(not line.startswith("b") for line in lines)


def test_regression_cab_3248_prometheus_parser_round_trip() -> None:
    """Rendered HELP text must parse cleanly and preserve the original documentation."""
    pusher = MetricsPusher()
    pusher.add_gauge("m", 1, help_text="a\nb\\c")

    rendered = pusher.render()
    families = list(text_string_to_metric_families(rendered))

    assert len(families) == 1
    assert families[0].name == "m"
    assert families[0].documentation == "a\nb\\c"
    assert families[0].type == "gauge"
    assert len(families[0].samples) == 1
    assert families[0].samples[0].value == 1.0


def test_regression_cab_3248_literal_backslash_n_round_trip() -> None:
    """Backslashes must be escaped before newlines so literal \\n does not become a newline."""
    pusher = MetricsPusher()
    raw_help = r"a\nb"
    pusher.add_gauge("m", 1, help_text=raw_help)

    rendered = pusher.render()
    lines = rendered.splitlines()

    assert "# HELP m a\\\\nb" in lines

    families = list(text_string_to_metric_families(rendered))
    assert len(families) == 1
    assert families[0].documentation == raw_help
    assert families[0].documentation != "a\nb"


def test_regression_cab_3248_plain_help_text_unchanged() -> None:
    """Ordinary HELP text without special characters must remain unchanged."""
    pusher = MetricsPusher()
    pusher.add_gauge("m", 1, help_text="Plain gauge help")

    rendered = pusher.render()
    lines = rendered.splitlines()

    assert "# HELP m Plain gauge help" in lines

    families = list(text_string_to_metric_families(rendered))
    assert len(families) == 1
    assert families[0].documentation == "Plain gauge help"
