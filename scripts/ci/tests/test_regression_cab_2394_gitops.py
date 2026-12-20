# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Guard the infrastructure repository defaults and local-only initialization."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def test_retired_repository_is_absent():
    retired = b"-".join((b"stoa", b"gitops"))
    matches = [
        path.relative_to(ROOT)
        for directory in ("scripts", "deploy/config", "tests/reconciliation")
        for path in (ROOT / directory).rglob("*")
        if path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts
        if retired in path.read_bytes()
    ]
    assert not matches


@pytest.mark.parametrize("script", ["init-gitops.sh", "init-platform-bootstrap.sh"])
def test_initialization_never_pushes(script):
    source = (ROOT / "scripts" / script).read_text()
    assert not re.search(r"\bgit\s+(?:-\S+\s+\S+\s+)*push\b", source)


@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_deploy_repositories(environment):
    settings = (ROOT / f"deploy/config/{environment}.env").read_text().splitlines()
    assert "GIT_PROVIDER=github" in settings
    assert "GITHUB_ORG=stoa-platform" in settings
    assert "GITHUB_CATALOG_REPO=stoa-catalog" in settings
    assert "GITHUB_GITOPS_OWNER=${GITHUB_ORG}" in settings
    assert "GITHUB_GITOPS_REPO=stoa-infra" in settings


@pytest.mark.parametrize("script", ["init-gitops.sh", "setup-argocd-git.sh"])
@pytest.mark.parametrize("env", [{}, {"GITHUB_GITOPS_OWNER": ""}], ids=["unset", "empty"])
def test_github_requires_gitops_owner(script, env):
    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / script)],
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0
    assert "Set GITHUB_GITOPS_OWNER" in result.stderr


@pytest.mark.parametrize(
    ("script", "url"),
    [
        ("init-gitops.sh", "git@github.com:example-org/stoa-infra.git"),
        ("setup-argocd-git.sh", "https://github.com/example-org/stoa-infra.git"),
    ],
)
def test_repository_url_uses_explicit_owner(script, url, tmp_path):
    # Capture the clone URL and repository manifest without remote access.
    (tmp_path / "_defaults.yaml").touch()
    (tmp_path / "environments").mkdir()
    result = subprocess.run(
        [
            "bash",
            "-c",
            """
            git() {
                case "$1" in
                    ls-remote) return 0 ;;
                    clone) echo "$2"; mkdir "$3" ;;
                    *) exit 1 ;;
                esac
            }
            kubectl() {
                if [[ "$*" == "apply -f -" ]]; then cat; fi
            }
            source "$1"
            """,
            "bash",
            str(ROOT / "scripts" / script),
        ],
        env={
            "GITHUB_GITOPS_OWNER": "example-org",
            "GITHUB_TOKEN": "test",
            "TEMPLATES_DIR": str(tmp_path),
            "TMPDIR": str(tmp_path),
        },
        input="n",
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    expected = f"  url: {url}" if script == "setup-argocd-git.sh" else url
    assert expected in result.stdout.splitlines()
