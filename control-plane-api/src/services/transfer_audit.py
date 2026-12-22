"""Hash-chained journal of file transfer lifecycle events, with an independent verifier.

A transfer moves through ``deposit``, ``scan``, ``verdict``, ``quarantine``,
``approval`` and ``release`` events. :class:`TransferAuditJournal` records them in
an append-only chain where each event stores the hash of its predecessor, so an
edited, deleted or reordered event breaks the chain.

Event format
------------
Every event is a JSON object with exactly these fields:

``seq``
    Position in the chain. The first event is 1 and each event adds one.
``transfer_id``
    Identifier of the transfer. A chain covers exactly one transfer.
``event_type``
    One of the :class:`TransferEventType` values.
``file_sha256``
    SHA-256 digest of the transferred file, as 64 lowercase hexadecimal characters.
``timestamp_utc``
    ISO-8601 instant in UTC. The journal writes ``YYYY-MM-DDTHH:MM:SS.ffffffZ``.
``clock_source``
    Non-empty label of the clock behind ``timestamp_utc``. Use
    :data:`CLOCK_SOURCE_SYSTEM_UTC` (``"system-utc"``) for the host clock and
    :data:`CLOCK_SOURCE_NTP_UTC` (``"ntp-utc"``) for an NTP-disciplined clock.
``payload``
    Event metadata as a JSON object. Required keys per event type:

    - ``deposit``: ``size_bytes``, a non-negative integer.
    - ``scan``: ``scanner``, a non-empty string.
    - ``verdict``: ``scope`` (``"complete"`` or ``"partial"``) and ``size_bytes``.
      ``partial`` is only allowed for files larger than 2 GiB
      (:data:`PARTIAL_SCAN_THRESHOLD_BYTES`).
    - ``quarantine``: ``reason``, a non-empty string.
    - ``approval``: ``approver``, a non-empty identifier.
    - ``release``: ``mode``, which must be ``"pull"``.

    Other keys are kept as additional metadata.
``prev_hash``
    ``event_hash`` of the previous event, or 64 zeros (:data:`GENESIS_PREV_HASH`)
    for the first event.
``event_hash``
    SHA-256 of the canonical JSON encoding of every other field.

The canonical encoding is ``json.dumps(fields, sort_keys=True, separators=(",", ":"),
ensure_ascii=False, allow_nan=False)`` encoded as UTF-8. Keys are sorted at every
nesting level. Event order is defined by ``seq``; timestamps are not required to
increase.

Verification
------------
:func:`verify_transfer_chain` checks serialized events without the journal that
produced them. The module depends only on the Python standard library, so the
check also runs outside the application::

    python3 -I src/services/transfer_audit.py events.jsonl --expected-head-hash <hash>

The command accepts a JSON array or JSON Lines and exits with 0 for a valid
chain, 1 for an invalid chain and 2 for unreadable input.

A hash chain shows that events were not changed relative to each other. Anyone
who can write the journal can still rebuild the whole chain, and removing
trailing events leaves a shorter chain that is valid. Record the head hash where
the journal writer cannot change it and pass it as ``expected_head_hash`` to
detect both cases.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import json
import re
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, TypeGuard

__all__ = [
    "CLOCK_SOURCE_NTP_UTC",
    "CLOCK_SOURCE_SYSTEM_UTC",
    "EVENT_FIELDS",
    "GENESIS_PREV_HASH",
    "PARTIAL_SCAN_THRESHOLD_BYTES",
    "TransferAuditError",
    "TransferAuditJournal",
    "TransferEvent",
    "TransferEventType",
    "VerdictScope",
    "VerificationIssue",
    "VerificationResult",
    "compute_event_hash",
    "load_events",
    "main",
    "verify_transfer_chain",
]

GENESIS_PREV_HASH = "0" * 64
"""``prev_hash`` of the first event in a chain."""

PARTIAL_SCAN_THRESHOLD_BYTES = 2 * 1024**3
"""Files strictly larger than this size (2 GiB) may receive a ``partial`` verdict."""

CLOCK_SOURCE_SYSTEM_UTC = "system-utc"
"""Timestamps read from the host clock in UTC."""

CLOCK_SOURCE_NTP_UTC = "ntp-utc"
"""Timestamps read from an NTP-disciplined clock in UTC."""

EVENT_FIELDS = (
    "seq",
    "transfer_id",
    "event_type",
    "file_sha256",
    "timestamp_utc",
    "clock_source",
    "payload",
    "prev_hash",
    "event_hash",
)
"""Fields of a serialized event. ``event_hash`` covers all the others."""

RELEASE_MODE_PULL = "pull"

_HEX_DIGEST = re.compile(r"[0-9a-f]{64}")


class TransferEventType(StrEnum):
    """Lifecycle events of a file transfer."""

    DEPOSIT = "deposit"
    SCAN = "scan"
    VERDICT = "verdict"
    QUARANTINE = "quarantine"
    APPROVAL = "approval"
    RELEASE = "release"


class VerdictScope(StrEnum):
    """Share of the file covered by a scan verdict."""

    COMPLETE = "complete"
    PARTIAL = "partial"


_EVENT_TYPES = frozenset(member.value for member in TransferEventType)
_VERDICT_SCOPES = frozenset(member.value for member in VerdictScope)


class TransferAuditError(ValueError):
    """Raised when the journal refuses an event or an identity value."""


@dataclass(frozen=True)
class TransferEvent:
    """One recorded event. Instances returned by the journal are independent copies."""

    seq: int
    transfer_id: str
    event_type: str
    file_sha256: str
    timestamp_utc: str
    clock_source: str
    payload: dict[str, Any]
    prev_hash: str
    event_hash: str

    def to_dict(self) -> dict[str, Any]:
        """Return the serialized form of the event, with a copied payload."""
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class VerificationIssue:
    """A problem found in a chain.

    ``index`` is the position in the input sequence and ``seq`` the sequence number
    read from the event. Either is ``None`` when it does not apply or cannot be read.
    """

    index: int | None
    seq: int | None
    code: str
    message: str

    def __str__(self) -> str:
        location = "chain" if self.index is None else f"event #{self.index} (seq {self.seq})"
        return f"{location}: {self.code}: {self.message}"


@dataclass(frozen=True)
class VerificationResult:
    """Outcome of :func:`verify_transfer_chain`.

    ``head_hash`` is the ``event_hash`` of the last event and is only set when the
    chain is valid. ``broken_at_seq`` is the expected sequence number of the first
    failing event, or ``None`` for a valid chain or a chain-wide issue.
    """

    event_count: int
    issues: tuple[VerificationIssue, ...]
    head_hash: str | None
    clock_sources: tuple[str, ...] = ()
    broken_at_seq: int | None = None

    @property
    def valid(self) -> bool:
        return not self.issues


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def compute_event_hash(event: Mapping[str, Any]) -> str:
    """Return the SHA-256 hex digest of every field of ``event`` except ``event_hash``.

    Raises ``TypeError`` or ``ValueError`` when the fields cannot be encoded as
    canonical JSON.
    """
    body = {key: value for key, value in event.items() if key != "event_hash"}
    return hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()


def _is_hex_digest(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and _HEX_DIGEST.fullmatch(value) is not None


def _is_integer(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


def _is_utc_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0)


def _check_size(payload: Mapping[str, Any], problems: list[str]) -> bool:
    size = payload.get("size_bytes")
    if _is_integer(size) and size >= 0:
        return True
    problems.append("size_bytes must be a non-negative integer")
    return False


def _check_text(payload: Mapping[str, Any], key: str, problems: list[str]) -> None:
    if not _is_text(payload.get(key)):
        problems.append(f"{key} must be a non-empty string")


def _payload_problems(event_type: str, payload: Mapping[str, Any]) -> list[str]:
    """Return the rule violations of ``payload`` for ``event_type``."""
    problems: list[str] = []
    if event_type == TransferEventType.DEPOSIT:
        _check_size(payload, problems)
    elif event_type == TransferEventType.SCAN:
        _check_text(payload, "scanner", problems)
    elif event_type == TransferEventType.VERDICT:
        scope = payload.get("scope")
        if not (isinstance(scope, str) and scope in _VERDICT_SCOPES):
            problems.append("verdict scope must be 'complete' or 'partial'")
        has_size = _check_size(payload, problems)
        if scope == VerdictScope.PARTIAL and has_size and payload["size_bytes"] <= PARTIAL_SCAN_THRESHOLD_BYTES:
            problems.append(
                f"a partial verdict is only allowed for files larger than {PARTIAL_SCAN_THRESHOLD_BYTES} bytes (2 GiB)"
            )
    elif event_type == TransferEventType.QUARANTINE:
        _check_text(payload, "reason", problems)
    elif event_type == TransferEventType.APPROVAL:
        _check_text(payload, "approver", problems)
    elif event_type == TransferEventType.RELEASE and payload.get("mode") != RELEASE_MODE_PULL:
        problems.append(f"release mode must be '{RELEASE_MODE_PULL}'")
    return problems


def _utc_now() -> datetime:
    return datetime.now(UTC)


class TransferAuditJournal:
    """Append-only, hash-chained journal of the events of one transfer.

    The journal assigns ``seq``, ``prev_hash``, ``timestamp_utc`` and ``event_hash``
    itself. An event that fails validation is refused and does not consume a
    sequence number. ``clock`` must return a timezone-aware ``datetime``; set
    ``clock_source`` to describe it.
    """

    def __init__(
        self,
        transfer_id: str,
        file_sha256: str,
        *,
        clock_source: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not _is_text(transfer_id):
            raise TransferAuditError("transfer_id must be a non-empty string")
        digest = file_sha256.lower() if isinstance(file_sha256, str) else file_sha256
        if not _is_hex_digest(digest):
            raise TransferAuditError("file_sha256 must be a 64-character hexadecimal SHA-256 digest")
        if not _is_text(clock_source):
            raise TransferAuditError("clock_source must be a non-empty string")
        self._transfer_id = transfer_id
        self._file_sha256: str = digest
        self._clock_source = clock_source
        self._clock = clock or _utc_now
        self._events: list[TransferEvent] = []

    @property
    def transfer_id(self) -> str:
        return self._transfer_id

    @property
    def file_sha256(self) -> str:
        return self._file_sha256

    @property
    def clock_source(self) -> str:
        return self._clock_source

    @property
    def events(self) -> tuple[TransferEvent, ...]:
        """Copies of the recorded events, in sequence order."""
        return tuple(_copy_event(event) for event in self._events)

    @property
    def head_hash(self) -> str | None:
        """``event_hash`` of the last event, or ``None`` for an empty journal."""
        return self._events[-1].event_hash if self._events else None

    def __len__(self) -> int:
        return len(self._events)

    def append(self, event_type: TransferEventType | str, payload: Mapping[str, Any]) -> TransferEvent:
        """Validate, chain and record an event, then return a copy of it."""
        if not (isinstance(event_type, str) and event_type in _EVENT_TYPES):
            raise TransferAuditError(f"unsupported event type {event_type!r}")
        kind = TransferEventType(event_type).value
        if not isinstance(payload, Mapping):
            raise TransferAuditError("payload must be a mapping")
        try:
            stored_payload: dict[str, Any] = json.loads(_canonical_json(dict(payload)))
        except (TypeError, ValueError) as exc:
            raise TransferAuditError("payload must be JSON-serializable, without NaN or infinity") from exc
        problems = _payload_problems(kind, stored_payload)
        if problems:
            raise TransferAuditError(f"invalid {kind} payload: {'; '.join(problems)}")

        fields: dict[str, Any] = {
            "seq": len(self._events) + 1,
            "transfer_id": self._transfer_id,
            "event_type": kind,
            "file_sha256": self._file_sha256,
            "timestamp_utc": self._timestamp(),
            "clock_source": self._clock_source,
            "payload": stored_payload,
            "prev_hash": self.head_hash or GENESIS_PREV_HASH,
        }
        event = TransferEvent(**fields, event_hash=compute_event_hash(fields))
        self._events.append(event)
        return _copy_event(event)

    def to_jsonl(self) -> str:
        """Serialize the journal as JSON Lines, one canonical event per line."""
        return "".join(_canonical_json(event.to_dict()) + "\n" for event in self._events)

    def _timestamp(self) -> str:
        now = self._clock()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise TransferAuditError("clock must return a timezone-aware datetime")
        return now.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _copy_event(event: TransferEvent) -> TransferEvent:
    return dataclasses.replace(event, payload=copy.deepcopy(event.payload))


@dataclass
class _ChainCursor:
    """State carried from one event to the next during verification."""

    expected_seq: int = 1
    previous_hash: str | None = GENESIS_PREV_HASH
    identity: tuple[object, object] | None = None


def _sequence_issue(index: int, seq: int, expected: int) -> tuple[str, str]:
    if index == 0:
        return "sequence_start", f"chain starts at seq {seq}, expected 1"
    if seq > expected:
        return "sequence_gap", f"expected seq {expected}, found {seq}: {seq - expected} event(s) missing"
    return "sequence_out_of_order", f"expected seq {expected}, found {seq}: event repeated or out of order"


def _check_record(index: int, record: Mapping[str, Any], cursor: _ChainCursor) -> list[tuple[str, str]]:
    """Check one event against its own content and the previous event."""
    found: list[tuple[str, str]] = []

    missing = [name for name in EVENT_FIELDS if name not in record]
    unexpected = sorted(str(key) for key in record if key not in EVENT_FIELDS)
    if missing:
        found.append(("malformed_event", f"missing field(s): {', '.join(missing)}"))
    if unexpected:
        found.append(("malformed_event", f"unexpected field(s): {', '.join(unexpected)}"))

    seq = record.get("seq")
    if _is_integer(seq):
        if seq != cursor.expected_seq:
            found.append(_sequence_issue(index, seq, cursor.expected_seq))
        cursor.expected_seq = seq + 1
    else:
        if "seq" in record:
            found.append(("invalid_seq", "seq must be an integer"))
        cursor.expected_seq += 1

    if "prev_hash" in record:
        prev_hash = record["prev_hash"]
        if not _is_hex_digest(prev_hash):
            found.append(("invalid_prev_hash", "prev_hash must be 64 lowercase hexadecimal characters"))
        elif index == 0:
            if prev_hash != GENESIS_PREV_HASH:
                found.append(("genesis_prev_hash", "the first event must have a prev_hash of 64 zeros"))
        elif cursor.previous_hash is not None and prev_hash != cursor.previous_hash:
            found.append(("prev_hash_mismatch", "prev_hash differs from the event_hash of the previous event"))

    stored_hash = record.get("event_hash")
    cursor.previous_hash = stored_hash if _is_hex_digest(stored_hash) else None
    if "event_hash" in record:
        if cursor.previous_hash is None:
            found.append(("invalid_event_hash", "event_hash must be 64 lowercase hexadecimal characters"))
        else:
            try:
                recomputed = compute_event_hash(record)
            except (TypeError, ValueError):
                found.append(("malformed_event", "event cannot be encoded as canonical JSON"))
            else:
                if recomputed != stored_hash:
                    found.append(("event_hash_mismatch", "recomputed event_hash differs from the stored value"))

    if "timestamp_utc" in record and not _is_utc_timestamp(record["timestamp_utc"]):
        found.append(("invalid_timestamp", "timestamp_utc must be an ISO-8601 timestamp in UTC"))
    if "clock_source" in record and not _is_text(record["clock_source"]):
        found.append(("invalid_clock_source", "clock_source must be a non-empty string"))

    payload = record.get("payload")
    if "payload" in record and not isinstance(payload, Mapping):
        found.append(("invalid_payload", "payload must be a JSON object"))
    if "event_type" in record:
        event_type = record["event_type"]
        if not (isinstance(event_type, str) and event_type in _EVENT_TYPES):
            found.append(("invalid_event_type", f"unsupported event type {event_type!r}"))
        elif isinstance(payload, Mapping):
            problems = _payload_problems(event_type, payload)
            if problems:
                found.append(("invalid_payload", "; ".join(problems)))

    transfer_id = record.get("transfer_id")
    file_sha256 = record.get("file_sha256")
    if "transfer_id" in record and not _is_text(transfer_id):
        found.append(("invalid_transfer_id", "transfer_id must be a non-empty string"))
    if "file_sha256" in record and not _is_hex_digest(file_sha256):
        found.append(("invalid_file_sha256", "file_sha256 must be 64 lowercase hexadecimal characters"))
    if cursor.identity is None:
        cursor.identity = (transfer_id, file_sha256)
    else:
        first_transfer_id, first_file_sha256 = cursor.identity
        if transfer_id != first_transfer_id:
            found.append(("transfer_mismatch", f"transfer_id {transfer_id!r} differs from {first_transfer_id!r}"))
        if file_sha256 != first_file_sha256:
            found.append(("file_digest_mismatch", "file_sha256 differs from the first event"))

    return found


def verify_transfer_chain(
    events: Iterable[Mapping[str, Any] | TransferEvent],
    *,
    expected_head_hash: str | None = None,
    expected_clock_source: str | None = None,
) -> VerificationResult:
    """Verify a serialized chain without relying on the journal that wrote it.

    Checks, for every event: the field set, ``seq`` continuity starting at 1, the
    genesis ``prev_hash``, the link to the previous ``event_hash``, the recomputed
    ``event_hash``, the UTC timestamp, the clock source, the event type and its
    payload rules, and that all events share one ``transfer_id`` and ``file_sha256``.
    When ``expected_head_hash`` is given, the last ``event_hash`` must equal it,
    which also detects removed trailing events. When supplied, the expected
    clock source must match every event. Only valid chains report their distinct
    sources in first-seen order. Malformed input is reported as issues.
    """
    issues: list[VerificationIssue] = []
    cursor = _ChainCursor()
    sources: dict[str, None] = {}
    count = 0

    for index, item in enumerate(events):
        count += 1
        record = item.to_dict() if isinstance(item, TransferEvent) else item
        if not isinstance(record, Mapping):
            issues.append(VerificationIssue(index, None, "malformed_event", "event is not a JSON object"))
            cursor.expected_seq += 1
            cursor.previous_hash = None
            continue
        seq = record.get("seq")
        seq_label = seq if _is_integer(seq) else None
        issues.extend(
            VerificationIssue(index, seq_label, code, message) for code, message in _check_record(index, record, cursor)
        )
        source = record.get("clock_source")
        if _is_text(source):
            sources[source] = None
        if expected_clock_source is not None and source != expected_clock_source:
            issues.append(
                VerificationIssue(
                    index, seq_label, "clock_source_mismatch", "clock_source differs from expected source"
                )
            )

    if count == 0:
        issues.append(VerificationIssue(None, None, "empty_chain", "the chain contains no events"))
    elif expected_head_hash is not None and cursor.previous_hash != expected_head_hash:
        issues.append(
            VerificationIssue(
                None,
                None,
                "head_hash_mismatch",
                "the last event_hash differs from the expected head hash; events may be missing at the end",
            )
        )

    # All events before the first issue form a contiguous sequence starting at 1.
    first_index = issues[0].index if issues else None
    return VerificationResult(
        event_count=count,
        issues=tuple(issues),
        head_hash=cursor.previous_hash if not issues else None,
        clock_sources=tuple(sources) if not issues else (),
        broken_at_seq=first_index + 1 if first_index is not None else None,
    )


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-finite number {name} is not allowed")


def load_events(path: Path) -> list[Any]:
    """Read events from a JSON array file or a JSON Lines file.

    Raises ``OSError`` when the file cannot be read and ``ValueError`` when it is
    not valid JSON.
    """
    text = path.read_text(encoding="utf-8")
    if text.lstrip().startswith("["):
        events: list[Any] = json.loads(text, parse_constant=_reject_constant)
        return events
    events = []
    # read_text normalizes CRLF and CR to LF. Unicode separators belong to the JSON payload.
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            events.append(json.loads(line, parse_constant=_reject_constant))
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from exc
    return events


def _head_hash_argument(value: str) -> str:
    if not _is_hex_digest(value):
        raise argparse.ArgumentTypeError("expected 64 lowercase hexadecimal characters")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    """Verify a journal file. Returns 0 if valid, 1 if invalid, 2 if unreadable."""
    parser = argparse.ArgumentParser(
        prog="transfer_audit",
        description="Verify a hash-chained transfer journal stored as a JSON array or JSON Lines.",
    )
    parser.add_argument("path", type=Path, help="journal file to verify")
    parser.add_argument(
        "--expected-head-hash",
        type=_head_hash_argument,
        default=None,
        help="event_hash of the last event, recorded independently of the journal",
    )
    parser.add_argument("--expected-clock-source", help="clock source required on every event")
    args = parser.parse_args(argv)
    if args.expected_clock_source is not None and not _is_text(args.expected_clock_source):
        parser.error("--expected-clock-source must be non-blank")

    try:
        events = load_events(args.path)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read {args.path}: {exc}", file=sys.stderr)
        return 2

    result = verify_transfer_chain(
        events, expected_head_hash=args.expected_head_hash, expected_clock_source=args.expected_clock_source
    )
    if result.valid:
        print(
            f"valid: {result.event_count} event(s), head_hash {result.head_hash}, "
            f"clock_sources {json.dumps(result.clock_sources)}"
        )
        return 0
    print(f"invalid: {len(result.issues)} issue(s) in {result.event_count} event(s)")
    for issue in result.issues:
        print(f"  {issue}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
