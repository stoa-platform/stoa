# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression: the pre-push hook checks the checkout and the commit a command really pushes."""
import json
import os
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[3] / ".claude/hooks/pre-push-quality-gate.sh"
SCAN = """#!/bin/sh
# Stands in for scripts/opsec-scan.sh: records the checkout it scans, fails on a marker.
git rev-parse --show-toplevel >> "$SCAN_LOG"
! git diff origin/main...HEAD | grep -q '^+finding'
"""


def git(cwd, *args):
    config = ["-c", "user.name=t", "-c", "user.email=t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *config, *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    """A main checkout whose own branch has a finding, plus two linked worktrees."""
    root = tmp_path_factory.mktemp("repo").resolve()
    main, scan = root / "main", root / "main/scripts/opsec-scan.sh"
    scan.parent.mkdir(parents=True)
    scan.write_text(SCAN)
    scan.chmod(0o755)
    git(main, "init", "-q", "-b", "main")
    git(main, "add", ".")
    git(main, "commit", "-qm", "base")
    git(main, "update-ref", "refs/remotes/origin/main", "HEAD")
    for name in ("clean", "finding"):
        git(main, "worktree", "add", "-q", "-b", name, str(root / name))
        (root / name / "note.md").write_text(name + "\n")
        git(root / name, "add", ".")
        git(root / name, "commit", "-qm", name)
    git(main, "merge", "-q", "--ff-only", "finding")
    return root


def run_hook(root, command, cwd):
    """Start the hook in the main checkout, as the desktop app does for a worktree session."""
    log = root / "scan.log"
    log.write_text("")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DISABLE_", "GIT_"))}
    env.update(SCAN_LOG=str(log), HOME=str(root), CLAUDE_MAX_HOOK_INSTANCES="999")
    data = {"tool_name": "Bash", "cwd": cwd and str(root / cwd),
            "tool_input": {"command": command.replace("ROOT", str(root))}}
    proc = subprocess.run(["bash", HOOK], input=json.dumps(data), cwd=root / "main",
                          env=env, text=True, capture_output=True)
    return proc.returncode, {Path(line).name for line in log.read_text().splitlines()}, proc.stderr


def test_regression_external_checkout_cannot_run_its_scanner(repo):
    outside = repo / "outside"
    git(repo, "clone", "-q", "-b", "clean", str(repo / "main"), str(outside))
    (repo / "alias").symlink_to(outside, target_is_directory=True)
    for cwd, command in [("outside", "git push"), ("main", "git -C ROOT/alias push")]:
        result = run_hook(repo, command, cwd)
        assert result[:2] == (2, set()) and "worktree" in result[2], result


def test_regression_registered_path_replaced_by_another_repo(repo):
    stale = repo / "stale"
    git(repo / "main", "worktree", "add", "-q", "--detach", str(stale), "clean")
    stale.rename(repo / "moved")
    git(repo, "clone", "-q", "-b", "clean", str(repo / "main"), str(stale))
    result = run_hook(repo, "git -C ROOT/stale push", "main")
    assert result[:2] == (2, set()) and "worktree" in result[2], result


def test_regression_symlink_to_registered_worktree_subdirectory(repo):
    (repo / "linked").symlink_to(repo / "clean", target_is_directory=True)
    result = run_hook(repo, "git -C ROOT/linked/scripts push origin HEAD", "main")
    assert result[:2] == (0, {"clean"}), result


def test_regression_component_check_treats_worktree_path_as_data(repo, monkeypatch):
    tree = repo / "linked $(touch injected)"
    git(repo / "main", "worktree", "add", "-q", "--detach", str(tree), "clean")
    api = tree / "control-plane-api"
    api.mkdir()
    (api / "change.py").touch()
    git(tree, "add", "control-plane-api")
    git(tree, "commit", "-qm", "change")
    tools = repo / "bin"
    tools.mkdir()
    for name, script in {
        "ruff": 'printf "%s\\n" "$PWD" "$@" > "$HOME/ruff.log"',
        "gitleaks": "cat >/dev/null",
    }.items():
        (tools / name).write_text(f"#!/bin/sh\n{script}\n")
        (tools / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    result = run_hook(repo, f"git -C '{tree}' push origin HEAD", "main")
    assert not (tree / "injected").exists()
    assert result[:2] == (0, {tree.name}), result
    assert (repo / "ruff.log").read_text().splitlines() == [str(api), "check", "src/"]


@pytest.mark.parametrize("tree, expected", [("clean", 0), ("finding", 2)])
@pytest.mark.parametrize("cwd, command", [
    ("TREE", "git push -u origin HEAD 2>&1 | tail -5"),
    ("TREE", "git push origin TREE:refs/heads/topic"),
    ("TREE", "git push --repo=origin TREE:refs/heads/topic"),
    ("TREE", "GIT_TRACE=0 git push"),
    ("TREE", "git fetch origin; timeout 60 git push"),
    ("main", "git -C ROOT/TREE push"),
    ("main", "git -C ROOT -C TREE --no-pager push origin HEAD"),
    ("main", "cd ROOT/TREE && git push"),
    ("main", "cd ~/TREE || exit 1\ngit push"),
    ("main", "(cd ../TREE && git push)"),
    ("main", 'echo "$(git -C "ROOT/TREE" push)"'),
    ("main", "bash -c 'cd ROOT/TREE && git push'"),
    ("main", "cat <<'EOF' > ~/note\nit's a note\nEOF\ncd ROOT/TREE && git push"),
])
def test_regression_push_is_checked_in_its_own_checkout(repo, tree, expected, cwd, command):
    result = run_hook(repo, command.replace("TREE", tree), cwd.replace("TREE", tree))
    assert result[:2] == (expected, {tree}), result


@pytest.mark.parametrize("command", [
    "git status",
    "git stash push -m wip",
    "git commit -m 'docs: explain `git push`'",
    "git commit -F - <<'EOF'\ndocs: don't chain\n\ngit push\nEOF",
    "grep -rn 'git push' . | head  # git push",
])
def test_regression_other_commands_are_not_checked(repo, command):
    assert run_hook(repo, command, "finding")[:2] == (0, set())


@pytest.mark.parametrize("cwd, command", [
    (None, "git push"),
    ("..", "git push"),
    ("clean", 'cd "$UNKNOWN" && git push'),
    ("clean", "cd ROOT/missing && git push"),
    ("clean", "test -f x && cd ../finding; git push"),
    ("clean", "GIT_DIR=ROOT/main/.git git push"),
    ("clean", "ssh host 'cd repo && git push'"),
    ("clean", "bash <<'EOF'\ncd ../finding\ngit push\nEOF"),
    ("clean", "git push origin finding"),
    ("clean", "git push --repo=origin finding:refs/heads/topic"),
    ("clean", "git push --repo origin +finding:refs/heads/topic HEAD:refs/heads/other"),
    ("clean", "git push --repo=origin HEAD:refs/heads/topic finding:refs/heads/other"),
    ("clean", "git push --all"),
    ("clean", "git commit -am wip && git push"),
    ("clean", "git push; git -C ../finding push"),
    ("clean", "git push 'unbalanced"),
])
def test_regression_unknown_target_blocks_with_a_reason(repo, cwd, command):
    result = run_hook(repo, command, cwd)
    assert result[:2] == (2, set()) and "Push BLOCKED" in result[2], result
