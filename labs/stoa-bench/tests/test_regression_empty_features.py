"""Regression tests for CAB-3199: empty features list in L1 scorer."""

from __future__ import annotations

from scoring.l1_scorer import score_l1


def _perfect_dimensions() -> dict[str, dict[str, int | float]]:
    return {
        "auth_chain": {"passes": 10, "fails": 0, "p95_seconds": 0.0},
        "mcp_discovery": {"passes": 10, "fails": 0, "p95_seconds": 0.0},
    }


def test_regression_cab_3199_empty_features_scores_zero() -> None:
    """Explicit empty features list must treat all 20 dimensions as unsupported."""
    result = score_l1(_perfect_dimensions(), features=[])

    assert result["l1a_core_score"] == 0.0
    assert result["l1b_ai_score"] == 0.0
    assert result["composite_score"] == 0.0
    assert len(result["dimensions"]) == 20
    assert all(not dim["supported"] for dim in result["dimensions"].values())
    assert result["weak_spots"] == []


def test_regression_cab_3199_none_features_allows_all_dimensions() -> None:
    """features=None must keep backward-compatible behavior and score all measured dimensions."""
    result = score_l1(_perfect_dimensions(), features=None)

    assert result["l1a_core_score"] == 14.0
    assert result["l1b_ai_score"] == 12.0
    assert result["composite_score"] == 12.8


def test_regression_cab_3199_explicit_features_filters_dimensions() -> None:
    """Explicit non-empty features list must score only listed dimensions."""
    result = score_l1(_perfect_dimensions(), features=["auth_chain"])

    assert result["l1a_core_score"] == 14.0
    assert result["l1b_ai_score"] == 0.0
    assert result["composite_score"] == 5.6
