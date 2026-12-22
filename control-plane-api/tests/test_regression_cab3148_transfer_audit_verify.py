"""Regression tests for POST /v1/audit/transfers/verify (CAB-3148).

The endpoint runs :func:`verify_transfer_chain` on a caller-supplied chain. Chains
are produced by the real :class:`TransferAuditJournal`; rule violations that the
journal refuses to write are produced by editing a valid chain and rebuilding its
hashes, as a writer with access to the journal could.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth.dependencies import User, get_current_user
from src.routers.audit import MAX_TRANSFER_VERIFY_BODY_BYTES, MAX_TRANSFER_VERIFY_EVENTS
from src.services.transfer_audit import (
    CLOCK_SOURCE_NTP_UTC,
    CLOCK_SOURCE_SYSTEM_UTC,
    PARTIAL_SCAN_THRESHOLD_BYTES,
    TransferAuditJournal,
    compute_event_hash,
)

VERIFY_PATH = "/v1/audit/transfers/verify"
TRANSFER_ID = "transfer-cab3148-0001"
FILE_SHA256 = hashlib.sha256(b"cab3148 sample transfer payload").hexdigest()
SMALL_FILE_SIZE = 4096
START = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
RESPONSE_KEYS = {"valid", "event_count", "transfer_id", "head_hash", "clock_sources", "error", "broken_at_seq"}
PAYLOAD_MARKER = "cab3148-payload-marker"


# ------------------------------------------------------------------- helpers


def _stepping_clock(start: datetime = START) -> Callable[[], datetime]:
    ticks: Iterator[int] = iter(range(10_000))
    return lambda: start + timedelta(seconds=next(ticks))


def _journal(size_bytes: int = SMALL_FILE_SIZE, scope: str = "complete") -> TransferAuditJournal:
    """Record a deposit -> scan -> verdict -> approval -> release lifecycle in pull mode."""
    journal = TransferAuditJournal(
        TRANSFER_ID,
        FILE_SHA256,
        clock_source=CLOCK_SOURCE_NTP_UTC,
        clock=_stepping_clock(),
    )
    journal.append("deposit", {"size_bytes": size_bytes, "filename": "dataset.tar"})
    journal.append("scan", {"scanner": "clamav"})
    journal.append("verdict", {"scope": scope, "size_bytes": size_bytes, "result": "clean"})
    journal.append("approval", {"approver": "reviewer-1"})
    journal.append("release", {"mode": "pull", "recipient": PAYLOAD_MARKER})
    return journal


def _records(journal: TransferAuditJournal | None = None) -> list[dict[str, Any]]:
    return [event.to_dict() for event in (journal or _journal()).events]


def _relink(records: list[dict[str, Any]], start: int = 0) -> None:
    """Recompute links and hashes from ``start`` onwards, as a writer rebuilding the chain would."""
    for index in range(start, len(records)):
        if index > 0:
            records[index]["prev_hash"] = records[index - 1]["event_hash"]
        records[index]["event_hash"] = compute_event_hash(records[index])


def _index_of(records: list[dict[str, Any]], event_type: str) -> int:
    return next(index for index, record in enumerate(records) if record["event_type"] == event_type)


def _verify(client: TestClient, events: list[Any], **extra: Any) -> Any:
    return client.post(VERIFY_PATH, json={"events": events, **extra})


def _assert_invalid(response: Any, code: str, *, broken_at_seq: int | None) -> dict[str, Any]:
    """Assert a 200 invalid verdict that names ``code`` and exposes no internals."""
    assert response.status_code == 200
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert body["valid"] is False
    assert body["broken_at_seq"] == broken_at_seq
    if broken_at_seq is not None:
        assert type(body["broken_at_seq"]) is int
    assert body["head_hash"] is None
    assert body["transfer_id"] is None
    assert body["clock_sources"] == []
    assert isinstance(body["error"], str)
    assert code in body["error"]
    assert "Traceback" not in response.text
    assert 'File "' not in response.text
    return body


@pytest.fixture
def admin_client(app_with_cpi_admin: FastAPI) -> Iterator[TestClient]:
    with TestClient(app_with_cpi_admin) as client:
        yield client


def _client_with_roles(app: FastAPI, roles: list[str]) -> TestClient:
    async def override() -> User:
        return User(
            id=f"{roles[0]}-user-id",
            email=f"{roles[0]}@example.com",
            username=roles[0],
            roles=roles,
            tenant_id="acme",
        )

    app.dependency_overrides[get_current_user] = override
    return TestClient(app)


# ------------------------------------------------------------- nominal chain


def test_regression_cab3148_valid_complete_chain_returns_summary(admin_client: TestClient) -> None:
    journal = _journal()

    response = _verify(admin_client, _records(journal))

    assert response.status_code == 200
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert body == {
        "valid": True,
        "event_count": 5,
        "transfer_id": TRANSFER_ID,
        "head_hash": journal.head_hash,
        "clock_sources": [CLOCK_SOURCE_NTP_UTC],
        "error": None,
        "broken_at_seq": None,
    }
    assert [record["event_type"] for record in _records(journal)] == [
        "deposit",
        "scan",
        "verdict",
        "approval",
        "release",
    ]
    assert all(record["file_sha256"] == FILE_SHA256 for record in _records(journal))


def test_regression_cab3148_accepts_journal_jsonl_lines_as_events(admin_client: TestClient) -> None:
    journal = _journal()
    events = [json.loads(line) for line in journal.to_jsonl().splitlines()]

    body = _verify(admin_client, events).json()

    assert body["valid"] is True
    assert body["broken_at_seq"] is None
    assert body["head_hash"] == journal.head_hash


def test_regression_cab3148_clock_sources_follow_first_appearance(admin_client: TestClient) -> None:
    records = _records()
    records[_index_of(records, "approval")]["clock_source"] = CLOCK_SOURCE_SYSTEM_UTC
    _relink(records)

    body = _verify(admin_client, records).json()

    assert body["valid"] is True
    assert body["broken_at_seq"] is None
    assert body["clock_sources"] == [CLOCK_SOURCE_NTP_UTC, CLOCK_SOURCE_SYSTEM_UTC]


def test_regression_cab3148_tenant_admin_can_verify(app_with_tenant_admin: FastAPI) -> None:
    with TestClient(app_with_tenant_admin) as client:
        body = _verify(client, _records()).json()

    assert body["valid"] is True
    assert body["broken_at_seq"] is None


# ---------------------------------------------------------------- tampering


def test_regression_cab3148_modified_field_breaks_event_hash(admin_client: TestClient) -> None:
    records = _records()
    records[_index_of(records, "approval")]["payload"]["approver"] = "someone-else"

    body = _assert_invalid(_verify(admin_client, records), "event_hash_mismatch", broken_at_seq=4)

    assert body["error"].startswith("event #3 (seq 4): event_hash_mismatch")


def test_regression_cab3148_rehashed_edit_breaks_next_link(admin_client: TestClient) -> None:
    records = _records()
    scan = _index_of(records, "scan")
    records[scan]["payload"]["scanner"] = "other-scanner"
    records[scan]["event_hash"] = compute_event_hash(records[scan])

    body = _assert_invalid(_verify(admin_client, records), "prev_hash_mismatch", broken_at_seq=scan + 2)

    assert body["error"].startswith(f"event #{scan + 1} (seq {scan + 2}): prev_hash_mismatch")


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("event_hash", "f" * 64, "event_hash_mismatch"),
        ("event_hash", "not-a-digest", "invalid_event_hash"),
        ("file_sha256", hashlib.sha256(b"another file").hexdigest(), "event_hash_mismatch"),
        ("transfer_id", "transfer-other", "event_hash_mismatch"),
        ("timestamp_utc", "2026-12-20T09:00:00+02:00", "event_hash_mismatch"),
    ],
)
def test_regression_cab3148_tampered_field_is_invalid(
    admin_client: TestClient, field: str, value: str, code: str
) -> None:
    records = _records()
    records[1][field] = value

    _assert_invalid(_verify(admin_client, records), code, broken_at_seq=2)


def test_regression_cab3148_unexpected_field_is_invalid(admin_client: TestClient) -> None:
    records = _records()
    records[0]["note"] = "added later"

    _assert_invalid(_verify(admin_client, records), "malformed_event", broken_at_seq=1)


def test_regression_cab3148_invalid_verdict_is_deterministic(admin_client: TestClient) -> None:
    records = _records()
    records[2]["payload"]["approver"] = "someone-else"
    records[4]["event_hash"] = "0" * 64

    first = _verify(admin_client, records)
    second = _verify(admin_client, records)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["broken_at_seq"] == 3
    assert first.json()["error"].endswith("(+1 more issue(s))")


# ------------------------------------------------------ missing or reordered


def test_regression_cab3148_missing_middle_event_is_invalid(admin_client: TestClient) -> None:
    records = _records()
    del records[_index_of(records, "verdict")]

    body = _assert_invalid(_verify(admin_client, records), "sequence_gap", broken_at_seq=3)

    assert body["event_count"] == 4


def test_regression_cab3148_missing_first_event_is_invalid(admin_client: TestClient) -> None:
    records = _records()[1:]

    _assert_invalid(_verify(admin_client, records), "sequence_start", broken_at_seq=1)


def test_regression_cab3148_reordered_events_are_invalid(admin_client: TestClient) -> None:
    records = _records()
    records[1], records[2] = records[2], records[1]

    body = _assert_invalid(_verify(admin_client, records), "sequence_gap", broken_at_seq=2)

    assert body["event_count"] == 5


def test_regression_cab3148_renumbered_reorder_is_still_invalid(admin_client: TestClient) -> None:
    """Swapping events and renumbering them without rebuilding hashes still fails."""
    records = _records()
    records[1], records[2] = records[2], records[1]
    records[1]["seq"], records[2]["seq"] = 2, 3

    body = _assert_invalid(_verify(admin_client, records), "prev_hash_mismatch", broken_at_seq=2)

    assert "more issue(s)" in body["error"]


def test_regression_cab3148_empty_chain_is_invalid(admin_client: TestClient) -> None:
    body = _assert_invalid(_verify(admin_client, []), "empty_chain", broken_at_seq=None)

    assert body["event_count"] == 0


# ------------------------------------------------ partial verdict threshold


@pytest.mark.parametrize(
    "size_bytes", [SMALL_FILE_SIZE, PARTIAL_SCAN_THRESHOLD_BYTES - 1, PARTIAL_SCAN_THRESHOLD_BYTES]
)
def test_regression_cab3148_partial_verdict_rejected_up_to_2_gib(admin_client: TestClient, size_bytes: int) -> None:
    records = _records(_journal(size_bytes=size_bytes))
    verdict = _index_of(records, "verdict")
    records[verdict]["payload"]["scope"] = "partial"
    _relink(records, verdict)

    body = _assert_invalid(_verify(admin_client, records), "invalid_payload", broken_at_seq=verdict + 1)

    assert "partial verdict is only allowed for files larger than" in body["error"]


@pytest.mark.parametrize("size_bytes", [PARTIAL_SCAN_THRESHOLD_BYTES + 1, 2 * PARTIAL_SCAN_THRESHOLD_BYTES])
def test_regression_cab3148_partial_verdict_accepted_above_2_gib(admin_client: TestClient, size_bytes: int) -> None:
    journal = _journal(size_bytes=size_bytes, scope="partial")

    body = _verify(admin_client, _records(journal)).json()

    assert body["valid"] is True
    assert body["broken_at_seq"] is None
    assert body["error"] is None
    assert body["head_hash"] == journal.head_hash


# ------------------------------------------------------------- release mode


@pytest.mark.parametrize("mode", ["push", "PULL", None])
def test_regression_cab3148_release_outside_pull_mode_is_invalid(admin_client: TestClient, mode: str | None) -> None:
    records = _records()
    release = _index_of(records, "release")
    if mode is None:
        del records[release]["payload"]["mode"]
    else:
        records[release]["payload"]["mode"] = mode
    _relink(records, release)

    body = _assert_invalid(_verify(admin_client, records), "invalid_payload", broken_at_seq=release + 1)

    assert "release mode must be 'pull'" in body["error"]


# -------------------------------------------------------- expected head hash


def test_regression_cab3148_matching_expected_head_hash_is_valid(admin_client: TestClient) -> None:
    journal = _journal()

    body = _verify(admin_client, _records(journal), expected_head_hash=journal.head_hash).json()

    assert body["valid"] is True
    assert body["broken_at_seq"] is None
    assert body["head_hash"] == journal.head_hash


def test_regression_cab3148_mismatched_expected_head_hash_is_invalid(admin_client: TestClient) -> None:
    body = _assert_invalid(
        _verify(admin_client, _records(), expected_head_hash="a" * 64), "head_hash_mismatch", broken_at_seq=None
    )

    assert body["error"].startswith("chain: head_hash_mismatch")


def test_regression_cab3148_truncated_chain_caught_by_expected_head_hash(admin_client: TestClient) -> None:
    journal = _journal()
    truncated = _records(journal)[:-1]

    body = _verify(admin_client, truncated).json()
    assert body["valid"] is True
    assert body["broken_at_seq"] is None
    _assert_invalid(
        _verify(admin_client, truncated, expected_head_hash=journal.head_hash), "head_hash_mismatch", broken_at_seq=None
    )


@pytest.mark.parametrize("expected", ["A" * 64, "a" * 63, "not-a-hash", 42])
def test_regression_cab3148_malformed_expected_head_hash_is_rejected(admin_client: TestClient, expected: Any) -> None:
    response = _verify(admin_client, _records(), expected_head_hash=expected)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["expected_head_hash"]


# ------------------------------------------------------------ payload bounds


def test_regression_cab3148_too_many_events_rejected(admin_client: TestClient) -> None:
    response = _verify(admin_client, [{}] * (MAX_TRANSFER_VERIFY_EVENTS + 1))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["events"]


def test_regression_cab3148_event_limit_is_inclusive(admin_client: TestClient) -> None:
    body = _verify(admin_client, [{}] * MAX_TRANSFER_VERIFY_EVENTS).json()

    assert body["valid"] is False
    assert body["event_count"] == MAX_TRANSFER_VERIFY_EVENTS
    assert body["broken_at_seq"] == 1


def test_regression_cab3148_oversized_body_rejected_from_content_length(admin_client: TestClient) -> None:
    padding = "x" * MAX_TRANSFER_VERIFY_BODY_BYTES
    response = admin_client.post(
        VERIFY_PATH,
        content=json.dumps({"events": [{"payload": {"padding": padding}}]}),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert padding not in response.text


def test_regression_cab3148_oversized_streamed_body_rejected(admin_client: TestClient) -> None:
    """A chunked body without Content-Length is cut off once it crosses the limit."""
    chunk = b"x" * 65_536
    chunk_count = MAX_TRANSFER_VERIFY_BODY_BYTES // len(chunk) + 2

    def body() -> Iterator[bytes]:
        yield b'{"events": [{"padding": "'
        for _ in range(chunk_count):
            yield chunk
        yield b'"}]}'

    response = admin_client.post(VERIFY_PATH, content=body(), headers={"Content-Type": "application/json"})

    assert response.status_code == 413


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"not json",
        b'{"events": [1, 2]}',
        b'{"events": {"seq": 1}}',
        b'{"expected_head_hash": null}',
        b'{"events": [], "unexpected": true}',
        b'{"events": [{"payload": ' + b"[" * 5_000 + b"]" * 5_000 + b"}]}",
    ],
    ids=["empty", "not-json", "non-object-events", "events-not-list", "missing-events", "extra-key", "deep-nesting"],
)
def test_regression_cab3148_malformed_body_rejected(admin_client: TestClient, raw: bytes) -> None:
    response = admin_client.post(VERIFY_PATH, content=raw, headers={"Content-Type": "application/json"})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail
    assert all(set(item) == {"loc", "msg", "type"} for item in detail)
    assert "Traceback" not in response.text


def test_regression_cab3148_validation_errors_do_not_echo_input(admin_client: TestClient) -> None:
    response = _verify(admin_client, [PAYLOAD_MARKER])

    assert response.status_code == 422
    assert PAYLOAD_MARKER not in response.text


def test_regression_cab3148_non_finite_number_is_invalid(admin_client: TestClient) -> None:
    raw = json.dumps({"events": _records()}).replace('"size_bytes": 4096', '"size_bytes": NaN', 1)

    response = admin_client.post(VERIFY_PATH, content=raw, headers={"Content-Type": "application/json"})

    _assert_invalid(response, "malformed_event", broken_at_seq=1)


# --------------------------------------------------------------- auth / RBAC


def test_regression_cab3148_unauthenticated_request_rejected(app: FastAPI) -> None:
    app.dependency_overrides.clear()
    with TestClient(app) as client:
        response = _verify(client, _records())

    assert response.status_code == 401


@pytest.mark.parametrize("role", ["viewer", "devops"])
def test_regression_cab3148_insufficient_role_rejected(app: FastAPI, role: str) -> None:
    try:
        with _client_with_roles(app, [role]) as client:
            response = _verify(client, _records())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403


def test_regression_cab3148_insufficient_role_rejected_before_body_limit(app: FastAPI) -> None:
    try:
        with _client_with_roles(app, ["viewer"]) as client:
            response = client.post(
                VERIFY_PATH,
                content=b"x" * (MAX_TRANSFER_VERIFY_BODY_BYTES + 1),
                headers={"Content-Type": "application/json"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403


# --------------------------------------------------------- logging / OpenAPI


def test_regression_cab3148_logs_omit_event_content(admin_client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    records = _records()
    records[0]["payload"]["filename"] = "tampered.tar"

    with caplog.at_level(logging.DEBUG, logger="src.routers.audit"):
        _verify(admin_client, records)
        _verify(admin_client, _records())

    logged = "\n".join(record.getMessage() for record in caplog.records if record.name == "src.routers.audit")
    assert "Transfer chain verification" in logged
    for value in (PAYLOAD_MARKER, TRANSFER_ID, FILE_SHA256, "tampered.tar", "reviewer-1"):
        assert value not in logged


def test_regression_cab3148_openapi_documents_request_body(app: FastAPI) -> None:
    operation = app.openapi()["paths"][VERIFY_PATH]["post"]

    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert schema["required"] == ["events"]
    assert schema["properties"]["events"]["maxItems"] == MAX_TRANSFER_VERIFY_EVENTS
    assert {"200", "413", "422"} <= set(operation["responses"])
