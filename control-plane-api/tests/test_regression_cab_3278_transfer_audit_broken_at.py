# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Locate the first broken transfer event in the verifier and HTTP response (CAB-3292)."""

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.transfer_audit import compute_event_hash, load_events, verify_transfer_chain

VECTORS = Path(__file__).resolve().parents[2] / "specs" / "transfer-audit" / "vectors"


@pytest.fixture
def events() -> list[dict[str, Any]]:
    return load_events(VECTORS / "valid-complete.jsonl")


def test_regression_cab_3278_transfer_audit_broken_at_valid(events: list[dict[str, Any]]) -> None:
    result = verify_transfer_chain(events)
    assert result.valid
    assert result.broken_at_seq is None


def test_regression_cab_3278_transfer_audit_broken_at_hash(events: list[dict[str, Any]]) -> None:
    events[1]["event_hash"] = "0" * 64
    result = verify_transfer_chain(events)
    assert [issue.code for issue in result.issues] == ["event_hash_mismatch", "prev_hash_mismatch"]
    assert result.broken_at_seq == 2


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("prev_hash", "0" * 64, "prev_hash_mismatch"),
        ("payload", {}, "invalid_payload"),
    ],
)
def test_regression_cab_3278_transfer_audit_broken_at_record(
    events: list[dict[str, Any]], field: str, value: Any, code: str
) -> None:
    events[2][field] = value
    events[2]["event_hash"] = compute_event_hash(events[2])
    result = verify_transfer_chain(events)
    assert result.issues[0].code == code
    assert result.broken_at_seq == 3


def test_regression_cab_3278_transfer_audit_broken_at_gap(events: list[dict[str, Any]]) -> None:
    """For 1, 3, ... report the missing 2 even though the next row says 3."""
    del events[1]
    result = verify_transfer_chain(events)
    assert result.issues[0].code == "sequence_gap"
    assert result.broken_at_seq == 2


def test_regression_cab_3278_transfer_audit_broken_at_duplicate(events: list[dict[str, Any]]) -> None:
    """For 1, 2, 2, ... report the expected 3 so the original 2 stays valid."""
    events.insert(2, events[1])
    result = verify_transfer_chain(events)
    assert result.issues[0].code == "sequence_out_of_order"
    assert result.broken_at_seq == 3


@pytest.mark.parametrize("record", [None, {}, {"seq": False}])
def test_regression_cab_3278_transfer_audit_broken_at_unreadable_seq(record: Any) -> None:
    result = verify_transfer_chain([record])
    assert not result.valid
    assert result.broken_at_seq == 1


def test_regression_cab_3278_transfer_audit_broken_at_chain_level(events: list[dict[str, Any]]) -> None:
    for result in (verify_transfer_chain([]), verify_transfer_chain(events, expected_head_hash="0" * 64)):
        assert not result.valid
        assert result.broken_at_seq is None


@pytest.mark.parametrize("valid", [True, False])
def test_regression_cab_3278_transfer_audit_broken_at_http(app_with_cpi_admin: FastAPI, valid: bool) -> None:
    events = load_events(VECTORS / ("valid-complete.jsonl" if valid else "tampered-hash.jsonl"))
    with TestClient(app_with_cpi_admin) as client:
        response = client.post("/v1/audit/transfers/verify", json={"events": events})

    assert response.status_code == 200
    assert response.json() == {
        "valid": valid,
        "event_count": 5,
        "transfer_id": "transfer-complete" if valid else None,
        "head_hash": events[-1]["event_hash"] if valid else None,
        "clock_sources": ["ntp-utc"] if valid else [],
        "error": (
            None
            if valid
            else "event #3 (seq 4): event_hash_mismatch: recomputed event_hash differs from the stored value"
        ),
        "broken_at_seq": None if valid else 4,
    }
