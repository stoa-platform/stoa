# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "cwd, script", [(ROOT, "quickstart/verify.sh"), (ROOT / "quickstart", "verify.sh")]
)
@pytest.mark.parametrize("bounded", ["1", "0"], ids=["direct", "supervised"])
def test_regression_cab_3274_verify_relative_path(tmp_path, cwd, script, bounded):
    # Only the curl wrapper from secret-input.sh sends the health URL via --config.
    curl = tmp_path / "curl"
    curl.write_text("""#!/bin/sh
case "$*" in
    */health) exit 22 ;;
esac
[ "$2" = "--config" ] || exit 1
grep -Fxq 'url = "http://control.test/health"' "$3" || exit 1
echo 503
""")
    docker = tmp_path / "docker"
    docker.write_text("#!/bin/sh\nexit 0\n")
    for stub in (curl, docker):
        stub.chmod(0o755)

    result = subprocess.run(
        ["bash", script],
        cwd=cwd,
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "VERIFY_BOUNDED": bounded,
            "CONTROL_PLANE_URL": "http://control.test",
        },
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert "No such file or directory" not in result.stderr
    assert "verify: control plane /health returned 503" in result.stderr
    assert result.returncode == 1
