# SPDX-License-Identifier: Apache-2.0
"""Regression and read-only simulation tests for CAB-3139 PR brief hook."""

from __future__ import annotations

import ast
import json
from dataclasses import replace
from pathlib import Path

import pytest
from pr_brief_hook import (
    BLOCKING_CATEGORIES,
    BriefDeduplicator,
    BriefPayload,
    BriefVerdict,
    PRSnapshot,
    TriageCategory,
    build_dedup_key,
    classify_pr,
    main,
    map_triage_to_brief,
    plan_brief_requests,
    render_wakeup_table,
    simulate_triage_brief_verdict,
)

BASE_READY = PRSnapshot(
    pr_number=101,
    head_sha="aaa1111",
    is_cross_repository=False,
    is_draft=False,
    merge_state_status="CLEAN",
    ci_state="SUCCESS",
)


@pytest.mark.parametrize(
    "snapshot, expected_category",
    [
        (replace(BASE_READY, merge_state_status="CONFLICTING"), TriageCategory.CONFLICT),
        (replace(BASE_READY, merge_state_status="DIRTY", ci_state="FAILURE"), TriageCategory.CONFLICT),
        (replace(BASE_READY, ci_state="FAILURE"), TriageCategory.CI_FAILED),
        (replace(BASE_READY, merge_state_status="BLOCKED", ci_state="ERROR"), TriageCategory.CI_FAILED),
        (replace(BASE_READY, ci_state="PENDING", age_seconds=1800), TriageCategory.DELAYED),
        (replace(BASE_READY, merge_state_status="BEHIND", age_seconds=2400), TriageCategory.DELAYED),
    ],
)
def test_regression_cab3139_blocking_categories_emit_brief_payload(
    snapshot: PRSnapshot,
    expected_category: TriageCategory,
) -> None:
    triage = classify_pr(snapshot)
    assert triage.category is expected_category
    assert triage.category in BLOCKING_CATEGORIES

    payload = map_triage_to_brief(triage, report_ref="reports/pr-101.md")
    assert payload == BriefPayload(
        pr_number=snapshot.pr_number,
        head_sha=snapshot.head_sha,
        category=expected_category,
        reason=triage.reason,
        dedup_key=build_dedup_key(
            expected_category.value,
            snapshot.pr_number,
            snapshot.head_sha,
            triage.reason,
        ),
        report_ref="reports/pr-101.md",
        draft_mode=True,
    )
    assert plan_brief_requests([triage], report_refs={101: "reports/pr-101.md"}) == [payload]


@pytest.mark.parametrize(
    "snapshot, expected_category",
    [
        (BASE_READY, TriageCategory.READY_TO_MERGE),
        (replace(BASE_READY, is_cross_repository=True, ci_state="FAILURE"), TriageCategory.IGNORED),
        (replace(BASE_READY, is_draft=True, merge_state_status="CONFLICTING"), TriageCategory.IGNORED),
        (replace(BASE_READY, ci_state="PENDING", age_seconds=1799), TriageCategory.IGNORED),
        (replace(BASE_READY, merge_state_status="UNKNOWN", age_seconds=3600), TriageCategory.IGNORED),
    ],
)
def test_regression_cab3139_non_blocking_categories_emit_no_brief(
    snapshot: PRSnapshot,
    expected_category: TriageCategory,
) -> None:
    triage = classify_pr(snapshot)
    assert triage.category is expected_category
    assert map_triage_to_brief(triage) is None
    assert plan_brief_requests([triage]) == []


