# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for inactive modules in a supplied ticket snapshot."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from inactive_module_control import (
    ModuleRule,
    TicketInput,
    classify_ticket_module,
    evaluate_inactive_modules,
    is_ticket_eligible,
)

GATEWAY = TicketInput("T-1", "Update routes", "Ready", ("component:gateway",))


@pytest.mark.parametrize("collection", [list, tuple, set])
def test_regression_cab_3134_mapping(collection):
    ticket = TicketInput.from_mapping(
        {
            "ticket_id": " T-1 ",
            "title": " Update  routes ",
            "state": " In\tProgress ",
            "labels": collection([" component:gateway ", " "]),
            "has_children": True,
        }
    )
    assert ticket == replace(GATEWAY, state="In Progress", has_children=True)


@pytest.mark.parametrize(
    ("title", "labels", "expected"),
    [
        ("", ("component:gateway", " COMPONENT : Control-Plane "), "control-plane-api"),
        ("Operator", ("component:portal", "Component:Gateway"), "stoa-gateway"),
        ("", ("bot:docs", "component:console-ui"), "console-portal"),
        ("stoactl", ("component:portal",), "console-portal"),
        ("Update STOA-Go", (), "stoa-go-operator"),
        ("Fix StoaCtl", ("component:ci",), "stoa-go-operator"),
        ("Operator changes", ("dir:devops",), "stoa-go-operator"),
        ("", ("dir:devops",), "ci-infra"),
        ("", ("component:other",), "ci-infra"),
        ("", ("component:ci",), "ci-infra"),
        ("", ("unmatched",), None),
        ("", (" MEGA-Ticket ", "component:gateway"), None),
        ("Operator", ("bot:docs", "component:other"), None),
        ("", ("bot:marketing", "dir:devops"), None),
        ("stoactl", ("BOT:Architecture",), None),
        ("Operator", ("bot:compliance",), None),
    ],
)
def test_regression_cab_3134_classification(title, labels, expected):
    for order in (labels, labels[::-1]):
        assert classify_ticket_module(replace(GATEWAY, title=title, labels=order)) == expected


@pytest.mark.parametrize("flag", ["is_parent", "has_children"])
def test_regression_cab_3134_parents(flag):
    parent = replace(GATEWAY, **{flag: True})
    assert classify_ticket_module(parent) is None
    assert not is_ticket_eligible(parent)
    assert evaluate_inactive_modules([parent]) == ()


@pytest.mark.parametrize(
    "ticket",
    [replace(GATEWAY, state=s) for s in ("In Review", "Done", "Canceled", "Backlog", "In Progress")]
    + [
        replace(GATEWAY, labels=GATEWAY.labels + (label,))
        for label in (" blocked ", "Decision-Required", "mega-ticket")
    ],
)
def test_regression_cab_3134_ineligible(ticket):
    assert not is_ticket_eligible(ticket)
    assert evaluate_inactive_modules([ticket]) == ()


def test_regression_cab_3134_active_modules():
    progress = replace(GATEWAY, ticket_id="T-2", state=" in  PROGRESS ")
    ci = TicketInput("T-3", "", "Todo", ("component:ci",))
    (remaining,) = evaluate_inactive_modules([GATEWAY, progress, ci])
    assert remaining.module == "ci-infra"
    assert evaluate_inactive_modules([GATEWAY], active_modules=[" STOA-Gateway "]) == ()


def test_regression_cab_3134_stable_snapshot():
    tickets = [
        replace(GATEWAY, ticket_id=key, state=state, labels=("component:ci", *GATEWAY.labels))
        for key, state in [("A-2", "todo"), ("B-2", "Ready"), ("A-1", "Todo"), ("B-10", " READY ")]
    ]
    tickets.append(TicketInput("C", "", "Ready", ("component:ci",)))
    result = evaluate_inactive_modules(tickets)
    assert result == evaluate_inactive_modules(tickets)
    assert result == evaluate_inactive_modules(
        replace(t, labels=t.labels[::-1]) for t in reversed(tickets)
    )
    assert [a.module for a in result] == ["ci-infra", "stoa-gateway"]
    _, anomaly = result
    assert anomaly.rule == "inactive_module"
    assert anomaly.fingerprint == "control|inactive_module|stoa-gateway"
    assert anomaly.eligible_ticket_ids == ("B-10", "B-2", "A-1", "A-2")
    assert (anomaly.ready_count, anomaly.todo_count) == (2, 2)
    assert (anomaly.window_minutes, anomaly.evaluated_at) == (45, None)
    payload = (
        b'{"eligible_ticket_ids":["B-10","B-2","A-1","A-2"],"module":"stoa-gateway",'
        b'"rule":"inactive_module","window_minutes":45}'
    )
    assert anomaly.fingerprint_sha256 == hashlib.sha256(payload).hexdigest()


def test_regression_cab_3134_window_and_timestamp():
    for minutes in (0, -1):
        with pytest.raises(ValueError):
            evaluate_inactive_modules([], window_minutes=minutes)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    (custom,) = evaluate_inactive_modules([GATEWAY], window_minutes=15, now=now)
    assert custom.window_minutes == 15
    assert custom.evaluated_at == now.isoformat()
    assert custom.fingerprint_sha256 != evaluate_inactive_modules([GATEWAY])[0].fingerprint_sha256
    (untimed,) = evaluate_inactive_modules([GATEWAY], window_minutes=15)
    assert replace(custom, evaluated_at=None) == untimed


def test_regression_cab_3134_custom_rules():
    rules = (ModuleRule("routing", label_matches=("COMPONENT:gateway",)),)
    assert classify_ticket_module(GATEWAY, excluded_labels=("Component:Gateway",)) is None
    assert not is_ticket_eligible(GATEWAY, eligible_states=("Todo",))
    assert evaluate_inactive_modules([GATEWAY], rules=rules)[0].module == "routing"
