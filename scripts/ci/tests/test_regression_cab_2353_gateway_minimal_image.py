"""Regression tests for CAB-2353: stoa-gateway ships a minimal runtime image.

The default (published) target must stay a static musl binary on a
digest-pinned distroless/static base, without shell or package manager,
running as a non-root user.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = ROOT / "stoa-gateway/Dockerfile"


def _stages() -> dict[str, list[str]]:
    stages: dict[str, list[str]] = {}
    current = None
    for raw in DOCKERFILE.read_text().splitlines():
        line = raw.strip()
        match = re.match(r"(?i)^FROM\s+(\S+)(?:\s+AS\s+(\S+))?", line)
        if match:
            current = (match.group(2) or match.group(1)).lower()
            stages[current] = [line]
        elif current is not None:
            stages[current].append(line)
    return stages


def test_regression_cab_2353_default_target_is_distroless_static_pinned() -> None:
    stages = _stages()
    last = list(stages)[-1]
    assert last == "runtime", "the published default target must be the last stage"
    base = stages["runtime"][0]
    assert re.match(
        r"(?i)^FROM gcr\.io/distroless/static-debian\d+@sha256:[0-9a-f]{64} AS runtime$", base
    ), base


def test_regression_cab_2353_runtime_is_non_root_without_shell_steps() -> None:
    body = "\n".join(_stages()["runtime"])
    assert re.search(r"^USER\s+(?!0\b|root\b)\S+", body, re.M), "runtime must run as non-root"
    assert not re.search(r"^(RUN|HEALTHCHECK\s+CMD\s+(?!\[))", body, re.M), (
        "distroless runtime has no shell: no RUN and no shell-form HEALTHCHECK"
    )
    assert "curl" not in body, "no curl-based probe in the distroless runtime"


def test_regression_cab_2353_builder_enforces_static_binary() -> None:
    stages = _stages()
    builder = "\n".join(stages["builder"])
    chef_base = stages["chef"][0]
    assert re.match(r"(?i)^FROM rust:[^@\s]*alpine[^@\s]*@sha256:[0-9a-f]{64} AS chef$", chef_base)
    assert "Requesting program interpreter" in builder
    assert "NEEDED" in builder


def test_regression_cab_2353_all_base_images_are_digest_pinned() -> None:
    for name, lines in _stages().items():
        image = lines[0].split()[1]
        if image.lower() in _stages():
            continue
        assert "@sha256:" in image, f"stage {name} uses an unpinned base image: {image}"
