"""Signed release tags and SBOMs, exercised on real Git objects and workflow steps."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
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
