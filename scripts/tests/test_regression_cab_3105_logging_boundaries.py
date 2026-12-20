# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Scripts report step, state and return code, never values or bodies (CAB-3105).

A fake ``curl`` on PATH returns synthetic bodies carrying a sentinel and ``openssl``
yields a known seed. No network or remote command runs.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
FILES = (
    "ops/rotate-secrets.sh demo/mtls-demo-commands.sh demo/reset-demo.sh setup-keycloak-totp.sh "
    "traffic/arena/run-arena-enterprise.sh traffic/arena/run-arena-verify.sh "
    "e2e/test-deploy-single-path.sh team-coca-test-suite.sh demo/smoke-test-production.sh"
).split()
SENTINEL = "SYNTH-SENTINEL-7Q"
SEED = "Qx7ZsyntheticSeedValue0123456789"
ADMIN_SENTINEL = "synth-admin-pass"
JWT_SENTINEL = "aa.bb.cc"
VPS = {"VPS_N8N_IP": "192.0.2.11", "VPS_KONG_IP": "192.0.2.12"}
VPS |= {"VPS_GRAVITEE_IP": "192.0.2.13", "VPS_WEBMETHODS_IP": "192.0.2.14"}
KC = {"KC_ADMIN_PASSWORD": ADMIN_SENTINEL, **VPS}
API = {"STOA_API_URL": "http://api.synthetic.invalid", "STOA_API_TOKEN": "synthetic"}
SMOKE = {"FEDERATION_SECRET_GAMMA": "x", "DEMO_PASSWORD": "x", "AUTH_TOKEN": "", "KUBECONFIG": "/"}
FORBIDDEN = (SENTINEL, SEED[:4], *VPS.values(), ADMIN_SENTINEL, "synth-client", JWT_SENTINEL)

FAKE_CURL = r"""#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
url = next((x for x in reversed(a) if x.startswith("http")), "")
code, body = int(os.environ["FAKE_CODE"]), os.environ["FAKE_BODY"]
for part, c, b in json.loads(os.environ["FAKE_ROUTES"]):
    if part in url:
        code, body = c, b
        break
if code >= 400 and any(x[:1] == "-" and x[1:2] != "-" and "f" in x for x in a):
    sys.exit(22)
out = a[a.index("-o") + 1] if "-o" in a else None
if out is None:
    sys.stdout.write(body)
elif out != "/dev/null":
    open(out, "w").write(body)
if "-w" in a:
    sys.stdout.write(a[a.index("-w") + 1].replace("%{http_code}", str(code)))
"""


@pytest.fixture
def run(tmp_path):
    if shutil.which("jq") is None:
        pytest.skip("jq is required by the scripts under test")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stubs = {"curl": FAKE_CURL, "openssl": f"#!/bin/sh\necho {SEED}\n"}
    stubs |= dict.fromkeys(["ssh", "gh", "kubectl", "vault"], "#!/bin/sh\nexit 1\n")
    for name, text in stubs.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)

    def _run(script, *args, code=200, body="", routes=(), **env):
        env |= {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}
        env |= {"FAKE_CODE": str(code), "FAKE_BODY": body, "FAKE_ROUTES": json.dumps(routes)}
        cmd = ["bash", str(SCRIPTS / script), *args]
        proc = subprocess.run(cmd, env=env, cwd=tmp_path, capture_output=True, text=True)
        return proc.returncode, proc.stdout + proc.stderr

    return _run


def check(run, script, *args, rc, want, **kwargs):
    got, out = run(script, *args, **kwargs)
    assert got == rc and want in out, out
    assert not [value for value in FORBIDDEN if value in out], out


@pytest.mark.parametrize("script", FILES)
def test_regression_cab_3105_scripts_parse_and_drop_previews(script):
    assert subprocess.run(["bash", "-n", str(SCRIPTS / script)]).returncode == 0
    text = (SCRIPTS / script).read_text()
    assert not re.search(r"\$\{\w+:0:\d+\}", text), "value preview"
    assert not re.search(r"(echo|log|printf).*Response:", text), "response body echo"
    assert not re.search(r"(RESP|BODY|response).*\|\s*head -c|head -c \d+ \"\$WORK_DIR/push", text)


