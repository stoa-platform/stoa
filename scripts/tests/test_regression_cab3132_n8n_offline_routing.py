# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the CAB-3132 offline n8n draft routing workflow."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPO_ROOT / "scripts" / "ai-ops" / "n8n-cab-3132-offline-routing-draft.json"

REQUIRED_TOP_LEVEL_FIELDS = ("name", "active", "nodes", "connections", "settings")

REQUIRED_NODE_NAMES = (
    "Manual Trigger",
    "Synthetic Input",
    "Parse and Normalise",
    "Deterministic Classification",
    "Classification Switch",
    "Calm Branch",
    "Ambiguous Branch",
    "Safe Anomaly Branch",
    "Silent Source Branch",
    "Daily Quota Gate",
    "Quota Outcome Switch",
    "Simulated Primary Provider",
    "Primary Provider Switch",
    "Simulated Backup Provider",
    "Alert Dedup",
    "Final State Output",
)

EXTERNAL_NODE_TYPES = {
    "n8n-nodes-base.httpRequest",
    "n8n-nodes-base.slack",
    "n8n-nodes-base.github",
    "n8n-nodes-base.gitlab",
    "n8n-nodes-base.emailSend",
    "n8n-nodes-base.postgres",
    "n8n-nodes-base.mysql",
    "n8n-nodes-base.redis",
    "n8n-nodes-base.ssh",
    "n8n-nodes-base.executeCommand",
    "n8n-nodes-base.webhook",
    "n8n-nodes-base.scheduleTrigger",
    "n8n-nodes-base.cron",
    "n8n-nodes-base.interval",
}

FORBIDDEN_TERM_PARTS: tuple[tuple[str, ...], ...] = (
    ("stoa", "-v2"),
    ("chris", "tophe"),
    ("c", "ve"),
    ("gh", "sa"),
    ("vulner", "ability"),
    ("expl", "oit"),
    ("aud", "it"),
    ("le", "ak"),
    ("p", "ii"),
    ("sec", "urity ", "review"),
)

SECRET_PATTERN_PARTS: tuple[tuple[str, ...], ...] = (
    ("gh", "p_"),
    ("github", "_pat_"),
    ("sk-", "[A-Za-z0-9]{16,}"),
    ("xox", "[bpas]-"),
    ("AK", "IA[0-9A-Z]{16}"),
    ("-----BEGIN ", "PRIVATE KEY-----"),
    ("Bearer ", "[A-Za-z0-9._-]{16,}"),
    (r"\$env", r"\."),
    ("(?:api_key|password|secret|token)", r"\s*[:=]\s*['\"][^'\"]{6,}['\"]"),
)

NODE_RUNNER_JS = r"""
const fs = require("fs");
const vm = require("vm");

const [workflowPath, payloadJson, staticJson] = process.argv.slice(1);
const workflow = JSON.parse(fs.readFileSync(workflowPath, "utf8"));
const initialPayload = JSON.parse(payloadJson);
const staticStore = JSON.parse(staticJson);

const nodesByName = new Map(workflow.nodes.map((node) => [node.name, node]));
const connections = workflow.connections || {};

function evalExpr(expr, itemJson) {
  if (typeof expr !== "string") return expr;
  const trimmed = expr.trim();
  const match = trimmed.match(/^=\{\{\s*\$json\.([a-zA-Z0-9_]+)\s*\}\}$/);
  if (!match) return expr;
  return itemJson[match[1]];
}

function evalSwitch(node, itemJson) {
  const rules = (node.parameters && node.parameters.rules && node.parameters.rules.values) || [];
  for (let idx = 0; idx < rules.length; idx += 1) {
    const condGroup = rules[idx].conditions || {};
    const conds = condGroup.conditions || [];
    const matched = conds.every((cond) => {
      const left = evalExpr(cond.leftValue, itemJson);
      const right = cond.rightValue;
      const op = cond.operator && cond.operator.operation;
      if (op === "equals") return left === right;
      throw new Error(`Unsupported switch operator: ${op}`);
    });
    if (matched) return idx;
  }
  return -1;
}

function runCodeNode(node, itemJson) {
  const sandbox = {
    $input: {
      first: () => ({ json: itemJson }),
      all: () => [{ json: itemJson }],
    },
    $getWorkflowStaticData: (scope) => {
      if (!staticStore[scope]) staticStore[scope] = {};
      return staticStore[scope];
    },
    Date,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    JSON,
    NaN,
    Infinity,
  };
  const wrapped = `(function() {\n${node.parameters.jsCode}\n})()`;
  const result = vm.runInNewContext(wrapped, sandbox, { timeout: 2000 });
  if (!Array.isArray(result) || result.length === 0 || !result[0] || !("json" in result[0])) {
    throw new Error(`Code node ${node.name} returned invalid n8n items`);
  }
  return result[0].json;
}

const visited = [];
const trigger = workflow.nodes.find((n) => n.type === "n8n-nodes-base.manualTrigger");
if (!trigger) throw new Error("Manual Trigger node missing");

let currentNode = trigger;
let currentJson = initialPayload;
let steps = 0;

while (currentNode) {
  steps += 1;
  if (steps > 50) throw new Error("Workflow execution exceeded step limit");

  let outputIndex = 0;
  if (currentNode.disabled === true) {
    visited.push(`${currentNode.name}:disabled_skipped`);
  } else {
    visited.push(currentNode.name);
    if (currentNode.type === "n8n-nodes-base.code") {
      currentJson = runCodeNode(currentNode, currentJson);
    } else if (currentNode.type === "n8n-nodes-base.switch") {
      outputIndex = evalSwitch(currentNode, currentJson);
      if (outputIndex < 0) {
        throw new Error(`No matching switch branch in ${currentNode.name}`);
      }
    } else if (currentNode.type !== "n8n-nodes-base.manualTrigger") {
      throw new Error(`Unexpected active node type: ${currentNode.type}`);
    }
  }

  const nodeConns = connections[currentNode.name];
  const outputs = nodeConns && nodeConns.main ? nodeConns.main : [];
  const nextEdges = outputs[outputIndex] || [];
  if (nextEdges.length === 0) break;
  currentNode = nodesByName.get(nextEdges[0].node);
  if (!currentNode) throw new Error(`Missing connection target: ${nextEdges[0].node}`);
}

process.stdout.write(JSON.stringify({ output: currentJson, visited, staticStore }));
"""


