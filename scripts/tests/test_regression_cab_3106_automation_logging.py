"""Read/parse/transport failures log operation, error type and status: no body, URL or message."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS / "ci"))

import detect_pr_for_issue  # noqa: E402
import linear_apply_label  # noqa: E402
import parse_council_report  # noqa: E402

BODY = "SYNTH-BODY-7f3a"
URL = "https://synthetic.invalid/v1/resource"
HTML = f"<html>{BODY} {URL}</html>"


def _load(rel: str, name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


batch = _load("ai-ops/batch-processor.py", "batch_processor")
netbox = _load("ops/netbox-import.py", "netbox_import")


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(URL, code, BODY, {}, io.BytesIO(BODY.encode()))


def _give(item):
    if isinstance(item, BaseException):
        raise item
    return item if isinstance(item, str) else json.dumps(item)


def _urlopen(monkeypatch, module, *items):
    queue = list(items)

    def fake(*args, **kwargs):
        resp = io.BytesIO(_give(queue.pop(0)).encode())
        resp.status = 200
        return resp

    monkeypatch.setattr(module.urllib.request, "urlopen", fake)


def _check(err: str, expected: str) -> None:
    assert expected in err
    assert BODY not in err and "synthetic.invalid" not in err


@pytest.mark.parametrize(("module", "items", "expected"), [
    (batch, (_http_error(503),), "create_batch error_type=HTTPError status=503"),
    (batch, (urllib.error.URLError(URL),), "create_batch error_type=URLError status=none"),
    (batch, (HTML,), "create_batch error_type=JSONDecodeError status=none"),
    (batch, (), "read_prompt error_type=FileNotFoundError status=none"),
    (netbox, (urllib.error.URLError(URL),), "netbox_status error_type=URLError status=none"),
    (netbox, (HTML,), "netbox_status error_type=JSONDecodeError status=none"),
    (netbox, ({"netbox-version": "4"}, _http_error(400)), "netbox_import error_type=HTTPError status=400"),
])
def test_regression_cab_3106_batch_and_netbox_exit_1(monkeypatch, capsys, tmp_path, module, items, expected):
    _urlopen(monkeypatch, module, *items)
    prompt, output = tmp_path / BODY, tmp_path / "result.json"
    if items:
        prompt.write_text("synthetic prompt")
    batch_argv = ["--prompt-file", str(prompt), "--output", str(output)]
    argv = ["--url", URL, "--token", "synthetic-token"] if module is netbox else batch_argv
    monkeypatch.setattr(sys, "argv", ["script", *argv])
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    with pytest.raises(SystemExit) as exit_info:
        module.main()
    assert exit_info.value.code == 1 and not output.exists()
    _check(capsys.readouterr().err, f"operation={expected}")


@pytest.mark.parametrize(("response", "expected"), [
    (subprocess.CalledProcessError(4, ["gh"], stderr=HTML), "CalledProcessError status=4"),
    (FileNotFoundError(BODY), "FileNotFoundError status=none"),
    (HTML, "ValueError status=none"),
])
def test_regression_cab_3106_detect_pr(monkeypatch, capsys, response, expected):
    monkeypatch.setattr(detect_pr_for_issue, "_run_gh", lambda args: _give(response))
    monkeypatch.setenv("GH_TOKEN", "synthetic-token")
    assert detect_pr_for_issue.main(["--issue-number", "7"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    _check(captured.err, f"operation=gh_pr_list error_type={expected}")


LABELED = ({"data": {"issueSearch": {"nodes": [{"id": "i1"}]}}}, {"data": {"issueLabels": {"nodes": [{"id": "l1"}]}}},
           {"data": {"issue": {}}}, {"data": {"issueUpdate": {"success": True}}})
GQL_ERRORS = {"errors": [{"message": BODY, "extensions": {"url": URL}}]}
SYNC = "Linear sync failed operation=linear_sync error_type="


@pytest.mark.parametrize(("items", "code", "expected"), [
    ((_http_error(401),), 1, f"{SYNC}HTTPError status=401"),
    ((TimeoutError(BODY),), 1, f"{SYNC}TimeoutError status=none"),
    ((*LABELED[:2], HTML), 1, f"{SYNC}ValueError status=none"),
    ((*LABELED, GQL_ERRORS), 0, "commentCreate failed operation=comment_create error_type=ValueError"),
])
def test_regression_cab_3106_linear_apply_label(monkeypatch, capsys, items, code, expected):
    _urlopen(monkeypatch, linear_apply_label, *items)
    monkeypatch.setenv("LINEAR_API_KEY", "synthetic-key")
    argv = ["--ticket-id", "CAB-1", "--namespace", "ticket", "--score", "8.5", "--comment-body", "x"]
    assert linear_apply_label.main(argv) == code
    out, err = capsys.readouterr()
    assert json.loads(out)["comment_posted"] is False if code == 0 else out == ""
    _check(err, expected)


@pytest.mark.parametrize(("content", "extra", "code", "expected"), [
    (f'{{"broken": "{BODY}', ["--strict"], 1, "read_execution_file error_type=JSONDecodeError"),
    (b"\xff" + BODY.encode(), ["--strict"], 1, "read_execution_file error_type=UnicodeDecodeError"),
    (None, ["--strict"], 1, "read_execution_file error_type=IsADirectoryError"),
    ("[]" + " " * 64, [], 2, "read_execution_file error_type=SizeLimitExceeded status=refused"),
    ("", ["--fallback-comment", "."], 0, "read_fallback_comment error_type=IsADirectoryError"),
])
def test_regression_cab_3106_parse_council_report(monkeypatch, capsys, tmp_path, content, extra, code, expected):
    path = tmp_path / BODY
    if content is None:
        path.mkdir()
    elif content:
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
    if code == 2:
        monkeypatch.setattr(parse_council_report, "MAX_EXECUTION_BYTES", 32)
    assert parse_council_report.main(["--execution-file", str(path), "--stage", "s1", *extra]) == code
    captured = capsys.readouterr()
    assert json.loads(captured.out)["score"] is None
    _check(captured.err, f"operation={expected}")


FAKE_CURL = """while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift 2 ;; *) shift ;; esac; done
[ "$FAKE_RC" = "0" ] || exit "$FAKE_RC"
printf '%s' "$FAKE_BODY" > "$out"; printf '%s' "$FAKE_STATUS"
"""


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq required")
@pytest.mark.parametrize(("call", "status", "rc", "code", "expected"), [
    ("anthropic_call sys usr out.json", "401", "0", 1, "error_type=http status=401"),
    ("anthropic_call sys usr out.json", "200", "0", 1, "error_type=parse status=200"),
    ("anthropic_call sys usr out.json", "", "7", 1, "error_type=transport status=000"),
    ("TICKET=CAB-1; fetch_linear_ticket", "", "7", 0, "error_type=transport status=000"),
])
def test_regression_cab_3106_council_review(tmp_path, call, status, rc, code, expected):
    (tmp_path / "bin").mkdir()
    for name, text in (("curl", FAKE_CURL), ("fake-timeout", 'shift; exec "$@"')):
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{text}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    script = (f'source "{SCRIPTS / "council-review.sh"}"; COUNCIL_TMPDIR="{tmp_path}"; '
              f'TIMEOUT_CMD="{tmp_path / "bin" / "fake-timeout"}"; {call}')
    env = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "FAKE_STATUS": status,
           "FAKE_RC": rc, "FAKE_BODY": HTML, "LINEAR_API_URL": URL,
           **{name: "synthetic" for name in ("ANTHROPIC_API_KEY", "LINEAR_API_KEY")}}
    proc = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert proc.returncode == code
    _check(proc.stderr, expected)
