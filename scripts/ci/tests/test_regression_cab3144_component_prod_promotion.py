# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3144 promotes each component's dev image through the prod environment."""

from graphlib import TopologicalSorter
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"
PROMOTE = yaml.safe_load((WORKFLOWS / "reusable-promote.yml").read_text())["jobs"]["promote"]
COMPONENTS = {
    "control-plane-api": ("control-plane-api", "https://api.gostoa.dev"),
    "control-plane-ui": ("control-plane-ui", "https://console.gostoa.dev"),
    "stoa-portal": ("portal", "https://portal.gostoa.dev"),
    "stoa-gateway": ("stoa-gateway", "https://mcp.gostoa.dev"),
}


@pytest.fixture(params=COMPONENTS)
def component(request):
    return request.param


@pytest.fixture
def jobs(component):
    return yaml.safe_load((WORKFLOWS / f"{component}-ci.yml").read_text())["jobs"]


def test_regression_cab3144_promotion_inputs(component, jobs):
    image, url = COMPONENTS[component]
    assert jobs["docker"]["with"]["image-name"] == image
    assert jobs["deploy"]["with"]["component"] == component
    job = jobs["promote-to-prod"]
    assert job["uses"] == "./.github/workflows/reusable-promote.yml"
    assert job["with"] == {
        "component": component,
        "image-name": image,
        "sha": "${{ github.sha }}",
        "source-env": "dev",
        "environment": "prod",
        "environment-url": url,
    }


def test_regression_cab3144_explicit_access(jobs):
    job = jobs["promote-to-prod"]
    assert job["secrets"] == {
        "STOA_INFRA_DISPATCH_TOKEN": "${{ secrets.STOA_INFRA_DISPATCH_TOKEN }}",
    }
    assert job["permissions"] == PROMOTE["permissions"] == {"contents": "read", "packages": "read"}


def test_regression_cab3144_job_graph(jobs):
    graph = {}
    for name, job in jobs.items():
        needs = job.get("needs", [])
        graph[name] = {needs} if isinstance(needs, str) else set(needs)

    # Sorting raises on cycles and includes any undeclared dependencies.
    assert set(TopologicalSorter(graph).static_order()) == set(jobs)
    assert "docker" in graph["deploy"]
    assert "deploy" in graph["smoke-test"]
    assert graph["promote-to-prod"] == {"docker", "deploy", "smoke-test"}
    assert graph["notify"] == {"ci", "docker", "deploy", "smoke-test"}


def test_regression_cab3144_prod_gate(jobs):
    assert PROMOTE["environment"]["name"] == "${{ inputs.environment }}"
    assert " ".join(jobs["promote-to-prod"]["if"].split()) == (
        "github.ref == 'refs/heads/main' && "
        "(github.event_name == 'push' || "
        "(github.event_name == 'workflow_dispatch' && github.event.inputs.environment == 'dev')) && "
        "needs.smoke-test.result == 'success' && vars.GITOPS_DEPLOY_ENABLED == 'true'"
    )


def test_regression_cab3144_main_branch_only(jobs):
    assert jobs["promote-to-prod"]["if"].startswith("github.ref == 'refs/heads/main' &&")
