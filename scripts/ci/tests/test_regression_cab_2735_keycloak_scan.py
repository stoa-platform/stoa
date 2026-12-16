"""Regression tests for CAB-2735: Keycloak RPM updates and Trivy HIGH gate."""

from __future__ import annotations

import json
import os
import re
import runpy
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]


def _write_high_exceptions(tmp_path: Path, exceptions: str) -> Path:
    """Run the workflow step that writes the HIGH gate exception file."""
    job = yaml.safe_load((ROOT / ".github/workflows/security-scan.yml").read_text())["jobs"]["container-scan"]
    step = next(step for step in job["steps"] if step["name"] == "Write HIGH gate exceptions")
    ignorefile = tmp_path / "runner-temp" / "trivy-high-exceptions"
    ignorefile.parent.mkdir(exist_ok=True)
    assert step["env"]["IGNOREFILE"] == "${{ runner.temp }}/trivy-high-exceptions"
    assert step["env"]["EXCEPTIONS"] == "${{ matrix.component.high_exceptions }}"
    proc = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]], cwd=tmp_path,
                          env=dict(os.environ, EXCEPTIONS=exceptions, IGNOREFILE=str(ignorefile)),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return ignorefile


def test_regression_cab_2735_high_gate_reads_only_matrix_exceptions(tmp_path: Path) -> None:
    """The HIGH gate ignore file is generated per run from REPORT_ONLY, never read from the repository."""
    job = yaml.safe_load((ROOT / ".github/workflows/security-scan.yml").read_text())["jobs"]["container-scan"]
    names = [step["name"] for step in job["steps"]]
    gate = job["steps"][names.index("Run Trivy (fail on fixable HIGH+)")]
    assert gate["env"]["TRIVY_IGNOREFILE"] == "${{ runner.temp }}/trivy-high-exceptions"
    assert not gate["with"].get("trivyignores")
    assert names.index("Write HIGH gate exceptions") < names.index("Run Trivy (fail on fixable HIGH+)")
    (tmp_path / ".trivyignore").write_text("CVE-2000-0001\n")
    assert _write_high_exceptions(tmp_path, "").read_text() == ""
    listed = _write_high_exceptions(tmp_path, "CVE-2026-102554 CVE-2026-1").read_text()
    assert listed == "CVE-2026-102554\nCVE-2026-1\n"
    assert "CVE-2000-0001" not in listed


@pytest.mark.skipif(shutil.which("trivy") is None, reason="requires the Trivy executable")
def test_regression_cab_2735_high_gate_tolerates_only_listed_ids(tmp_path: Path) -> None:
    """Only explicitly listed IDs are tolerated in this synthetic matrix."""
    job = yaml.safe_load((ROOT / ".github/workflows/security-scan.yml").read_text())["jobs"]["container-scan"]
    gate = next(step for step in job["steps"] if step["name"] == "Run Trivy (fail on fixable HIGH+)")
    ignorefile = _write_high_exceptions(tmp_path, "CVE-2026-102554")
    exit_code = gate["with"]["exit-code"].replace("${{ matrix.component.blocking && '1' || '0' }}", "1")
    env = {key: value for key, value in os.environ.items() if not key.startswith("TRIVY_")}
    env["TRIVY_IGNOREFILE"] = str(ignorefile)

    def replay(findings: list[dict[str, str]]) -> subprocess.CompletedProcess[str]:
        report = tmp_path / "report.json"
        report.write_text(json.dumps({"SchemaVersion": 2, "ArtifactName": "fixture",
                                     "ArtifactType": "container_image", "Results": [
                                         {"Target": "fixture", "Class": "lang-pkgs", "Type": "jar",
                                          "Vulnerabilities": findings}]}))
        return subprocess.run(["trivy", "convert", "--format", "json", "--severity", gate["with"]["severity"],
                               "--exit-code", exit_code, str(report)],
                              cwd=tmp_path, env=env, capture_output=True, text=True)

    guava = {"VulnerabilityID": "CVE-2026-102554", "PkgName": "com.google.guava:guava",
             "InstalledVersion": "33.6.0-jre", "FixedVersion": "33.7.2", "Severity": "HIGH"}
    sqlite = {"VulnerabilityID": "CVE-2026-119373", "PkgName": "sqlite-libs",
              "InstalledVersion": "3.34.1-11.el9_8", "FixedVersion": "3.34.1-12.el9_9", "Severity": "HIGH"}
    tolerated = replay([guava])
    assert tolerated.returncode == 0, tolerated.stderr
    blocked = replay([guava, sqlite])
    assert blocked.returncode == 1, blocked.stderr
    remaining = json.loads(blocked.stdout)["Results"][0]["Vulnerabilities"]
    assert [v["VulnerabilityID"] for v in remaining] == ["CVE-2026-119373"]


