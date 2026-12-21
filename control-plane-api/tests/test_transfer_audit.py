"""Tests for the hash-chained transfer journal and its independent verifier."""

import hashlib
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from src.services.transfer_audit import (
    CLOCK_SOURCE_NTP_UTC,
    GENESIS_PREV_HASH,
    PARTIAL_SCAN_THRESHOLD_BYTES,
    TransferAuditError,
    TransferAuditJournal,
    TransferEventType,
    compute_event_hash,
    main,
    verify_transfer_chain,
)

FILE_SHA256 = hashlib.sha256(b"sample transfer payload").hexdigest()
LARGE_FILE_SIZE = PARTIAL_SCAN_THRESHOLD_BYTES + 1024
START = datetime(2026, 12, 19, 9, 30, tzinfo=UTC)


def _stepping_clock(start: datetime = START) -> Callable[[], datetime]:
    ticks: Iterator[int] = iter(range(10_000))
    return lambda: start + timedelta(seconds=next(ticks))


def _journal(**overrides: Any) -> TransferAuditJournal:
    options: dict[str, Any] = {
        "transfer_id": "transfer-0001",
        "file_sha256": FILE_SHA256,
        "clock_source": CLOCK_SOURCE_NTP_UTC,
        "clock": _stepping_clock(),
    }
    options.update(overrides)
    return TransferAuditJournal(**options)


def _full_lifecycle() -> TransferAuditJournal:
    journal = _journal()
    journal.append("deposit", {"size_bytes": LARGE_FILE_SIZE, "filename": "dataset.tar"})
    journal.append("scan", {"scanner": "clamav"})
    journal.append("verdict", {"scope": "partial", "size_bytes": LARGE_FILE_SIZE, "result": "clean"})
    journal.append("quarantine", {"reason": "partial scan of a file larger than 2 GiB"})
    journal.append("approval", {"approver": "security-officer-1"})
    journal.append("release", {"mode": "pull", "recipient": "partner-gateway"})
    return journal


def _records() -> list[dict[str, Any]]:
    return [event.to_dict() for event in _full_lifecycle().events]


def _rehash(record: dict[str, Any]) -> None:
    record["event_hash"] = compute_event_hash(record)


def _relink(records: list[dict[str, Any]], start: int) -> None:
    """Recompute hashes from ``start`` onwards, as a writer rebuilding the chain would."""
    for index in range(start, len(records)):
        if index > 0:
            records[index]["prev_hash"] = records[index - 1]["event_hash"]
        _rehash(records[index])


def _codes(records: list[dict[str, Any]], **kwargs: Any) -> set[str]:
    return {issue.code for issue in verify_transfer_chain(records, **kwargs).issues}


# ---------------------------------------------------------------- valid chain


def test_full_lifecycle_chain_is_valid() -> None:
    journal = _full_lifecycle()
    events = journal.events

    assert [event.event_type for event in events] == [
        "deposit",
        "scan",
        "verdict",
        "quarantine",
        "approval",
        "release",
    ]
    assert [event.seq for event in events] == [1, 2, 3, 4, 5, 6]
    assert events[0].prev_hash == GENESIS_PREV_HASH
    for previous, current in pairwise(events):
        assert current.prev_hash == previous.event_hash
    assert all(event.transfer_id == "transfer-0001" for event in events)
    assert all(event.file_sha256 == FILE_SHA256 for event in events)
    assert all(event.clock_source == CLOCK_SOURCE_NTP_UTC for event in events)
    assert events[0].timestamp_utc == "2026-12-19T09:30:00.000000Z"
    assert events[2].payload["scope"] == "partial"
    assert events[4].payload["approver"] == "security-officer-1"
    assert events[5].payload["mode"] == "pull"
    assert journal.head_hash == events[-1].event_hash

    result = verify_transfer_chain(events)
    assert result.valid
    assert result.issues == ()
    assert result.event_count == 6
    assert result.head_hash == journal.head_hash
    assert verify_transfer_chain(events, expected_head_hash=journal.head_hash).valid


