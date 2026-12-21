# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Check the shared transfer audit vectors against the schema and the independent verifier."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from src.services.transfer_audit import PARTIAL_SCAN_THRESHOLD_BYTES, load_events, verify_transfer_chain

SPEC = Path(__file__).resolve().parents[2] / "specs" / "transfer-audit"
VECTORS = SPEC / "vectors"
COMPLETE = VECTORS / "valid-complete.jsonl"
PARTIAL = VECTORS / "valid-partial-over-2gib.jsonl"
TAMPERED = VECTORS / "tampered-hash.jsonl"


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    schema = json.loads((SPEC / "transfer-event.schema.json").read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


@pytest.mark.parametrize("path", [COMPLETE, PARTIAL, TAMPERED], ids=lambda path: path.name)
def test_canonical_lines_and_closed_objects(path: Path, validator: Draft202012Validator) -> None:
    data = path.read_bytes()
    assert data.endswith(b"\n")
    for line in data[:-1].split(b"\n"):
        event = json.loads(line)
        assert line == json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        validator.validate(event)
        assert not validator.is_valid({**event, "unknown": True})
        assert not validator.is_valid({**event, "payload": {**event["payload"], "unknown": True}})


def test_verdict_threshold_and_payload_dispatch(validator: Draft202012Validator) -> None:
    verdict = load_events(PARTIAL)[2]
    assert verdict["payload"] == {"scope": "partial", "size_bytes": PARTIAL_SCAN_THRESHOLD_BYTES + 1}
    verdict["payload"]["size_bytes"] = PARTIAL_SCAN_THRESHOLD_BYTES
    assert not validator.is_valid(verdict)
    verdict["payload"]["scope"] = "complete"
    validator.validate(verdict)
    assert not validator.is_valid({**verdict, "event_type": "deposit"})
    assert not validator.is_valid({**verdict, "event_type": "release", "payload": {"mode": "push"}})


@pytest.mark.parametrize(
    ("path", "types", "head_hash"),
    [
        (
            COMPLETE,
            ["deposit", "scan", "verdict", "approval", "release"],
            "5a77b35748ae65f9dd3cfa7ea8eac21bb153dff6d222ad10ca7f9b4b63d7b3e3",
        ),
        (
            PARTIAL,
            ["deposit", "scan", "verdict", "quarantine"],
            "b3b6dc61a88b5e56ba52ae5f6fa1fb4a90e4693f3e2454b2438cdb8d6cf78db5",
        ),
    ],
    ids=["complete", "partial"],
)
def test_valid_chain(path: Path, types: list[str], head_hash: str) -> None:
    events = load_events(path)
    assert [event["event_type"] for event in events] == types
    assert events[0]["payload"]["size_bytes"] == events[2]["payload"]["size_bytes"]
    result = verify_transfer_chain(events)
    assert result.valid, result.issues
    assert result.head_hash == head_hash


def test_tampered_approval_on_line_four() -> None:
    expected = load_events(COMPLETE)
    expected[3]["payload"]["approver"] = "reviewer-b"
    events = load_events(TAMPERED)
    assert events == expected
    result = verify_transfer_chain(events)
    assert not result.valid
    assert result.head_hash is None
    assert [(issue.code, issue.index, issue.seq) for issue in result.issues] == [("event_hash_mismatch", 3, 4)]
