# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""AT-5 depends on a real AT-4 call whose request id is in the gateway logs."""

import http.client
import json
import os
import shlex
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "demo-smoke-test.sh"
REQUEST_ID = "req-at5-proof"
METRICS = b'proxy_requests_total{route="demo"} 1\n'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._serve()

    def do_POST(self):
        # The client may send the body after the headers. Drain it before closing.
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._serve()

    def _serve(self):
        path = self.path.split("?", 1)[0]
        case = os.environ["STUB_AT5_CASE"]
        if path == "/metrics":
            self._send(200, b"\n" if case == "mock" else METRICS)
        elif path == "/apis/demo-api-smoke/get":
            self._send(200, b"{}", json.loads(os.environ["STUB_REQUEST_IDS"]))
        elif path.endswith("/lifecycle/drafts"):
            self._send(201, b'{"api_id":"stub-api"}')
        elif path.endswith("/applications"):
            self._send(201, b'{"id":"stub-app"}')
        elif "/subscribe/" in path:
            self._send(201, b'{"id":"stub-sub","api_key":"REPLACE_ME"}')
        else:
            self._send(200, b"{}")

    def _send(self, status, body, request_ids=()):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for index, value in enumerate(request_ids):
            self.send_header("X-Stoa-Request-Id" if index else "x-STOA-Request-ID", value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def stub_curl():
    # Read the curl config on fd 3 and serve HTTP without a listening port.
    config = [line.split(" = ", 1) for line in sys.stdin if " = " in line]
    options = {key: json.loads(value) for key, value in config}
    path = urlsplit(options["url"]).path
    with HTTPServer(("127.0.0.1", 0), Handler, bind_and_activate=False) as server:
        client_sock, server_sock = socket.socketpair()
        with client_sock, server_sock:
            worker = Thread(
                target=server.process_request, args=(server_sock, ("127.0.0.1", 0)), daemon=True
            )
            worker.start()
            client = http.client.HTTPConnection("localhost")
            client.sock = client_sock
            client.request(options.get("request", "GET"), path, options.get("data"))
            response = client.getresponse()
            body = response.read()
            worker.join()
    if "dump-header" in options:
        Path(options["dump-header"]).write_text(response.headers.as_string())
    if "output" in options:
        Path(options["output"]).write_bytes(body)
    else:
        sys.stdout.buffer.write(body)
    if "write-out" in options:
        print(response.status, end="")


@pytest.fixture
def run_smoke(tmp_path):
    curl = tmp_path / "curl"
    curl.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(__file__)} <&3\n")
    curl.chmod(0o755)
    base = "http://localhost"
    log_file = tmp_path / "gateway.log"
    log_file.write_text("noise\n")

    def run(case, *, log_cmd=None, request_ids=None, logs=None):
        simulated = case in {"mock", "mock_gateway"}
        if request_ids is None:
            request_ids = {"no_request_id": [], "placeholder": ["n/a"]}.get(case, [REQUEST_ID])
        if logs is not None:
            log_file.write_text(logs)
        elif case == "pass":
            log_file.write_text(f"request_id={REQUEST_ID}\n")
        elif case == "other_id":
            log_file.write_text(f"request_id={REQUEST_ID}-other\n")
        elif case == "json":
            log_file.write_text(json.dumps({"fields": {"request_id": REQUEST_ID}}) + "\n")
        elif case == "placeholder":
            log_file.write_text("request_id=n/a\n")
        env = {
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "AT": "4,5" if case in {"at4_fail", "mock"} else "1,3,4,5",
            "API_URL": base,
            "GATEWAY_URL": base,
            "MOCK_BACKEND_URL": base,
            "GATEWAY_METRICS_URL": f"{base}/metrics",
            "OBS_VISIBILITY_CHECK": "off",
            "MOCK_MODE": "all" if simulated else "none",
            "STOA_DISABLE_AUTH": "false",
            "STUB_AT5_CASE": case,
            "STUB_REQUEST_IDS": json.dumps(request_ids),
        }
        if case == "skipped":
            env["AT"] = "5"
        if case == "mock_gateway":
            docker = tmp_path / "docker"
            docker.write_text(
                "#!/bin/sh\n"
                '[ "$*" = "compose -f docker-compose.yml -f docker-compose.demo.yml '
                '--profile demo logs stoa-gateway" ] || exit 2\n'
                'cat "$STUB_LOG_FILE"\n'
            )
            docker.chmod(0o755)
            env["STUB_LOG_FILE"] = str(log_file)
        elif case != "compose_logs" and log_cmd is None:
            log_cmd = "compose-recent"
            docker = tmp_path / "docker"
            if not docker.exists():
                docker.write_text(
                    "#!/bin/sh\n"
                    '[ "$#" -eq 12 ] && [ "$*" = "compose -f docker-compose.yml -f '
                    "docker-compose.demo.yml --profile demo logs --no-log-prefix "
                    '--tail 200 stoa-gateway" ] || exit 2\n'
                    '[ "$STUB_AT5_CASE" != unavailable ] || exit 9\n'
                    'cat "$STUB_LOG_FILE"\n'
                )
                docker.chmod(0o755)
            env["STUB_LOG_FILE"] = str(log_file)
        if log_cmd is not None:
            env["GATEWAY_LOG_CMD"] = log_cmd
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    return run


@pytest.mark.parametrize(
    ("case", "exit_code", "present", "absent"),
    [
        ("at4_fail", 1, ("[FAIL] AT-4", "[FAIL] AT-5", "depends on AT-4"), ("[PASS] AT-5",)),
        ("skipped", 1, ("[FAIL] AT-5", "depends on AT-4"), ("[PASS] AT-5",)),
        ("no_request_id", 1, ("[FAIL] AT-4", "no request ID"), ("request_id=n/a",)),
        ("placeholder", 1, ("[FAIL] AT-4", "depends on AT-4"), ("[PASS] AT-5",)),
        (
            "unavailable",
            1,
            ("[PASS] AT-4", "[FAIL] AT-5 gateway log source unavailable\n"),
            ("(exit 9)",),
        ),
        ("other_id", 1, ("[PASS] AT-4", "[FAIL] AT-5", "request id not found"), ()),
        ("log_miss", 1, ("[PASS] AT-4", "[FAIL] AT-5", "request id not found"), ("no-log-check",)),
        ("json", 0, ("[PASS] AT-4", "[PASS] AT-5"), ("no-log-check",)),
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


@pytest.mark.parametrize("log_cmd", [None, ""], ids=["unset", "empty"])
def test_at5_uses_demo_compose_logs_by_default(run_smoke, tmp_path, log_cmd):
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        '[ "$#" -eq 10 ] && [ "$*" = "compose -f docker-compose.yml -f docker-compose.demo.yml '
        '--profile demo logs --no-log-prefix stoa-gateway" ] || exit 1\n'
        f"printf '%s\\n' 'request_id={REQUEST_ID}'\n"
    )
    docker.chmod(0o755)

    result = run_smoke("compose_logs", log_cmd=log_cmd)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "[PASS] AT-4" in result.stdout
    assert "[PASS] AT-5" in result.stdout
    assert "request_id matched in docker logs" in result.stdout


if __name__ == "__main__":
    stub_curl()
