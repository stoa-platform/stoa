"""Regression tests for CAB-3204: Prometheus label value escaping in MetricsPusher.render."""

from __future__ import annotations

from prometheus_client.parser import text_string_to_metric_families
from scoring.push_metrics import MetricsPusher


def _parse_single_sample(rendered: str):
    families = list(text_string_to_metric_families(rendered))
    assert len(families) == 1
    assert len(families[0].samples) == 1
    return families[0], families[0].samples[0]


def test_regression_cab_3204_double_quote_round_trip():
    pusher = MetricsPusher()
    raw_value = 'upstream returned "502 Bad Gateway"'
    pusher.add_gauge(
        "stoa_bench_error_info",
        1.0,
        {"detail": raw_value},
        "Error detail gauge",
    )

    rendered = pusher.render()
    _, sample = _parse_single_sample(rendered)

    assert sample.labels["detail"] == raw_value
    assert sample.value == 1.0


def test_regression_cab_3204_newline_round_trip():
    pusher = MetricsPusher()
    raw_value = "first line\nsecond line"
    pusher.add_gauge(
        "stoa_bench_error_info",
        1.0,
        {"detail": raw_value},
        "Error detail gauge",
    )

    rendered = pusher.render()
    _, sample = _parse_single_sample(rendered)

    assert sample.labels["detail"] == raw_value
    assert sample.value == 1.0


def test_regression_cab_3204_literal_backslash_n_round_trip():
    pusher = MetricsPusher()
    raw_value = r"path\name"
    pusher.add_gauge(
        "stoa_bench_error_info",
        1.0,
        {"detail": raw_value},
        "Error detail gauge",
    )

    rendered = pusher.render()
    _, sample = _parse_single_sample(rendered)

    assert sample.labels["detail"] == raw_value
    assert sample.labels["detail"] != "path\name"
    assert sample.value == 1.0


def test_regression_cab_3204_combined_escape_sequences_round_trip():
    pusher = MetricsPusher()
    raw_value = 'msg="boom"\npath\\new\\"'
    pusher.add_gauge(
        "stoa_bench_error_info",
        1.0,
        {"detail": raw_value},
        "Error detail gauge",
    )

    rendered = pusher.render()
    _, sample = _parse_single_sample(rendered)

    assert sample.labels["detail"] == raw_value
    assert sample.value == 1.0


def test_regression_cab_3204_ordinary_label_unchanged():
    pusher = MetricsPusher()
    pusher.add_gauge(
        "stoa_bench_cuj_status",
        1.0,
        {"cuj": "CUJ-01", "layer": "L2"},
        "CUJ pass status",
    )

    rendered = pusher.render()
    assert 'stoa_bench_cuj_status{cuj="CUJ-01",layer="L2"} 1.0' in rendered

    _, sample = _parse_single_sample(rendered)
    assert sample.labels == {"cuj": "CUJ-01", "layer": "L2"}
    assert sample.value == 1.0


def test_regression_cab_3204_help_and_type_emitted_once():
    pusher = MetricsPusher()
    pusher.add_gauge(
        "stoa_bench_error_info",
        1.0,
        {"detail": 'err "A"\nline2', "cuj": "CUJ-01"},
        "Error detail gauge",
    )
    pusher.add_gauge(
        "stoa_bench_error_info",
        0.0,
        {"detail": r"ok\none", "cuj": "CUJ-02"},
        "Error detail gauge",
    )

    rendered = pusher.render()
    assert rendered.count("# HELP stoa_bench_error_info Error detail gauge") == 1
    assert rendered.count("# TYPE stoa_bench_error_info gauge") == 1

    families = list(text_string_to_metric_families(rendered))
    assert len(families) == 1
    family = families[0]
    assert family.name == "stoa_bench_error_info"
    assert family.documentation == "Error detail gauge"
    assert family.type == "gauge"
    assert len(family.samples) == 2
    assert family.samples[0].labels == {"cuj": "CUJ-01", "detail": 'err "A"\nline2'}
    assert family.samples[1].labels == {"cuj": "CUJ-02", "detail": r"ok\none"}
