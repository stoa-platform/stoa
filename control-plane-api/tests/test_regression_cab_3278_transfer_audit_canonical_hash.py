# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Freeze the canonical UTF-8 bytes and SHA-256 chain for a single transfer."""

import hashlib
from datetime import UTC, datetime

import pytest

from src.services.transfer_audit import (
    TransferAuditError,
    TransferAuditJournal,
    TransferEvent,
    _canonical_json,
    compute_event_hash,
    verify_transfer_chain,
)

DEPOSIT_HASH = "302ebd62d023bf5745590dd14fd0c9410da27c44a5668620c224ab90fb6e379a"
SCAN_HASH = "c738fd03c7c42001a05b1c448835dd532ad603c2ccc82f49bd162a1d89b3f5f3"
VERDICT_HASH = "6792a8cda89f2d047c16d9d2b08b38508441a2760811e1c44002789847639f3d"
RELEASE_HASH = "63c156c96dafc99f0427ef080ed98203fbbfef6a6865e06bc097d89f592e3956"


@pytest.fixture
def journal() -> TransferAuditJournal:
    return TransferAuditJournal(
        "transfer-001",
        "ab" * 32,
        clock_source="system-utc",
        clock=lambda: datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=UTC),
    )


@pytest.fixture
def chain(journal: TransferAuditJournal) -> tuple[TransferEvent, ...]:
    journal.append("deposit", {"size_bytes": 42})
    journal.append("scan", {"scanner": "Analyse été 東京"})
    journal.append("verdict", {"size_bytes": 42, "scope": "complete"})
    journal.append("release", {"mode": "pull"})
    return journal.events


def test_regression_cab_3278_canonical_chain(chain: tuple[TransferEvent, ...]) -> None:
    hashes = (DEPOSIT_HASH, SCAN_HASH, VERDICT_HASH, RELEASE_HASH)
    for record, expected in zip(chain, hashes, strict=True):
        event = record.to_dict()
        assert record.event_hash == expected
        assert compute_event_hash(event) == expected
        del event["event_hash"]
        canonical = _canonical_json(event).encode("utf-8")
        assert hashlib.sha256(canonical).hexdigest() == expected

    result = verify_transfer_chain(chain, expected_head_hash=RELEASE_HASH)
    assert result.valid, result.issues


def test_regression_cab_3278_unicode_scan(chain: tuple[TransferEvent, ...]) -> None:
    scan = chain[1].to_dict()
    assert _canonical_json(scan["payload"]) == '{"scanner":"Analyse été 東京"}'
    assert compute_event_hash(scan) == SCAN_HASH


def test_regression_cab_3278_key_order(chain: tuple[TransferEvent, ...]) -> None:
    event = chain[2].to_dict()
    del event["event_hash"]
    canonical = _canonical_json(event)
    for keys in (list(event), sorted(event), list(reversed(event))):
        for payload in (event["payload"], dict(reversed(event["payload"].items()))):
            reordered = {key: event[key] for key in keys}
            reordered["payload"] = payload
            assert _canonical_json(reordered) == canonical
            assert compute_event_hash(reordered) == VERDICT_HASH


def test_regression_cab_3278_invalid_release_mode(journal: TransferAuditJournal) -> None:
    # Free text has no length limit. A release mode must match "pull" exactly.
    with pytest.raises(TransferAuditError, match="release mode must be 'pull'"):
        journal.append("release", {"mode": "pull" + "x" * 4096})
    assert len(journal) == 0


def test_regression_cab_3278_non_utc_timestamp(journal: TransferAuditJournal) -> None:
    event = journal.append("deposit", {"size_bytes": 42}).to_dict()
    event["timestamp_utc"] = "2026-01-02T04:04:05.123456+01:00"
    event["event_hash"] = compute_event_hash(event)
    result = verify_transfer_chain([event])
    assert not result.valid
    assert [issue.code for issue in result.issues] == ["invalid_timestamp"]