def _load_workflow() -> dict[str, Any]:
    return json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))


def _run_workflow(
    payload: dict[str, Any],
    static_store: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node runtime required for offline workflow execution tests")
    proc = subprocess.run(
        [
            node_bin,
            "-e",
            NODE_RUNNER_JS,
            "--",
            str(WORKFLOW_PATH),
            json.dumps(payload),
            json.dumps(static_store or {}),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Workflow runner failed: {proc.stderr}"
    result = json.loads(proc.stdout)
    return result["output"], result["visited"], result["staticStore"]


def test_regression_cab3132_required_fields_and_inactive_draft() -> None:
    assert WORKFLOW_PATH.is_file(), f"Missing workflow file: {WORKFLOW_PATH}"
    workflow = _load_workflow()

    for field in REQUIRED_TOP_LEVEL_FIELDS:
        assert field in workflow, f"Missing required top-level field: {field}"

    assert workflow["active"] is False
    assert isinstance(workflow["name"], str) and workflow["name"].strip()
    assert isinstance(workflow["nodes"], list) and len(workflow["nodes"]) >= len(
        REQUIRED_NODE_NAMES
    )
    assert isinstance(workflow["connections"], dict) and workflow["connections"]
    assert isinstance(workflow["settings"], dict) and workflow["settings"].get("executionOrder")

    node_ids = [node["id"] for node in workflow["nodes"]]
    node_names = [node["name"] for node in workflow["nodes"]]
    assert len(node_ids) == len(set(node_ids)), "Node IDs must be unique"
    assert len(node_names) == len(set(node_names)), "Node names must be unique"

    for node in workflow["nodes"]:
        assert isinstance(node.get("type"), str) and node["type"]
        assert isinstance(node.get("typeVersion"), (int, float))
        position = node.get("position")
        assert isinstance(position, list) and len(position) == 2
        assert all(isinstance(coord, (int, float)) for coord in position)


def test_regression_cab3132_manual_trigger_only_and_read_only_offline() -> None:
    workflow = _load_workflow()
    nodes = workflow["nodes"]

    triggers = [
        n for n in nodes if "trigger" in n["type"].lower() or "webhook" in n["type"].lower()
    ]
    assert len(triggers) == 1
    assert triggers[0]["type"] == "n8n-nodes-base.manualTrigger"
    assert triggers[0].get("disabled", False) is False

    for node in nodes:
        assert "credentials" not in node, f"Node {node['name']} must not declare credentials"
        if node["type"] in EXTERNAL_NODE_TYPES:
            assert node.get("disabled") is True, (
                f"External node {node['name']} ({node['type']}) must be disabled"
            )
            if node["type"] == "n8n-nodes-base.httpRequest":
                method = str(node.get("parameters", {}).get("method", "GET")).upper()
                assert method == "GET", f"External placeholder must remain read-only, got {method}"

        js_code = str(node.get("parameters", {}).get("jsCode", ""))
        lowered_js = js_code.lower()
        for forbidden_call in (
            "require(",
            "fetch(",
            "xmlhttprequest",
            "git push",
            "pr merge",
            "child_process",
        ):
            assert forbidden_call not in lowered_js, (
                f"Node {node['name']} contains disallowed runtime call {forbidden_call!r}"
            )

    raw_text = WORKFLOW_PATH.read_text(encoding="utf-8")
    urls = re.findall(r"https?://[^\s\"'\\]+", raw_text)
    assert urls, "Expected neutral placeholder URLs in workflow"
    for url in urls:
        parsed = urlparse(url)
        assert parsed.hostname is not None and parsed.hostname.endswith(".invalid"), (
            f"Non-placeholder hostname found in workflow: {url}"
        )

    ipv4_matches = re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", raw_text)
    assert not ipv4_matches, f"IPv4 literal found in workflow: {ipv4_matches}"


def test_regression_cab3132_connections_and_required_branches() -> None:
    workflow = _load_workflow()
    nodes_by_name = {node["name"]: node for node in workflow["nodes"]}

    for required_name in REQUIRED_NODE_NAMES:
        assert required_name in nodes_by_name, f"Missing required node: {required_name}"

    connections = workflow["connections"]
    for source_name, channel_map in connections.items():
        assert source_name in nodes_by_name, f"Connection source missing from nodes: {source_name}"
        for outputs in channel_map.values():
            assert isinstance(outputs, list)
            for branch_edges in outputs:
                assert isinstance(branch_edges, list)
                for edge in branch_edges:
                    target_name = edge["node"]
                    assert target_name in nodes_by_name, (
                        f"Connection target {target_name!r} from {source_name!r} does not exist"
                    )

    classification_switch = nodes_by_name["Classification Switch"]
    assert classification_switch["type"] == "n8n-nodes-base.switch"
    rules = classification_switch["parameters"]["rules"]["values"]
    branch_keys = [rule["outputKey"] for rule in rules]
    assert branch_keys == ["calm", "ambiguous", "safe_anomaly", "silent_source"]

    switch_outputs = connections["Classification Switch"]["main"]
    assert len(switch_outputs) == 4
    wired_targets = [branch[0]["node"] for branch in switch_outputs]
    assert wired_targets == [
        "Calm Branch",
        "Ambiguous Branch",
        "Safe Anomaly Branch",
        "Silent Source Branch",
    ]

    quota_outputs = connections["Quota Outcome Switch"]["main"]
    assert [branch[0]["node"] for branch in quota_outputs] == [
        "Simulated Primary Provider",
        "Alert Dedup",
    ]

    primary_outputs = connections["Primary Provider Switch"]["main"]
    assert [branch[0]["node"] for branch in primary_outputs] == [
        "Alert Dedup",
        "Simulated Backup Provider",
    ]


def test_regression_cab3132_no_secrets_or_forbidden_terms() -> None:
    raw_text = WORKFLOW_PATH.read_text(encoding="utf-8")
    lowered = raw_text.lower()

    for parts in FORBIDDEN_TERM_PARTS:
        term = "".join(parts)
        assert term not in lowered, f"Forbidden term matched in workflow JSON ({parts})"

    for parts in SECRET_PATTERN_PARTS:
        pattern = "".join(parts)
        assert not re.search(pattern, raw_text, flags=re.IGNORECASE), (
            f"Secret-like pattern matched in workflow JSON ({parts})"
        )


def test_regression_cab3132_branch_calm() -> None:
    output, visited, _ = _run_workflow({})

    assert output["classification"] == "calm"
    assert output["attempts"] == []
    assert output["alert_decision"] == "suppress_calm"
    assert output["read_only"] is True
    assert output["offline_simulation"] is True
    assert output["path"] == [
        "parse_normalise",
        "classify:calm",
        "branch:calm",
        "final_state",
    ]
    assert "Calm Branch" in visited
    assert "Daily Quota Gate" not in visited
    assert "Simulated Primary Provider" not in visited
    assert "Simulated Backup Provider" not in visited
    assert "External Notification Placeholder (Disabled):disabled_skipped" in visited


def test_regression_cab3132_branch_ambiguous_primary_success() -> None:
    output, visited, _ = _run_workflow(
        {
            "event_id": "evt-ambiguous-01",
            "signal_confidence": 0.45,
            "anomaly_score": 0.42,
        }
    )

    assert output["classification"] == "ambiguous"
    assert output["active_provider"] == "primary"
    assert output["alert_decision"] == "emit_alert"
    assert len(output["attempts"]) == 1
    assert output["attempts"][0]["provider"] == "primary"
    assert output["attempts"][0]["status"] == "success"
    assert output["attempts"][0]["simulated"] is True
    assert output["attempts"][0]["endpoint"].startswith("https://primary.example.invalid/")
    assert output["path"] == [
        "parse_normalise",
        "classify:ambiguous",
        "branch:ambiguous",
        "quota:allowed",
        "provider:primary_success",
        "dedup:allowed",
        "final_state",
    ]
    assert "Ambiguous Branch" in visited
    assert "Simulated Primary Provider" in visited
    assert "Simulated Backup Provider" not in visited


def test_regression_cab3132_branch_safe_anomaly_primary_success() -> None:
    output, visited, _ = _run_workflow(
        {
            "event_id": "evt-anomaly-01",
            "signal_confidence": 0.92,
            "anomaly_score": 0.88,
            "error_rate_pct": 8.5,
        }
    )

    assert output["classification"] == "safe_anomaly"
    assert output["active_provider"] == "primary"
    assert output["alert_decision"] == "emit_alert"
    assert output["alert_severity"] == "high"
    assert len(output["attempts"]) == 1
    assert output["attempts"][0]["verdict"] == "confirmed_anomaly"
    assert output["path"] == [
        "parse_normalise",
        "classify:safe_anomaly",
        "branch:safe_anomaly",
        "quota:allowed",
        "provider:primary_success",
        "dedup:allowed",
        "final_state",
    ]
    assert "Safe Anomaly Branch" in visited
    assert "Simulated Backup Provider" not in visited


@pytest.mark.parametrize(
    "payload",
    [
        {
            "event_id": "evt-silent-stale",
            "observed_at": "2026-01-15T10:30:00Z",
            "last_heartbeat_at": "2026-01-15T10:00:00Z",
            "silence_threshold_seconds": 900,
        },
        {
            "event_id": "evt-silent-missing",
            "observed_at": "2026-01-15T10:30:00Z",
            "last_heartbeat_at": None,
        },
    ],
)
def test_regression_cab3132_branch_silent_source(payload: dict[str, Any]) -> None:
    output, visited, _ = _run_workflow(payload)

    assert output["classification"] == "silent_source"
    assert output["attempts"] == []
    assert output["alert_decision"] == "emit_alert"
    assert output["alert_reason"] == "silent_source_detected"
    assert output["path"] == [
        "parse_normalise",
        "classify:silent_source",
        "branch:silent_source",
        "dedup:allowed",
        "final_state",
    ]
    assert "Silent Source Branch" in visited
    assert "Daily Quota Gate" not in visited
    assert "Simulated Primary Provider" not in visited


def test_regression_cab3132_primary_failure_falls_back_to_backup() -> None:
    output, visited, _ = _run_workflow(
        {
            "event_id": "evt-fallback-01",
            "signal_confidence": 0.9,
            "anomaly_score": 0.85,
            "provider_config": {
                "simulate_primary_failure": True,
                "simulate_backup_failure": False,
            },
        }
    )

    assert output["classification"] == "safe_anomaly"
    assert output["active_provider"] == "backup"
    assert output["alert_decision"] == "emit_alert"
    assert [(a["provider"], a["status"]) for a in output["attempts"]] == [
        ("primary", "failed"),
        ("backup", "success"),
    ]
    assert output["attempts"][0]["error_code"] == "SIMULATED_PRIMARY_UNAVAILABLE"
    assert output["attempts"][1]["endpoint"].startswith("https://backup.example.invalid/")
    assert output["path"] == [
        "parse_normalise",
        "classify:safe_anomaly",
        "branch:safe_anomaly",
        "quota:allowed",
        "provider:primary_failed",
        "provider:backup_success",
        "dedup:allowed",
        "final_state",
    ]
    assert "Simulated Primary Provider" in visited
    assert "Simulated Backup Provider" in visited


def test_regression_cab3132_both_providers_failing_escalates() -> None:
    output, visited, _ = _run_workflow(
        {
            "event_id": "evt-both-fail-01",
            "signal_confidence": 0.9,
            "anomaly_score": 0.91,
            "provider_config": {
                "simulate_primary_failure": True,
                "simulate_backup_failure": True,
            },
        }
    )

    assert output["classification"] == "safe_anomaly"
    assert output["active_provider"] == "none"
    assert output["alert_decision"] == "escalate_all_providers_failed"
    assert output["alert_severity"] == "critical"
    assert output["alert_reason"] == "all_providers_failed"
    assert [(a["provider"], a["status"]) for a in output["attempts"]] == [
        ("primary", "failed"),
        ("backup", "failed"),
    ]
    assert output["path"] == [
        "parse_normalise",
        "classify:safe_anomaly",
        "branch:safe_anomaly",
        "quota:allowed",
        "provider:primary_failed",
        "provider:backup_failed",
        "dedup:allowed",
        "final_state",
    ]
    assert "Simulated Primary Provider" in visited
    assert "Simulated Backup Provider" in visited


def test_regression_cab3132_daily_quota_and_utc_reset() -> None:
    base_event = {
        "signal_confidence": 0.9,
        "anomaly_score": 0.85,
        "quota_config": {"daily_limit": 2},
    }

    out1, _, state = _run_workflow(
        {
            **base_event,
            "event_id": "evt-q1",
            "source_id": "src-a",
            "observed_at": "2026-01-15T10:00:00Z",
        },
        static_store={},
    )
    assert out1["quota"] == {
        "day": "2026-01-15",
        "limit": 2,
        "used": 1,
        "remaining": 1,
        "allowed": True,
        "reset_applied": False,
    }
    assert len(out1["attempts"]) == 1

    out2, _, state = _run_workflow(
        {
            **base_event,
            "event_id": "evt-q2",
            "source_id": "src-b",
            "observed_at": "2026-01-15T11:00:00Z",
            "last_heartbeat_at": "2026-01-15T10:59:00Z",
        },
        static_store=state,
    )
    assert out2["quota"]["used"] == 2
    assert out2["quota"]["remaining"] == 0
    assert out2["quota"]["allowed"] is True
    assert out2["quota"]["reset_applied"] is False
    assert len(out2["attempts"]) == 1

    out3, visited3, state = _run_workflow(
        {
            **base_event,
            "event_id": "evt-q3",
            "source_id": "src-c",
            "observed_at": "2026-01-15T12:00:00Z",
            "last_heartbeat_at": "2026-01-15T11:59:00Z",
        },
        static_store=state,
    )
    assert out3["quota"]["allowed"] is False
    assert out3["quota"]["used"] == 2
    assert out3["quota"]["remaining"] == 0
    assert out3["quota"]["reset_applied"] is False
    assert out3["attempts"] == []
    assert out3["alert_decision"] == "emit_quota_exhausted"
    assert "quota:exhausted" in out3["path"]
    assert "Simulated Primary Provider" not in visited3

    out4, visited4, _ = _run_workflow(
        {
            **base_event,
            "event_id": "evt-q4",
            "source_id": "src-d",
            "observed_at": "2026-01-16T00:05:00Z",
            "last_heartbeat_at": "2026-01-16T00:04:00Z",
        },
        static_store=state,
    )
    assert out4["quota"] == {
        "day": "2026-01-16",
        "limit": 2,
        "used": 1,
        "remaining": 1,
        "allowed": True,
        "reset_applied": True,
    }
    assert len(out4["attempts"]) == 1
    assert "Simulated Primary Provider" in visited4


def test_regression_cab3132_alert_dedup_window_and_expiry() -> None:
    silent_base = {
        "source_id": "edge-gw-01",
        "last_heartbeat_at": None,
        "dedup_config": {"window_seconds": 1800},
    }

    first, _, state = _run_workflow(
        {**silent_base, "event_id": "evt-d1", "observed_at": "2026-01-15T10:00:00Z"},
        static_store={},
    )
    assert first["dedup"]["status"] == "unique_allowed"
    assert first["dedup"]["key"] == "silent_source|edge-gw-01|silent_source"
    assert first["alert_decision"] == "emit_alert"

    duplicate, _, state = _run_workflow(
        {**silent_base, "event_id": "evt-d2", "observed_at": "2026-01-15T10:15:00Z"},
        static_store=state,
    )
    assert duplicate["dedup"]["status"] == "duplicate_suppressed"
    assert duplicate["alert_decision"] == "suppress_duplicate"
    assert "dedup:suppressed" in duplicate["path"]

    other_source, _, state = _run_workflow(
        {
            **silent_base,
            "event_id": "evt-d3",
            "source_id": "edge-gw-02",
            "observed_at": "2026-01-15T10:16:00Z",
        },
        static_store=state,
    )
    assert other_source["dedup"]["status"] == "unique_allowed"
    assert other_source["alert_decision"] == "emit_alert"

    expired, _, _ = _run_workflow(
        {**silent_base, "event_id": "evt-d4", "observed_at": "2026-01-15T10:31:00Z"},
        static_store=state,
    )
    assert expired["dedup"]["status"] == "unique_allowed"
    assert expired["alert_decision"] == "emit_alert"
    assert "dedup:allowed" in expired["path"]
