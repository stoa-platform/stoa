# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for authentication on the published demo route."""

import http.client
import json
import os
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

SCRIPT = Path(__file__).resolve().parents[1] / "demo-smoke-test.sh"
ROUTE = "/apis/example/check"


class Gateway(BaseHTTPRequestHandler):
    def do_POST(self):
        key = self.headers.get("X-Api-Key")
        auth = self.headers.get("Authorization")
        print(json.dumps([self.path, key, auth]), file=sys.stderr)
        case = "key" if key else "bearer" if auth else "missing"
        status = 200 if key == "valid" else json.loads(os.environ["STATUSES"])[case]
        self.send_response_only(status)
        self.send_header("X-Stoa-Request-Id", "req-valid")
        self.end_headers()


if __name__ == "__main__":
    config = [line.split(" = ", 1) for line in sys.stdin if " = " in line]
    opts = {k: json.loads(v) for k, v in config}
    path = urlsplit(opts["url"]).path
    if path.startswith("/apis/"):
        headers = dict(json.loads(v).split(": ", 1) for k, v in config if k == "header")
        client_sock, server_sock = socket.socketpair()
        with client_sock, server_sock:
            client = http.client.HTTPConnection("localhost")
            client.sock = client_sock
            client.request(opts["request"], path, headers=headers)
            Gateway(server_sock, ("localhost", 0), None)
            response = client.getresponse()
            if "dump-header" in opts:
                Path(opts["dump-header"]).write_text(response.headers.as_string())
            print(response.status, end="")
    elif path == "/metrics":
        print('proxy_requests_total{route="example"} 1')
    else:
        body = {
            "drafts": {"api_id": "api"},
            "deployments": {"deployment_id": "d", "lifecycle": {"deployments": [{"id": "d", "gateway_name": "gw"}]}},
            "routes": [{"api_id": "api", "deployment_id": "d"}],
            "applications": {"id": "app"},
            "api": {"api_key": "valid"},
        }.get(path.split("/")[-1], {})
        Path(opts["output"]).write_text(json.dumps(body))
        print(200, end="")


def run_smoke(missing=401, key=401, bearer=401, **settings):
    env = {
        "PATH": os.environ["PATH"], "PYTHON": sys.executable, "STUB": __file__,
        "DEMO_GATEWAY_PATH": ROUTE, "DEMO_ENDPOINT_METHOD": "POST",
        "DEMO_ADMIN_TOKEN": "admin", "GATEWAY_LOG_CMD": "echo req-valid",
        "STATUSES": json.dumps(dict(missing=missing, key=key, bearer=bearer)), **settings,
    }
    launcher = """
command() { if [[ "$1" == curl ]]; then "$PYTHON" -BS "$STUB" <&3 2>&4; else builtin command "$@"; fi; }
source "$0" 4>&2
"""
    return subprocess.run(["bash", "-c", launcher, str(SCRIPT)], env=env, text=True, capture_output=True, timeout=20)


def test_negative_step_passes_when_gateway_requires_auth():
    result = run_smoke(AT="1,2,3,4,5")
    assert result.returncode == 0, result.stdout + result.stderr
    summary = result.stdout.split("Smoke Test — Results")[1]
    assert "[PASS] AT-4b no credential=401, invalid API key=401, invalid bearer=401" in summary
    ids = [line.split()[1] for line in summary.splitlines() if "] AT-" in line]
    assert ids[:8] == ["AT-0", "AT-1", "AT-2", "AT-3", "AT-4", "AT-4b", "AT-5", "AT-5b"]
    assert list(map(json.loads, result.stderr.splitlines())) == [
        [ROUTE, "valid", None], [ROUTE, None, None],
        [ROUTE, "invalid", None], [ROUTE, None, "Bearer invalid"],
    ]


def test_negative_step_fails_when_gateway_accepts_any_call():
    for missing, key, bearer in [(200, 200, 200), (200, 401, 401), (401, 403, 401), (401, 401, 500)]:
        result = run_smoke(missing, key, bearer)
        assert result.returncode == 1, result.stdout
        detail = f"no credential={missing}, invalid API key={key}, invalid bearer={bearer}"
        assert f"[FAIL] AT-4b {detail}" in result.stdout


def test_regression_negative_step_prerequisites():
    unproven = "[FAIL] AT-4b route not proven by AT-4"
    for steps, mode, code, message in [
        ("4b", "none", 1, unproven), ("4,4b", "none", 1, unproven),
        ("4,4b", "all", 0, "[MOCK] AT-4b "),
        ("1", "none", 0, "=== AT-4b  Reject missing or invalid credentials ===\n  (skipped by AT filter)"),
    ]:
        result = run_smoke(AT=steps, MOCK_MODE=mode)
        assert result.returncode == code and message in result.stdout, result.stdout
        assert not result.stderr


def load_tests(loader, tests, pattern):
    from unittest import FunctionTestCase, TestSuite
    return TestSuite(FunctionTestCase(fn) for name, fn in globals().items() if name.startswith("test_"))
