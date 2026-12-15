# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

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
COMPOSE_DIR = SCRIPT.parents[1] / "deploy" / "docker-compose"
REQUEST_ID = "stub-request-id"


class SmokeHandler(BaseHTTPRequestHandler):
    def respond(self):
        status, body = {
            "/health": (200, b"{}"),
            "/ping": (200, b"{}"),
            "/v1/tenants/demo/apis/lifecycle/drafts": (201, b'{"api_id":"stub-api"}'),
            "/v1/tenants/demo/apis/stub-api/lifecycle/validate": (200, b"{}"),
            "/v1/tenants/demo/applications": (201, b'{"id":"stub-app"}'),
            "/v1/tenants/demo/applications/stub-app/subscribe/stub-api": (
                201,
                b'{"api_key":"REPLACE_ME"}',
            ),
            "/apis/demo-api-smoke/get": (200, b"{}"),
            "/metrics": (200, b'proxy_requests_total{route="demo"} 1\n'),
        }.get(self.path, (404, b"{}"))
        self.send_response(status)
        if self.path == "/apis/demo-api-smoke/get":
            self.send_header("x-stoa-request-id", REQUEST_ID)
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = respond

    def log_message(self, *_args):
        pass


def stub_curl():
    # Read the secret-input helper's curl config on fd 3, as in the lifecycle test.
    config = [line.split(" = ", 1) for line in sys.stdin if " = " in line]
    options = {key: json.loads(value) for key, value in config}
    path = urlsplit(options["url"]).path
    # Serve real HTTP over a local socket pair so the test needs no listening port.
    with HTTPServer(("127.0.0.1", 0), SmokeHandler, bind_and_activate=False) as server:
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
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}"}

    def run(at, *args, **overrides):
        settings = env | {"AT": at} | overrides
        return subprocess.run(
            [
                "env",
                "-i",
                *(f"{key}={value}" for key, value in settings.items()),
                "bash",
                str(SCRIPT),
                *args,
            ],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    return run


@pytest.mark.parametrize(
    ("flags", "tenant", "exit_code", "step", "skip_reason"),
    [
        (("--no-observability-ui",), "demo", 0, "[PASS] AT-1", "OBS_VISIBILITY_CHECK=off"),
        ((), "demo", 0, "[PASS] AT-1", "GRAFANA_PASSWORD is empty"),
        (("--no-observability-ui",), "missing", 1, "[FAIL] AT-1", "OBS_VISIBILITY_CHECK=off"),
    ],
)
def test_real_mode_without_grafana_password(run_smoke, flags, tenant, exit_code, step, skip_reason):
    result = run_smoke("1", *flags, TENANT_ID=tenant)
    assert result.returncode == exit_code, result.stdout + result.stderr
    assert "MOCK_MODE=none" in result.stdout
    assert step in result.stdout
    assert f"[INFO] AT-5b skipped ({skip_reason})" in result.stdout


def test_gateway_logs_use_compose_service(run_smoke, tmp_path):
    shim = tmp_path / "docker"
    trace = tmp_path / "docker.args"
    shim.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$PWD" "$COMPOSE_PROJECT_NAME" "$@" >> {shlex.quote(str(trace))}\n'
        f"printf '%s\\n' 'request_id={REQUEST_ID}'\n"
    )
    shim.chmod(0o755)
    result = run_smoke(
        "1,3,4,5",
        "--no-observability-ui",
        COMPOSE_PROJECT_NAME="another-demo",
        GRAFANA_PASSWORD="unused",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "request_id matched in docker logs" in result.stdout
    assert trace.read_text().splitlines() == [
        str(COMPOSE_DIR),
        "another-demo",
        "compose",
        "-f",
        "docker-compose.yml",
        "-f",
        "docker-compose.demo.yml",
        "--profile",
        "demo",
        "logs",
        "--no-log-prefix",
        "stoa-gateway",
    ]


def test_no_direct_container_commands():
    result = subprocess.run(
        [
            "grep",
            "-En",
            r"docker[[:space:]]+(container[[:space:]]+)?(logs|exec)[[:space:]]",
            str(SCRIPT),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr


if __name__ == "__main__":
    stub_curl()