def test_event_hash_is_sha256_of_sorted_compact_json_without_event_hash() -> None:
    event = _full_lifecycle().events[0].to_dict()
    body = {key: value for key, value in event.items() if key != "event_hash"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    assert event["event_hash"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert compute_event_hash(event) == event["event_hash"]


def test_jsonl_export_round_trips_through_the_verifier() -> None:
    journal = _full_lifecycle()
    lines = journal.to_jsonl().splitlines()

    assert len(lines) == 6
    assert verify_transfer_chain([json.loads(line) for line in lines]).valid


def test_returned_events_cannot_alter_the_journal() -> None:
    journal = _full_lifecycle()
    journal.events[4].payload["approver"] = "someone-else"

    assert journal.events[4].payload["approver"] == "security-officer-1"
    assert verify_transfer_chain(journal.events).valid


def test_timestamps_with_explicit_utc_offset_are_accepted() -> None:
    records = _records()
    records[0]["timestamp_utc"] = "2026-12-19T09:30:00+00:00"
    records[1]["timestamp_utc"] = "2026-12-19T09:30:01Z"
    _relink(records, 0)

    assert verify_transfer_chain(records).valid


# ----------------------------------------------------------- tampered fields


@pytest.mark.parametrize(
    ("index", "field", "value"),
    [
        (4, "approver", "intruder"),
        (2, "scope", "complete"),
        (0, "size_bytes", 1024),
        (5, "mode", "push"),
    ],
)
def test_tampered_payload_field_is_detected(index: int, field: str, value: Any) -> None:
    records = _records()
    records[index]["payload"][field] = value

    result = verify_transfer_chain(records)

    assert not result.valid
    mismatches = [issue for issue in result.issues if issue.code == "event_hash_mismatch"]
    assert [issue.seq for issue in mismatches] == [index + 1]
    assert result.head_hash is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("transfer_id", "transfer-9999"),
        ("file_sha256", hashlib.sha256(b"another file").hexdigest()),
        ("event_type", "deposit"),
        ("timestamp_utc", "2026-12-19T10:00:00.000000Z"),
        ("clock_source", "system-utc"),
    ],
)
def test_tampered_top_level_field_is_detected(field: str, value: str) -> None:
    records = _records()
    records[1][field] = value

    assert "event_hash_mismatch" in _codes(records)


def test_tampered_event_hash_breaks_the_next_link() -> None:
    records = _records()
    records[2]["event_hash"] = "f" * 64

    result = verify_transfer_chain(records)

    assert not result.valid
    by_code = {issue.code: issue.seq for issue in result.issues}
    assert by_code["event_hash_mismatch"] == 3
    assert by_code["prev_hash_mismatch"] == 4


def test_rehashed_forgery_is_caught_by_the_following_link() -> None:
    records = _records()
    records[4]["payload"]["approver"] = "intruder"
    _rehash(records[4])

    result = verify_transfer_chain(records)

    assert [(issue.code, issue.seq) for issue in result.issues] == [("prev_hash_mismatch", 6)]


def test_tampered_prev_hash_is_detected() -> None:
    records = _records()
    records[3]["prev_hash"] = records[1]["event_hash"]

    codes = _codes(records)

    assert "prev_hash_mismatch" in codes
    assert "event_hash_mismatch" in codes


def test_tampered_genesis_prev_hash_is_detected() -> None:
    records = _records()
    records[0]["prev_hash"] = "1" * 64
    _rehash(records[0])

    assert "genesis_prev_hash" in _codes(records)


def test_malformed_hash_value_is_reported() -> None:
    records = _records()
    records[2]["prev_hash"] = "not-a-digest"

    assert "invalid_prev_hash" in _codes(records)


# ------------------------------------------------- missing or reordered events


def test_deleted_middle_event_leaves_a_sequence_gap() -> None:
    records = _records()
    del records[3]

    result = verify_transfer_chain(records)

    assert not result.valid
    gaps = [issue for issue in result.issues if issue.code == "sequence_gap"]
    assert [issue.seq for issue in gaps] == [5]
    assert "prev_hash_mismatch" in {issue.code for issue in result.issues}


