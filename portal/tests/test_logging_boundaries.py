"""CAB-3104: access logs and bootstrap output report steps and status only (synthetic inputs)."""

import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
from io import StringIO
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "deploy/platform-bootstrap/scripts"
NGINX_FILES = [
    "control-plane-ui/nginx.conf.template",
    "portal/nginx.conf.template",
    "deploy/docker-compose/config/nginx/nginx.conf",
]
SHELL_SCRIPTS = [
    "deploy/local/vault/setup-vault-local.sh",
    "deploy/platform-bootstrap/scripts/register-gateway-application.sh",
    "deploy/platform-bootstrap/scripts/sync-gateway-openapi.sh",
]
ALLOWED_LOG_VARIABLES = {"request_method", "status", "request_time", "bytes_sent"}
MARKER = "example-marker-1"
SYNTHETIC_INPUT_ONE = "example-value-1"
SYNTHETIC_INPUT_TWO = "example-value-2"
SENSITIVE_VARIABLE = re.compile(
    r"\$\{?[A-Z_]*(PASSWORD|TOKEN|SECRET|_URL|ISSUER|_RESPONSE|_RESULT|_BODY|_RAW)(?![A-Z0-9_])"
)
OUTPUT_COMMAND = re.compile(r"^(echo|printf|log|log_\w+|warn|err)\b")
GATEWAY_ENV = {
    "GATEWAY_URL": "http://gateway.example.invalid",
    "GATEWAY_PASSWORD": SYNTHETIC_INPUT_ONE,
}


def _assert_clean(output, *extra):
    found = [
        value
        for value in (MARKER, SYNTHETIC_INPUT_ONE, "example.invalid", *extra)
        if value in output
    ]
    assert not found, f"output contains {found}"


@pytest.mark.parametrize("relative_path", NGINX_FILES)
def test_regression_cab3104_nginx_access_log_format_limited(relative_path):
    text = re.sub(r"(?m)^\s*#.*$", "", (REPO_ROOT / relative_path).read_text())
    formats = dict(re.findall(r"\blog_format\s+(\w+)\s+((?:'[^']*'\s*)+);", text))
    assert formats, "an explicit named access log format is required"
    for name, body in formats.items():
        assert "${" not in body, f"{name} must not contain envsubst placeholders"
        assert set(re.findall(r"\$(\w+)", body)) == ALLOWED_LOG_VARIABLES, name

    directives = re.findall(r"\baccess_log\s+([^;\s]+)(?:\s+([^;\s]+))?\s*;", text)
    enabled = [(path, fmt) for path, fmt in directives if path != "off"]
    assert enabled, "access logging must stay enabled"
    for path, fmt in enabled:
        assert fmt in formats, f"access_log {path} must use the restricted format"


