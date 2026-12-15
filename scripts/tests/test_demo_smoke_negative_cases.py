# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise the real smoke script and curl over a private Unix socket."""

import json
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
CATALOG_ID = "7e952dff-8688-4029-bdc3-13c73304d851"


class Gateway(BaseHTTPRequestHandler):
    def _handle(self):
        payload = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        status = 200
        body = {
            "drafts": b'{"api_id":"api"}',
            "deployments": b'{"deployment_id":"d","lifecycle":{"deployments":[{"id":"d","gateway_name":"gw"}]}}',
            "routes": json.dumps([{
                "id": CATALOG_ID, "deployment_id": "d", "api_id": "api", "tenant_id": "demo", "require_auth": True,
            }]).encode(),
            "applications": b'{"id":"app"}',
            "metrics": b'proxy_requests_total{route="example"} 1\n',
        }.get(urlsplit(self.path).path.rsplit("/", 1)[-1], b"{}")
        if "/subscribe/" in self.path:
            self.server.subscriptions.append(self.path.rsplit("/", 1)[-1])
            if self.server.fallback:
                status = 404
            else:
                body = b'{"id":"sub","api_key":"fixture"}'
        elif self.path == "/v1/subscriptions":
            self.server.subscriptions.append(json.loads(payload)["api_id"])
            body = b'{"id":"sub","api_key":"fixture"}'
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

    do_GET = do_POST = _handle


@pytest.fixture
def run_smoke(tmp_path, monkeypatch):
    # A relative socket name also works under long macOS temporary paths.
    monkeypatch.chdir(tmp_path)
    curl = tmp_path / "curl"
    curl.write_text('#!/bin/sh\nexec "$REAL_CURL" -q --unix-socket demo.sock "$@"\n')
    curl.chmod(0o755)
    docker = tmp_path / "docker"
    docker.write_text("#!/bin/sh\necho request_id=stub-request\n")
    docker.chmod(0o755)
    env = {
        "REAL_CURL": shutil.which("curl"),
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "AT": "1,2,3,4,5",  # The real demo workflow selects the complete REST scenario.
        "DEMO_GATEWAY_PATH": "/apis/example/read",
        "DEMO_ENDPOINT_METHOD": "POST",
        "ROUTE_SYNC_GRACE_SECS": "1",
        "GATEWAY_LOG_CMD": "compose-recent",
        "DEMO_ADMIN_TOKEN": "stub-admin",
    }
    with UnixStreamServer("demo.sock", Gateway) as server:
        def run(codes=(401, 401, 401), fallback=False, **settings):
            server.fallback, server.subscriptions = fallback, []
            server.codes, server.calls = codes, []
            result = subprocess.run(
                ["bash", SCRIPT], env=env | settings, text=True, capture_output=True, timeout=15
            )
            run.subscriptions = server.subscriptions
            return result, server.calls

        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield run
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("fallback", [False, True])
def test_negative_step_passes_when_gateway_requires_auth(run_smoke, fallback):
    result, calls = run_smoke(fallback=fallback)
    assert run_smoke.subscriptions == [CATALOG_ID] * (2 if fallback else 1)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "skipped by AT filter" not in result.stdout
    report = result.stdout.split("Smoke Test — Results")[1]
    assert re.findall(r"\] AT-(\d+b?) ", report) == ["0", "1", "2", "3", "4", "4b", "5", "5b"]
    assert "[PASS] AT-4b no-credential=401 invalid-api-key=401 invalid-bearer=401" in report
    valid, anonymous, key, bearer = calls
    assert valid == ("fixture", None) and anonymous == (None, None)
    assert key[0] and key[0] != valid[0] and key[1] is None
    assert bearer[0] is None and re.fullmatch(r"Bearer \S+", bearer[1]) and bearer[1] != "Bearer stub-admin"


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
