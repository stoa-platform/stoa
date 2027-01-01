"""The MCP OAuth flow script must not use metadata from a different issuer."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().with_name("test-mcp-oauth-flow.sh")
ISSUER = "https://auth.example.test/realms/stoa"
ENDPOINTS = {f"https://auth.example.test/{name}" for name in ("register", "authorize", "token")}

# Logs every requested URL and answers the two metadata documents.
FAKE_CURL = """#!/usr/bin/env bash
for arg in "$@"; do case "$arg" in https://*) url="$arg" ;; esac; done
echo "${url%%\\?*}" >> "$CURL_LOG"
[[ "$url" != */register ]] || echo '{"client_id":"test-client"}'
case " $* " in *" -w "*) printf 'HTTP_CODE:200'; exit 0 ;; esac
case "$url" in
  */oauth-protected-resource)
    echo '{"resource":"https://mcp.example.test","authorization_servers":["'"$ADVERTISED"'"]}' ;;
  */.well-known/oauth-authorization-server/*)
    echo '{"issuer":"'"$RETURNED"'","registration_endpoint":"https://auth.example.test/register",
      "authorization_endpoint":"https://auth.example.test/authorize",
      "token_endpoint":"https://auth.example.test/token"}' ;;
esac
"""


def run_flow(
    tmp_path: Path, returned: str, advertised: str = ISSUER
) -> tuple[subprocess.CompletedProcess[str], set[str]]:
    curl = tmp_path / "curl"
    curl.write_text(FAKE_CURL)
    curl.chmod(0o755)
    log = tmp_path / "curl.log"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "CURL_LOG": str(log),
        "ADVERTISED": advertised,
        "RETURNED": returned,
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "https://mcp.example.test"],
        env=env, capture_output=True, text=True, timeout=60, check=False,
    )
    return result, set(log.read_text().splitlines())


# Values are inserted into JSON strings, so "\\n" is a JSON newline escape.
@pytest.mark.parametrize(
    ("returned", "advertised"),
    [
        pytest.param("https://other.example.test/realms/stoa", ISSUER, id="other-host"),
        pytest.param(f"{ISSUER}/", ISSUER, id="trailing-slash"),
        pytest.param("", ISSUER, id="empty"),
        pytest.param(f"{ISSUER}\\n", ISSUER, id="returned-trailing-newline"),
        pytest.param(ISSUER, f"{ISSUER}\\n", id="advertised-trailing-newline"),
    ],
)
def test_regression_issuer_mismatch_stops_before_any_endpoint_call(
    tmp_path: Path, returned: str, advertised: str
) -> None:
    result, urls = run_flow(tmp_path, returned, advertised)

    assert result.returncode == 1
    assert "Issuer mismatch" in result.stdout
    assert "https://auth.example.test/.well-known/oauth-authorization-server/realms/stoa" in urls
    assert not urls & ENDPOINTS


def test_matching_issuer_reaches_the_advertised_endpoints(tmp_path: Path) -> None:
    result, urls = run_flow(tmp_path, ISSUER)

    assert "Issuer mismatch" not in result.stdout
    assert urls >= ENDPOINTS
