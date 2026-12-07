"""Regression tests: the distroless Python images carry the fixed libssl3t64.

gcr.io/distroless/cc-debian13 (base digest pinned in these Dockerfiles) still
ships libssl3t64 3.5.9-1~deb13u1, affected by CVE-2026-107494 and
CVE-2026-124709. The runtime-libs stage downloads the trixie-security build and
its files and dpkg status.d entries (control fields and md5sums) overwrite the
base ones. Drop the pin, and these tests, once the base digest ships
3.5.10-1~deb13u1 or later.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILES = (
    "control-plane-api/Dockerfile",
    "deploy/poc-roles-agents/Dockerfile.agent",
    "examples/agent-roles/Dockerfile.agent",
)
FIXED = (3, 5, 10)


def _stages(path: str) -> dict[str, str]:
    """Return each stage's instructions, keyed by stage name, continuation lines joined."""
    text = (ROOT / path).read_text().replace("\\\n", " ")
    stages: dict[str, list[str]] = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        match = re.match(r"(?i)^FROM\s+(\S+)(?:\s+AS\s+(\S+))?", line)
        if match:
            current = (match.group(2) or match.group(1)).lower()
            stages[current] = [line]
        elif current is not None and line and not line.startswith("#"):
            stages[current].append(line)
    return {name: "\n".join(lines) for name, lines in stages.items()}


@pytest.mark.parametrize("dockerfile", DOCKERFILES)
def test_regression_libssl3t64_pinned_to_fixed_version(dockerfile: str) -> None:
    stage = _stages(dockerfile)["runtime-libs"]
    match = re.search(r"\blibssl3t64=(\d+)\.(\d+)\.(\d+)-\S+", stage)
    assert match, f"{dockerfile}: runtime-libs must download libssl3t64 at a pinned version"
    version = tuple(int(part) for part in match.groups())
    assert version >= FIXED, f"{dockerfile}: libssl3t64 {version} is older than {FIXED}"


@pytest.mark.parametrize("dockerfile", DOCKERFILES)
def test_regression_libssl3t64_status_d_records_md5sums(dockerfile: str) -> None:
    stage = _stages(dockerfile)["runtime-libs"]
    assert 'dpkg-deb --field "$deb" > "/rootfs/var/lib/dpkg/status.d/$pkg"' in stage
    # The base keeps libssl3t64.md5sums next to its control file: it must be
    # replaced too, or it would keep the 3.5.9 hashes.
    assert 'dpkg-deb --info "$deb" md5sums > "/rootfs/var/lib/dpkg/status.d/$pkg.md5sums"' in stage
    # The base also ships the libssl3t64 changelogs: the stage keeps the new
    # ones so that they match the new md5sums.
    assert "! -path '*/doc/libssl3t64/*'" in stage


@pytest.mark.parametrize("dockerfile", DOCKERFILES)
def test_regression_libssl3t64_overlays_distroless_base(dockerfile: str) -> None:
    stages = _stages(dockerfile)
    assert list(stages)[-1] == "runtime", f"{dockerfile}: runtime must stay the default target"
    runtime = stages["runtime"]
    base = runtime.splitlines()[0]
    assert re.match(
        r"(?i)^FROM gcr\.io/distroless/cc-debian13@sha256:[0-9a-f]{64} AS runtime$", base
    ), base
    assert "COPY --from=runtime-libs /rootfs/ /" in runtime
