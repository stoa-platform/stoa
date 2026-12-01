#!/usr/bin/env python3
"""Select security scan build contexts, using the same Git diff as ci-gate."""

import json
import os
import re
import subprocess
from datetime import date
from pathlib import Path

COMPONENTS = ("control-plane-api", "portal", "stoa-gateway", "control-plane-ui", "keycloak")
WEB = {"portal", "control-plane-ui"}
# Images built from a Dockerfile.agent: container scan only (no SAST, no
# dependency audit job of their own). Name -> build context directory.
AGENT_IMAGES = {
    "agent-roles": "examples/agent-roles",
    "poc-roles-agents": "deploy/poc-roles-agents",
}
AGENT_DOCKERFILE = "Dockerfile.agent"
FULL_SCAN_EVENTS = {"merge_group", "push", "schedule", "workflow_dispatch"}
# HIGH findings tolerated by the fixable HIGH+ gate, per component and per
# vulnerability ID, until REPORT_ONLY_UNTIL. Every other HIGH finding blocks,
# and CRITICAL always blocks (CAB-2588 / #3103). The findings stay visible in
# the SARIF report (GitHub Security), which never reads this list.
# CAB-2711 / CAB-2735: guava 33.6.0-jre ships inside the Keycloak distribution
# (fixed in 33.7.2) and cannot be replaced cleanly in the image; sqlite-libs is
# patched in keycloak/Dockerfile and is no longer tolerated.
REPORT_ONLY = {"keycloak": ("CVE-2026-102554",)}
REPORT_ONLY_UNTIL = date(2026, 12, 31)
COMMON = {
    "LICENSE", "NOTICE", ".dockerignore", "scripts/ci/release_legal.py",
    ".github/workflows/security-scan.yml", ".github/scripts/security-scan-changes.py",
    "scripts/ci/tests/test_security_scan_paths.py",
}
SAST_COMMON = {
    ".github/workflows/ci-gate.yml", "pyproject.toml", ".bandit",
    ".eslintrc", ".eslintrc.json", ".eslintrc.js", ".eslintrc.cjs",
    "eslint.config.js", "eslint.config.mjs", "eslint.config.cjs",
    "Cargo.toml", "Cargo.lock", "rust-toolchain", "rust-toolchain.toml",
    "clippy.toml", ".clippy.toml",
}


def web_filters() -> dict[str, list[str]]:
    """Share SAST inputs with paths-filter without duplicating global rules."""
    common = ["shared/**", "tsconfig.base.json", ".cargo/**", *sorted(COMMON | SAST_COMMON)]
    return {component: [
        "{" + ",".join([f"{component}/**", *common]) + "}",
        "!**/*.{md,mdx}", "!.claude/**",
    ] for component in sorted(WEB)}


def _relevant_paths(event: str, paths: list[str], *, sast: bool = False) -> list[str] | None:
    """Changed paths that can affect a scan, or None when every target is scanned."""
    if event in FULL_SCAN_EVENTS:
        return None
    if event != "pull_request":
        raise ValueError(f"Unsupported scan event: {event}")
    # SAST still scans executable files under docs/; prose needs neither scan.
    return [p for p in paths if not (
        p.endswith((".md", ".mdx")) or (not sast and "docs" in Path(p).parts)
        or p.startswith(".claude/")
    )]


def select_agent_images(event: str, paths: list[str]) -> list[str]:
    """Agent images whose build context (or a shared scan input) changed."""
    relevant = _relevant_paths(event, paths)
    if relevant is None:
        return list(AGENT_IMAGES)
    return [name for name, directory in AGENT_IMAGES.items() if any(
        p in COMMON or p.startswith(f"{directory}/") for p in relevant
    )]


def high_exceptions(name: str) -> str:
    """Space-separated vulnerability IDs the HIGH gate tolerates today for a scan target."""
    if date.today() > REPORT_ONLY_UNTIL:
        return ""
    ids = REPORT_ONLY.get(name, ())
    if not all(re.fullmatch(r"CVE-\d{4}-\d{4,}", vuln) for vuln in ids):
        raise ValueError(f"Invalid report-only vulnerability ID for {name}: {ids}")
    return " ".join(ids)


def container_matrix(components: list[str], images: list[str]) -> dict[str, list[dict[str, str | bool]]]:
    return {"component": [
        *({"name": c, "path": c, "context": "." if c in WEB else c, "dockerfile": "Dockerfile",
           "blocking": True, "high_exceptions": high_exceptions(c)}
          for c in components),
        *({"name": name, "path": AGENT_IMAGES[name], "context": AGENT_IMAGES[name],
           "dockerfile": AGENT_DOCKERFILE, "blocking": True, "high_exceptions": high_exceptions(name)}
          for name in images),
    ]}


def select_components(event: str, paths: list[str], *, sast: bool = False) -> list[str]:
    relevant = _relevant_paths(event, paths, sast=sast)
    if relevant is None:
        return list(COMPONENTS)
    paths = relevant
    return [component for component in COMPONENTS if any(
        p in COMMON or p.startswith(f"{component}/")
        or (sast and (p in SAST_COMMON or p.startswith(".cargo/")))
        or (component in WEB and (p.startswith("shared/") or p == "tsconfig.base.json"))
        for p in paths
    )]


def main() -> None:
    event = os.environ["EVENT_NAME"]
    paths = []
    if event == "pull_request":
        # NUL delimiters and no rename folding preserve both sides of moves.
        diff = subprocess.run(
            ["git", "diff", "-z", "--no-renames", "--name-only",
             os.environ["BASE_SHA"], os.environ["HEAD_SHA"]],
            check=True, capture_output=True,
        )
        paths = [os.fsdecode(p) for p in diff.stdout.split(b"\0") if p]
    selected = select_components(event, paths)
    sast = select_components(event, paths, sast=True)
    images = select_agent_images(event, paths)
    matrix = container_matrix(selected, images)
    outputs = {c: str(c in selected).lower() for c in COMPONENTS}
    outputs.update({"container-scan": str(bool(selected or images)).lower(),
                    "container-matrix": json.dumps(matrix, separators=(",", ":")),
                    "web-filters": json.dumps(web_filters(), separators=(",", ":")),
                    "sast-rust": str("stoa-gateway" in sast).lower(),
                    "sast-python": str("control-plane-api" in sast).lower(),
                    "sast-javascript": str(bool(WEB.intersection(sast))).lower()})
    text = "".join(f"{key}={value}\n" for key, value in outputs.items())
    print(text, end="")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write(text)


if __name__ == "__main__":
    main()
