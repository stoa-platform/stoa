"""Regression tests for Council score denominators (CAB-3203)."""

from __future__ import annotations

import pytest
from parse_council_report import parse_text


@pytest.mark.parametrize("stage", ["s1", "s2"])
@pytest.mark.parametrize("label", ["Council Score", "Plan Score", "Score"])
@pytest.mark.parametrize("denominator", [100, 101])
def test_regression_cab_3203_rejects_longer_denominators(stage, label, denominator):
    result = parse_text(f"{label}: 9/{denominator}", stage, source_hint="regex")
    assert result["score"] is None
    assert result["verdict"] is None


@pytest.mark.parametrize("stage", ["s1", "s2"])
@pytest.mark.parametrize("label", ["Council Score", "Plan Score", "Score"])
def test_regression_cab_3203_accepts_score_out_of_ten(stage, label):
    result = parse_text(f"{label}: 9/10", stage, source_hint="regex")
    assert result["score"] == 9.0
    assert result["verdict"] == "go"


def test_regression_cab_3203_s2_prefers_plan_score():
    result = parse_text("Plan Score: 9/10\nScore: 7/10", "s2", source_hint="regex")
    assert result["score"] == 9.0
    assert result["verdict"] == "go"


def test_regression_cab_3203_s2_uses_last_valid_generic_score():
    text = "Score: 5/10\nScore: 7/10\nScore: 8/100"
    result = parse_text(text, "s2", source_hint="regex")
    assert result["score"] == 7.0
    assert result["verdict"] == "fix"
