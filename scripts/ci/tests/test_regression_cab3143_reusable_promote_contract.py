# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3143 keeps the verified source image intact through GitOps promotion."""

import json
import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"
PROMOTE = yaml.safe_load((WORKFLOWS / "reusable-promote.yml").read_text())
CALL = PROMOTE.get("on", PROMOTE.get(True))["workflow_call"]  # PyYAML parses on as True.
JOB = PROMOTE["jobs"]["promote"]
DISPATCH = "peter-evans/repository-dispatch@28959ce8df70de7be546dd1250a005dd32156697"


def test_regression_cab3143_workflow_call():
    inputs = CALL["inputs"]
    assert {key for key, spec in inputs.items() if spec["required"]} == {
        "component",
        "image-name",
        "sha",
    }
    assert all(spec["type"] == "string" for spec in inputs.values())
    assert inputs["source-env"]["default"] == "dev"
    assert inputs["environment"]["default"] == "prod"
    assert inputs["environment-url"]["default"] == ""
    token = CALL["secrets"]["STOA_INFRA_DISPATCH_TOKEN"]
    assert token["required"] is True and token["description"]
    assert "inputs." not in str(PROMOTE.get("env", {}))


def test_regression_cab3143_gitops_job():
    deploy = yaml.safe_load((WORKFLOWS / "reusable-gitops-deploy.yml").read_text())
    reference = deploy["jobs"]["gitops-deploy"]
    assert PROMOTE["permissions"] == {"contents": "read"}
    assert JOB["permissions"] == {"contents": "read", "packages": "read"}
    assert JOB["if"] == reference["if"] == "vars.GITOPS_DEPLOY_ENABLED == 'true'"
    assert JOB["timeout-minutes"] > 0
    assert "${{ inputs.environment }}" in JOB["name"]
    assert (
        JOB["environment"]
        == reference["environment"]
        == {
            "name": "${{ inputs.environment }}",
            "url": "${{ inputs.environment-url }}",
        }
    )
    for step in JOB["steps"]:
        if "uses" in step:
            assert re.search(r"@[0-9a-f]{40}$", step["uses"])
        if "run" in step:
            assert step["env"]
            assert step["run"].startswith("set -euo pipefail\n")
            assert "${{" not in step["run"]

    health = next(step for step in JOB["steps"] if "curl " in step.get("run", ""))
    assert health["if"] == "inputs.environment == 'prod'"
    summary = next(step for step in JOB["steps"] if "GITHUB_STEP_SUMMARY" in step.get("run", ""))
    assert summary["if"] == "always()"
    assert summary["env"]["TARGET_ENV"] == "${{ inputs.environment }}"
    assert "${TARGET_ENV}" in summary["run"]
    assert '} >> "$GITHUB_STEP_SUMMARY"' in summary["run"]


@pytest.mark.parametrize(
    ("source", "target", "expected_tag", "expected_target"),
    [
        (None, None, "ghcr.io/stoa-platform/portal:dev-abc123", "prod"),
        ("test", "stage", "ghcr.io/stoa-platform/portal:test-abc123", "stage"),
    ],
)
def test_regression_cab3143_dispatch(source, target, expected_tag, expected_target):
    inputs = CALL["inputs"]
    values = {
        "inputs.image-name": "portal",
        "inputs.component": "stoa-portal",
        "inputs.sha": "abc123",
        "inputs.source-env": source or inputs["source-env"]["default"],
        "inputs.environment": target or inputs["environment"]["default"],
    }
    tag = JOB["env"]["IMAGE_TAG"]
    for key, value in values.items():
        tag = tag.replace("${{ " + key + " }}", value)
    assert tag == expected_tag
    verify = next(step for step in JOB["steps"] if "docker manifest inspect" in step.get("run", ""))
    assert verify["env"]["PROMOTE_IMAGE"] == "${{ env.IMAGE_TAG }}"
    assert 'docker manifest inspect "$PROMOTE_IMAGE"' in verify["run"]

    dispatch = next(step for step in JOB["steps"] if step.get("uses") == DISPATCH)
    assert JOB["steps"].index(verify) < JOB["steps"].index(dispatch)
    options = dispatch["with"]
    assert options["token"] == "${{ secrets.STOA_INFRA_DISPATCH_TOKEN }}"
    assert options["event-type"] == "image-updated"
    payload = options["client-payload"]
    for key, value in {**values, "env.IMAGE_TAG": tag}.items():
        payload = payload.replace("${{ toJSON(" + key + ") }}", json.dumps(value))
    data = json.loads(payload)
    assert data["component"] == "stoa-portal"
    assert data["image_tag"] == expected_tag
    assert data["environment"] == expected_target
    assert data["sha"] == "abc123"


def test_regression_cab3143_prod_callers():
    caller = yaml.safe_load((WORKFLOWS / "promote-to-prod.yml").read_text())
    jobs = {
        name: job
        for name, job in caller["jobs"].items()
        if job.get("uses") == "./.github/workflows/reusable-promote.yml"
    }
    assert set(jobs) == {"promote-api", "promote-ui", "promote-portal", "promote-gw"}
    for job in jobs.values():
        assert job["secrets"] == "inherit"
        assert job["needs"] == "gate"
        assert set(job["with"]) == {"component", "image-name", "sha"}
        assert job["with"]["sha"] == "${{ inputs.sha }}"
        assert JOB["permissions"].items() <= job.get("permissions", caller["permissions"]).items()
