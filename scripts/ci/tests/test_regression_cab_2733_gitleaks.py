# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Keep root and component test fixtures in scope for secret scanning."""

import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / ".gitleaks.toml"


def test_allowlists_do_not_exclude_test_paths():
    config = tomllib.loads(CONFIG.read_text())
    paths = [
        "tests/fixtures/config.yaml",
        "tests/load/README.md",
        "tests/reconciliation/scripts/validate-state.sh",
        "control-plane-api/tests/demo/test_demo_fixtures.py",
        "stoa-gateway/tests/fixtures/signing.rs",
        "charts/stoa-platform/templates/tests/test-connection.yaml",
        "scripts/demo/tests/test_demo_up.sh",
        "scripts/traffic/arena/tests/test_compare_results.py",
    ]
    for section in [config, *config["rules"]]:
        for pattern in section.get("allowlist", {}).get("paths", []):
            for path in paths:
                assert not re.search(pattern, path), (section.get("id", "global"), pattern, path)


@pytest.mark.skipif(not shutil.which("gitleaks"), reason="Gitleaks is not installed")
def test_gitleaks_detects_synthetic_fixtures(tmp_path):
    # Assemble probes at runtime so compiled bytecode stays clean too.
    value = "synthetic"
    probes = {
        "k8s-secret-password": f"DB_PASSWORD: {value}",
        "password-in-comment": f"# Password: {value}",
        "bcrypt-hash": f"$2b$12${'A' * 53}",
        "shell-password-default": f"${{TOKEN:-{value}}}",
        "hardcoded-client-secret": f"client_secret={value}",
    }
    fixtures = ["tests/fixtures/sample.yaml", "control-plane-api/tests/sample.yaml"]
    for name in fixtures:
        fixture = tmp_path / name
        fixture.parent.mkdir(parents=True)
        fixture.write_text("\n".join(probes.values()) + "\n")

    report = tmp_path / "report.json"
    result = subprocess.run(
        [
            "gitleaks",
            "detect",
            "--no-git",
            "--redact",
            "--config",
            str(CONFIG),
            "--gitleaks-ignore-path",
            str(ROOT / ".gitleaksignore"),
            "--report-format",
            "json",
            "--report-path",
            str(report),
            "--exit-code",
            "42",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 42, result.stderr
    hits = {(hit["File"], hit["RuleID"]) for hit in json.loads(report.read_text())}
    assert {(name, rule) for name in fixtures for rule in probes} <= hits
