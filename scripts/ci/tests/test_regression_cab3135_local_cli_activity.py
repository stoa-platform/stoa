# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for module activity from supplied process lines."""

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from inactive_module_control import ModuleRule, TicketInput, evaluate_inactive_modules
from local_cli_activity import (
    CliSession,
    WorktreeBinding,
    build_dry_run_state_payload,
    evaluate_modules_with_local_activity,
    parse_cli_processes,
    resolve_active_modules,
)

GATEWAY = TicketInput("CAB-1010", "Update routes", "Ready", ("component:gateway",))
CI = TicketInput("CAB-2020", "Update checks", "Todo", ("component:ci",))


def test_regression_cab3135_parse_direct_commands():
    assert parse_cli_processes(
        [
            "PID TTY TIME CMD",
            '101 pts/1 00:01:02 /bin/codex -C "/work/route changes" CAB-1010',
            "dev 102 1 0 09:10 ? 00:00:12 claude --branch=feat/cab-2020-checks",
            "dev 103 0.1 0.2 100 50 ?? S 9:10AM 0:01.00 /bin/agy --cwd /work/api",
            "104 grep codex CAB-1010",
            "105 python /bin/claude",
            "106 agy-helper",
            "107 sh -c 'codex CAB-1010'",
            "",
        ]
    ) == (
        CliSession("codex", worktree_path="/work/route changes", ticket_id="CAB-1010"),
        CliSession("claude", branch="feat/cab-2020-checks", ticket_id="CAB-2020"),
        CliSession("agy", worktree_path="/work/api"),
    )


@pytest.mark.parametrize(
    "prefix",
    ["601 00:01", "601 1 00:01:01", "602 1 0 09:00 ? 00:01:05", "dev 102 1 0 Dec 12 ? 00:00:12"],
)
def test_regression_cab3135_process_columns(prefix):
    lines = [f"{prefix} /bin/node /bin/codex CAB-1010", f"{prefix} node script.js codex"]
    assert parse_cli_processes(lines) == (CliSession("codex", ticket_id="CAB-1010"),)


def test_regression_cab3135_custom_commands():
    lines = ["codex", "201 /bin/editor --cd=/work/wt-cab-1010"]
    assert parse_cli_processes(lines, target_commands=("editor",)) == (
        CliSession("editor", worktree_path="/work/wt-cab-1010", ticket_id="CAB-1010"),
    )


@pytest.mark.parametrize(
    ("line", "binding"),
    [
        ("codex --cd /work/routes/src", WorktreeBinding("/work/routes/", ticket_id="cab-1010")),
        ("claude --branch routes", WorktreeBinding(branch="routes", module="stoa-gateway")),
        ("agy branch=refs/heads/routes", WorktreeBinding(branch="routes", ticket_id="CAB-1010")),
        ("agy --worktree /work/routes", WorktreeBinding("/work/routes", module="stoa-gateway")),
    ],
)
def test_regression_cab3135_binding_forces_active(line, binding):
    sessions = parse_cli_processes([line, line])
    assert resolve_active_modules(sessions, tickets=[GATEWAY], worktree_bindings=[binding]) == (
        "stoa-gateway",
    )
    result = evaluate_modules_with_local_activity([GATEWAY], [line], worktree_bindings=[binding])
    assert result.active_modules == ("stoa-gateway",)
    assert result.anomalies == ()


def test_regression_cab3135_no_false_inactive_during_cli_coding():
    todo = replace(GATEWAY, ticket_id="CAB-1011", state="Todo")
    tickets = [GATEWAY, todo, CI]
    assert len(evaluate_inactive_modules(tickets)) == 2
    result = evaluate_modules_with_local_activity(iter(tickets), ["501 codex -C /work/wt-cab-1011"])
    assert result.anomalies == evaluate_inactive_modules([CI])
    assert result.anomalies[0].rule == "inactive_module"


def test_regression_cab3135_worktree_precedes_prompt_reference():
    lines = ["codex 'see CAB-2020' -C /work/wt-cab-1010"]
    result = evaluate_modules_with_local_activity([GATEWAY, CI], lines)
    assert result.anomalies == evaluate_inactive_modules([CI])


def test_regression_cab3135_unmatched_sessions_leave_queue_unchanged():
    lines = ["codex /work/routes-old", "claude branch=routes-old", "agy CAB-10100", "codex"]
    bindings = [WorktreeBinding("/work/routes", branch="routes", module="stoa-gateway")]
    result = evaluate_modules_with_local_activity([GATEWAY], lines, worktree_bindings=bindings)
    assert result.anomalies == evaluate_inactive_modules([GATEWAY])


def test_regression_cab3135_custom_rules_and_other_activity():
    rules = (ModuleRule("routing", GATEWAY.labels), ModuleRule("checks", CI.labels))
    result = evaluate_modules_with_local_activity(
        [GATEWAY, CI], ["agy CAB-1010"], extra_active_modules=[" Checks "], rules=rules
    )
    assert result.active_modules == ("checks", "routing")
    assert result.anomalies == ()
    progress = replace(CI, state="In Progress", ticket_id="CAB-2021")
    result = evaluate_modules_with_local_activity([CI, progress], [])
    assert result.active_modules == ("ci-infra",)
    assert result.anomalies == ()


def test_regression_cab3135_deterministic_dry_run():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    tickets = [CI, GATEWAY]
    lines = ["agy -C /work/wt-cab-1010", "claude CAB-1010 update routes"]

    def payload(rows, processes):
        snapshot = evaluate_modules_with_local_activity(rows, processes, now=now, window_minutes=15)
        return build_dry_run_state_payload(snapshot)

    state = payload(tickets, lines)
    encoded = json.dumps(state)
    assert encoded == json.dumps(payload(reversed(tickets), reversed(lines)))
    assert json.loads(encoded) == state
    assert state["dry_run"] is True
    assert state["active_modules"] == ["stoa-gateway"]
    assert state["anomalies"][0]["eligible_ticket_ids"] == ["CAB-2020"]
    assert state["anomalies"][0]["evaluated_at"] == now.isoformat()
    assert state["anomalies"][0]["window_minutes"] == 15
    assert "/work" not in encoded and "update routes" not in encoded
