# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression name for the strict AT-4 and AT-5 demo smoke checks."""

import json

import pytest
import test_demo_smoke_strict_at5 as cases

run_smoke = cases.run_smoke
RID = "req.42_A-b"
MATCH = f"request_id={RID}"
UNAVAILABLE = "gateway log source unavailable"
MISSING = "request id not found in gateway logs"
INVALID = "depends on AT-4"


def test_regression_strict_at5_cases_are_defined():
    assert callable(cases.test_at5_depends_on_at4_and_logged_request_id)


@pytest.mark.parametrize(
    "request_id",
    [
        pytest.param("req.*", id="regex"),
        pytest.param("req/42", id="outside-alphabet"),
        pytest.param("req\x1b[31m", id="control"),
        pytest.param("a" * 65, id="too-long"),
    ],
)
def test_mock_rejects_invalid_request_id_before_display_or_lookup(run_smoke, request_id):
    result = run_smoke("mock_gateway", request_ids=[request_id], logs=f"request_id={request_id}\n")
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "[FAIL] AT-4 " in result.stdout and "invalid ID" in result.stdout
    assert "[FAIL] AT-5 depends on AT-4" in result.stdout
    assert request_id not in output
    assert "request_id matched" not in output


@pytest.mark.parametrize(
    ("request_id", "logged_id", "matched"),
    [
        pytest.param("req.42", "reqX42", False, id="literal-dot"),
        pytest.param("--req-42", "--req-42", True, id="leading-dash"),
        pytest.param("a" * 64, "a" * 64, True, id="max-length"),
    ],
)
def test_mock_matches_request_id_literally(run_smoke, request_id, logged_id, matched):
    result = run_smoke("mock_gateway", request_ids=[request_id], logs=f"request_id={logged_id}\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "MOCK_MODE=all" in result.stdout
    assert "[PASS] AT-4 " in result.stdout and f"request_id={request_id}" in result.stdout
    assert "[PASS] AT-5 " in result.stdout
    proof = "request_id matched in docker logs" if matched else "no-log-check"
    assert f"log={proof}" in result.stdout
    assert "grep:" not in result.stderr


@pytest.mark.parametrize("nested", [False, True], ids=["root", "fields"])
@pytest.mark.parametrize(("first", "second"), [("a", "b"), ("b", "a"), ("a", "a")])
def test_at5_rejects_duplicate_request_id_keys(run_smoke, nested, first, second):
    # Keep both keys on the wire, including when their values agree.
    record = f'{{"request_id":"{first}","request_id":"{second}"}}'
    if nested:
        record = f'{{"fields":{record}}}'
    result = run_smoke("controlled", request_ids=["a"], logs=record + "\n")
    assert result.returncode == 1, result.stdout
    assert "[PASS] AT-4 " in result.stdout
    assert f"[FAIL] AT-5 {MISSING}" in result.stdout
    assert "[PASS] AT-5 " not in result.stdout


@pytest.mark.parametrize(
    ("headers", "logs", "failure"),
    [
        pytest.param([f" \t{RID}\t "], MATCH, None, id="surrounding-whitespace"),
        pytest.param(["A"], "request_id=A", None, id="one-character"),
        pytest.param(["a" * 64], "request_id=" + "a" * 64, None, id="max-length"),
        pytest.param(["a" * 65], "request_id=" + "a" * 65, INVALID, id="too-long"),
        pytest.param([RID + " suffix"], MATCH, INVALID, id="suffix"),
        pytest.param([RID + "\tmore"], MATCH, INVALID, id="tab-suffix"),
        pytest.param([RID + "\x00more"], MATCH, INVALID, id="nul-suffix"),
        pytest.param([RID, RID], MATCH, INVALID, id="duplicate"),
        pytest.param([RID, ""], MATCH, INVALID, id="empty-duplicate"),
        pytest.param([" \t"], MATCH, INVALID, id="blank"),
        pytest.param(["n/a"], "request_id=n/a", INVALID, id="placeholder"),
        pytest.param(["mock-req-id"], "request_id=mock-req-id", INVALID, id="simulation-id"),
        pytest.param(["-"], "request_id=-", INVALID, id="missing-value-marker"),
        pytest.param([RID], json.dumps({"request_id": RID}), None, id="json"),
        pytest.param([RID], json.dumps({"fields": {"request_id": RID}}), None, id="nested-json"),
        pytest.param([RID], f"noise\nlevel=info {MATCH} status=200\n", None, id="text"),
        pytest.param(
            [RID],
            f"2026-03-01T10:20:30.123Z INFO access_log: request completed method=GET {MATCH}",
            None,
            id="compact-access-log",
        ),
        pytest.param([RID], f"INFO access_log: received {MATCH}", MISSING, id="message-fragment"),
        pytest.param([RID], f"{MATCH} request_id=other", MISSING, id="ambiguous-text"),
        pytest.param(
            [RID],
            json.dumps({"request_id": RID, "fields": {"request_id": "other"}}),
            MISSING,
            id="ambiguous-json",
        ),
        pytest.param([RID], json.dumps({"trace_id": RID}), MISSING, id="other-field"),
        pytest.param([RID], json.dumps({"message": f"got {MATCH} ok"}), MISSING, id="message"),
        pytest.param([RID], f'msg="got {MATCH} ok"', MISSING, id="quoted-message"),
        pytest.param([RID], f'{{"message":" {MATCH} ', MISSING, id="invalid-json"),
        pytest.param([RID], RID, MISSING, id="bare-id"),
        pytest.param([RID], f"other_{MATCH}", MISSING, id="other-key"),
        pytest.param([RID], MATCH + "-suffix", MISSING, id="partial-id"),
        pytest.param([RID], MATCH.replace(".", "\x00."), MISSING, id="embedded-nul"),
        pytest.param([RID], MATCH.replace(".", "x"), MISSING, id="literal-dot"),
        pytest.param([RID], "stderr-only", MISSING, id="stderr-only"),
        pytest.param([RID], "custom", UNAVAILABLE, id="custom-failure"),
        pytest.param([RID], "compose", UNAVAILABLE, id="compose-failure"),
    ],
)
def test_regression_smoke_requires_exact_request_id(run_smoke, tmp_path, headers, logs, failure):
    case = "compose_logs" if logs == "compose" else "controlled"
    if failure == UNAVAILABLE or logs == "stderr-only":
        docker = tmp_path / "docker"
        collector = (
            f"echo '{MATCH}'; printf 'RAW_LOG_SENTINEL\\000'; echo \"$@\" DIAGNOSTIC_SENTINEL >&2; exit 7"
            if failure == UNAVAILABLE
            else f"echo '{MATCH}' >&2"
        )
        docker.write_text(f"#!/bin/sh\n{collector}\n")
        docker.chmod(0o755)

    result = run_smoke(case, request_ids=headers, logs=logs)
    output = result.stdout + result.stderr
    assert "command substitution" not in output
    assert result.returncode == (0 if failure is None else 1), output
    assert ("[FAIL] AT-4 " if failure == INVALID else "[PASS] AT-4 ") in result.stdout, output
    if failure is None:
        assert "[PASS] AT-5 " in result.stdout, output
    else:
        assert f"[FAIL] AT-5 {failure}" in (line.strip() for line in result.stdout.splitlines()), (
            output
        )
        assert "[PASS] AT-5 " not in output
    if failure == UNAVAILABLE:
        for marker in (
            "SENTINEL",
            "compose-recent",
            "demo_compose",
            "--no-log-prefix",
            "stoa-gateway",
        ):
            assert marker not in output


def test_at5_rejects_unknown_log_source_without_running_it(run_smoke, tmp_path):
    marker = tmp_path / "COMMAND_SENTINEL"
    result = run_smoke("pass", log_cmd=f'touch "{marker}"')
    assert not marker.exists()
    assert result.returncode == 1
    assert "[FAIL] AT-5 unsupported gateway log source" in result.stdout
    assert "COMMAND_SENTINEL" not in result.stdout + result.stderr
