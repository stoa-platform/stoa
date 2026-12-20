# SPDX-License-Identifier: Apache-2.0
"""Integration tests for the 15-minute module activity check."""

import json
from datetime import UTC, datetime

from inactive_module_control import TicketInput
from local_cli_activity import (
    WorktreeBinding,
    build_dry_run_state_payload,
    evaluate_modules_with_local_activity,
)

NOW = datetime(2026, 1, 1, 12, 15, tzinfo=UTC)
QUEUE = (
    TicketInput("CAB-101", "List APIs", "Ready", ("component:control-plane",)),
    TicketInput("CAB-201", "Update routes", "Todo", ("component:gateway",)),
    TicketInput("CAB-301", "Show routes", "Ready", ("component:portal",)),
    TicketInput("CAB-401", "Update operator defaults", "Todo"),
    TicketInput("CAB-501", "Run checks", "Todo", ("component:ci",)),
    TicketInput("CAB-503", "Check formatting", "Ready", ("component:ci",)),
    TicketInput("CAB-502", "Check imports", "Ready", ("component:ci",)),
)
IN_PROGRESS = (
    TicketInput("CAB-102", "Filter APIs", "In Progress", ("component:control-plane",)),
    TicketInput("CAB-302", "Filter routes", "In Progress", ("component:console-ui",)),
)
PROCESSES = (
    "codex -C /work/wt-cab-201",
    "claude --branch feat/routes",
    "grep codex CAB-501",
)
BINDINGS = (WorktreeBinding(branch="feat/routes", ticket_id="CAB-301"),)
EXCLUDED = (
    TicketInput("CAB-504", "Build", "Ready", ("component:ci", "BLOCKED")),
    TicketInput("CAB-505", "Package", "Todo", ("component:ci", "decision-required")),
    TicketInput("CAB-506", "Plan checks", "Ready", ("component:ci", "mega-ticket")),
    TicketInput("CAB-507", "Describe checks", "Todo", ("component:other", "bot:docs")),
    TicketInput("CAB-508", "Group checks", "In Progress", ("component:ci",), is_parent=True),
    TicketInput("CAB-402", "Group operator tasks", "In Progress", has_children=True),
    TicketInput("CAB-403", "Update operator tests", "Done"),
)
TICKETS = QUEUE + IN_PROGRESS + EXCLUDED


def dry_run(tickets=TICKETS, processes=PROCESSES):
    snapshot = evaluate_modules_with_local_activity(
        tickets, processes, worktree_bindings=BINDINGS, window_minutes=15, now=NOW
    )
    return build_dry_run_state_payload(snapshot)


def test_regression_cab3136_dry_run_stable_module_anomalies():
    state = dry_run()
    encoded = json.dumps(state)
    assert encoded == json.dumps(dry_run())
    assert encoded == json.dumps(dry_run(reversed(TICKETS), reversed(PROCESSES)))
    assert state["dry_run"] is True
    assert state["commands"] == ["claude", "codex"]
    assert state["active_modules"] == ["console-portal", "control-plane-api", "stoa-gateway"]
    assert [
        (a["module"], a["eligible_ticket_ids"], a["ready_count"], a["todo_count"])
        for a in state["anomalies"]
    ] == [
        ("ci-infra", ["CAB-502", "CAB-503", "CAB-501"], 2, 1),
        ("stoa-go-operator", ["CAB-401"], 0, 1),
    ]
    for anomaly in state["anomalies"]:
        assert anomaly["rule"] == "inactive_module"
        assert anomaly["fingerprint"] == f"control|inactive_module|{anomaly['module']}"
        assert anomaly["window_minutes"] == 15
        assert anomaly["evaluated_at"] == NOW.isoformat()


def test_regression_cab3136_dry_run_single_activity_source():
    tickets_only = dry_run(processes=())
    assert tickets_only["active_modules"] == ["console-portal", "control-plane-api"]
    assert [a["module"] for a in tickets_only["anomalies"]] == [
        "ci-infra",
        "stoa-gateway",
        "stoa-go-operator",
    ]

    local_only = dry_run(QUEUE + EXCLUDED)
    assert local_only["active_modules"] == ["console-portal", "stoa-gateway"]
    assert [a["module"] for a in local_only["anomalies"]] == [
        "ci-infra",
        "control-plane-api",
        "stoa-go-operator",
    ]


def test_regression_cab3136_dry_run_exclusions_preserve_state():
    assert dry_run() == dry_run(QUEUE + IN_PROGRESS)
