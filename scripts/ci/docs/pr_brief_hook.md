# PR Brief Hook — Technical Draft Note (CAB-3139)

Status: **Draft / Read-Only Simulation (Not Activated)**
Parent tracking: CAB-3069 (sub-ticket 03 / CAB-3139)
Module: `scripts/ci/pr_brief_hook.py`
Tests: `scripts/ci/tests/test_regression_cab3139_pr_brief_hook.py`

## Overview

`pr_brief_hook.py` maps blocking pull request triage outcomes from `scripts/ci/pr_triage.py` into minimal structured `BriefPayload` records, applies deterministic deduplication, renders a Markdown wake-up table, and exposes a local read-only simulation entrypoint.

When `scripts/ci/pr_triage.py` is available on the import path, the module imports `PRSnapshot`, `TriageCategory`, `TriageResult`, `build_dedup_key`, and `classify_pr` directly from it. A compatible local fallback is included so standalone branch verification works before upstream triage changes merge.

## Explicit Non-Activation and Draft Mode

- **Draft / dry-run only**: every emitted `BriefPayload` sets `draft_mode=True` by default, and `simulate_triage_brief_verdict` always runs in draft mode.
- **No live webhooks**: the module performs zero network requests, zero subprocess calls, and zero external webhook deliveries.
- **No filesystem writes**: the CLI only reads the file passed to `--input` and writes formatted output to `stdout`.
- **Not wired into CI workflows**: no workflow, scheduled trigger, or notification sink is enabled by this change.

## Usage

### Python API

```python
from pr_brief_hook import PRSnapshot, simulate_triage_brief_verdict

snapshots = [
    PRSnapshot(
        pr_number=42,
        head_sha="abc1234",
        is_cross_repository=False,
        is_draft=False,
        merge_state_status="CONFLICTING",
        ci_state="SUCCESS",
    )
]

result = simulate_triage_brief_verdict(
    snapshots,
    seen_keys=set(),
    report_refs={42: "reports/pr-42.md"},
    stale_threshold_seconds=1800,
)
print(result.wakeup_table)
```

### Read-Only CLI

```bash
python3 scripts/ci/pr_brief_hook.py --input snapshots.json --format json
python3 scripts/ci/pr_brief_hook.py --input snapshots.json --format markdown
```

Optional flag: `--stale-threshold-seconds <int>` overrides the `DELAYED` age threshold (default `1800`).

## Input and Output Contract

### Input JSON

The CLI accepts either a JSON array of `PRSnapshot` objects or a configuration object:

```json
{
  "snapshots": [
    {
      "pr_number": 42,
      "head_sha": "abc1234",
      "is_cross_repository": false,
      "is_draft": false,
      "merge_state_status": "CLEAN",
      "ci_state": "FAILURE",
      "age_seconds": 600
    }
  ],
  "seen_keys": [],
  "report_refs": {
    "42": "reports/pr-42.md"
  },
  "stale_threshold_seconds": 1800
}
```

### Brief Payload Mapping

Only blocking triage categories produce a `BriefPayload`:

| Triage Category | Emits Brief Payload |
| --- | --- |
| `CONFLICT` | Yes |
| `CI_FAILED` | Yes |
| `DELAYED` | Yes |
| `READY_TO_MERGE` | No |
| `IGNORED` | No |

Each `BriefPayload` contains:

- `pr_number` (`int`)
- `head_sha` (`str`)
- `category` (`TriageCategory`)
- `reason` (`str`)
- `dedup_key` (`str`) — encoded via `build_dedup_key(category, pr_number, head_sha, reason)`
- `report_ref` (`str | None`, default `None`)
- `draft_mode` (`bool`, default `True`)

### Deduplication

`BriefDeduplicator` and `plan_brief_requests` deduplicate deterministically by `dedup_key` (anchored on `category`, `pr_number`, `head_sha`, and `reason`):

- Identical unchanged inputs do not re-emit a brief request.
- A new `head_sha` or a new `reason` produces a distinct `dedup_key` and emits again.
- Caller-supplied `seen_keys` collections are never mutated.

### Wake-Up Table and Verdicts

`simulate_triage_brief_verdict` assigns each snapshot a `BriefVerdict` with an `action` of `EMIT_BRIEF`, `DEDUPLICATED`, or `NO_BRIEF`, and renders a Markdown wake-up table via `render_wakeup_table(verdicts)`:

- Base columns: `PR`, `Category`, `Action`, `Reason`, `Head SHA`.
- Conditional column: `Report` is appended automatically whenever at least one row has a non-empty `report_ref` (rows without one display `-`).

## Limits

- Stateless by design: persistence of `seen_keys` between runs is the caller's responsibility.
- Does not query pull request APIs, compute wall-clock ages, or generate report files.
- Does not deliver notifications, retry requests, or mutate repository state.
