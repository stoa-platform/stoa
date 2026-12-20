# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "demo-smoke-test.sh"
ADMIN_TOKEN = "stub-token"
GATEWAY_INSTANCE_ID = "b51ee158-4a05-4fe9-9b57-9fbe003aa17f"
DEPLOYMENT_ID = "08ec11cc-7bae-4b6b-bf77-f6acc5180732"
GATEWAY_NAME = "registered gateway+dev"
REQUESTED_GATEWAY = "requested-gateway"
ROUTES = "/v1/internal/gateways/routes?gateway_name=registered+gateway%2Bdev"

# Read the secret-input helper's curl config without opening a socket.
CURL_STUB = """
import json
import os
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit

config = [line.split(" = ", 1) for line in sys.stdin if " = " in line]
options = {key: json.loads(value) for key, value in config}
method = options.get("request", "GET")
url = urlsplit(options["url"])
query = urlencode(sorted(parse_qsl(url.query)))
path = url.path + ("?" + query if query else "")
body = json.loads(options.get("data", "null"))
headers = dict(json.loads(value).split(": ", 1) for key, value in config if key == "header")
status, response = json.loads(os.environ["STUB_RESPONSES"]).get(f"{method} {path}", (404, {}))
if url.path.startswith("/v1/"):
    print(json.dumps([[method, path], body, headers]), file=sys.stderr)
    demo_bypass = os.environ["STUB_DEMO_BYPASS"] == "true" and headers.get("X-Demo-Mode") == "true"
    if headers.get("Authorization") != os.environ["STUB_AUTHORIZATION"] and not demo_bypass:
        status, response = 401, {"detail": "Not authenticated"}
with open(options["output"], "w") as output:
    json.dump(response, output)
print(status, end="")
"""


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
        ("explicit", 0, f"[PASS] AT-2 DEPLOYMENT_ID={DEPLOYMENT_ID}"),
        ("inferred", 0, f"[PASS] AT-2 DEPLOYMENT_ID={DEPLOYMENT_ID}"),
        ("ambiguous", 1, "multiple gateways in dev; set GATEWAY_ID to a matching name"),
        ("duplicate", 1, f"multiple enabled gateways named {REQUESTED_GATEWAY}"),
        ("missing", 1, "[FAIL] AT-2 route not synced"),
        ("stale", 1, "[FAIL] AT-2 route not synced"),
        ("wrong-tenant", 1, "[FAIL] AT-2 route not synced"),
        ("missing-auth", 1, "[FAIL] AT-2 expected require_auth=true"),
        ("public", 1, "[FAIL] AT-2 expected require_auth=true"),
        ("bad-id", 1, "[FAIL] AT-2 invalid catalog UUID"),
        ("wrong-api", 1, "[FAIL] AT-2 route not synced"),
        ("no-gateway", 1, f"no gateway name for deployment {DEPLOYMENT_ID}"),
    ],
)
def test_regression_demo_smoke_lifecycle_path(scenario, exit_code, detail):
    conflict = scenario in {"resume", "wrong-name", "wrong-version", "legacy", "ready-spec-changed"}
    demo = scenario == "demo"
    tenant_id = "demo" if conflict else "demo-tenant"
    apis = f"/v1/tenants/{tenant_id}/apis"
    draft_path = f"{apis}/lifecycle/drafts"
    name = "  --- Demo\u00a0--AP\u0130\u001c Smo\u212ae --  " if conflict else "demo-httpbin"
    api_id = "demo-api-smoke" if conflict else "created-api"
    lookup = f"{apis}/{api_id}/lifecycle"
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
        ("POST", draft_path): (409, {}) if conflict else (201, state),
        ("GET", lookup): (200, state),
        ("POST", validate): validation,
    }
    at2 = scenario in {
        "explicit", "inferred", "ambiguous", "duplicate", "missing", "stale", "wrong-api", "no-gateway",
        "wrong-tenant", "missing-auth", "public", "bad-id",
    }
    deploy = f"{lookup}/deployments"
    at2_responses = {}
    if at2:
        selected = {"id": GATEWAY_INSTANCE_ID, "name": REQUESTED_GATEWAY, "enabled": True}
        other = {"id": "other-id", "name": GATEWAY_NAME, "enabled": True}
        first_page = [other] + [{"enabled": False}] * 99
        pages = {
            "explicit": [first_page, [selected]],
            "ambiguous": [first_page, [{**selected, "name": "second-gateway"}]],
            "inferred": [[other]],
            "duplicate": [[selected, {**selected, "id": other["id"]}]],
        }.get(scenario, [[selected]])
        for page, items in enumerate(pages, 1):
            inventory = (
                f"/v1/admin/gateways?environment=dev&page={page}&page_size=100&tenant_id={tenant_id}"
            )
            at2_responses["GET", inventory] = (
                200, {"items": items, "page": page, "page_size": 100, "total": sum(map(len, pages))},
            )
    if at2 and scenario not in {"ambiguous", "duplicate"}:
        current = {"id": DEPLOYMENT_ID, "gateway_name": None if scenario == "no-gateway" else GATEWAY_NAME}
        older = {"id": "older-deployment", "gateway_name": "old-gateway"}
        at2_responses["POST", deploy] = (200, {"deployment_id": DEPLOYMENT_ID, "lifecycle": {"deployments": [older, current]}})
        if scenario != "no-gateway":
            route = {
                "id": api_id if scenario == "bad-id" else "7e952dff-8688-4029-bdc3-13c73304d851",
                "tenant_id": "other" if scenario == "wrong-tenant" else tenant_id,
                "require_auth": scenario != "public",
                "api_id": "unrelated-api" if scenario == "wrong-api" else api_id,
                "deployment_id": older["id"] if scenario == "stale" else DEPLOYMENT_ID,
            }
            if scenario == "missing-auth":
                del route["require_auth"]
            at2_responses["GET", ROUTES] = (200, [] if scenario == "missing" else [route])

    env = {
        "PATH": os.environ["PATH"], "AT": "1,2" if at2 else "1", "GRAFANA_PASSWORD": "unused",
        "OBS_VISIBILITY_CHECK": "off", "ROUTE_SYNC_GRACE_SECS": "1", "GATEWAY_ID": REQUESTED_GATEWAY,
        "DEMO_API_NAME": name if conflict else "ignored",
        "STUB_PYTHON": sys.executable, "STUB_CURL": CURL_STUB, "STUB_AUTHORIZATION": f"Bearer {ADMIN_TOKEN}",
        "STUB_DEMO_BYPASS": "true" if scenario in {"demo", "no-token"} else "false",
        "STUB_RESPONSES": json.dumps({f"{m} {p}": result for (m, p), result in (responses | at2_responses).items()}),
    }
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
    # Read curl's config on fd 3 and keep traces on fd 4 past stderr redirection.
    launcher = """
command() {
    [[ "$1" == curl ]] || { builtin command "$@"; return; }
    "$STUB_PYTHON" -c "$STUB_CURL" <&3 2>&4
}
source "$0" 4>&2
"""
    result = subprocess.run(["bash", "-c", launcher, str(SCRIPT)], capture_output=True, text=True, timeout=15, env=env)
    requests = [(tuple(route), body, headers) for route, body, headers in map(json.loads, result.stderr.splitlines())]

    expected_routes = [("POST", draft_path)]
    if conflict:
        expected_routes.append(("GET", lookup))
    if scenario not in {"no-token", "wrong-name", "wrong-version"}:
        expected_routes.append(("POST", validate))
    expected_routes.extend(at2_responses)
    assert [route for route, _, _ in requests] == expected_routes, result.stdout
    assert all(headers.get("X-Demo-Mode") == ("true" if demo else None) for _, _, headers in requests)
    assert result.returncode == exit_code, result.stdout
    assert detail in result.stdout
    assert ("[MOCK]" in result.stdout) == (scenario == "validate-mock")
    if ("POST", deploy) in expected_routes:
        expected_body = {"environment": "dev"}
        if scenario != "inferred":
            expected_body["gateway_instance_id"] = GATEWAY_INSTANCE_ID
        assert requests[expected_routes.index(("POST", deploy))][1] == expected_body

    draft = requests[0][1]
    assert draft["name"] == draft["display_name"] == name
    assert draft["version"] == "1.0.0"
    assert draft["backend_url"] == "http://mock-backend:9090"
    paths = draft["openapi_spec"]["paths"]
    assert {path: list(item) for path, item in paths.items()} == {"/get": ["get"]}
    assert paths["/get"]["get"]["operationId"] == ("demo_get" if conflict else "demo_httpbin_get")
