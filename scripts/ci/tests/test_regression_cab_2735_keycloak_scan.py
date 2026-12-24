"""Regression tests for Keycloak RPM updates and the Trivy HIGH gate."""

from __future__ import annotations

import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SELECTOR = ROOT / ".github/scripts/security-scan-changes.py"
ADVISORY = "CVE-2026-102554"
WORKFLOW = (ROOT / ".github/workflows/security-scan.yml").read_text()
JOBS = yaml.safe_load(WORKFLOW)["jobs"]
STEPS = {step["name"]: step for step in JOBS["container-scan"]["steps"]}


def test_matrix_carries_report_only_deadline(tmp_path: Path) -> None:
    detector = JOBS["scan-changes"]
    step = next(step for step in detector["steps"] if step.get("id") == "matrix")
    assert step["env"]["MATRIX"] == "${{ steps.diff.outputs.container-matrix }}"
    assert detector["outputs"]["container-matrix"] == "${{ steps.matrix.outputs.container-matrix }}"
    assert JOBS["container-scan"]["strategy"]["matrix"] == "${{ fromJSON(needs.scan-changes.outputs.container-matrix) }}"
    scan = runpy.run_path(str(SELECTOR))
    assert scan["REPORT_ONLY_UNTIL"].isoformat() not in WORKFLOW
    matrix = scan["container_matrix"](["keycloak"], ["agent-roles"])
    output = tmp_path / "output"
    subprocess.run([sys.executable, "-c", step["run"]], check=True, cwd=ROOT,
                   env=dict(os.environ, MATRIX=json.dumps(matrix), GITHUB_OUTPUT=str(output)))
    key, value = output.read_text().strip().split("=", 1)
    assert key == "container-matrix"
    for target in matrix["component"]:
        target["report_only_until"] = scan["REPORT_ONLY_UNTIL"].isoformat()
    assert json.loads(value) == matrix


def _write_high_exceptions(
    tmp_path: Path, deadline: str, exceptions: str = ADVISORY, component: str = "keycloak",
) -> Path | None:
    """Execute the same exception policy generator as the container scan."""
    writer = STEPS["Write HIGH gate exceptions"]
    gate = STEPS["Run Trivy (fail on fixable HIGH+)"]
    assert writer["shell"] == "python"
    assert list(STEPS).index(writer["name"]) < list(STEPS).index(gate["name"])
    assert writer["env"] == {
        "COMPONENT": "${{ matrix.component.name }}",
        "EXCEPTIONS": "${{ matrix.component.high_exceptions }}",
        "REPORT_ONLY_UNTIL": "${{ matrix.component.report_only_until }}",
    }
    assert gate["with"]["ignore-policy"] == "${{ steps." + writer["id"] + ".outputs.policy }}"
    output, summary = tmp_path / "output", tmp_path / "summary"
    output.write_text("")
    summary.write_text("")
    env = dict(os.environ, COMPONENT=component, EXCEPTIONS=exceptions, REPORT_ONLY_UNTIL=deadline,
               RUNNER_TEMP=str(tmp_path), GITHUB_OUTPUT=str(output), GITHUB_STEP_SUMMARY=str(summary))
    subprocess.run([sys.executable, "-c", writer["run"]], cwd=tmp_path, env=env, check=True)
    if not output.read_text():
        return None
    assert deadline in summary.read_text()
    key, path = output.read_text().strip().split("=", 1)
    assert key == "policy" and Path(path).parent == tmp_path
    return Path(path)


def test_regression_cab_2735_high_gate_reads_only_matrix_exceptions(tmp_path: Path) -> None:
    assert _write_high_exceptions(tmp_path, "2099-01-01", "") is None
    with pytest.raises(subprocess.CalledProcessError):
        _write_high_exceptions(tmp_path, "2099-01-01", component="portal")
    with pytest.raises(subprocess.CalledProcessError):
        _write_high_exceptions(tmp_path, "2099-01-01", ADVISORY + " CVE-2026-1234")


