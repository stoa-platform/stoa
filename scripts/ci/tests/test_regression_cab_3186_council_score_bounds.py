"""Regression tests for CAB-3186: reject invalid Council scores."""

from __future__ import annotations

import pytest

from map_score_to_label import main, map_score


@pytest.mark.parametrize("namespace", ["ticket", "plan"])
@pytest.mark.parametrize(
    "score",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        1e309,
        -0.1,
        10.1,
        True,
        False,
    ],
)
def test_regression_cab_3186_map_score_rejects_invalid_numeric_scores(score, namespace):
    with pytest.raises(ValueError, match="invalid score"):
        map_score(score, namespace)


@pytest.mark.parametrize("namespace", ["ticket", "plan"])
@pytest.mark.parametrize(
    "raw_score",
    ["nan", "inf", "-inf", "1e309", "-0.1", "10.1", "not-a-number"],
)
def test_regression_cab_3186_cli_rejects_invalid_numeric_scores_without_label(
    raw_score, namespace, capsys
):
    exit_code = main([f"--score={raw_score}", "--namespace", namespace])
    assert exit_code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "invalid score" in captured.err


@pytest.mark.parametrize("namespace", ["ticket", "plan"])
@pytest.mark.parametrize(
    "raw_score,score,verdict",
    [
        ("0.0", 0.0, "redo"),
        ("10.0", 10.0, "go"),
    ],
)
def test_regression_cab_3186_accepts_valid_score_bounds(
    raw_score, score, verdict, namespace, capsys
):
    expected = f"council:{namespace}-{verdict}"
    assert map_score(score, namespace) == expected
    exit_code = main([f"--score={raw_score}", "--namespace", namespace])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == expected
    assert captured.err == ""
