# SPDX-License-Identifier: Apache-2.0
"""Emit the image block for Demo Smoke from rendered demo Compose JSON on stdin."""

import json
import re
import sys

PREFIX = "ghcr.io/stoa-platform/"
REPOS = {
    "demo-policy-init": "control-plane-api",
    "db-migrate": "control-plane-api",
    "control-plane-api": "control-plane-api",
    "control-plane-ui": "control-plane-ui",
    "portal": "portal",
    "stoa-gateway": "stoa-gateway",
    "stoa-gateway-staging": "stoa-gateway",
    "stoa-gateway-link": "stoa-gateway",
    "stoa-gateway-connect": "stoa-gateway",
}


def manifest(model, built):
    """Expand verified repository digests to one line per product service."""
    products = {
        k: v["image"] for k, v in model["services"].items() if v.get("image", "").startswith(PREFIX)
    }
    if products.keys() != REPOS.keys() or not built.keys() <= set(REPOS.values()):
        raise ValueError("Unexpected product set")
    pins, lines = {}, []
    for service, repo in sorted(REPOS.items()):
        path = PREFIX + repo
        match = re.fullmatch(
            re.escape(path) + r"(?::[\w.-]+)?(@sha256:[0-9a-f]{64})", products[service]
        )
        if not match or pins.setdefault(repo, match[1]) != match[1]:
            raise ValueError(f"Invalid or inconsistent pin for {service}")
        ref = built.get(repo, path + match[1])
        if not re.fullmatch(re.escape(path) + r"@sha256:[0-9a-f]{64}", ref):
            raise ValueError(f"Invalid build reference for {repo}")
        kind = "built" if repo in built else "pinned"
        lines.append(f"image {service} {kind} {ref}")
    return "\n".join(lines)


if __name__ == "__main__":
    # Optional JSON file maps built repositories to their immutable references.
    if len(sys.argv) > 2:
        sys.exit("Usage: demo_candidate_images.py [built.json] < compose.json")
    builds = {}
    if len(sys.argv) == 2:
        with open(sys.argv[1]) as source:
            builds = json.load(source)
    print(manifest(json.load(sys.stdin), builds))
