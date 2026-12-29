# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Verify the export format shared with the gateway through the HTTP endpoint."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.transfer_audit import compute_event_hash

VECTORS = Path(__file__).resolve().parents[2] / "specs" / "transfer-audit" / "vectors"
COMPLETE = "valid-complete.jsonl"
COMPLETE_HEAD = "5a77b35748ae65f9dd3cfa7ea8eac21bb153dff6d222ad10ca7f9b4b63d7b3e3"
PARTIAL_HEAD = "b3b6dc61a88b5e56ba52ae5f6fa1fb4a90e4693f3e2454b2438cdb8d6cf78db5"


def _events(name: str) -> list[dict[str, Any]]:
    # Split on LF only: str.splitlines() also splits on U+0085, U+2028 and U+2029.
    text = (VECTORS / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.removesuffix("\n").split("\n")]


def _verify(app: FastAPI, events: list[dict[str, Any]], head: str | None = None) -> dict[str, Any]:
    with TestClient(app) as client:
        response = client.post("/v1/audit/transfers/verify", json={"events": events, "expected_head_hash": head})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(("name", "head"), [(COMPLETE, COMPLETE_HEAD), ("valid-partial-over-2gib.jsonl", PARTIAL_HEAD)])
def test_regression_cab3345_shared_export_is_valid_unchanged(app_with_cpi_admin: FastAPI, name: str, head: str) -> None:
    events = _events(name)
    body = _verify(app_with_cpi_admin, events, head)
    assert body["valid"] is True, body["error"]
    assert body["head_hash"] == head
    assert body["event_count"] == len(events)
    assert body["transfer_id"] == events[0]["transfer_id"]
    assert body["clock_sources"] == ["ntp-utc"]


def test_regression_cab3345_tampered_export_is_refused(app_with_cpi_admin: FastAPI) -> None:
    body = _verify(app_with_cpi_admin, _events("tampered-hash.jsonl"))
    assert body["valid"] is False
    assert body["broken_at_seq"] == 4


def test_regression_cab3345_blank_text_and_leap_seconds_are_refused(app_with_cpi_admin: FastAPI) -> None:
    # The gateway applies the same rules before it writes an event.
    for index, field, value in [(1, "scanner", " \x1c\x1f"), (0, "timestamp_utc", "2026-12-31T23:59:60.000000Z")]:
        events = _events(COMPLETE)
        target = events[index]["payload"] if field == "scanner" else events[index]
        target[field] = value
        events[index]["event_hash"] = compute_event_hash(events[index])
        body = _verify(app_with_cpi_admin, events[: index + 1])
        assert body["valid"] is False
        assert body["broken_at_seq"] == index + 1
        assert field in body["error"]


def test_regression_cab3345_former_gateway_fields_are_refused(app_with_cpi_admin: FastAPI) -> None:
    events = _events(COMPLETE)
    events[0]["stage"] = events[0].pop("event_type")
    events[0]["metadata"] = events[0].pop("payload")
    body = _verify(app_with_cpi_admin, events)
    assert body["valid"] is False
    assert body["broken_at_seq"] == 1
