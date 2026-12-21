# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Check the strict 20% cost and latency limits for CAB-3196."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from score import _aggregate, _verdict_for_variant  # noqa: E402


@pytest.mark.parametrize(
    "cost,latency,expected",
    [
        (119, 119, "GREEN"),
        (120, 100, "RED"),
        (100, 120, "RED"),
        (121, 100, "RED"),
    ],
)
def test_regression_cab_3196_score_gate(cost: int, latency: int, expected: str) -> None:
    models = ("claude-sonnet-4-6", "claude-opus-4-7")
    prompts = [
        {"id": "p1", "tenant": "demo", "api": "orders", "ground_truth": {"op_id": "listOrders"}}
    ]
    runs = []
    for model in models:
        runs.append(
            {
                "prompt_id": "p1",
                "model": model,
                "condition": "coarse",
                "tool_call": None,
                "tokens_in": 100,
                "latency_ms": 100,
            }
        )
        runs.append(
            {
                "prompt_id": "p1",
                "model": model,
                "condition": "enriched-single",
                "tool_call": {"tool_name": "demo:orders", "input": {"action": "listOrders"}},
                "tokens_in": cost,
                "latency_ms": latency,
            }
        )

    result = _verdict_for_variant(_aggregate(prompts, runs), "enriched-single")

    assert result["verdict"] == expected
    for model in models:
        report = result["per_model"][model]
        checks = report["checks"]
        assert checks["gain_10pts"] is True
        assert checks["ci95_lower_positive"] is True
        assert checks["cost_not_regressed"] is (cost < 120)
        assert checks["latency_not_regressed"] is (latency < 120)
        assert report["cost_regression"] == cost / 100 - 1
        assert report["latency_regression"] == latency / 100 - 1
