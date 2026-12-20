# SPDX-License-Identifier: Apache-2.0
"""Regression tests for pull request classification and notification keys."""

from dataclasses import replace

import pytest
from pr_triage import PRSnapshot, TriageCategory, build_dedup_key, classify_pr, triage_prs

READY = PRSnapshot(
    pr_number=42,
    head_sha="abc123",
    is_cross_repository=False,
    is_draft=False,
    merge_state_status="CLEAN",
    ci_state="SUCCESS",
)


@pytest.mark.parametrize(
    "merge, ci, expected",
    [
        (" clean ", " Success ", TriageCategory.READY_TO_MERGE),
        ("CONFLICTING", "SUCCESS", TriageCategory.CONFLICT),
        ("DIRTY", "ERROR", TriageCategory.CONFLICT),
        (" dirty ", "FAILURE", TriageCategory.CONFLICT),
        ("CONFLICTING", "PENDING", TriageCategory.CONFLICT),
        ("CLEAN", "FAILURE", TriageCategory.CI_FAILED),
        ("BLOCKED", " error ", TriageCategory.CI_FAILED),
        ("UNKNOWN", "PENDING", TriageCategory.DELAYED),
        ("CLEAN", " expected ", TriageCategory.DELAYED),
        (" blocked ", "SUCCESS", TriageCategory.DELAYED),
        ("BEHIND", "", TriageCategory.DELAYED),
        ("UNSTABLE", "UNKNOWN", TriageCategory.DELAYED),
    ],
)
def test_regression_cab_3137_notifications(merge, ci, expected):
    pr = replace(READY, merge_state_status=merge, ci_state=ci, age_seconds=1800)
    result = classify_pr(pr)

    assert (result.pr_number, result.head_sha) == (pr.pr_number, pr.head_sha)
    assert result.category is expected
    assert result.should_notify is True
    assert result.reason
    assert result.dedup_key == build_dedup_key(expected.value, 42, "abc123", result.reason)
    assert triage_prs([pr]) == [result]


@pytest.mark.parametrize(
    "pr",
    [
        replace(READY, is_cross_repository=True, ci_state="FAILURE"),
        replace(READY, is_draft=True, merge_state_status="DIRTY"),
        replace(READY, ci_state="PENDING", age_seconds=1799),
        replace(READY, ci_state="EXPECTED"),
        replace(READY, merge_state_status="BLOCKED", age_seconds=1799),
        replace(READY, merge_state_status="BEHIND"),
        replace(READY, merge_state_status="UNSTABLE", age_seconds=0),
        replace(READY, merge_state_status="UNKNOWN", age_seconds=3600),
        replace(READY, ci_state="", age_seconds=3600),
    ],
)
def test_regression_cab_3137_ignored(pr):
    result = classify_pr(pr)
    assert result.category is TriageCategory.IGNORED
    assert result.should_notify is False
    assert result.dedup_key is None
    assert result.reason
    assert triage_prs([pr]) == []


def test_regression_cab_3137_fork_precedes_draft():
    fork = replace(READY, is_cross_repository=True)
    assert classify_pr(replace(fork, is_draft=True)) == classify_pr(fork)
    assert classify_pr(fork).reason != classify_pr(replace(READY, is_draft=True)).reason


def test_regression_cab_3137_delay_threshold_and_repeat_polls():
    pending = replace(READY, ci_state="PENDING", age_seconds=60)
    before = replace(pending, age_seconds=59)
    later = replace(pending, age_seconds=61)
    alert = classify_pr(pending, stale_threshold_seconds=60)

    assert alert.category is TriageCategory.DELAYED
    assert triage_prs([before], stale_threshold_seconds=60) == []
    assert classify_pr(later, stale_threshold_seconds=60).dedup_key == alert.dedup_key
    assert triage_prs([before, pending, later], stale_threshold_seconds=60) == [alert]
    assert triage_prs([later], seen_keys={alert.dedup_key}, stale_threshold_seconds=60) == []


def test_regression_cab_3137_key_components():
    key = build_dedup_key("CONFLICT", 42, "abc123")
    assert key == '["CONFLICT",42,"abc123",""]'
    assert key == build_dedup_key("CONFLICT", 42, "abc123", "")
    keys = {
        key,
        build_dedup_key("CI_FAILED", 42, "abc123"),
        build_dedup_key("CONFLICT", 43, "abc123"),
        build_dedup_key("CONFLICT", 42, "def456"),
        build_dedup_key("CONFLICT", 42, "abc123", "first"),
        build_dedup_key("CONFLICT", 42, "abc123", "second"),
    }
    assert len(keys) == 6


def test_regression_cab_3137_batch_keeps_first_new_event_in_order():
    failed = replace(READY, ci_state="FAILURE")
    revised = replace(READY, head_sha="def456")
    seen = {classify_pr(READY).dedup_key}
    original = seen.copy()
    batch = [READY, revised, failed, revised, replace(READY, is_draft=True), failed]
    expected = [classify_pr(revised), classify_pr(failed)]

    assert triage_prs(iter(batch), seen_keys=seen) == expected
    assert seen == original
    assert triage_prs(batch, seen_keys=seen) == expected
    assert classify_pr(READY) == classify_pr(READY)
