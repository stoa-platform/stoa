"""Signed release tags and SBOMs, exercised on real Git objects and workflow steps."""

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import release_app_version
import release_sbom
import release_tag
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github/workflows"
TAG = "portal-v1.2.3"
# Stands in for gitsign: produces a CMS-shaped block and checks the identity it is given.
GITSIGN = """#!/usr/bin/env bash
if [ "$1" = verify-tag ]; then
  [ "$3" = "https://github.com/stoa-platform/stoa/.github/workflows/$EXPECTED_WORKFLOW@refs/heads/main" ] &&
    [ "$5" = "https://token.actions.githubusercontent.com" ]
  exit
fi
[ "$GITSIGN_TOKEN_PROVIDER" = github-actions ] || exit 1
cat > /dev/null
echo "[GNUPG:] SIG_CREATED " >&2
printf '%s\\n' '-----BEGIN SIGNED MESSAGE-----' ZmFrZQ== '-----END SIGNED MESSAGE-----'
"""

# Stands in for the GitHub CLI: serves one release from files and never overwrites an asset.
GH = """#!/usr/bin/env bash
set -euo pipefail
assets="$GH_STATE/assets"
case "$1 $2" in
  "api --paginate") jq -r "$5" "$GH_STATE/releases.json" ;;
  "release view") ls "$assets" | jq -R . | jq -s '{assets: map({name: .})}' | jq -r "$7" ;;
  "release download") cp "$assets/$5" "$7/" ;;
  "release upload") [ $# = 4 ] && [ ! -e "$assets/$(basename "$4")" ] && cp "$4" "$assets/" ;;
  *) echo "unexpected gh $*" >&2; exit 1 ;;
esac
"""
IMAGE = "ghcr.io/stoa-platform/stoa-gateway@sha256:" + "a" * 64
HELM = f"""#!/usr/bin/env bash
[ "$1" = template ] && [ -f "$3" ] && echo 'image: "{IMAGE}"'
"""


def git(*args, **kwargs):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, **kwargs).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for key in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(key)
    tools, work = tmp_path / "bin", tmp_path / "work"
    tools.mkdir()
    (tools / "gitsign").write_text(GITSIGN)
    (tools / "gitsign").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    monkeypatch.setenv("EXPECTED_WORKFLOW", "release-please.yml")
    monkeypatch.setenv("GITSIGN_TOKEN_PROVIDER", "")
    monkeypatch.setattr(release_tag.time, "sleep", lambda _: None)
    git("init", "-q", "--bare", str(tmp_path / "origin.git"))
    git("init", "-q", "-b", "main", str(work))
    monkeypatch.chdir(work)
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    git("remote", "add", "origin", str(tmp_path / "origin.git"))
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("push", "-q", "origin", "main")
    return git("rev-parse", "HEAD")


def push_raw_tag(revision, signature, name=TAG, ref=TAG):
    body = f"object {revision}\ntype commit\ntag {name}\ntagger Test <test@example.com> 1 +0000\n\nrelease\n{signature}"
    sha = git("hash-object", "-t", "tag", "-w", "--stdin", input=body)
    git("push", "-q", "origin", f"{sha}:refs/tags/{ref}")
    return sha


def test_regression_automated_tag_is_annotated_signed_and_verified(repo):
    release_tag.sign(TAG, repo)
    assert git("ls-remote", "origin", f"refs/tags/{TAG}^{{}}").split()[0] == repo
    assert git("cat-file", "-t", f"refs/tags/{TAG}") == "tag"
    git("tag", "-d", TAG)
    release_tag.verify(TAG, repo)


def test_regression_unverifiable_signature_is_not_pushed(repo, monkeypatch):
    monkeypatch.setenv("EXPECTED_WORKFLOW", "other.yml")
    with pytest.raises(SystemExit, match="not pushed"):
        release_tag.sign(TAG, repo)
    assert git("ls-remote", "--tags", "origin") == ""


def test_regression_unsigned_tags_are_rejected(repo):
    git("push", "-q", "origin", f"{repo}:refs/tags/{TAG}")
    with pytest.raises(SystemExit, match="lightweight"):
        release_tag.verify(TAG, repo)
    push_raw_tag(repo, "", "stoa-go-v1.2.3", "stoa-go-v1.2.3")
    with pytest.raises(SystemExit, match="annotated but not signed"):
        release_tag.verify("stoa-go-v1.2.3", repo)


