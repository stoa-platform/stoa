# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""AT-5 depends on a real AT-4 call whose request id is in the gateway logs."""

import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "demo-smoke-test.sh"
REQUEST_ID = "req-at5-proof"
METRICS = b'proxy_requests_total{route="demo"} 1\n'


class Handler(BaseHTTPRequestHandler):
    request_id = REQUEST_ID
    with_metrics = True

    def do_GET(self):
        self._serve()

    def do_POST(self):
        self._serve()

    def _serve(self):
        path = self.path.split("?", 1)[0]
        if path == "/metrics":
            self._send(200, METRICS if self.with_metrics else b"\n")
        elif path == "/apis/demo-api-smoke/get":
            self._send(200, b"{}", self.request_id)
        elif path.endswith("/lifecycle/drafts"):
            self._send(201, b'{"api_id":"stub-api"}')
        elif path.endswith("/applications"):
            self._send(201, b'{"id":"stub-app"}')
        elif "/subscribe/" in path:
            self._send(201, b'{"id":"stub-sub","api_key":"stoa_test_key"}')
        else:
            self._send(200, b"{}")

    def _send(self, status, body, request_id=None):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if request_id:
            self.send_header("X-Stoa-Request-Id", request_id)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def run_smoke(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    log_file = tmp_path / "gateway.log"
    log_file.write_text("noise\n")

    def run(case):
        simulated = case == "mock"
        Handler.request_id = "" if case == "no_request_id" else REQUEST_ID
        Handler.with_metrics = not simulated
        if case == "pass":
            log_file.write_text(f"request_id={REQUEST_ID}\n")
        env = os.environ.copy()
        env.update(
            {
                "AT": "4,5" if case in {"at4_fail", "mock"} else "1,3,4,5",
                "API_URL": base,
                "GATEWAY_URL": base,
                "MOCK_BACKEND_URL": base,
                "GATEWAY_METRICS_URL": f"{base}/metrics",
                "OBS_VISIBILITY_CHECK": "off",
                "GATEWAY_LOG_CMD": "false" if simulated else f"cat {log_file}",
                "MOCK_MODE": "all" if simulated else "none",
            }
        )
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    yield run
    server.shutdown()


@pytest.mark.parametrize(
    ("case", "exit_code", "present", "absent"),
    [
        ("at4_fail", 1, ("[FAIL] AT-4", "[FAIL] AT-5", "depends on AT-4"), ("[PASS] AT-5",)),
        ("no_request_id", 1, ("[FAIL] AT-4", "no request ID"), ("request_id=n/a",)),
        ("log_miss", 1, ("[PASS] AT-4", "[FAIL] AT-5", "request id not found"), ("no-log-check",)),
        ("pass", 0, ("[PASS] AT-4", REQUEST_ID, "[PASS] AT-5"), ("no-log-check",)),
        ("mock", 0, ("[MOCK] AT-4", "[MOCK] AT-5", "MOCK_PASS"), ("[FAIL] AT-5",)),
    ],
)
def test_at5_depends_on_at4_and_logged_request_id(run_smoke, case, exit_code, present, absent):
    result = run_smoke(case)
    assert result.returncode == exit_code, result.stdout + result.stderr
    for snippet in present:
        assert snippet in result.stdout, result.stdout
    for snippet in absent:
        assert snippet not in result.stdout, result.stdout