def test_regression_cab_2735_high_gate_tolerates_only_listed_ids(tmp_path: Path) -> None:
    """Replay the same advisory across packages, severities and expiry dates with real Trivy."""
    gate = STEPS["Run Trivy (fail on fixable HIGH+)"]
    env = {key: value for key, value in os.environ.items() if not key.startswith("TRIVY_")}
    env["TRIVY_IGNOREFILE"] = gate["env"]["TRIVY_IGNOREFILE"]
    (tmp_path / ".trivyignore").write_text(ADVISORY + "\n")

    def replay(findings: list[dict[str, str]], deadline: str = "2099-01-01") -> list[dict[str, str]]:
        policy = _write_high_exceptions(tmp_path, deadline)
        report = tmp_path / "report.json"
        report.write_text(json.dumps({"SchemaVersion": 2, "ArtifactName": "fixture",
                                     "ArtifactType": "container_image", "Results": [
                                         {"Target": "fixture", "Class": "lang-pkgs", "Type": "jar",
                                          "Vulnerabilities": findings}]}))
        args = ["trivy", "convert", "--format", "json", "--severity", gate["with"]["severity"],
                "--exit-code", gate["with"]["exit-code"]]
        if policy:
            args.extend(["--ignore-policy", str(policy)])
        proc = subprocess.run([*args, str(report)], cwd=tmp_path, env=env, capture_output=True, text=True)
        assert proc.stdout, proc.stderr
        remaining = json.loads(proc.stdout)["Results"][0].get("Vulnerabilities", [])
        assert proc.returncode == int(bool(remaining)), proc.stderr
        return remaining

    guava = {"VulnerabilityID": ADVISORY, "PkgName": "com.google.guava:guava",
             "InstalledVersion": "33.6.0-jre", "FixedVersion": "33.7.2", "Severity": "HIGH"}
    other = dict(guava, PkgName="org.example:other")
    sqlite = {"VulnerabilityID": "CVE-2026-119373", "PkgName": "sqlite-libs",
              "InstalledVersion": "3.34.1-11.el9_8", "FixedVersion": "3.34.1-12.el9_9", "Severity": "HIGH"}
    assert replay([guava]) == []
    assert {v["PkgName"] for v in replay([guava, other, sqlite])} == {other["PkgName"], sqlite["PkgName"]}
    assert replay([dict(guava, Severity="CRITICAL")])
    assert replay([dict(guava, VulnerabilityID="CVE-2026-1234")])
    assert replay([guava], "2000-01-01")


def test_regression_cab_2735_keycloak_sqlite_libs_is_patched() -> None:
    """sqlite-libs 3.34.1-13.el9_9 is installed on a full rootfs copy and copied with its rpm database."""
    dockerfile = (ROOT / "keycloak/Dockerfile").read_text()
    stage = dockerfile.split(" AS sqlite-update\n", 1)[1].split("\nFROM ", 1)[0]
    assert "ARG SQLITE_LIBS_VERSION=3.34.1-13.el9_9" in stage
    # Upgrade on a copy of the whole Keycloak rootfs, never on an empty one
    # (an empty installroot would replace /var/lib/rpm and hide the other packages).
    assert re.search(r"^COPY --from=quay\.io/keycloak/keycloak:\S+ / /mnt/rootfs$", stage, flags=re.M)
    assert "--installroot /mnt/rootfs" in stage
    runtime = dockerfile.rsplit("\nFROM ", 1)[1]
    assert sorted(re.findall(r"^COPY --from=sqlite-update (.+)$", runtime, flags=re.M)) == [
        "/mnt/patched-out/ /",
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


def test_regression_cve_2026_149235_keycloak_nss_is_patched() -> None:
    """Every NSPR/NSS package is upgraded, checked against its floor, and copied to the runtime image."""
    stage = (ROOT / "keycloak/Dockerfile").read_text().split(" AS sqlite-update\n", 1)[1].split("\nFROM ", 1)[0]
    packages = "nspr nss nss-softokn nss-softokn-freebl nss-sysinit nss-util"
    assert "ARG NSPR_MIN_VERSION=4.39.0-8.el9_8" in stage
    assert "ARG NSS_MIN_VERSION=3.124.0-8.el9_8" in stage
    assert packages in stage.split("dnf upgrade", 1)[1].split(";", 1)[0]
    check = stage.split(f"for p in {packages}; do", 1)[1].split("done;", 1)[0]
    assert "rpm --root /mnt/rootfs -q" in check and '"$p"' in check
    assert "NSPR_MIN_VERSION" in check and "NSS_MIN_VERSION" in check
    assert "rpm.vercmp" in check and "-ge 0" in check
    file_list = stage.split("%{FILENAMES}", 1)[1].split("/tmp/patched-files", 1)[0]
    assert packages in file_list


def test_regression_cab_3048_keycloak_guava_is_patched_and_blocking() -> None:
    """Keycloak 26.8.3 ships Guava 33.7.2-jre in the official distribution."""
    dockerfile = (ROOT / "keycloak/Dockerfile").read_text()
    refs = re.findall(r"^(?:FROM |COPY --from=)(quay\.io/keycloak/keycloak:\S+)", dockerfile, re.M)
    assert len(refs) == 3 and len(set(refs)) == 1
    version = refs[0].split(":")[1].split("@")[0]
    assert tuple(map(int, version.split("."))) >= (26, 8, 3)
    scan = runpy.run_path(str(SELECTOR))
    target, = scan["container_matrix"](["keycloak"], [])["component"]
    assert target["blocking"] is True and target["high_exceptions"] == ""