@pytest.mark.parametrize("case", ["name", "revision"])
def test_regression_signed_tag_must_name_itself_and_the_release_commit(repo, case):
    block = "-----BEGIN SIGNED MESSAGE-----\nZmFrZQ==\n-----END SIGNED MESSAGE-----\n"
    push_raw_tag(repo, block, name="portal-v1.2.2" if case == "name" else TAG)
    with pytest.raises(SystemExit, match="does not name itself"):
        release_tag.verify(TAG, "b" * 40 if case == "revision" else repo)


@pytest.mark.parametrize("kind", ["PGP", "SSH"])
@pytest.mark.parametrize("verified", [True, False])
@pytest.mark.parametrize("tag", [TAG, "v2.3.0"])
def test_regression_maintainer_signature_must_be_verified_by_github(repo, monkeypatch, kind, verified, tag):
    sha = push_raw_tag(repo, f"-----BEGIN {kind} SIGNATURE-----\nZmFrZQ==\n-----END {kind} SIGNATURE-----\n", tag, tag)

    def github(cmd):
        assert cmd == ["gh", "api", f"repos/stoa-platform/stoa/git/tags/{sha}"]
        return json.dumps({"sha": sha, "verification": {"verified": verified, "reason": "unknown_key"}})

    monkeypatch.setattr(release_tag.subprocess, "check_output", github)
    if verified:
        release_tag.verify(tag, repo)
    else:
        with pytest.raises(SystemExit, match="unknown_key"):
            release_tag.verify(tag, repo)


def test_regression_workflows_only_sign_their_own_tags(repo):
    assert release_tag.workflow_for("helm-v0.1.0") == "helm-release.yml"
    assert release_tag.workflow_for("stoa-gateway-v0.9.72") == "release-please.yml"
    with pytest.raises(SystemExit, match="Unsupported"):
        release_tag.workflow_for("demo")
    with pytest.raises(SystemExit, match="by a maintainer"):
        release_tag.sign("v2.3.0", repo)
    push_raw_tag(repo, "-----BEGIN SIGNED MESSAGE-----\nZmFrZQ==\n-----END SIGNED MESSAGE-----\n", "v2.3.0", "v2.3.0")
    with pytest.raises(SystemExit, match="by a maintainer"):
        release_tag.verify("v2.3.0", repo)


def run_steps(name, outputs, stop=None):
    """Run the shell steps of a release workflow like the runner does, up to the one containing stop."""
    log = ""
    for step in yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]["release"]["steps"]:
        run = step.get("run", "")
        if stop and stop in run:
            break
        condition = re.fullmatch(r"steps\.check_release\.outputs\.exists == '(\w+)'", step.get("if", ""))
        if not run or "install-gitsign.sh" in run or condition and condition[1] != outputs["check_release"]["exists"]:
            continue

        def render(text):
            text = text.replace("${{ github.token }}", "token")
            return re.sub(r"\$\{\{ steps\.(\w+)\.outputs\.(\w+) \}\}", lambda m: outputs[m[1]][m[2]], text)

        output = Path(os.environ["GITHUB_OUTPUT"])
        output.write_text("")
        env = {**os.environ, **{k: render(v) for k, v in step.get("env", {}).items()}}
        result = subprocess.run(["bash", "-e", "-c", render(run)], env=env, capture_output=True, text=True)
        log += result.stdout + result.stderr
        if result.returncode:
            return result.returncode, log
        if "id" in step:
            outputs[step["id"]] = dict(line.split("=", 1) for line in output.read_text().splitlines())
    return 0, log


def write_chart(version="0.1.0", app_version='"2.0.0"'):
    chart = Path("charts/stoa-platform/Chart.yaml")
    chart.parent.mkdir(parents=True, exist_ok=True)
    chart.write_text(f"apiVersion: v2\nname: stoa-platform\nversion: {version}\nappVersion: {app_version}\n")


@pytest.mark.parametrize("on_main", [True, False])
def test_regression_platform_release_requires_a_commit_on_main(repo, tmp_path, monkeypatch, on_main):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_REF_NAME", "v2.3.0")
    if not on_main:
        git("checkout", "-q", "--detach")
        git("commit", "-q", "--allow-empty", "-m", "never merged")
    # Stops before the first repository script: nothing from the tagged commit may run earlier.
    code, log = run_steps("release.yml", {}, stop="scripts/")
    assert (code == 0) is on_main, log
    assert on_main or "not on main" in log


