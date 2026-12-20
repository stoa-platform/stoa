# SPDX-License-Identifier: Apache-2.0
"""Combine caller-supplied direct CLI activity and tickets without reading the host."""

import posixpath
import re
import shlex
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import PurePosixPath

if __package__:
    from . import inactive_module_control as control
else:
    import inactive_module_control as control


@dataclass(frozen=True)
class CliSession:
    command: str
    worktree_path: str | None = None
    branch: str | None = None
    ticket_id: str | None = None


@dataclass(frozen=True)
class WorktreeBinding:
    worktree_path: str | None = None
    branch: str | None = None
    ticket_id: str | None = None
    module: str | None = None

    def matches(self, session: CliSession) -> bool:
        if self.branch and self.branch.removeprefix("refs/heads/") == session.branch:
            return True
        if not self.worktree_path or not session.worktree_path:
            return False
        path = PurePosixPath(posixpath.normpath(session.worktree_path))
        return path.is_relative_to(posixpath.normpath(self.worktree_path))


@dataclass(frozen=True)
class LocalActivitySnapshot:
    sessions: tuple[CliSession, ...]
    active_modules: tuple[str, ...]
    anomalies: tuple[control.ModuleAnomaly, ...]


# Strip only recognized ps columns so arguments of other commands cannot start sessions.
_PS_PREFIX = re.compile(
    r"^(?:"
    r"\S+\s+\d+\s+[\d.]+\s+[\d.]+\s+\d+\s+\d+\s+\S+\s+\S+\s+\S+\s+[\d:.]+\s+"  # aux
    r"|(?:\S+\s+)?\d+\s+\d+\s+\d+\s+\S+\s+(?:\d+\s+)?\S+\s+[\d:.]+\s+"  # -ef
    r"|(?:\S+\s+)?\d+\s+(?:(?:\S+\s+(?:[A-Z+<Ns]+\s+)?)?[\d-]+:[\d:.]+\s+|\d+\s+)?"
    r")"
)
_TICKET = re.compile(r"(?<![a-z0-9])CAB-\d+(?![a-z0-9])", re.IGNORECASE)


def parse_cli_processes(
    process_lines: Iterable[str], *, target_commands: Iterable[str] = ("codex", "claude", "agy")
) -> tuple[CliSession, ...]:
    """Parse command lines with optional ps columns, keeping only activity hints."""
    targets = set(target_commands)
    sessions = []
    for line in process_lines:
        command_line = line.strip()
        if posixpath.basename(command_line.partition(" ")[0]) not in targets:
            command_line = _PS_PREFIX.sub("", command_line)
        try:
            args = shlex.split(command_line)
        except ValueError:
            # Process listings can contain unquoted apostrophes or truncated arguments.
            args = command_line.split()
        if len(args) > 1 and posixpath.basename(args[0]) == "node" and "/" in args[1]:
            args = args[1:]
        if not args or (command := posixpath.basename(args[0])) not in targets:
            continue
        sessions.append(_parse_session(command, args[1:]))
    return tuple(sessions)


def _parse_session(command: str, args: list[str]) -> CliSession:
    path = branch = None
    options = iter(args)
    for arg in options:
        name, sep, value = arg.partition("=")
        if name in ("-C", "--cd", "--cwd", "--worktree", "-w", "cwd", "worktree"):
            path = value if sep else next(options, None)
        elif name in ("--branch", "branch"):
            branch = value if sep else next(options, None)
        elif not path and arg.startswith(("/", "./", "~/")):
            path = arg
        elif not branch and arg.startswith(("refs/heads/", "feat/", "fix/", "flow/")):
            branch = arg
    if branch:
        branch = branch.removeprefix("refs/heads/")
    # Prefer worktree and branch hints over incidental references in the prompt.
    hint = _TICKET.search(" ".join([path or "", branch or "", *args]))
    return CliSession(command, path, branch, hint[0].upper() if hint else None)


def resolve_active_modules(
    sessions: Iterable[CliSession],
    *,
    tickets: Iterable[control.TicketInput] = (),
    worktree_bindings: Iterable[WorktreeBinding] = (),
    rules: Sequence[control.ModuleRule] = control.DEFAULT_MODULE_RULES,
) -> tuple[str, ...]:
    """Combine ticket hints and explicit bindings for the observed sessions only."""
    bindings = tuple(worktree_bindings)
    ticket_ids = set()
    modules = set()
    for session in sessions:
        if session.ticket_id:
            ticket_ids.add(session.ticket_id.casefold())
        for binding in bindings:
            if binding.matches(session):
                if binding.ticket_id:
                    ticket_ids.add(binding.ticket_id.casefold())
                if binding.module:
                    modules.add(binding.module.strip().casefold())
    for ticket in tickets:
        if ticket.ticket_id.casefold() in ticket_ids:
            if module := control.classify_ticket_module(ticket, rules=rules):
                modules.add(module)
    return tuple(sorted(modules))


def evaluate_modules_with_local_activity(
    tickets: Iterable[control.TicketInput],
    process_lines: Iterable[str],
    *,
    extra_active_modules: Iterable[str] = (),
    worktree_bindings: Iterable[WorktreeBinding] = (),
    window_minutes: int = 45,
    now: datetime | str | None = None,
    rules: Sequence[control.ModuleRule] = control.DEFAULT_MODULE_RULES,
) -> LocalActivitySnapshot:
    """Evaluate one supplied window, including local, external and in-progress activity."""
    tickets = tuple(tickets)
    sessions = parse_cli_processes(process_lines)
    local = resolve_active_modules(
        sessions, tickets=tickets, worktree_bindings=worktree_bindings, rules=rules
    )
    active = set(local)
    active.update(name.strip().casefold() for name in extra_active_modules if name.strip())
    for ticket in tickets:
        if " ".join(ticket.state.split()).casefold() == "in progress":
            if module := control.classify_ticket_module(ticket, rules=rules):
                active.add(module)
    anomalies = control.evaluate_inactive_modules(
        tickets, active_modules=active, window_minutes=window_minutes, now=now, rules=rules
    )
    return LocalActivitySnapshot(sessions, tuple(sorted(active)), anomalies)


def build_dry_run_state_payload(snapshot: LocalActivitySnapshot) -> dict[str, object]:
    """Return JSON-ready state without process arguments, paths or branch names."""
    return {
        "dry_run": True,
        "active_modules": list(snapshot.active_modules),
        "commands": sorted(session.command for session in snapshot.sessions),
        "anomalies": [
            {**asdict(item), "eligible_ticket_ids": list(item.eligible_ticket_ids)}
            for item in snapshot.anomalies
        ],
    }
