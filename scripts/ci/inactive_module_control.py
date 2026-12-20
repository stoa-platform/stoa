# SPDX-License-Identifier: Apache-2.0
"""Identify inactive modules from a caller-supplied ticket snapshot."""

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime


def _clean(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _key(value: str) -> str:
    return _clean(value).casefold().replace(" :", ":").replace(": ", ":")


@dataclass(frozen=True)
class TicketInput:
    ticket_id: str
    title: str
    state: str
    labels: tuple[str, ...] = ()
    is_parent: bool = False
    has_children: bool = False

    @classmethod
    def from_mapping(cls, row: Mapping[str, object]) -> "TicketInput":
        labels = row.get("labels")
        if not isinstance(labels, (list, tuple, set)):
            labels = ()
        return cls(
            ticket_id=_clean(row.get("ticket_id")),
            title=_clean(row.get("title")),
            state=_clean(row.get("state")),
            labels=tuple(sorted(filter(None, map(_clean, labels)))),
            is_parent=bool(row.get("is_parent")),
            has_children=bool(row.get("has_children")),
        )


@dataclass(frozen=True)
class ModuleRule:
    name: str
    label_matches: tuple[str, ...] = ()
    title_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModuleAnomaly:
    rule: str
    module: str
    fingerprint: str
    fingerprint_sha256: str
    window_minutes: int
    eligible_ticket_ids: tuple[str, ...]
    ready_count: int
    todo_count: int
    evaluated_at: str | None


RULE = "inactive_module"
DEFAULT_MODULE_RULES = (
    ModuleRule("control-plane-api", ("component:control-plane",)),
    ModuleRule("stoa-gateway", ("component:gateway",)),
    ModuleRule("console-portal", ("component:console-ui", "component:portal")),
    ModuleRule("stoa-go-operator", title_keywords=("stoa-go", "stoactl", "operator")),
    ModuleRule("ci-infra", ("dir:devops", "component:other", "component:ci")),
)
NON_CODING_ROLES = ("bot:docs", "bot:marketing", "bot:architecture", "bot:compliance")


def classify_ticket_module(
    ticket: TicketInput,
    *,
    rules: Sequence[ModuleRule] = DEFAULT_MODULE_RULES,
    excluded_labels: Iterable[str] = ("mega-ticket",),
    non_coding_only_labels: Iterable[str] = NON_CODING_ROLES,
) -> str | None:
    """Return the first matching module in rule order, regardless of label order."""
    labels = set(map(_key, ticket.labels))
    if ticket.is_parent or ticket.has_children or labels.intersection(map(_key, excluded_labels)):
        return None
    if labels.intersection(map(_key, non_coding_only_labels)):
        # Broad fallback labels and title keywords alone do not establish coding work.
        specific = labels - {"component:other", "dir:devops"}
        if not any(_key(label) in specific for rule in rules for label in rule.label_matches):
            return None
    title = _key(ticket.title)
    for rule in rules:
        if labels.intersection(map(_key, rule.label_matches)) or any(
            _key(word) in title for word in rule.title_keywords
        ):
            return rule.name
    return None


def is_ticket_eligible(
    ticket: TicketInput,
    *,
    eligible_states: Iterable[str] = ("Ready", "Todo"),
    excluded_labels: Iterable[str] = ("BLOCKED", "decision-required", "mega-ticket"),
) -> bool:
    """Check queue eligibility independently of module membership."""
    return (
        not ticket.is_parent
        and not ticket.has_children
        and _key(ticket.state) in map(_key, eligible_states)
        and set(map(_key, ticket.labels)).isdisjoint(map(_key, excluded_labels))
    )


def evaluate_inactive_modules(
    tickets: Iterable[TicketInput],
    *,
    active_modules: Iterable[str] = (),
    window_minutes: int = 45,
    now: datetime | str | None = None,
    rules: Sequence[ModuleRule] = DEFAULT_MODULE_RULES,
) -> tuple[ModuleAnomaly, ...]:
    """Evaluate the supplied activity window without reading the clock."""
    if window_minutes <= 0:
        raise ValueError("window_minutes must be positive")

    active = set(map(_key, active_modules))
    ready: dict[str, list[str]] = defaultdict(list)
    todo: dict[str, list[str]] = defaultdict(list)
    for ticket in tickets:
        module = classify_ticket_module(ticket, rules=rules)
        if module is None:
            continue
        state = _key(ticket.state)
        if state == "in progress":
            active.add(_key(module))
        elif is_ticket_eligible(ticket):
            queue = ready if state == "ready" else todo
            queue[module].append(ticket.ticket_id)

    anomalies = []
    for module in sorted(ready.keys() | todo.keys()):
        if _key(module) in active:
            continue
        ids = tuple(sorted(ready[module]) + sorted(todo[module]))
        payload = json.dumps(
            {
                "rule": RULE,
                "module": module,
                "window_minutes": window_minutes,
                "eligible_ticket_ids": list(ids),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        anomalies.append(
            ModuleAnomaly(
                rule=RULE,
                module=module,
                fingerprint=f"control|{RULE}|{module}",
                fingerprint_sha256=hashlib.sha256(payload.encode()).hexdigest(),
                window_minutes=window_minutes,
                eligible_ticket_ids=ids,
                ready_count=len(ready[module]),
                todo_count=len(todo[module]),
                evaluated_at=now.isoformat() if isinstance(now, datetime) else now,
            )
        )
    return tuple(anomalies)