def test_regression_cab3139_dedup_skips_unchanged_and_reemits_on_new_sha_or_reason() -> None:
    first_triage = classify_pr(replace(BASE_READY, ci_state="FAILURE"))
    repeated_triage = classify_pr(replace(BASE_READY, ci_state="FAILURE"))
    new_sha_triage = classify_pr(replace(BASE_READY, head_sha="bbb2222", ci_state="FAILURE"))
    new_reason_triage = replace(first_triage, reason="Lint step failed")
    new_category_triage = classify_pr(replace(BASE_READY, merge_state_status="CONFLICTING"))

    first_batch = plan_brief_requests([first_triage, repeated_triage])
    assert len(first_batch) == 1
    first_payload = first_batch[0]

    seen = {first_payload.dedup_key}
    seen_snapshot = set(seen)

    assert plan_brief_requests([repeated_triage], seen_keys=seen) == []
    assert seen == seen_snapshot

    reemitted = plan_brief_requests(
        [repeated_triage, new_sha_triage, new_reason_triage, new_category_triage],
        seen_keys=seen,
    )
    assert [item.head_sha for item in reemitted] == ["bbb2222", "aaa1111", "aaa1111"]
    assert [item.reason for item in reemitted] == [
        "CI failed",
        "Lint step failed",
        "Merge conflict",
    ]
    assert len({item.dedup_key for item in reemitted}) == 3
    assert seen == seen_snapshot

    deduper = BriefDeduplicator(seen)
    assert deduper.should_emit(first_payload) is False
    assert deduper.accept(first_payload) is False
    assert deduper.should_emit(reemitted[0]) is True
    assert deduper.accept(reemitted[0]) is True
    assert deduper.accept(reemitted[0]) is False


def test_regression_cab3139_wakeup_table_includes_report_column_when_available() -> None:
    conflict = BriefVerdict(
        pr_number=201,
        head_sha="sha201",
        category=TriageCategory.CONFLICT,
        reason="Merge conflict",
        action="EMIT_BRIEF",
        report_ref="reports/pr-201.md",
    )
    ready = BriefVerdict(
        pr_number=202,
        head_sha="sha202",
        category=TriageCategory.READY_TO_MERGE,
        reason="Clean merge and successful CI",
        action="NO_BRIEF",
        report_ref=None,
    )

    table_with_report = render_wakeup_table([conflict, ready])
    lines = table_with_report.splitlines()
    assert lines[0] == "| PR | Category | Action | Reason | Head SHA | Report |"
    assert lines[1] == "| --- | --- | --- | --- | --- | --- |"
    assert "| #201 | CONFLICT | EMIT_BRIEF | Merge conflict | sha201 | reports/pr-201.md |" == lines[2]
    assert "| #202 | READY_TO_MERGE | NO_BRIEF | Clean merge and successful CI | sha202 | - |" == lines[3]

    table_without_report = render_wakeup_table([replace(conflict, report_ref="   "), ready])
    no_ref_lines = table_without_report.splitlines()
    assert no_ref_lines[0] == "| PR | Category | Action | Reason | Head SHA |"
    assert "Report" not in no_ref_lines[0]

    empty_table = render_wakeup_table([])
    assert empty_table.splitlines() == [
        "| PR | Category | Action | Reason | Head SHA |",
        "| --- | --- | --- | --- | --- |",
    ]


def test_regression_cab3139_wakeup_table_escapes_markdown_pipes() -> None:
    verdict = BriefVerdict(
        pr_number=301,
        head_sha="sha301",
        category=TriageCategory.CI_FAILED,
        reason="Step A | Step B\nline 2",
        action="EMIT_BRIEF",
        report_ref="reports/a|b.md",
    )
    table = render_wakeup_table([verdict])
    row_line = table.splitlines()[2]
    assert r"Step A \| Step B line 2" in row_line
    assert r"reports/a\|b.md" in row_line


