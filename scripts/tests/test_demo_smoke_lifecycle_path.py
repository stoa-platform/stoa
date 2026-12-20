# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise the lifecycle requests with real curl confined to a local HTTP stub."""

import json
import os
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import UnixStreamServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "demo-smoke-test.sh"
APIS = "/v1/tenants/demo/apis"
DRAFTS = f"{APIS}/lifecycle/drafts"
INVENTORY = "/v1/admin/gateways"
ROUTES = "/v1/internal/gateways/routes"


@pytest.fixture
def smoke(tmp_path, monkeypatch):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def respond(self):
            url = urlsplit(self.path)
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            key = (self.command, url.path)
            query = parse_qs(url.query)
            requests.append((key, query, json.loads(data or b"null"), self.headers))
            status, body = responses.get(key, (404, {}))
            if url.path == INVENTORY:
                page = int(query["page"][0])
                if gateways[page - 1] is None:
                    status = 503
                body = {
                    "page": page,
                    "page_size": 1,
                    "total": len(gateways),
                    "items": gateways[page - 1 : page],
                }
            self.send_response_only(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        do_GET = do_POST = respond

    monkeypatch.chdir(tmp_path)
    curl = tmp_path / "curl"
    curl.write_text('#!/bin/sh\nexec "$REAL_CURL" -q --unix-socket smoke.sock "$@"\n')
    curl.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "REAL_CURL": shutil.which("curl"),
        "AT": "1,2",
        "GATEWAY_ID": "selected",
        "ROUTE_SYNC_GRACE_SECS": "1",
    }
    responses = {("GET", path): (200, {}) for path in ("/health", "/ping", INVENTORY)}
    gateways = [{"id": str(uuid4()), "name": "selected"}]

    def run(**settings):
        return subprocess.run(
            ["bash", SCRIPT], env=env | settings, text=True, capture_output=True, timeout=15
        )

    with UnixStreamServer("smoke.sock", Handler) as server:
        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield run, requests, responses, gateways
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("scenario", ["present", "missing", "stale", "replay"])
def test_lifecycle_route(smoke, scenario):
    run, requests, responses, gateways = smoke
    gateways.append({"id": str(uuid4()), "name": "other"})
    replay = scenario == "replay"
    api_id = "demo-api-smoke" if replay else "assigned-api"
    state = {"api_id": api_id, "api_name": "demo-api-smoke", "version": "1.0.0"}
    lifecycle = f"{APIS}/{api_id}/lifecycle"
    deploy = f"{lifecycle}/deployments"
    deployment = {"id": str(uuid4()), "gateway_name": "selected"}
    route = {
        "id": str(uuid4()),
        "tenant_id": "demo",
        "api_id": api_id,
        "require_auth": True,
        "deployment_id": "previous" if scenario == "stale" else deployment["id"],
    }
    responses["POST", DRAFTS] = (409, {}) if replay else (201, state)
    responses["GET", lifecycle] = (200, state)
    responses["POST", f"{lifecycle}/validate"] = (200, {})
    responses["POST", deploy] = (
        200,
        {
            "deployment_id": deployment["id"],
            "lifecycle": {"deployments": [deployment]},
        },
    )
    responses["GET", ROUTES] = (200, [] if scenario == "missing" else [route])

    result = run(DEMO_MODE_HEADER="true") if replay else run()
    expected = [("POST", DRAFTS)]
    if replay:
        expected.append(("GET", lifecycle))
    expected.append(("POST", f"{lifecycle}/validate"))
    expected.extend([("GET", INVENTORY)] * len(gateways))
    expected.extend([("POST", deploy), ("GET", ROUTES)])
    calls = [r for r in requests if r[0][1].startswith("/v1/")]
    assert [r[0] for r in calls] == expected, result.stdout
    if replay:
        assert all(r[3].get("X-Demo-Mode") == "true" for r in calls)
    else:
        assert all("X-Demo-Mode" not in r[3] for r in requests)
    draft = calls[0][2]
    assert draft["name"] == draft["display_name"] == state["api_name"]
    assert draft["version"] == state["version"] and draft["backend_url"]
    paths = draft["openapi_spec"]["paths"]
    assert list(paths) == ["/get"] and list(paths["/get"]) == ["get"]
    assert calls[-2][2] == {"environment": "dev", "gateway_instance_id": gateways[0]["id"]}
    assert calls[-1][1] == {"gateway_name": ["selected"]}
    assert "[PASS] AT-1" in result.stdout and "[MOCK]" not in result.stdout
    if scenario in {"missing", "stale"}:
        assert result.returncode == 1 and "[FAIL] AT-2 route not synced" in result.stdout
    else:
        assert result.returncode == 0 and "[PASS] AT-2" in result.stdout


@pytest.mark.parametrize(
    ("first", "second", "reason"),
    [
        ("other", "another", "multiple gateways in dev; set GATEWAY_ID"),
        ("selected", "selected", "multiple enabled gateways named selected"),
        ("selected", None, "incomplete gateway inventory"),
    ],
)
def test_unresolved_gateways_across_pages(smoke, first, second, reason):
    run, requests, responses, gateways = smoke
    gateways[0]["name"] = first
    gateways.append({"id": str(uuid4()), "name": second} if second else None)
    responses["POST", DRAFTS] = (201, {"api_id": "assigned-api"})
    responses["POST", f"{APIS}/assigned-api/lifecycle/validate"] = (200, {})
    result = run()
    assert result.returncode == 1 and f"[FAIL] AT-2 {reason}" in result.stdout
    assert not any(key[1].endswith("/deployments") for key, *_ in requests)
