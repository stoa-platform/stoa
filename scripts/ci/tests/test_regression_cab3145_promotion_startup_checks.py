# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise the promotion command separately from the tests it runs."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CHECK = Path("scripts/ci/check-promotion-workflows.sh")
requires_actionlint = pytest.mark.skipif(
    not shutil.which("actionlint"), reason="requires actionlint"
)


@requires_actionlint
def test_regression_cab3145_real_workflows(tmp_path):
    subprocess.run([ROOT / CHECK], cwd=tmp_path, check=True)


def test_regression_cab3145_missing_actionlint(tmp_path):
    (tmp_path / "bash").symlink_to(shutil.which("bash"))
    result = subprocess.run(
        [ROOT / CHECK], env={"PATH": str(tmp_path)}, capture_output=True, text=True
    )
    assert result.returncode == 127
    assert "actionlint" in result.stderr


@requires_actionlint
@pytest.mark.parametrize(
    ("change", "expected_failure"),
    [
        ("missing-job", "test_regression_cab3144_promotion_inputs"),
        ("missing-dependency", "test_regression_cab3144_job_graph"),
        ("wrong-branch", "test_regression_cab3145_main_push"),
        ("wrong-environment", "test_regression_cab3144_promotion_inputs"),
        ("invalid-key", "invalid-key"),
    ],
)
def test_regression_cab3145_broken_workflow(tmp_path, change, expected_failure):
    workflows = tmp_path / ".github/workflows"
    shutil.copytree(ROOT / ".github/workflows", workflows)
    shutil.copytree(ROOT / "scripts/ci", tmp_path / "scripts/ci")
    path = workflows / "stoa-portal-ci.yml"
    workflow = yaml.safe_load(path.read_text())
    # Preserve the Actions trigger key when dumping YAML 1.1 back to disk.
    if True in workflow:
        workflow["on"] = workflow.pop(True)
    jobs = workflow["jobs"]
    if change == "missing-job":
        del jobs["promote-to-prod"]
    elif change == "missing-dependency":
        jobs["promote-to-prod"]["needs"].remove("deploy")
    elif change == "wrong-branch":
        workflow["on"]["push"]["branches"] = ["develop"]
    elif change == "wrong-environment":
        jobs["promote-to-prod"]["with"]["environment"] = "dev"
    elif change == "invalid-key":
        workflow["invalid-key"] = True
    path.write_text(yaml.safe_dump(workflow, sort_keys=False))

    result = subprocess.run([tmp_path / CHECK], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode != 0
    assert expected_failure in result.stdout + result.stderr, result.stdout + result.stderr