def test_deleted_genesis_event_is_detected() -> None:
    records = _records()[1:]

    codes = _codes(records)

    assert "sequence_start" in codes
    assert "genesis_prev_hash" in codes


def test_reordered_events_are_detected() -> None:
    records = _records()
    records[2], records[3] = records[3], records[2]

    codes = _codes(records)

    assert "sequence_gap" in codes
    assert "sequence_out_of_order" in codes
    assert "prev_hash_mismatch" in codes


def test_duplicated_event_is_detected() -> None:
    records = _records()
    records.insert(2, dict(records[1]))

    assert "sequence_out_of_order" in _codes(records)


def test_truncated_tail_is_detected_with_an_anchored_head_hash() -> None:
    journal = _full_lifecycle()
    truncated = [event.to_dict() for event in journal.events][:-1]

    assert verify_transfer_chain(truncated).valid
    assert _codes(truncated, expected_head_hash=journal.head_hash) == {"head_hash_mismatch"}


def test_empty_chain_is_not_valid() -> None:
    result = verify_transfer_chain([])

    assert not result.valid
    assert [issue.code for issue in result.issues] == ["empty_chain"]


# --------------------------------------------------- timestamp and clock source


@pytest.mark.parametrize(
    "timestamp",
    [
        "2026-12-19T09:30:00",
        "2026-12-19T10:30:00+01:00",
        "19/12/2026 09:30",
        "",
        1766136600,
    ],
)
def test_non_utc_or_invalid_timestamp_is_rejected(timestamp: Any) -> None:
    records = _records()
    records[1]["timestamp_utc"] = timestamp
    _relink(records, 1)

    assert _codes(records) == {"invalid_timestamp"}


@pytest.mark.parametrize("clock_source", ["", "   ", None])
def test_empty_clock_source_is_rejected(clock_source: Any) -> None:
    records = _records()
    records[0]["clock_source"] = clock_source

    assert "invalid_clock_source" in _codes(records)


# ------------------------------------------------------ verifier input shape


def test_unknown_or_missing_fields_are_reported() -> None:
    records = _records()
    records[1]["note"] = "injected"
    del records[2]["clock_source"]

    issues = verify_transfer_chain(records).issues
    malformed = {issue.seq for issue in issues if issue.code == "malformed_event"}

    assert malformed == {2, 3}


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("seq", "2", "invalid_seq"),
        ("event_hash", "F" * 64, "invalid_event_hash"),
        ("payload", ["approver"], "invalid_payload"),
        ("event_type", "upload", "invalid_event_type"),
        ("event_type", ["scan"], "invalid_event_type"),
        ("transfer_id", " ", "invalid_transfer_id"),
        ("file_sha256", FILE_SHA256.upper(), "invalid_file_sha256"),
    ],
)
def test_malformed_field_values_are_reported(field: str, value: Any, code: str) -> None:
    records = _records()
    records[1][field] = value

    assert code in _codes(records)


def test_non_canonical_payload_is_reported_without_raising() -> None:
    records = _records()
    records[1]["payload"]["ratio"] = float("nan")

    assert "malformed_event" in _codes(records)


def test_non_mapping_entry_is_reported_without_raising() -> None:
    records: list[Any] = _records()
    records[1] = "not an event"

    assert "malformed_event" in _codes(records)


def test_event_from_another_transfer_is_reported() -> None:
    other = _journal(transfer_id="transfer-0002")
    other.append("deposit", {"size_bytes": 10})
    records = _records()
    spliced = other.events[0].to_dict()
    spliced["seq"] = 2
    spliced["prev_hash"] = records[0]["event_hash"]
    _rehash(spliced)
    records[1] = spliced
    _relink(records, 2)

    assert _codes(records) == {"transfer_mismatch"}


def test_invalid_payload_rules_are_reported_by_the_verifier() -> None:
    records = _records()
    records[4]["payload"] = {}
    _relink(records, 4)

    assert _codes(records) == {"invalid_payload"}


