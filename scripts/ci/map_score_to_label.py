#!/usr/bin/env python3
"""Map a Council score to a Linear label name.

Phase 2a of CI-1 rewrite (CI-1-REWRITE-PLAN.md B.4). Extracted from the
duplicated score→label mapping inline in
.github/workflows/claude-issue-to-pr.yml (council-validate and
plan-validate Sync-to-Linear steps).

Thresholds (preserved from legacy bash):
    score >= 8.0 -> go
    score >= 6.0 -> fix
    else         -> redo

Example:
    $ python3 map_score_to_label.py --score 8.2 --namespace ticket
    council:ticket-go
"""

from __future__ import annotations

import argparse
import math
import sys

# Shared Council score thresholds. The legacy workflow hardcoded these as
# `>= 8.0` and `>= 6.0` in bash bc comparisons at 5 different sites; the
# Phase 2a extraction imports them from here to keep a single source of
# truth (Council S3 pre-push gate finding D2).
SCORE_GO = 8.0
SCORE_FIX = 6.0


def map_score(score: float, namespace: str) -> str:
    if namespace not in ("ticket", "plan"):
        raise ValueError(f"namespace must be 'ticket' or 'plan', got {namespace!r}")
    if (
        isinstance(score, bool)
        or not isinstance(score, (int, float))
        or not math.isfinite(score)
        or not (0.0 <= score <= 10.0)
    ):
        raise ValueError(f"invalid score: {score!r} (expected finite number in 0.0-10.0)")
    if score >= SCORE_GO:
        verdict = "go"
    elif score >= SCORE_FIX:
        verdict = "fix"
    else:
        verdict = "redo"
    return f"council:{namespace}-{verdict}"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Map a Council score to a Linear label name.",
    )
    p.add_argument("--score", required=True, help="Council score (float, 0.0-10.0).")
    p.add_argument(
        "--namespace",
        required=True,
        choices=("ticket", "plan"),
        help="Label namespace.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        score = float(args.score)
        label = map_score(score, args.namespace)
    except ValueError:
        print(f"invalid score: {args.score!r}", file=sys.stderr)
        return 1
    print(label)
    return 0


if __name__ == "__main__":
    sys.exit(main())
