"""Exercise the API shard and combined-coverage gates with real pytest runs."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest
import yaml
from coverage import CoverageData

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/reusable-python-ci.yml").read_text())
JOBS = WORKFLOW["jobs"]


def run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("COV_CORE_")}
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)


def shard_identities(report: ET.Element) -> set[str]:
    # Pytest versions differ in whether JUnit names include xdist's group suffix.
    identities = [c.attrib["name"].partition("@")[0] for c in report.iter("testcase")]
    counts = Counter(identities)
    assert all(count == 1 for count in counts.values()), f"Repeated test identities: {counts}"
    return set(identities)


@pytest.mark.parametrize("duplicate", ("test_0", "test_0@group0"))
def test_repeated_identity_within_one_shard_fails(duplicate: str) -> None:
    report = ET.fromstring(f'<testsuite><testcase name="test_0"/><testcase name="{duplicate}"/></testsuite>')
    with pytest.raises(AssertionError):
        shard_identities(report)


def aggregate(cwd: Path, count: int = 4) -> subprocess.CompletedProcess[str]:
    step = next(s for s in JOBS["coverage"]["steps"] if s.get("name") == "Combine coverage and enforce threshold")
    # Dependencies are installed by the test workflow; exercise the production gate itself.
    script = "\n".join(line for line in step["run"].splitlines() if "pip install" not in line)
    script = script.replace("${{ inputs.coverage-threshold }}", "70")
    return run(["bash", "-eo", "pipefail", "-c", f"COMPONENT=component\nTEST_SHARDS={count}\n" + script], cwd)


def test_workflow_keeps_shards_and_combined_coverage_required() -> None:
    api = yaml.safe_load((ROOT / ".github/workflows/control-plane-api-ci.yml").read_text())
    assert api["jobs"]["ci"]["with"]["test-shards"] == 4
    assert api["jobs"]["ci"]["with"]["parallel-tests"] is True
    assert api["jobs"]["ci"]["with"]["test-markers"] == "not integration"
    assert api["jobs"]["ci"]["with"]["coverage-threshold"] == 70
    assert JOBS["test"]["strategy"]["fail-fast"] is False
    matrix = JOBS["test"]["strategy"]["matrix"]["shard"]
    assert "inputs.test-shards == 4 && '[1,2,3,4]'" in matrix
    assert "inputs.test-shards == 2 && '[1,2]'" in matrix
    assert JOBS["lint"]["if"] == "inputs.test-shards > 1"
    assert set(JOBS["coverage"]["needs"]) == {"lint", "test"}
    assert JOBS["coverage"]["if"] == "always() && inputs.test-shards > 1"
    steps = JOBS["test"]["steps"]
    command = next(s["run"] for s in steps if s["name"] == "Run tests")
    assert "--splits {0} --group {1} --splitting-algorithm least_duration', inputs.test-shards, matrix.shard" in command
    assert "-n auto --dist loadgroup" in command
    assert "--cov-fail-under=${{ inputs.test-shards > 1 && '0' || inputs.coverage-threshold }}" in command
    downloads = [s for s in JOBS["coverage"]["steps"] if s.get("uses", "").startswith("actions/download-artifact@")]
    assert len(downloads) == 4
    for i, step in enumerate(downloads, 1):
        assert step["with"]["name"] == "coverage-${{ inputs.component }}-" + str(i)
        assert step["with"]["path"] == "${{ inputs.component }}/coverage-shards/" + str(i)
        assert step.get("if") == ("inputs.test-shards == 4" if i > 2 else None)
    gate = JOBS["coverage"]["steps"][0]
    assert gate["env"] == {"TEST_RESULT": "${{ needs.test.result }}", "LINT_RESULT": "${{ needs.lint.result }}"}
    env = {**os.environ, "TEST_RESULT": "success", "LINT_RESULT": "success"}
    for job in gate["env"]:
        for state in ("failure", "cancelled", "skipped", ""):
            proc = subprocess.run(["bash", "-c", gate["run"]], env=env | {job: state})
            assert proc.returncode != 0
    assert subprocess.run(["bash", "-c", gate["run"]], env=env).returncode == 0
    upload = next(s for s in JOBS["test"]["steps"] if s.get("name") == "Upload coverage shard")
    assert upload["with"]["include-hidden-files"] is True
    assert upload["with"]["if-no-files-found"] == "error"


@pytest.mark.parametrize("count", (2, 4))
def test_real_shards_are_disjoint_complete_and_combined_coverage_is_enforced(tmp_path: Path, count: int) -> None:
    project = tmp_path / "component"
    (project / "src").mkdir(parents=True)
    (project / "src/__init__.py").write_text("")
    source = "\n".join(f"def f{i}(flag):\n    a = {i}\n    if flag:\n        return a + 1\n    return a + 3\n" for i in range(8))
    (project / "src/sample.py").write_text(source)
    tests = "from src import sample\nimport pytest\n" + "\n".join(
        f"@pytest.mark.xdist_group('group{i % 2}')\ndef test_{i}():\n    assert sample.f{i}(True) == {i + 1}\n    assert sample.f{i}(False) == {i + 3}\n" for i in range(8)
    )
    (project / "test_sample.py").write_text(tests)
    (project / "pyproject.toml").write_text('[tool.coverage.run]\nsource = ["src"]\nbranch = true\n[tool.coverage.report]\nfail_under = 70\n')
    selected = []
    for shard in range(1, count + 1):
        runner = tmp_path / f"runner-{shard}/component"
        shutil.copytree(project, runner, ignore=shutil.ignore_patterns("coverage-shards"))
        proc = run([sys.executable, "-m", "pytest", "test_sample.py", "-q", "-n", "2", "--dist", "loadgroup",
                    "--splits", str(count), "--group", str(shard), "--splitting-algorithm", "least_duration",
                    "--cov=src", "--cov-fail-under=0", f"--junitxml=results-{shard}.xml"], runner)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        selected.append(shard_identities(ET.parse(runner / f"results-{shard}.xml").getroot()))
        assert run([sys.executable, "-m", "coverage", "report", "--fail-under=70"], runner).returncode != 0
        destination = project / f"coverage-shards/{shard}"
        destination.mkdir(parents=True)
        (runner / ".coverage").rename(destination / f".coverage.shard-{shard}")
    assert all(selected)
    assert Counter(test for shard in selected for test in shard) == Counter(f"test_{i}" for i in range(8))
    combined = aggregate(project, count)
    assert combined.returncode == 0, combined.stdout + combined.stderr
    rates = ET.parse(project / "coverage.xml").getroot().attrib
    assert float(rates["line-rate"]) == float(rates["branch-rate"]) == 1

    # New uncovered code must still fail the production aggregate threshold.
    with (project / "src/sample.py").open("a") as target:
        target.write("\n".join(f"uncovered_{i} = {i}" for i in range(100)))
    assert aggregate(project, count).returncode != 0


@pytest.mark.parametrize("invalid_shard", (1, 2, 3, 4))
@pytest.mark.parametrize("invalid_data", ("missing", "malformed", "empty-file", "empty-database"))
def test_unusable_coverage_shard_fails(tmp_path: Path, invalid_shard: int, invalid_data: str) -> None:
    source = tmp_path / "src/sample.py"
    source.parent.mkdir()
    source.write_text("answer = 42\n")
    (tmp_path / "pyproject.toml").write_text("[tool.coverage.report]\nfail_under = 70\n")
    for shard in range(1, 5):
        if shard == invalid_shard and invalid_data == "missing":
            continue
        path = tmp_path / f"coverage-shards/{shard}/.coverage.shard-{shard}"
        path.parent.mkdir(parents=True)
        if shard == invalid_shard and invalid_data != "empty-database":
            path.write_text("not a coverage database" if invalid_data == "malformed" else "")
        else:
            data = CoverageData(basename=str(path))
            data.add_lines({str(source): set() if shard == invalid_shard else {1}})
            data.write()
            data.close()
    assert aggregate(tmp_path).returncode != 0
