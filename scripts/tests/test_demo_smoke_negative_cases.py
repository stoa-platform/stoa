# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise the real smoke script and curl over a private Unix socket."""

import os
import re
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import UnixStreamServer
from threading import Thread
from urllib.parse import urlsplit

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "demo-smoke-test.sh"


class Gateway(BaseHTTPRequestHandler):
    def do_GET(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        status = 200
        body = {
            "drafts": b'{"api_id":"api"}',
            "deployments": b'{"deployment_id":"d","lifecycle":{"deployments":[{"id":"d","gateway_name":"gw"}]}}',
            "routes": b'[{"deployment_id":"d","api_id":"api"}]',
            "applications": b'{"id":"app"}',
            "api": b'{"id":"sub","api_key":"fixture"}',
            "metrics": b'proxy_requests_total{route="example"} 1\n',
        }.get(urlsplit(self.path).path.rsplit("/", 1)[-1], b"{}")
        if self.path == "/apis/example/read" and self.command == "POST":
            key, auth = self.headers.get("X-Api-Key"), self.headers.get("Authorization")
            self.server.calls.append((key, auth))
            if key != "fixture":
                anonymous, invalid_key, invalid_bearer = self.server.codes
                status = invalid_bearer if auth else invalid_key if key else anonymous
        self.send_response_only(status)
        self.send_header("X-Stoa-Request-Id", "stub-request")
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET


@pytest.fixture
def run_smoke(tmp_path, monkeypatch):
    # A relative socket name also works under long macOS temporary paths.
    monkeypatch.chdir(tmp_path)
    curl = tmp_path / "curl"
    curl.write_text('#!/bin/sh\nexec "$REAL_CURL" -q --unix-socket demo.sock "$@"\n')
    curl.chmod(0o755)
    env = {
        "REAL_CURL": shutil.which("curl"),
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "AT": "1,2,3,4,4b,5",  # REST only. Live MCP requires a published UAC contract.
        "DEMO_GATEWAY_PATH": "/apis/example/read",
        "DEMO_ENDPOINT_METHOD": "POST",
        "ROUTE_SYNC_GRACE_SECS": "1",
        "GATEWAY_LOG_CMD": "echo stub-request",
        "DEMO_ADMIN_TOKEN": "stub-admin",
    }
    with UnixStreamServer("demo.sock", Gateway) as server:
        def run(codes=(401, 401, 401), **settings):
            server.codes, server.calls = codes, []
            result = subprocess.run(
                ["bash", SCRIPT], env=env | settings, text=True, capture_output=True, timeout=15
            )
            return result, server.calls

        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield run
        finally:
            server.shutdown()
            worker.join()


def test_negative_step_passes_when_gateway_requires_auth(run_smoke):
    result, calls = run_smoke()
    assert result.returncode == 0, result.stdout + result.stderr
    report = result.stdout.split("Smoke Test — Results")[1]
    assert re.findall(r"\] AT-(\d+b?) ", report) == ["0", "1", "2", "3", "4", "4b", "5", "5b"]
    assert "[PASS] AT-4b no-credential=401 invalid-api-key=401 invalid-bearer=401" in report
    valid, anonymous, key, bearer = calls
    assert valid == ("fixture", None) and anonymous == (None, None)
    assert key[0] and key[0] != valid[0] and key[1] is None
    assert bearer[0] is None and re.fullmatch(r"Bearer \S+", bearer[1]) and bearer[1] != "Bearer stub-admin"


def test_regression_workflow_rest_filter_runs_negative_checks(run_smoke):
    result, calls = run_smoke(AT="1,2,3,4,5")
    assert result.returncode == 0
    assert "skipped by AT filter" not in result.stdout
    assert "[PASS] AT-4b" in result.stdout and len(calls) == 4


def test_negative_step_fails_when_gateway_accepts_any_call(run_smoke):
    result, _ = run_smoke((200, 200, 200))
    assert result.returncode == 1
    assert "[FAIL] AT-4b no-credential=200 invalid-api-key=200 invalid-bearer=200" in result.stdout


def test_regression_negative_step_prerequisites(run_smoke):
    result, calls = run_smoke(AT="4b")
    assert result.returncode == 1 and "[FAIL] AT-4b depends on AT-4" in result.stdout and not calls
    result, calls = run_smoke(AT="", MOCK_MODE="all", DRY_RUN_CONTRACT="1")
    assert result.returncode == 0 and "[MOCK] AT-4b" in result.stdout and not calls
    assert "[MOCK] AT-MCP" in result.stdout


@pytest.mark.parametrize("mode", ["none", "all"])
@pytest.mark.parametrize("codes", [(200, 401, 401), (401, 403, 401), (401, 401, 500)])
def test_negative_step_requires_each_401_after_real_call(run_smoke, mode, codes):
    result, _ = run_smoke(codes, AT="1,3,4,4b", MOCK_MODE=mode)
    assert result.returncode == 1 and "[FAIL] AT-4b" in result.stdout, result.stdout
