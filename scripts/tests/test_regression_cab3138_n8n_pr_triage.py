# SPDX-License-Identifier: Apache-2.0
"""Offline checks for the manual PR triage draft."""

import json
import re
import subprocess
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).parents[1] / "ai-ops/n8n-cab-3138-pr-triage-draft.json"
CATEGORIES = {"ready", "ci_pending", "ci_failed", "needs_review", "blocked"}


@pytest.fixture
def workflow():
    return json.loads(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture
def nodes(workflow):
    return {node["name"]: node for node in workflow["nodes"]}


def test_regression_cab3138_manual_read_only(workflow, nodes):
    assert {"name", "nodes", "connections", "settings"} <= workflow.keys()
    assert workflow["name"] and isinstance(workflow["settings"], dict)
    assert workflow["active"] is False
    assert len(nodes) == len(workflow["nodes"])
    assert {name: node["type"] for name, node in nodes.items()} == {
        "Manual Trigger": "n8n-nodes-base.manualTrigger",
        "Fetch Open PRs": "n8n-nodes-base.httpRequest",
        "Sample PRs": "n8n-nodes-base.code",
        "Empty PR List?": "n8n-nodes-base.if",
        "Stop": "n8n-nodes-base.noOp",
        "Classify PRs": "n8n-nodes-base.code",
        "Filter Unseen PRs": "n8n-nodes-base.code",
        "Build Table and Wake-up": "n8n-nodes-base.code",
    }
    fetch = nodes["Fetch Open PRs"]
    assert fetch["disabled"] is True
    assert fetch["parameters"]["method"] == "GET"
    assert fetch["parameters"]["url"] == "https://example.invalid/pulls?state=open"
    for node in nodes.values():
        assert "credentials" not in node
        if node is not fetch:
            assert node.get("disabled", False) is False
        code = node["parameters"].get("jsCode", "")
        assert not re.search(r"require\(|\bfetch\(|\$http|\$env|\$getWorkflowStaticData", code)


def test_regression_cab3138_public_content(workflow):
    # Keep restricted words out of the source as well as the workflow.
    restricted = (
        r"sto[a]-v2|chris[t]ophe|c[v]e|gh[s]a|vul[n]erabilit[y]|explo[i]t|"
        r"aud[i]t|lea[k]|p[i]i|security\s+review"
    )
    sensitive = (
        r"password|secret|token|api[_ -]?key|authorization|bearer\s+|private key|"
        r"gh[pousr]_|github_pat_|xox[baprs]-|sk-[\w-]{16,}|AKIA[A-Z0-9]{16}|"
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b|https?://(?!example\.invalid/)"
    )
    content = json.dumps(workflow, ensure_ascii=False)
    assert not re.search(restricted, content, re.I)
    assert not re.search(sensitive, content, re.I)


def test_regression_cab3138_connections_and_empty_stop(workflow, nodes):
    connections = workflow["connections"]
    expected = {
        "Manual Trigger": ["Fetch Open PRs"],
        "Fetch Open PRs": ["Sample PRs"],
        "Sample PRs": ["Empty PR List?"],
        "Empty PR List?": ["Stop", "Classify PRs"],
        "Classify PRs": ["Filter Unseen PRs"],
        "Filter Unseen PRs": ["Build Table and Wake-up"],
    }
    assert connections.keys() == expected.keys()
    for source, targets in expected.items():
        assert source in nodes and set(targets) <= nodes.keys()
        assert connections[source] == {
            "main": [[{"node": target, "type": "main", "index": 0}] for target in targets]
        }

    (condition,) = nodes["Empty PR List?"]["parameters"]["conditions"]["conditions"]
    assert condition["leftValue"] == "={{ $json.prs.length }}"
    assert condition["operator"] == {"type": "number", "operation": "equals"}
    assert condition["rightValue"] == 0
    assert "Stop" not in connections


def run_code(node, items):
    """Run the actual Code node with the n8n input methods used by this draft."""
    code = node["parameters"]["jsCode"]
    script = f"""
        const items = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
        const $input = {{first: () => items[0], all: () => items}};
        const run = () => {{
            {code}
        }};
        console.log(JSON.stringify(run()));
    """
    result = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(items),
        text=True,
        capture_output=True,
        check=True,
        timeout=5,
    )
    return json.loads(result.stdout)


def test_regression_cab3138_classifier_and_report(nodes):
    classifier = nodes["Classify PRs"]
    code = classifier["parameters"]["jsCode"]
    allowed = re.search(r"const allowed = (\[.*?\]);", code)
    assert allowed and set(json.loads(allowed[1])) == CATEGORIES

    sample = run_code(nodes["Sample PRs"], [{"json": {}}])
    classified = run_code(classifier, sample)
    fresh = run_code(nodes["Filter Unseen PRs"], classified)
    (output,) = run_code(nodes["Build Table and Wake-up"], fresh)
    table = output["json"]["table"]
    assert "5 new, 1 ready" in output["json"]["wakeUp"]
    assert [(row["PR"], row["SHA"]) for row in table] == [
        (pr["number"], pr["sha"]) for pr in sample[0]["json"]["prs"] if pr["number"] != 16
    ]
    assert all(set(row) == {"PR", "SHA", "status", "report"} and row["report"] for row in table)
    assert [row["status"] for row in table] == [
        "ready",
        "ci_pending",
        "ci_failed",
        "needs_review",
        "blocked",
    ]


def test_regression_cab3138_dedup_by_pr_and_sha(nodes):
    first = {"PR": 1, "SHA": "aa11111"}
    revised = {"PR": 1, "SHA": "bb22222"}
    other = {"PR": 2, "SHA": "aa11111"}
    batch = {"rows": [first, revised, revised, other], "seen": ["1:aa11111"]}
    dedup = nodes["Filter Unseen PRs"]
    assert run_code(dedup, [{"json": batch}]) == [{"json": revised}, {"json": other}]
    batch["seen"].extend(["1:bb22222", "2:aa11111"])
    assert run_code(dedup, [{"json": batch}]) == []
