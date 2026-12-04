# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "demo-smoke-test.sh"
ADMIN_TOKEN = "stub-token"
APIS = "/v1/tenants/demo/apis"
DRAFT = f"{APIS}/lifecycle/drafts"


@pytest.mark.parametrize(
    ("scenario", "exit_code", "detail"),
    [
        ("real", 0, "[PASS] AT-1 API_ID=created-api"),
        ("resume", 0, "[PASS] AT-1 API_ID=demo-api-smoke"),
        ("wrong-name", 1, "lifecycle lookup for demo-api-smoke returned an unexpected ID, name or version"),
        ("wrong-version", 1, "lifecycle lookup for demo-api-smoke returned an unexpected ID, name or version"),
        ("demo", 0, "[PASS] AT-1 API_ID=created-api"),
        ("no-token", 1, "[FAIL] AT-1 draft HTTP=401"),
        ("legacy", 1, "has no OpenAPI spec. Recreate the legacy smoke API"),
        ("ready-spec-changed", 1, "Check its lifecycle state and return it to draft if its spec changed"),
        ("validate-mock", 0, "[MOCK] AT-1 validate HTTP=422, mocked API_ID=mock-api-id-00000000"),
    ],
)
def test_regression_demo_smoke_lifecycle_path(scenario, exit_code, detail):
    conflict = scenario in {"resume", "wrong-name", "wrong-version", "legacy", "ready-spec-changed"}
    demo = scenario == "demo"
    name = "  --- Demo\u00a0--AP\u0130\u001c Smo\u212ae --  " if conflict else "demo-httpbin"
    api_id = "demo-api-smoke" if conflict else "created-api"
    lookup = f"{APIS}/{api_id}/lifecycle"
    validate = f"{lookup}/validate"
    state = {
        "api_id": api_id,
        "api_name": "demo-api-smoke" if scenario == "wrong-name" else name.strip(),
        "version": "2.0.0" if scenario == "wrong-version" else "1.0.0",
    }
    validation = (200, {})
    if scenario in {"legacy", "validate-mock"}:
        validation = (422, {"detail": {"code": "openapi_spec_missing", "message": "OpenAPI spec is required"}})
    elif scenario == "ready-spec-changed":
        validation = (409, {"detail": "Ready API spec changed; return the API to draft before validating again"})
    responses = {
        ("GET", "/health"): (200, {}),
        ("GET", "/ping"): (200, {}),
        ("POST", DRAFT): (409, {}) if conflict else (201, state),
        ("GET", lookup): (200, state),
        ("POST", validate): validation,
    }
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            route = (self.command, self.path)
            status, response = responses.get(route, (404, {}))
            if self.path.startswith("/v1/"):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                requests.append((route, json.loads(body) if body else None, self.headers))
                demo_bypass = scenario in {"demo", "no-token"} and self.headers.get("X-Demo-Mode") == "true"
                if self.headers.get("Authorization") != f"Bearer {ADMIN_TOKEN}" and not demo_bypass:
                    status, response = 401, {"detail": "Not authenticated"}
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

        do_POST = do_GET

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        env = {"PATH": os.environ["PATH"], "AT": "1", "GRAFANA_PASSWORD": "unused"}
        env.update(API_URL=url, GATEWAY_URL=url, MOCK_BACKEND_URL=url, DEMO_API_NAME=name if conflict else "ignored")
        if not conflict:
            env["DEMO_UAC_CONTRACT"] = "specs/uac/demo-httpbin.uac.json"
            env["DEMO_ENDPOINT_PATH"] = "/ignored-by-contract"
            env["MOCK_BACKEND_UPSTREAM_URL"] = "http://ignored-by-contract"
        if demo:
            env["DEMO_MODE_HEADER"] = "true"
        elif scenario != "no-token":
            env["DEMO_ADMIN_TOKEN"] = ADMIN_TOKEN
        if scenario == "validate-mock":
            env["MOCK_MODE"] = "all"
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, timeout=15, env=env)
        finally:
            server.shutdown()
            thread.join()

    expected_routes = [("POST", DRAFT)]
    if conflict:
        expected_routes.append(("GET", lookup))
    if scenario not in {"no-token", "wrong-name", "wrong-version"}:
        expected_routes.append(("POST", validate))
    assert [route for route, _, _ in requests] == expected_routes, result.stdout
    assert all(headers.get("X-Demo-Mode") == ("true" if demo else None) for _, _, headers in requests)
    assert result.returncode == exit_code, result.stdout
    assert detail in result.stdout
    assert ("[MOCK]" in result.stdout) == (scenario == "validate-mock")

    draft = requests[0][1]
    assert draft["name"] == draft["display_name"] == name
    assert draft["version"] == "1.0.0"
    assert draft["backend_url"] == "http://mock-backend:9090"
    paths = draft["openapi_spec"]["paths"]
    assert {path: list(item) for path, item in paths.items()} == {"/get": ["get"]}
    assert paths["/get"]["get"]["operationId"] == ("demo_get" if conflict else "demo_httpbin_get")
