# regression for CAB-3267
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import SkipTest

SCRIPT = Path(__file__).parent / "scripts" / "validate-state.sh"


def _validate_state(gateway_apis):
    if not shutil.which("jq"):
        raise SkipTest("validate-state.sh requires jq")

    with TemporaryDirectory() as tmp:
        apis = Path(tmp) / "platform/webmethods/apis"
        apis.mkdir(parents=True)
        (apis / "orders.yaml").write_text("name: orders\n")

        curl = Path(tmp) / "curl"
        curl.write_text('#!/bin/sh\nprintf "%s\\n" "$GATEWAY_JSON"\n')
        curl.chmod(0o755)
        return subprocess.run(
            ["bash", SCRIPT],
            env={
                "PATH": tmp + os.pathsep + os.environ["PATH"],
                "LC_ALL": "C",
                "GITOPS_DIR": tmp,
                "WM_ADMIN_PASSWORD": "dummy",
                "GATEWAY_JSON": json.dumps({"apiResponse": gateway_apis}),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )


def test_regression_cab_3267_aligned_state():
    result = _validate_state([{"apiName": "orders"}])
    assert result.returncode == 0, result.stdout
    assert "ALIGNED" in result.stdout
    assert "integer expected" not in result.stdout
    assert "integer expression expected" not in result.stdout
    assert "arithmetic syntax error" not in result.stdout
    assert "unbound variable" not in result.stdout


def test_regression_cab_3267_real_drift():
    result = _validate_state([])
    assert result.returncode == 1, result.stdout
    assert "Drift: 100%" in result.stdout
    assert "arithmetic syntax error" not in result.stdout
