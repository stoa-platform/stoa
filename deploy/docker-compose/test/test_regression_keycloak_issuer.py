# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression test: the compose file fixes the Keycloak issuer.

Runs the render check in test-compose-issuer.sh (static mode, no container):
the API and the gateway validate the public issuer, and Keycloak announces the
same public address, so tokens requested inside the Docker network are accepted.
Skipped when Docker Compose or jq is not installed.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("test-compose-issuer.sh")


@pytest.mark.skipif(
    shutil.which("docker") is None or shutil.which("jq") is None,
    reason="docker compose and jq are required to render the compose file",
)
def test_regression_keycloak_issuer_is_fixed_for_in_network_tokens() -> None:
    result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, timeout=300, check=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "[FAIL]" not in result.stdout
