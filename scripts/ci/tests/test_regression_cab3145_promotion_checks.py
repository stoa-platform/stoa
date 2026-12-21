# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3145 checks the triggers upstream of CAB-3144's promotion job contract."""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"


@pytest.mark.parametrize(
    ("component", "source"),
    [
        ("control-plane-api", "control-plane-api/**"),
        ("control-plane-ui", "control-plane-ui/**"),
        ("stoa-portal", "portal/**"),
        ("stoa-gateway", "stoa-gateway/**"),
    ],
)
def test_regression_cab3145_main_push(component, source):
    workflow = yaml.safe_load((WORKFLOWS / f"{component}-ci.yml").read_text())
    triggers = workflow.get("on", workflow.get(True))  # PyYAML reads unquoted on as True.
    assert "push" in triggers
    assert triggers["push"]["branches"] == ["main"]
    assert source in triggers["push"]["paths"]


def test_regression_cab3145_reusable_startup():
    workflow = yaml.safe_load((WORKFLOWS / "reusable-promote.yml").read_text())
    triggers = workflow.get("on", workflow.get(True))
    assert "workflow_call" in triggers
    assert workflow["jobs"]["promote"]["if"] == "vars.GITOPS_DEPLOY_ENABLED == 'true'"