@pytest.mark.parametrize("version", ["0.1.0", "2.0.0", "1.2.3-rc.1", "1.2.3+build.5"])
def test_regression_chart_versions_accept_semver(repo, tmp_path, monkeypatch, version):
    assert release_app_version._SEMVER.fullmatch(version)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    outputs = {}
    write_chart(version, f'"{version}"')
    code, log = run_steps("helm-release.yml", outputs, stop="gh api")
    assert code == 0, log
    assert outputs["version"] == {"version": version, "app_version": version, "tag": f"helm-v{version}"}


@pytest.mark.parametrize("field", ["version", "app_version"])
@pytest.mark.parametrize("value", [
    "$(touch${IFS}injected)", "`id`", "2.0.0;id", '"2.0.0 $(id)"', "2.0", "v2.0.0", "01.0.0", "",
    "2.0.0\nversion: 9.9.9\nappVersion: 9.9.9",
])
def test_regression_chart_versions_reject_anything_else(repo, tmp_path, monkeypatch, field, value):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    write_chart(**{field: value})
    code, log = run_steps("helm-release.yml", {}, stop="gh api")
    assert code != 0 and "semantic version" in log
    assert (tmp_path / "output").read_text() == ""


def test_regression_release_workflows_never_interpolate_expressions_in_shell():
    for name in ("release.yml", "helm-release.yml"):
        steps = yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]["release"]["steps"]
        assert not [s["name"] for s in steps if "${{" in s.get("run", "")]


@pytest.fixture
def chart_release(repo, tmp_path, monkeypatch):
    """A published chart release whose signed tag is older than the commit that triggers the workflow."""
    monkeypatch.setenv("EXPECTED_WORKFLOW", "helm-release.yml")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_REPOSITORY", "stoa-platform/stoa")
    monkeypatch.setenv("GH_STATE", str(tmp_path))
    for name, script in (("gh", GH), ("helm", HELM)):
        (tmp_path / "bin" / name).write_text(script)
        (tmp_path / "bin" / name).chmod(0o755)
    write_chart()
    Path("scripts").symlink_to(ROOT / "scripts")
    git("add", "charts")
    git("commit", "-q", "-m", "chart")
    release_tag.sign("helm-v0.1.0", git("rev-parse", "HEAD"))
    git("commit", "-q", "--allow-empty", "-m", "later")
    git("push", "-q", "origin", "main")
    monkeypatch.setenv("GITHUB_SHA", git("rev-parse", "HEAD"))
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "stoa-platform-0.1.0.tgz").write_bytes(b"published chart")
    document = release_sbom.chart_sbom(b"published chart", "0.1.0", f"image: {IMAGE}\n")
    (assets / "helm-v0.1.0.spdx.json").write_text(json.dumps(document))
    (tmp_path / "releases.json").write_text(json.dumps([{"tag_name": "helm-v0.1.0", "draft": False}]))
    return assets


def published(assets):
    return {p.name: p.read_bytes() for p in assets.iterdir()}


def test_regression_existing_chart_release_is_verified_and_left_unchanged(chart_release):
    before = published(chart_release)
    code, log = run_steps("helm-release.yml", {})
    assert code == 0, log
    assert "signed tag verified" in log and "SBOM verified" in log
    assert published(chart_release) == before


def test_regression_existing_chart_release_receives_a_missing_sbom(chart_release):
    (chart_release / "helm-v0.1.0.spdx.json").unlink()
    archive = published(chart_release)
    code, log = run_steps("helm-release.yml", {})
    assert code == 0, log
    after = published(chart_release)
    raw = after.pop("helm-v0.1.0.spdx.json")
    assert after == archive
    release_sbom.verify_chart_sbom(raw, b"published chart", "0.1.0", f"image: {IMAGE}\n")


