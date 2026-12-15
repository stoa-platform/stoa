"""Keep both agent builds on the same hashed dependencies (CAB-2694)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
POC = ROOT / "deploy/poc-roles-agents/requirements-agent.txt"
EXAMPLE = ROOT / "examples/agent-roles/requirements-agent.txt"


def test_agent_requirements_are_identical() -> None:
    poc, example = POC.read_bytes(), EXAMPLE.read_bytes()
    assert poc, "deploy/poc-roles-agents/requirements-agent.txt is empty"
    assert poc == example, (
        "deploy/poc-roles-agents/requirements-agent.txt and "
        "examples/agent-roles/requirements-agent.txt must stay identical"
    )
