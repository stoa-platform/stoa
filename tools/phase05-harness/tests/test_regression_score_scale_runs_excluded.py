# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Scaled runs must not leak into the primary per-op bucket (CAB-3244)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from score import _aggregate  # noqa: E402


def _run(scale: int | None, tokens_in: int) -> dict:
    run = {
        "prompt_id": "p1",
        "model": "m",
        "condition": "per-op",
        "tool_call": None,
        "tokens_in": tokens_in,
        "tokens_out": 0,
        "latency_ms": 10.0,
    }
    if scale is not None:
        run["scale"] = scale
    return run


def test_regression_cab_3244_scaled_runs_excluded_from_primary_bucket() -> None:
    prompts = [
        {"id": "p1", "tenant": "demo", "api": "orders", "ground_truth": {"op_id": "listOrders"}}
    ]
    out = _aggregate(prompts, [_run(None, 100), _run(200, 10000)])
    cell = out["per_cell"]["m|per-op"]
    assert cell["n"] == 1
    assert cell["median_cost_tokens"] == 100
    assert len(out["scale"][("m", "per-op", 200)]) == 1
