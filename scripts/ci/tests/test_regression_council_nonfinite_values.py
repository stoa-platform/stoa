"""Regression tests for CAB-3219: reject non-finite values in Council JSON reports."""

from __future__ import annotations

import json

import pytest
from parse_council_report import _coerce_float, _coerce_int, parse_text

NONFINITE_JSON_LITERALS = [
    "NaN",
    "Infinity",
    "-Infinity",
    '"nan"',
    '"NaN"',
    '"inf"',
    '"-inf"',
    '"Infinity"',
    '"-Infinity"',
]


@pytest.mark.parametrize("raw_score", NONFINITE_JSON_LITERALS)
def test_regression_cab_3219_parse_text_rejects_nonfinite_score(raw_score):
    text = f'```json\n{{"score": {raw_score}}}\n```'
    result = parse_text(text, "s1", source_hint="regex")
    assert result["score"] is None
    assert result["verdict"] is None
    assert result["source"] == "structured_json"
    dumped = json.dumps(result)
    assert "NaN" not in dumped
    assert "Infinity" not in dumped
    strict_dumped = json.dumps(result, allow_nan=False)
    assert json.loads(strict_dumped)["score"] is None


@pytest.mark.parametrize("raw_estimate", NONFINITE_JSON_LITERALS)
def test_regression_cab_3219_parse_text_nonfinite_estimate_falls_back_to_zero(raw_estimate):
    text = f'```json\n{{"score": 9, "estimate_points": {raw_estimate}}}\n```'
    result = parse_text(text, "s1", source_hint="regex")
    assert result["score"] == 9.0
    assert result["verdict"] == "go"
    assert result["estimate_points"] == 0
    strict_dumped = json.dumps(result, allow_nan=False)
    assert "NaN" not in strict_dumped
    assert "Infinity" not in strict_dumped


@pytest.mark.parametrize("raw_estimate", NONFINITE_JSON_LITERALS)
def test_regression_cab_3219_parse_text_nonfinite_estimate_falls_back_to_regex(raw_estimate):
    text = (
        "Summary.\n"
        "Estimate: 5 pts\n"
        f'```json\n{{"score": 9, "estimate_points": {raw_estimate}}}\n```'
    )
    result = parse_text(text, "s1", source_hint="regex")
    assert result["score"] == 9.0
    assert result["verdict"] == "go"
    assert result["estimate_points"] == 5


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        "nan",
        "NaN",
        "inf",
        "-inf",
        "Infinity",
        "-Infinity",
        "1e309",
        True,
        False,
    ],
)
def test_regression_cab_3219_coerce_float_rejects_nonfinite(value):
    assert _coerce_float(value) is None


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        "nan",
        "NaN",
        "inf",
        "-inf",
        "Infinity",
        "-Infinity",
        True,
        False,
    ],
)
def test_regression_cab_3219_coerce_int_rejects_nonfinite(value):
    assert _coerce_int(value) is None


def test_regression_cab_3219_coerce_preserves_finite_values():
    assert _coerce_float(9) == 9.0
    assert _coerce_float(8.5) == 8.5
    assert _coerce_float("7.25") == 7.25
    assert _coerce_int(5) == 5
    assert _coerce_int(5.0) == 5
    assert _coerce_int("5") == 5