# ------------------------------------------------------ journal enforcement


@pytest.mark.parametrize(
    ("event_type", "payload", "message"),
    [
        ("upload", {}, "unsupported event type"),
        ("deposit", {}, "size_bytes"),
        ("deposit", {"size_bytes": -1}, "size_bytes"),
        ("deposit", {"size_bytes": True}, "size_bytes"),
        ("scan", {"scanner": " "}, "scanner"),
        ("verdict", {"size_bytes": 10}, "scope"),
        ("verdict", {"scope": "unknown", "size_bytes": 10}, "scope"),
        ("verdict", {"scope": "partial", "size_bytes": PARTIAL_SCAN_THRESHOLD_BYTES}, "larger than"),
        ("verdict", {"scope": "complete"}, "size_bytes"),
        ("quarantine", {}, "reason"),
        ("approval", {}, "approver"),
        ("approval", {"approver": ""}, "approver"),
        ("release", {}, "mode"),
        ("release", {"mode": "push"}, "mode"),
    ],
)
def test_journal_rejects_invalid_events(event_type: str, payload: dict[str, Any], message: str) -> None:
    journal = _journal()

    with pytest.raises(TransferAuditError, match=message):
        journal.append(event_type, payload)

    assert journal.events == ()


def test_rejected_event_does_not_consume_a_sequence_number() -> None:
    journal = _journal()
    journal.append(TransferEventType.DEPOSIT, {"size_bytes": 10})
    with pytest.raises(TransferAuditError):
        journal.append("approval", {})
    event = journal.append(TransferEventType.APPROVAL, {"approver": "security-officer-1"})

    assert event.seq == 2
    assert verify_transfer_chain(journal.events).valid


def test_complete_verdict_is_allowed_for_any_size() -> None:
    journal = _journal()
    journal.append("verdict", {"scope": "complete", "size_bytes": LARGE_FILE_SIZE})
    journal.append("verdict", {"scope": "complete", "size_bytes": 1})

    assert verify_transfer_chain(journal.events).valid


