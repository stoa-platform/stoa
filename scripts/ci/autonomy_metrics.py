# SPDX-License-Identifier: Apache-2.0
"""Normalize operational events and summarize an inclusive UTC time window."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum, auto
from math import isfinite
from operator import attrgetter

RawEvents = Iterable[Mapping[str, object]]


class EventType(StrEnum):
    AUTONOMOUS_ACTION = auto()
    AGENT_WAKEUP = auto()
    ALERT_ESCALATION = auto()
    JOB_EXECUTION = auto()
    UNKNOWN = auto()


class EventStatus(StrEnum):
    SUCCESS = auto()
    FAILURE = auto()
    SKIPPED = auto()
    UNKNOWN = auto()


@dataclass(frozen=True)
class NormalizedEvent:
    event_id: str
    event_type: EventType
    status: EventStatus
    timestamp: datetime
    source: str
    action: str
    exit_code: int | None = None


@dataclass(frozen=True)
class InvalidEventRecord:
    reason: str
    raw_index: int


@dataclass(frozen=True)
class WindowSummary:
    window_start: datetime
    window_end: datetime
    window_hours: float
    total_events: int
    invalid_events: int
    excluded_before_window: int
    excluded_after_window: int
    counts_by_type: dict[str, int]
    counts_by_status: dict[str, int]
    autonomous_actions_total: int
    autonomous_actions_success: int
    agent_wakeups_routine: int
    agent_wakeups_alert: int
    autonomy_rate_pct: float
    reliability_rate_pct: float

    def to_dict(self) -> dict[str, object]:
        """Return independent, JSON-ready values with ISO 8601 UTC boundaries."""
        return asdict(self) | {
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
        }


def parse_utc_timestamp(value: object) -> datetime | None:
    """Parse ISO 8601, epoch seconds or a datetime. Naive times denote UTC."""
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.strip())
        if isinstance(value, datetime):
            return value.replace(tzinfo=UTC) if value.utcoffset() is None else value.astimezone(UTC)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return datetime.fromtimestamp(value, UTC)
        return None
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def normalize_events(
    raw_events: RawEvents,
) -> tuple[list[NormalizedEvent], list[InvalidEventRecord]]:
    """Record missing or invalid timestamps as invalid_timestamp at the zero-based index."""
    events, invalid = [], []
    for index, row in enumerate(raw_events):
        timestamp = parse_utc_timestamp(row.get("timestamp")) if isinstance(row, Mapping) else None
        if timestamp is None:
            invalid.append(InvalidEventRecord("invalid_timestamp", index))
            continue
        kind = _text(row.get("event_type", row.get("type"))).upper()
        status = _text(row.get("status")).upper()
        code = row.get("exit_code")
        events.append(
            NormalizedEvent(
                event_id=_text(row.get("event_id", row.get("id"))),
                event_type=EventType.__members__.get(kind, EventType.UNKNOWN),
                status=EventStatus.__members__.get(status, EventStatus.UNKNOWN),
                timestamp=timestamp,
                source=_text(row.get("source")),
                action=_text(row.get("action")),
                exit_code=code if type(code) is int else None,
            )
        )
    return events, invalid


def _bounds(reference_time: datetime, hours: float) -> tuple[datetime, datetime]:
    if not isfinite(hours) or hours <= 0:
        raise ValueError("window_hours must be positive and finite")
    end = parse_utc_timestamp(reference_time)
    if end is None:
        raise ValueError("Invalid reference_time")
    return end - timedelta(hours=hours), end


def filter_events_in_window(
    events: Iterable[NormalizedEvent], *, reference_time: datetime, window_hours: float = 24.0
) -> tuple[list[NormalizedEvent], int, int]:
    """Include both endpoints of [reference_time - window_hours, reference_time] in UTC."""
    inside, before, after = _select(events, *_bounds(reference_time, window_hours))
    inside.sort(key=attrgetter("timestamp", "event_id", "source", "action"))
    return inside, before, after


def _select(events: Iterable[NormalizedEvent], start: datetime, end: datetime):
    inside = []
    before = after = 0
    for event in events:
        if event.timestamp < start:
            before += 1
        elif event.timestamp > end:
            after += 1
        else:
            inside.append(event)
    return inside, before, after


def _percentage(part: int, total: int) -> float:
    return round(100 * part / total, 2) if total else 0.0


def aggregate_rolling_window(
    raw_events: RawEvents, *, reference_time: datetime, window_hours: float = 24.0
) -> WindowSummary:
    """Measure autonomous actions as a share of all autonomous actions and wakeups.

    Escalations and wakeups marked alert are alert wakeups. Other wakeups are routine.
    Reliability counts jobs with exit code zero among jobs with known outcomes.
    Without a code, only explicit success or failure determines a job's outcome.
    """
    start, end = _bounds(reference_time, window_hours)
    events, invalid = normalize_events(raw_events)
    inside, before, after = _select(events, start, end)
    types = Counter(e.event_type.value for e in inside)
    statuses = Counter(e.status.value for e in inside)
    actions = types[EventType.AUTONOMOUS_ACTION]
    wakeups = types[EventType.AGENT_WAKEUP] + types[EventType.ALERT_ESCALATION]
    successes = routine = jobs = passed = 0
    for event in inside:
        if event.event_type == EventType.AUTONOMOUS_ACTION:
            successes += event.status == EventStatus.SUCCESS
        elif event.event_type == EventType.AGENT_WAKEUP:
            routine += event.action.lower() not in ("alert", "escalation")
        elif event.event_type == EventType.JOB_EXECUTION:
            code = event.exit_code
            if code is not None or event.status in (EventStatus.SUCCESS, EventStatus.FAILURE):
                jobs += 1
                passed += code == 0 if code is not None else event.status == EventStatus.SUCCESS
    return WindowSummary(
        window_start=start,
        window_end=end,
        window_hours=float(window_hours),
        total_events=len(inside),
        invalid_events=len(invalid),
        excluded_before_window=before,
        excluded_after_window=after,
        counts_by_type=dict(sorted(types.items())),
        counts_by_status=dict(sorted(statuses.items())),
        autonomous_actions_total=actions,
        autonomous_actions_success=successes,
        agent_wakeups_routine=routine,
        agent_wakeups_alert=wakeups - routine,
        autonomy_rate_pct=_percentage(actions, actions + wakeups),
        reliability_rate_pct=_percentage(passed, jobs),
    )
