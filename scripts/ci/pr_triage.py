# SPDX-License-Identifier: Apache-2.0
"""Classify open pull requests using only caller-supplied snapshots."""

import json
from collections.abc import Iterable, Set as AbstractSet
from dataclasses import dataclass
from enum import StrEnum


@dataclass(frozen=True)
class PRSnapshot:
    """The caller supplies the age of the current state in seconds, if known."""

    pr_number: int
    head_sha: str
    is_cross_repository: bool
    is_draft: bool
    merge_state_status: str
    ci_state: str
    age_seconds: int | None = None


class TriageCategory(StrEnum):
    IGNORED = "IGNORED"
    READY_TO_MERGE = "READY_TO_MERGE"
    CONFLICT = "CONFLICT"
    CI_FAILED = "CI_FAILED"
    DELAYED = "DELAYED"


@dataclass(frozen=True)
class TriageResult:
    pr_number: int
    head_sha: str
    category: TriageCategory
    should_notify: bool
    dedup_key: str | None
    reason: str


def build_dedup_key(event_type: str, pr_number: int, head_sha: str, reason: str = "") -> str:
    """Encode the four fields unambiguously, including any punctuation in the reason."""
    return json.dumps([event_type, pr_number, head_sha, reason], separators=(",", ":"))


def classify_pr(pr: PRSnapshot, *, stale_threshold_seconds: int = 1800) -> TriageResult:
    """Apply the first matching rule and keep notification reasons stable across polls."""
    merge = pr.merge_state_status.strip().upper()
    ci = pr.ci_state.strip().upper()

    if pr.is_cross_repository:
        category, reason = TriageCategory.IGNORED, "External fork"
    elif pr.is_draft:
        category, reason = TriageCategory.IGNORED, "Draft pull request"
    elif merge in {"CONFLICTING", "DIRTY"}:
        category, reason = TriageCategory.CONFLICT, "Merge conflict"
    elif ci in {"FAILURE", "ERROR"}:
        category, reason = TriageCategory.CI_FAILED, "CI failed"
    elif merge == "CLEAN" and ci == "SUCCESS":
        category, reason = TriageCategory.READY_TO_MERGE, "Clean merge and successful CI"
    elif ci in {"PENDING", "EXPECTED"} or merge in {"BLOCKED", "BEHIND", "UNSTABLE"}:
        if pr.age_seconds is not None and pr.age_seconds >= stale_threshold_seconds:
            category, reason = TriageCategory.DELAYED, "Still waiting for CI or merge readiness"
        else:
            category, reason = TriageCategory.IGNORED, "Delay threshold not reached"
    else:
        category, reason = TriageCategory.IGNORED, "No actionable status"

    notify = category is not TriageCategory.IGNORED
    return TriageResult(
        pr_number=pr.pr_number,
        head_sha=pr.head_sha,
        category=category,
        should_notify=notify,
        dedup_key=(
            build_dedup_key(category.value, pr.pr_number, pr.head_sha, reason) if notify else None
        ),
        reason=reason,
    )


def triage_prs(
    prs: Iterable[PRSnapshot],
    *,
    seen_keys: AbstractSet[str] = frozenset(),
    stale_threshold_seconds: int = 1800,
) -> list[TriageResult]:
    """Return each new notification once, in first-seen order."""
    emitted: set[str] = set()
    results = []
    for pr in prs:
        result = classify_pr(pr, stale_threshold_seconds=stale_threshold_seconds)
        key = result.dedup_key
        if key is None or key in seen_keys or key in emitted:
            continue
        emitted.add(key)
        results.append(result)
    return results