def test_regression_cab3139_readonly_pipeline_simulation_is_deterministic() -> None:
    snapshots = [
        replace(BASE_READY, pr_number=10, head_sha="s10", merge_state_status="CONFLICTING"),
        replace(BASE_READY, pr_number=11, head_sha="s11", ci_state="FAILURE"),
        replace(BASE_READY, pr_number=12, head_sha="s12", ci_state="PENDING", age_seconds=1800),
        replace(BASE_READY, pr_number=13, head_sha="s13"),
        replace(BASE_READY, pr_number=14, head_sha="s14", is_draft=True, ci_state="FAILURE"),
        replace(BASE_READY, pr_number=11, head_sha="s11", ci_state="FAILURE"),
    ]
    initial_seen: set[str] = set()
    report_refs = {10: "reports/pr-10.md", 12: "reports/pr-12.md"}

    sim_first = simulate_triage_brief_verdict(
        snapshots,
        seen_keys=initial_seen,
        report_refs=report_refs,
        stale_threshold_seconds=1800,
    )
    sim_second = simulate_triage_brief_verdict(
        iter(snapshots),
        seen_keys=initial_seen,
        report_refs=report_refs,
        stale_threshold_seconds=1800,
    )

    assert sim_first == sim_second
    assert initial_seen == set()
    assert report_refs == {10: "reports/pr-10.md", 12: "reports/pr-12.md"}
    assert sim_first.draft_mode is True
    assert [p.pr_number for p in sim_first.brief_payloads] == [10, 11, 12]
    assert all(p.draft_mode is True for p in sim_first.brief_payloads)
    assert [v.action for v in sim_first.verdicts] == [
        "EMIT_BRIEF",
        "EMIT_BRIEF",
        "EMIT_BRIEF",
        "NO_BRIEF",
        "NO_BRIEF",
        "DEDUPLICATED",
    ]
    assert "| Report |" in sim_first.wakeup_table
    assert "reports/pr-10.md" in sim_first.wakeup_table
    assert "reports/pr-12.md" in sim_first.wakeup_table

    # Subsequent poll with unchanged state emits no new briefs; updated head_sha emits again.
    next_snapshots = [
        replace(BASE_READY, pr_number=10, head_sha="s10", merge_state_status="CONFLICTING"),
        replace(BASE_READY, pr_number=11, head_sha="s11-new", ci_state="FAILURE"),
    ]
    sim_next = simulate_triage_brief_verdict(
        next_snapshots,
        seen_keys=sim_first.seen_keys,
        report_refs=report_refs,
    )
    assert [p.pr_number for p in sim_next.brief_payloads] == [11]
    assert [v.action for v in sim_next.verdicts] == ["DEDUPLICATED", "EMIT_BRIEF"]


def test_regression_cab3139_module_has_no_network_or_subprocess_imports() -> None:
    module_path = Path(__file__).resolve().parent.parent / "pr_brief_hook.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    forbidden = {"urllib", "http", "socket", "subprocess", "requests", "httpx", "aiohttp"}
    assert imported.isdisjoint(forbidden)


def test_regression_cab3139_cli_json_and_markdown_draft_mode(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_file = tmp_path / "snapshots.json"
    input_file.write_text(
        json.dumps(
            {
                "snapshots": [
                    {
                        "pr_number": 55,
                        "head_sha": "abc55",
                        "is_cross_repository": False,
                        "is_draft": False,
                        "merge_state_status": "CLEAN",
                        "ci_state": "FAILURE",
                    },
                    {
                        "pr_number": 56,
                        "head_sha": "abc56",
                        "is_cross_repository": False,
                        "is_draft": False,
                        "merge_state_status": "CLEAN",
                        "ci_state": "SUCCESS",
                    },
                ],
                "report_refs": {"55": "reports/pr-55.md"},
            }
        ),
        encoding="utf-8",
    )

    rc_json = main(["--input", str(input_file), "--format", "json"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["draft_mode"] is True
    assert payload["summary"] == {
        "total_prs": 2,
        "brief_count": 1,
        "deduplicated_count": 0,
        "non_blocking_count": 1,
    }
    assert payload["brief_payloads"][0]["pr_number"] == 55
    assert payload["brief_payloads"][0]["report_ref"] == "reports/pr-55.md"

    rc_md = main(["--input", str(input_file), "--format", "markdown"])
    assert rc_md == 0
    md_out = capsys.readouterr().out
    assert "| PR | Category | Action | Reason | Head SHA | Report |" in md_out
    assert "| #55 | CI_FAILED | EMIT_BRIEF | CI failed | abc55 | reports/pr-55.md |" in md_out


def test_regression_cab3139_cli_accepts_list_input_and_rejects_bad_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    list_file = tmp_path / "list_snapshots.json"
    list_file.write_text(
        json.dumps(
            [
                {
                    "pr_number": 77,
                    "head_sha": "abc77",
                    "is_cross_repository": False,
                    "is_draft": False,
                    "merge_state_status": "CONFLICTING",
                    "ci_state": "SUCCESS",
                }
            ]
        ),
        encoding="utf-8",
    )
    assert main(["--input", str(list_file), "--format", "markdown"]) == 0
    out = capsys.readouterr().out
    assert "Report" not in out.splitlines()[0]
    assert "| #77 | CONFLICT | EMIT_BRIEF | Merge conflict | abc77 |" in out

    missing = tmp_path / "does_not_exist.json"
    assert main(["--input", str(missing)]) == 1
    assert "error:" in capsys.readouterr().err