@pytest.mark.parametrize("case, message", [
    ("draft", "draft"), ("duplicate", "draft"), ("no archive", "archive"), ("other archive", "does not match"),
    ("other images", "does not match"), ("unsigned", "lightweight"), ("no tag", "helm-v0.1.0"),
    ("off main", "not on main"), ("other version", "does not contain chart version"),
])
def test_regression_inconsistent_chart_release_fails_without_changes(chart_release, tmp_path, case, message):
    tag, sbom = "helm-v0.1.0", chart_release / "helm-v0.1.0.spdx.json"
    release = {"tag_name": tag, "draft": case == "draft"}
    if case in ("draft", "duplicate"):
        (tmp_path / "releases.json").write_text(json.dumps([release, {**release, "draft": True}][:1 + (case != "draft")]))
    elif case == "no archive":
        (chart_release / "stoa-platform-0.1.0.tgz").unlink()
    elif case == "other archive":
        (chart_release / "stoa-platform-0.1.0.tgz").write_bytes(b"replaced")
    elif case == "other images":
        sbom.write_text(sbom.read_text().replace("a" * 64, "b" * 64))
    else:
        git("push", "-q", "origin", f":refs/tags/{tag}")
        git("tag", "-d", tag)
        if case == "unsigned":
            git("push", "-q", "origin", f"HEAD~1:refs/tags/{tag}")
        elif case == "off main":
            release_tag.sign(tag, git("commit-tree", "HEAD^{tree}", "-m", "never merged"))
        elif case == "other version":
            release_tag.sign(tag, git("rev-list", "--max-parents=0", "HEAD"))
    before = published(chart_release)
    code, log = run_steps("helm-release.yml", {})
    assert code != 0 and message in log, log
    assert published(chart_release) == before


def test_regression_platform_release_checks_the_tag_and_sbom_first():
    job = yaml.safe_load((WORKFLOWS / "release.yml").read_text())["jobs"]["release"]
    runs = [s.get("run", s.get("uses", "")) for s in job["steps"]]
    order = [next(i for i, run in enumerate(runs) if text in run) for text in (
        "release_tag.py verify", "syft scan", "action-gh-release",
    )]
    assert order == sorted(order)
    release = job["steps"][order[-1]]["with"]
    assert release["files"].endswith(".source.spdx.json") and release["fail_on_unmatched_files"] is True
    assert not any("if" in s or "continue-on-error" in s for s in job["steps"])


def test_regression_helm_release_signs_the_tag_and_attaches_the_sbom():
    steps = yaml.safe_load((WORKFLOWS / "helm-release.yml").read_text())["jobs"]["release"]["steps"]
    publish = next(s["run"] for s in steps if "gh release create" in s.get("run", ""))
    assert publish.index("release_tag.py sign") < publish.index("release_tag.py verify") < publish.index("gh release create")
    assert '"/tmp/helm-release/$TAG.spdx.json" --verify-tag' in publish
    assert "git tag" not in publish


def test_regression_chart_sbom_binds_the_archive_and_pinned_images():
    sha = "a" * 64
    manifests = f'spec:\n  - image: "ghcr.io/stoa-platform/portal@sha256:{sha}"\n    image: curlimages/curl:8.7.1@sha256:{sha}\n'
    document = release_sbom.chart_sbom(b"chart", "1.0.0", manifests)
    chart, *images = document["packages"]
    assert chart["checksums"][0]["checksumValue"] == hashlib.sha256(b"chart").hexdigest()
    assert [i["name"] for i in images] == ["curlimages/curl", "ghcr.io/stoa-platform/portal"]
    unpinned = manifests.replace(f"@sha256:{sha}", "")
    for invalid in ("", unpinned):
        with pytest.raises(SystemExit):
            release_sbom.chart_sbom(b"chart", "1.0.0", invalid)


@pytest.mark.parametrize("change", [{"packages": []}, {"spdxVersion": "other"}, {"relationships": []}])
def test_regression_empty_source_sbom_is_rejected(change):
    document = {
        "spdxVersion": "SPDX-2.3",
        "packages": [{"SPDXID": "root", "name": "portal", "versionInfo": "1"}, {"SPDXID": "x", "name": "x"}],
        "relationships": [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                           "relatedSpdxElement": "root"}],
    }
    release_sbom.source_sbom(json.dumps(document).encode(), "portal", "1")
    with pytest.raises(SystemExit):
        release_sbom.source_sbom(json.dumps({**document, **change}).encode(), "portal", "1")
    with pytest.raises(SystemExit, match="no dependency"):
        release_sbom.source_sbom(json.dumps({**document, "packages": document["packages"][:1]}).encode(), "portal", "1")