def test_payload_must_be_json_serializable() -> None:
    journal = _journal()

    with pytest.raises(TransferAuditError, match="JSON"):
        journal.append("scan", {"scanner": "clamav", "started": datetime.now(UTC)})
    with pytest.raises(TransferAuditError, match="JSON"):
        journal.append("scan", {"scanner": "clamav", "ratio": float("nan")})


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"transfer_id": ""}, "transfer_id"),
        ({"file_sha256": "abc"}, "file_sha256"),
        ({"file_sha256": "g" * 64}, "file_sha256"),
        ({"clock_source": ""}, "clock_source"),
    ],
)
def test_journal_rejects_invalid_identity(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(TransferAuditError, match=message):
        _journal(**overrides)


def test_journal_normalizes_uppercase_digest() -> None:
    journal = _journal(file_sha256=FILE_SHA256.upper())
    event = journal.append("deposit", {"size_bytes": 10})

    assert event.file_sha256 == FILE_SHA256


def test_journal_rejects_naive_clock() -> None:
    journal = _journal(clock=lambda: datetime(2026, 12, 19, 9, 30))  # noqa: DTZ001

    with pytest.raises(TransferAuditError, match="timezone-aware"):
        journal.append("deposit", {"size_bytes": 10})


def test_journal_converts_aware_clock_to_utc() -> None:
    paris = timezone(timedelta(hours=1))
    journal = _journal(clock=lambda: datetime(2026, 12, 19, 10, 30, tzinfo=paris))

    event = journal.append("deposit", {"size_bytes": 10})

    assert event.timestamp_utc == "2026-12-19T09:30:00.000000Z"


def test_journal_defaults_to_the_system_clock() -> None:
    journal = TransferAuditJournal("transfer-0001", FILE_SHA256, clock_source="system-utc")
    before = datetime.now(UTC)

    event = journal.append("deposit", {"size_bytes": 10})

    recorded = datetime.fromisoformat(event.timestamp_utc)
    assert before <= recorded <= datetime.now(UTC)
    assert (journal.transfer_id, journal.file_sha256, journal.clock_source) == (
        "transfer-0001",
        FILE_SHA256,
        "system-utc",
    )
    assert len(journal) == 1


def test_journal_rejects_non_mapping_payload() -> None:
    with pytest.raises(TransferAuditError, match="mapping"):
        _journal().append("scan", ["clamav"])  # type: ignore[arg-type]


# ----------------------------------------------------------------------- CLI


def test_cli_accepts_jsonl_and_reports_success(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    journal = _full_lifecycle()
    path = tmp_path / "chain.jsonl"
    path.write_text(journal.to_jsonl(), encoding="utf-8")

    assert main([str(path), "--expected-head-hash", journal.head_hash or ""]) == 0
    output = capsys.readouterr().out
    assert "valid" in output
    assert journal.head_hash in output


def test_cli_accepts_json_array_and_reports_issues(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    records = _records()
    records[4]["payload"]["approver"] = "intruder"
    path = tmp_path / "chain.json"
    path.write_text(json.dumps(records), encoding="utf-8")

    assert main([str(path)]) == 1
    assert "event_hash_mismatch" in capsys.readouterr().out


def test_cli_rejects_unreadable_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "chain.jsonl"
    path.write_text('{"seq": 1}\nnot json\n', encoding="utf-8")

    assert main([str(path)]) == 2
    assert "line 2" in capsys.readouterr().err
    assert main([str(tmp_path / "missing.jsonl")]) == 2


def test_cli_rejects_non_finite_numbers(tmp_path: Path) -> None:
    path = tmp_path / "chain.jsonl"
    path.write_text('{"seq": NaN}\n', encoding="utf-8")

    assert main([str(path)]) == 2


def test_cli_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "chain.jsonl"
    path.write_text("\n" + _full_lifecycle().to_jsonl().replace("\n", "\n\n"), encoding="utf-8")

    assert main([str(path)]) == 0


def test_cli_rejects_a_truncated_json_array(tmp_path: Path) -> None:
    path = tmp_path / "chain.json"
    path.write_text("[1, 2", encoding="utf-8")

    assert main([str(path)]) == 2


def test_cli_rejects_a_malformed_expected_head_hash(tmp_path: Path) -> None:
    path = tmp_path / "chain.jsonl"
    path.write_text(_full_lifecycle().to_jsonl(), encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        main([str(path), "--expected-head-hash", "abc"])

    assert exit_info.value.code == 2


def test_clock_sources_in_first_seen_order_and_all_mismatches() -> None:
    records = _records()
    for index in (1, 4):
        records[index]["clock_source"] = "system-utc"
    _relink(records, 1)
    assert verify_transfer_chain(iter(records)).clock_sources == ("ntp-utc", "system-utc")

    result = verify_transfer_chain(records, expected_clock_source="ntp-utc")
    assert not result.valid
    assert [(issue.seq, issue.code) for issue in result.issues] == [
        (2, "clock_source_mismatch"),
        (5, "clock_source_mismatch"),
    ]
    assert result.clock_sources == ()
    assert result.head_hash is None
    assert verify_transfer_chain(records, expected_head_hash="a" * 64).clock_sources == ()
    records[0]["clock_source"] = []
    assert verify_transfer_chain(records).clock_sources == ()


def test_cli_expected_clock_source(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "chain.jsonl"
    path.write_text(_full_lifecycle().to_jsonl(), encoding="utf-8")
    assert main([str(path), "--expected-clock-source", "ntp-utc"]) == 0
    assert "ntp-utc" in capsys.readouterr().out
    assert main([str(path), "--expected-clock-source", "system-utc"]) == 1
    assert "clock_source_mismatch" in capsys.readouterr().out


@pytest.mark.parametrize("source", ["", " \t"])
def test_cli_rejects_blank_expected_clock_source(source: str) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["chain.jsonl", "--expected-clock-source", source])
    assert exc.value.code == 2