@pytest.mark.parametrize("relative_path", SHELL_SCRIPTS)
def test_regression_cab3104_shell_output_has_no_raw_bodies_or_secrets(relative_path):
    offending = []
    for number, line in enumerate((REPO_ROOT / relative_path).read_text().splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        for segment in re.split(r"\|\||&&|;", line):
            command = re.sub(r"^\s*(if|then|elif|else|!)?\s*", "", segment)
            if not OUTPUT_COMMAND.match(command) or not SENSITIVE_VARIABLE.search(command):
                continue
            # Piping a body into jq is parsing, as long as nothing reaches stdout.
            if "| jq" in command and re.search(r"(?<!2)>\s*/dev/null|\|\s*grep -q\b", command):
                continue
            offending.append(f"{number}: {line.strip()}")
    assert not offending, "output lines print sensitive values:\n" + "\n".join(offending)


def _run_with_fake_curl(tmp_path, script, curl_body, env):
    if shutil.which("jq") is None or shutil.which("bash") is None:
        pytest.skip("bash and jq are required")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text("#!/bin/sh\n" + curl_body)
    (bin_dir / "curl").chmod(0o755)
    full_env = {**os.environ, **env, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        ["bash", str(SCRIPTS / script)], env=full_env, capture_output=True, text=True, timeout=30
    )


def test_regression_cab3104_register_application_reports_status_only(tmp_path):
    curl_body = (
        'case " $* " in\n'
        f'  *" POST "*) printf \'%s\\n%s\' \'{{"message":"{MARKER}"}}\' 400 ;;\n'
        "  *) printf '%s\\n%s' '{\"applications\":[]}' 200 ;;\n"
        "esac\n"
    )
    env = {**GATEWAY_ENV, "CONTACT_EMAIL": "ops@example.invalid"}
    result = _run_with_fake_curl(tmp_path, "register-gateway-application.sh", curl_body, env)
    output = result.stdout + result.stderr
    assert result.returncode == 1
    assert "Creating gateway application: failed (HTTP 400)" in output
    _assert_clean(output)


def test_regression_cab3104_sync_openapi_reports_step_and_exit_code(tmp_path):
    env = {**GATEWAY_ENV, "BACKEND_URL": "http://backend.example.invalid"}
    result = _run_with_fake_curl(tmp_path, "sync-gateway-openapi.sh", "exit 22\n", env)
    output = result.stdout + result.stderr
    assert result.returncode == 1
    assert "Fetching OpenAPI spec (route /openapi.json): failed (curl exit 22)" in output
    _assert_clean(output)


@pytest.fixture
def audience_module(monkeypatch):
    requests = pytest.importorskip("requests")
    env = {"KEYCLOAK_URL": "https://kc.example.invalid", "KEYCLOAK_ADMIN_PASS": SYNTHETIC_INPUT_ONE}
    env |= {"KEYCLOAK_ADMIN_USER": "example-user-1", "CLIENTS_TO_CONFIGURE": "example-client-1"}
    for name, value in {**env, "DRY_RUN": "false"}.items():
        monkeypatch.setenv(name, value)
    spec = importlib.util.spec_from_file_location(
        "configure_keycloak_audience", SCRIPTS / "configure_keycloak_audience.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    stream = StringIO()
    capture = logging.StreamHandler(stream)
    module.logger.addHandler(capture)
    yield module, requests, stream
    module.logger.removeHandler(capture)


def _response(requests, status, payload):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(payload).encode()
    response.url = f"https://kc.example.invalid/admin?clientId={MARKER}"
    return response


def _run_main(module, session, capsys, stream):
    with mock.patch.object(module.requests, "Session", return_value=session):
        with pytest.raises(SystemExit) as exit_info:
            module.main()
    assert exit_info.value.code == 1
    return stream.getvalue() + capsys.readouterr().out


def test_regression_cab3104_keycloak_audience_logs_step_and_status(audience_module, capsys):
    module, requests, stream = audience_module
    session = mock.MagicMock()
    session.post.side_effect = [
        _response(requests, 200, {"access_token": SYNTHETIC_INPUT_TWO}),
        _response(requests, 409, {"errorMessage": MARKER}),
    ]
    session.get.side_effect = lambda url, **_: _response(
        requests, 200, [{"id": "example-uuid-1"}] if url.endswith("/clients") else []
    )
    output = _run_main(module, session, capsys, stream)
    assert "Authenticating with Keycloak admin API: ok" in output
    assert "Creating client mapper: failed (HTTP 409)" in output
    _assert_clean(output, SYNTHETIC_INPUT_TWO, "example-user-1")


def test_regression_cab3104_keycloak_auth_failure_hides_url_and_body(audience_module, capsys):
    module, requests, stream = audience_module
    session = mock.MagicMock()
    session.post.return_value = _response(requests, 401, {"error": MARKER})
    output = _run_main(module, session, capsys, stream)
    assert "Authenticating with Keycloak admin API: failed (HTTP 401)" in output
    _assert_clean(output, "example-user-1")