def test_regression_cab_2735_keycloak_sqlite_libs_is_patched() -> None:
    """sqlite-libs 3.34.1-12.el9_9 is installed on a full rootfs copy and copied with its rpm database."""
    dockerfile = (ROOT / "keycloak/Dockerfile").read_text()
    stage = dockerfile.split(" AS sqlite-update\n", 1)[1].split("\nFROM ", 1)[0]
    assert "ARG SQLITE_LIBS_VERSION=3.34.1-12.el9_9" in stage
    # Upgrade on a copy of the whole Keycloak rootfs, never on an empty one
    # (an empty installroot would replace /var/lib/rpm and hide the other packages).
    assert re.search(r"^COPY --from=quay\.io/keycloak/keycloak:\S+ / /mnt/rootfs$", stage, flags=re.M)
    assert "--installroot /mnt/rootfs" in stage
    runtime = dockerfile.rsplit("\nFROM ", 1)[1]
    # CAB-2735 also stages the patched glibc tree from the same build stage.
    assert sorted(re.findall(r"^COPY --from=sqlite-update (.+)$", runtime, flags=re.M)) == [
        "/mnt/glibc-out/ /",
        "/mnt/rootfs/usr/lib64/libsqlite3.so.0.8.6 /usr/lib64/libsqlite3.so.0.8.6",
        "/mnt/rootfs/var/lib/rpm/ /var/lib/rpm/",
    ]


def test_regression_cab_3035_keycloak_glibc_accepts_newer_ubi_releases() -> None:
    """UBI replaces old builds. Select by name and enforce the floor on each installed RPM."""
    stage = (ROOT / "keycloak/Dockerfile").read_text().split(" AS sqlite-update\n", 1)[1].split("\nFROM ", 1)[0]
    assert "ARG GLIBC_MIN_VERSION=2.34-290.el9_9.3" in stage
    upgrade = stage.split("dnf upgrade", 1)[1].split(";", 1)[0]
    assert "glibc glibc-common glibc-langpack-en" in upgrade
    check = stage.split("for p in glibc glibc-common glibc-langpack-en; do", 1)[1].split("done;", 1)[0]
    assert "rpm --root /mnt/rootfs -q" in check and '"$p"' in check
    assert "rpm.vercmp" in check and "GLIBC_MIN_VERSION" in check and "-ge 0" in check


def test_regression_cab_3048_keycloak_guava_is_patched_and_blocking() -> None:
    """Keycloak 26.8.3 ships Guava 33.7.2-jre in the official distribution."""
    dockerfile = (ROOT / "keycloak/Dockerfile").read_text()
    refs = re.findall(r"^(?:FROM |COPY --from=)(quay\.io/keycloak/keycloak:\S+)", dockerfile, re.M)
    assert len(refs) == 3 and len(set(refs)) == 1
    version = refs[0].split(":")[1].split("@")[0]
    assert tuple(map(int, version.split("."))) >= (26, 8, 3)
    scan = runpy.run_path(str(ROOT / ".github/scripts/security-scan-changes.py"))
    target, = scan["container_matrix"](["keycloak"], [])["component"]
    assert target["blocking"] is True and target["high_exceptions"] == ""