def test_regression_cab_3105_reset_demo_reports_code_not_body(run):
    body = f'{{"detail":"{SENTINEL}"}}'
    check(run, "demo/reset-demo.sh", rc=1, want="unexpected HTTP 500", code=500, body=body, **API)
    body = f'{{"status":"{SENTINEL}"}}'
    check(run, "demo/reset-demo.sh", rc=1, want="without status reset_complete", body=body, **API)
    body = f'{{"status":"reset_complete","note":"{SENTINEL}"}}'
    check(run, "demo/reset-demo.sh", rc=0, want="reset complete (HTTP 200)", body=body, **API)


def test_regression_cab_3105_rotate_secrets_hides_values(run):
    s, kc, body = "ops/rotate-secrets.sh", ("keycloak-admin", "--dry-run"), f'{{"x":"{SENTINEL}"}}'
    check(run, s, *kc, rc=1, want="New password: generated", body=body, **KC)
    ids = f'[{{"id":"{SENTINEL}"}}]'
    token = json.dumps({"access_token": JWT_SENTINEL})
    users = [["/token", 200, token], ["/users?", 200, ids]]
    check(run, s, *kc, rc=0, want="Admin user: found", routes=users, **KC)
    check(run, s, "all-vps", "--no-vault", rc=0, want="${VPS_KONG_IP}", **KC)


def test_regression_cab_3105_arena_enterprise_token_failure_hides_body_and_client(run):
    env = {"OIDC_CLIENT_ID": "synth-client", "OIDC_CLIENT_SECRET": "s", "OIDC_TOKEN_URL": "u"}
    script, body = "traffic/arena/run-arena-enterprise.sh", f'{{"error":"{SENTINEL}"}}'
    check(run, script, rc=1, want="JWT fetch failed", body=body, **env)


def test_regression_cab_3105_smoke_verbose_shows_code_never_body(run):
    script = "demo/smoke-test-production.sh"
    check(run, script, "--verbose", rc=1, want="FAIL\x1b[0m  CP API health", body=SENTINEL, **SMOKE)
    check(run, script, "--verbose", rc=1, want="HTTP 503", code=503, body=SENTINEL, **SMOKE)


def test_regression_cab_3105_mtls_printed_commands_reference_variables(run, tmp_path):
    certs = tmp_path / "certs"
    certs.mkdir()
    creds = {"credentials": [{"client_id": "synth-client", "client_secret": SENTINEL}]}
    (certs / "credentials.json").write_text(json.dumps(creds))
    (certs / "fingerprints.csv").write_text(f"name,fingerprint\nc1,{SENTINEL}\n")
    want = "client_secret=$CONSUMER_CLIENT_SECRET"
    check(run, "demo/mtls-demo-commands.sh", rc=0, want=want, MTLS_CERTS_DIR=str(certs))


def test_regression_cab_3105_static_boundaries():
    verify = (SCRIPTS / "traffic/arena/run-arena-verify.sh").read_text()
    assert 'echo "token_failed" >&2' in verify and 'echo "introspect_failed" >&2' in verify
    bare = re.findall(r"^\s+curl -s .*$", (SCRIPTS / "setup-keycloak-totp.sh").read_text(), re.M)
    assert bare and all("-o /dev/null" in line for line in bare)
    deploy = (SCRIPTS / "e2e/test-deploy-single-path.sh").read_text()
    assert not re.search(r"echo .*\$\{(API_ID|GATEWAY_ID)\}", deploy)
    assert "DEPLOY_BODY" not in deploy
    rotate = (SCRIPTS / "ops/rotate-secrets.sh").read_text()
    assert not re.search(r"echo .*\$\{(new_password|new_token|admin_id)\}", rotate)
