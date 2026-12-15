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
    ("headers", "logs", "failure"),
    [
        pytest.param([f" \t{RID}\t "], MATCH, None, id="surrounding-whitespace"),
        pytest.param(["A"], "request_id=A", None, id="one-character"),
        pytest.param(["a" * 64], "request_id=" + "a" * 64, None, id="max-length"),
        pytest.param(["a" * 65], "request_id=" + "a" * 65, INVALID, id="too-long"),
        pytest.param([RID + " suffix"], MATCH, INVALID, id="suffix"),
        pytest.param([RID + "\tmore"], MATCH, INVALID, id="tab-suffix"),
        pytest.param([RID, RID], MATCH, INVALID, id="duplicate"),
        pytest.param([RID, ""], MATCH, INVALID, id="empty-duplicate"),
        pytest.param([" \t"], MATCH, INVALID, id="blank"),
        pytest.param(["n/a"], "request_id=n/a", INVALID, id="placeholder"),
        pytest.param([RID], json.dumps({"request_id": RID}), None, id="json"),
        pytest.param([RID], json.dumps({"fields": {"request_id": RID}}), None, id="nested-json"),
        pytest.param([RID], f"noise\nlevel=info {MATCH} status=200\n", None, id="text"),
        pytest.param([RID], json.dumps({"trace_id": RID}), MISSING, id="other-field"),
        pytest.param([RID], json.dumps({"message": f"got {MATCH} ok"}), MISSING, id="message"),
        pytest.param([RID], f'msg="got {MATCH} ok"', MISSING, id="quoted-message"),
        pytest.param([RID], f'{{"message":" {MATCH} ', MISSING, id="invalid-json"),
        pytest.param([RID], RID, MISSING, id="bare-id"),
        pytest.param([RID], f"other_{MATCH}", MISSING, id="other-key"),
        pytest.param([RID], MATCH + "-suffix", MISSING, id="partial-id"),
        pytest.param([RID], MATCH.replace(".", "x"), MISSING, id="literal-dot"),
        pytest.param([RID], "stderr-only", MISSING, id="stderr-only"),
        pytest.param([RID], "custom", UNAVAILABLE, id="custom-failure"),
        pytest.param([RID], "compose", UNAVAILABLE, id="compose-failure"),
    ],
)
def test_regression_smoke_requires_exact_request_id(run_smoke, tmp_path, headers, logs, failure):
    log_cmd = None
    case = "controlled"
    if failure == UNAVAILABLE:
        collector = (
            f"echo '{MATCH}'; echo RAW_LOG_SENTINEL; "
            "echo DIAGNOSTIC_SENTINEL >&2; exit 7"
        )
        if logs == "compose":
            case = "compose_logs"
            docker = tmp_path / "docker"
            docker.write_text(f"#!/bin/sh\necho \"$@\" >&2\n{collector}\n")
            docker.chmod(0o755)
        else:
            log_cmd = f"echo COMMAND_SENTINEL; {collector}"
    elif logs == "stderr-only":
        log_cmd = f"echo '{MATCH}' >&2"

    result = run_smoke(case, request_ids=headers, logs=logs, log_cmd=log_cmd)
    output = result.stdout + result.stderr
    assert result.returncode == (0 if failure is None else 1), output
    assert ("[FAIL] AT-4 " if failure == INVALID else "[PASS] AT-4 ") in result.stdout, output
    if failure is None:
        assert "[PASS] AT-5 " in result.stdout, output
    else:
        assert f"[FAIL] AT-5 {failure}" in (line.strip() for line in result.stdout.splitlines()), output
        assert "[PASS] AT-5 " not in output
    if failure == UNAVAILABLE:
        for marker in ("SENTINEL", "exit 7", "demo_compose", "--no-log-prefix", "stoa-gateway"):
            assert marker not in output
