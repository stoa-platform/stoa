# SPDX-License-Identifier: Apache-2.0
"""Map blocking pull request triage results to draft brief payloads and wake-up tables.

Read-only local module built on ``scripts/ci/pr_triage.py`` for deterministic
triage -> brief payload -> verdict simulation with zero network or webhook calls.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping, Set as AbstractSet
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

try:
    from pr_triage import (
        PRSnapshot,
        TriageCategory,
        TriageResult,
        build_dedup_key,
        classify_pr,
    )
except ImportError:
    try:
        from scripts.ci.pr_triage import (
            PRSnapshot,
            TriageCategory,
            TriageResult,
            build_dedup_key,
            classify_pr,
        )
    except ImportError:
        # Local compatibility fallback matching scripts/ci/pr_triage.py (CAB-3137)
        # when this module is evaluated on a branch prior to CAB-3137 merge.
        @dataclass(frozen=True)
        class PRSnapshot:  # type: ignore[no-redef]
            """The caller supplies the age of the current state in seconds, if known."""

            pr_number: int
            head_sha: str
            is_cross_repository: bool
            is_draft: bool
            merge_state_status: str
            ci_state: str
            age_seconds: int | None = None

        class TriageCategory(StrEnum):  # type: ignore[no-redef]
            IGNORED = "IGNORED"
            READY_TO_MERGE = "READY_TO_MERGE"
            CONFLICT = "CONFLICT"
            CI_FAILED = "CI_FAILED"
            DELAYED = "DELAYED"

        @dataclass(frozen=True)
        class TriageResult:  # type: ignore[no-redef]
            pr_number: int
            head_sha: str
            category: TriageCategory
            should_notify: bool
            dedup_key: str | None
            reason: str

        def build_dedup_key(  # type: ignore[no-redef]
            event_type: str,
            pr_number: int,
            head_sha: str,
            reason: str = "",
        ) -> str:
            """Encode the four fields unambiguously, including any punctuation in the reason."""
            return json.dumps([event_type, pr_number, head_sha, reason], separators=(",", ":"))

        def classify_pr(  # type: ignore[no-redef]
            pr: PRSnapshot,
            *,
            stale_threshold_seconds: int = 1800,
        ) -> TriageResult:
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
                    category = TriageCategory.DELAYED
                    reason = "Still waiting for CI or merge readiness"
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
                    build_dedup_key(category.value, pr.pr_number, pr.head_sha, reason)
                    if notify
                    else None
                ),
                reason=reason,
            )


BLOCKING_CATEGORIES: frozenset[TriageCategory] = frozenset(
    {
        TriageCategory.CONFLICT,
        TriageCategory.CI_FAILED,
        TriageCategory.DELAYED,
    }
)


@dataclass(frozen=True)
class BriefPayload:
    """Minimal structured brief request generated for a blocking pull request."""

    pr_number: int
    head_sha: str
    category: TriageCategory
    reason: str
    dedup_key: str
    report_ref: str | None = None
    draft_mode: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "pr_number": self.pr_number,
            "head_sha": self.head_sha,
            "category": self.category.value,
            "reason": self.reason,
            "dedup_key": self.dedup_key,
            "report_ref": self.report_ref,
            "draft_mode": self.draft_mode,
        }


@dataclass(frozen=True)
class BriefVerdict:
    """Per-pull-request verdict after triage and brief hook evaluation."""

    pr_number: int
    head_sha: str
    category: TriageCategory
    reason: str
    action: str
    brief_payload: BriefPayload | None = None
    report_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pr_number": self.pr_number,
            "head_sha": self.head_sha,
            "category": self.category.value,
            "reason": self.reason,
            "action": self.action,
            "brief_payload": self.brief_payload.to_dict() if self.brief_payload else None,
            "report_ref": self.report_ref,
        }


@dataclass(frozen=True)
class SimulationResult:
    """Deterministic result of the local read-only triage -> brief -> verdict pipeline."""

    triage_results: tuple[TriageResult, ...]
    brief_payloads: tuple[BriefPayload, ...]
    verdicts: tuple[BriefVerdict, ...]
    seen_keys: frozenset[str]
    wakeup_table: str
    draft_mode: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "draft_mode": self.draft_mode,
            "summary": {
                "total_prs": len(self.verdicts),
                "brief_count": len(self.brief_payloads),
                "deduplicated_count": sum(
                    1 for verdict in self.verdicts if verdict.action == "DEDUPLICATED"
                ),
                "non_blocking_count": sum(
                    1 for verdict in self.verdicts if verdict.action == "NO_BRIEF"
                ),
            },
            "brief_payloads": [payload.to_dict() for payload in self.brief_payloads],
            "verdicts": [verdict.to_dict() for verdict in self.verdicts],
            "seen_keys": sorted(self.seen_keys),
            "wakeup_table": self.wakeup_table,
        }


def _normalize_report_ref(report_ref: str | None) -> str | None:
    if report_ref is None:
        return None
    cleaned = report_ref.strip()
    return cleaned or None


def build_brief_dedup_key(result: TriageResult) -> str:
    """Build a deterministic deduplication key anchored on category, PR, head SHA, and reason."""
    return build_dedup_key(result.category.value, result.pr_number, result.head_sha, result.reason)


def map_triage_to_brief(
    result: TriageResult,
    *,
    report_ref: str | None = None,
    draft_mode: bool = True,
) -> BriefPayload | None:
    """Map a blocking triage result to a BriefPayload; return None for non-blocking categories."""
    if result.category not in BLOCKING_CATEGORIES:
        return None
    return BriefPayload(
        pr_number=result.pr_number,
        head_sha=result.head_sha,
        category=result.category,
        reason=result.reason,
        dedup_key=build_brief_dedup_key(result),
        report_ref=_normalize_report_ref(report_ref),
        draft_mode=draft_mode,
    )


class BriefDeduplicator:
    """Track emitted brief keys so identical unchanged inputs do not re-emit."""

    def __init__(self, seen_keys: Iterable[str] = ()) -> None:
        self._seen: set[str] = set(seen_keys)

    @property
    def seen_keys(self) -> frozenset[str]:
        return frozenset(self._seen)

    def should_emit(self, payload: BriefPayload) -> bool:
        return payload.dedup_key not in self._seen

    def accept(self, payload: BriefPayload) -> bool:
        if payload.dedup_key in self._seen:
            return False
        self._seen.add(payload.dedup_key)
        return True


def plan_brief_requests(
    results: Iterable[TriageResult],
    *,
    seen_keys: AbstractSet[str] = frozenset(),
    report_refs: Mapping[int, str] | None = None,
    draft_mode: bool = True,
) -> list[BriefPayload]:
    """Return deduplicated brief payloads for blocking results in first-seen order."""
    deduper = BriefDeduplicator(seen_keys)
    refs = report_refs or {}
    planned: list[BriefPayload] = []
    for result in results:
        payload = map_triage_to_brief(
            result,
            report_ref=refs.get(result.pr_number),
            draft_mode=draft_mode,
        )
        if payload is not None and deduper.accept(payload):
            planned.append(payload)
    return planned


def _escape_md_cell(value: str) -> str:
    return value.replace("\r\n", " ").replace("\n", " ").replace("|", r"\|").strip()


def render_wakeup_table(verdicts: Iterable[BriefVerdict]) -> str:
    """Render verdicts as a Markdown table, adding a Report column if any row has one."""
    rows = list(verdicts)
    resolved_refs = [
        _normalize_report_ref(
            row.report_ref or (row.brief_payload.report_ref if row.brief_payload else None)
        )
        for row in rows
    ]
    include_report = any(ref is not None for ref in resolved_refs)

    headers = ["PR", "Category", "Action", "Reason", "Head SHA"]
    if include_report:
        headers.append("Report")

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row, ref in zip(rows, resolved_refs, strict=True):
        cells = [
            f"#{row.pr_number}",
            _escape_md_cell(row.category.value),
            _escape_md_cell(row.action),
            _escape_md_cell(row.reason),
            _escape_md_cell(row.head_sha),
        ]
        if include_report:
            cells.append(_escape_md_cell(ref) if ref is not None else "-")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def simulate_triage_brief_verdict(
    snapshots: Iterable[PRSnapshot],
    *,
    seen_keys: AbstractSet[str] | Iterable[str] | None = None,
    report_refs: Mapping[int, str] | None = None,
    stale_threshold_seconds: int = 1800,
) -> SimulationResult:
    """Run local read-only triage -> brief mapping -> verdict simulation in draft mode."""
    deduper = BriefDeduplicator(seen_keys or ())
    refs = report_refs or {}

    triage_results: list[TriageResult] = []
    brief_payloads: list[BriefPayload] = []
    verdicts: list[BriefVerdict] = []

    for snapshot in snapshots:
        result = classify_pr(snapshot, stale_threshold_seconds=stale_threshold_seconds)
        triage_results.append(result)
        report_ref = _normalize_report_ref(refs.get(result.pr_number))
        payload = map_triage_to_brief(result, report_ref=report_ref, draft_mode=True)

        if payload is None:
            verdicts.append(
                BriefVerdict(
                    pr_number=result.pr_number,
                    head_sha=result.head_sha,
                    category=result.category,
                    reason=result.reason,
                    action="NO_BRIEF",
                    brief_payload=None,
                    report_ref=report_ref,
                )
            )
            continue

        if deduper.accept(payload):
            brief_payloads.append(payload)
            verdicts.append(
                BriefVerdict(
                    pr_number=result.pr_number,
                    head_sha=result.head_sha,
                    category=result.category,
                    reason=result.reason,
                    action="EMIT_BRIEF",
                    brief_payload=payload,
                    report_ref=report_ref,
                )
            )
        else:
            verdicts.append(
                BriefVerdict(
                    pr_number=result.pr_number,
                    head_sha=result.head_sha,
                    category=result.category,
                    reason=result.reason,
                    action="DEDUPLICATED",
                    brief_payload=None,
                    report_ref=report_ref,
                )
            )

    return SimulationResult(
        triage_results=tuple(triage_results),
        brief_payloads=tuple(brief_payloads),
        verdicts=tuple(verdicts),
        seen_keys=deduper.seen_keys,
        wakeup_table=render_wakeup_table(verdicts),
        draft_mode=True,
    )


def _snapshot_from_dict(item: Mapping[str, Any]) -> PRSnapshot:
    required = (
        "pr_number",
        "head_sha",
        "is_cross_repository",
        "is_draft",
        "merge_state_status",
        "ci_state",
    )
    missing = [field for field in required if field not in item]
    if missing:
        raise ValueError(f"snapshot missing required fields: {', '.join(missing)}")
    age_raw = item.get("age_seconds")
    if age_raw is not None and (isinstance(age_raw, bool) or not isinstance(age_raw, int)):
        raise ValueError("age_seconds must be an integer or null")
    if isinstance(item["pr_number"], bool) or not isinstance(item["pr_number"], int):
        raise ValueError("pr_number must be an integer")
    return PRSnapshot(
        pr_number=item["pr_number"],
        head_sha=str(item["head_sha"]),
        is_cross_repository=bool(item["is_cross_repository"]),
        is_draft=bool(item["is_draft"]),
        merge_state_status=str(item["merge_state_status"]),
        ci_state=str(item["ci_state"]),
        age_seconds=age_raw,
    )


def _load_simulation_input(
    raw: Any,
    *,
    stale_override: int | None = None,
) -> tuple[list[PRSnapshot], frozenset[str], dict[int, str], int]:
    if isinstance(raw, list):
        raw_snapshots = raw
        seen: frozenset[str] = frozenset()
        refs: dict[int, str] = {}
        stale_threshold = 1800
    elif isinstance(raw, dict):
        raw_snapshots = raw.get("snapshots")
        if not isinstance(raw_snapshots, list):
            raise ValueError("input object must contain a 'snapshots' list")
        raw_seen = raw.get("seen_keys") or []
        if not isinstance(raw_seen, list) or not all(isinstance(k, str) for k in raw_seen):
            raise ValueError("'seen_keys' must be a list of strings")
        seen = frozenset(raw_seen)
        raw_refs = raw.get("report_refs") or {}
        if not isinstance(raw_refs, dict):
            raise ValueError("'report_refs' must be a mapping of PR number to report reference")
        refs = {}
        for key, value in raw_refs.items():
            try:
                pr_num = int(key)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"invalid PR number in report_refs: {key!r}") from exc
            if value is not None:
                refs[pr_num] = str(value)
        raw_threshold = raw.get("stale_threshold_seconds", 1800)
        if isinstance(raw_threshold, bool) or not isinstance(raw_threshold, int):
            raise ValueError("'stale_threshold_seconds' must be an integer")
        stale_threshold = raw_threshold
    else:
        raise ValueError("input JSON must be a list of snapshots or a configuration object")

    snapshots = []
    for entry in raw_snapshots:
        if not isinstance(entry, dict):
            raise ValueError("each snapshot must be a JSON object")
        snapshots.append(_snapshot_from_dict(entry))

    if stale_override is not None:
        stale_threshold = stale_override
    return snapshots, seen, refs, stale_threshold


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only draft simulator mapping pull request snapshots to brief payloads "
            "and a wake-up Markdown table (no network or webhook calls)."
        ),
    )
    parser.add_argument(
        "--input",
        required=True,
        help="Path to a local JSON file containing PR snapshots.",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Output format (default: json).",
    )
    parser.add_argument(
        "--stale-threshold-seconds",
        type=int,
        default=None,
        help="Optional override for the DELAYED threshold in seconds.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    input_path = Path(args.input)
    try:
        raw_text = input_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: failed to read input file {input_path}: {exc}", file=sys.stderr)
        return 1

    try:
        parsed = json.loads(raw_text)
        snapshots, seen_keys, report_refs, stale_threshold = _load_simulation_input(
            parsed,
            stale_override=args.stale_threshold_seconds,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"error: invalid input JSON: {exc}", file=sys.stderr)
        return 1

    simulation = simulate_triage_brief_verdict(
        snapshots,
        seen_keys=seen_keys,
        report_refs=report_refs,
        stale_threshold_seconds=stale_threshold,
    )
    if args.format == "markdown":
        print(simulation.wakeup_table)
    else:
        print(json.dumps(simulation.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
