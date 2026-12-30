"""Release pull requests must carry commits signed by GitHub and signed off."""

import copy
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/ci"))
import sign_release_commits as signer  # noqa: E402

CONFIG = json.loads((ROOT / "release-please-config.json").read_text())
FLOW = yaml.safe_load((ROOT / ".github/workflows/release-please.yml").read_text())
REPO = "example/repo"
OLD, NEW, PARENT, TREE = "a" * 40, "b" * 40, "c" * 40, "d" * 40
TITLE = "chore(main): release portal 1.2.3"
BRANCH = "release-please--branches--main--components--portal"


class FakeGitHub:
    def __init__(self, **commit):
        self.writes = []
        self.status, self.signed, self.errors = "ahead", True, None
        self.head_repo = {"full_name": REPO, "node_id": "R_1"}
        self.commit = {
            "commit": {
                "message": TITLE,
                "tree": {"sha": TREE},
                "verification": {"verified": False, "reason": "unsigned"},
            },
            "parents": [{"sha": PARENT}],
            "files": [
                {"filename": ".release-please-manifest.json"},
                {"filename": "portal/CHANGELOG.md"},
                {"filename": "portal/package.json"},
            ],
        }
        self.commit.update(commit)

    def __call__(self, token, path, body=None):
        if body is not None:
            self.writes.append((token, path, body))
            if path == "graphql":
                return {"errors": self.errors} if self.errors else {"data": {}}
            reason = "valid" if self.signed else "unsigned"
            return {"sha": NEW, "verification": {"verified": self.signed, "reason": reason}}
        if "/pulls?" in path:
            if f"head=example:{BRANCH}" not in path:
                return []
            head = {"sha": OLD, "ref": BRANCH, "repo": self.head_repo}
            return [{"number": 7, "title": TITLE, "head": head}]
        if "/compare/" in path:
            assert f"{PARENT}...main" in path
            return {"status": self.status}
        assert path == f"repos/{REPO}/commits/{OLD}"
        return copy.deepcopy(self.commit)


def run(github):
    return signer.run(github, REPO, "signing", "push", CONFIG)


def test_regression_release_commit_is_recreated_signed_and_signed_off():
    github = FakeGitHub()
    assert run(github) == 0
    (sign_token, sign_path, commit), (push_token, _, move) = github.writes
    assert (sign_token, sign_path) == ("signing", f"repos/{REPO}/git/commits")
    # A custom author or committer would make GitHub leave the commit unsigned.
    assert commit == {
        "message": f"{TITLE}\n\nSigned-off-by: {CONFIG['signoff']}",
        "tree": TREE,
        "parents": [PARENT],
    }
    # The workflow token would not start the pull request checks.
    assert push_token == "push"
    assert move["variables"] == {
        "repo": "R_1", "ref": f"refs/heads/{BRANCH}", "before": OLD, "after": NEW,
    }


def test_existing_signoff_is_not_repeated():
    message = f"{TITLE}\n\nSigned-off-by: {CONFIG['signoff']}"
    assert signer.with_signoff(message, CONFIG["signoff"]) == message


def test_verified_commit_and_fork_branch_are_left_alone():
    github = FakeGitHub()
    github.commit["commit"]["verification"] = {"verified": True, "reason": "valid"}
    assert run(github) == 0 and github.writes == []
    github = FakeGitHub()
    github.head_repo = {"full_name": "fork/repo", "node_id": "R_2"}
    assert run(github) == 0 and github.writes == []


@pytest.mark.parametrize("change", [
    {"parents": [{"sha": PARENT}, {"sha": OLD}]},
    {"files": []},
    {"files": [{"filename": "portal/src/App.tsx"}]},
    {"files": [{"filename": "portal/package.json", "previous_filename": "portal/src/App.tsx"}]},
    {"files": [{"filename": "control-plane-ui/package.json"}]},
    {"files": [{"filename": ".github/workflows/release-please.yml"}]},
    {"commit": {"message": "feat: other", "tree": {"sha": TREE},
                "verification": {"verified": False, "reason": "unsigned"}}},
    {"commit": {"message": TITLE, "tree": {"sha": TREE},
                "verification": {"verified": False, "reason": "bad_email"}}},
])
def test_commit_that_is_not_release_output_is_never_signed(change, capsys):
    github = FakeGitHub(**change)
    assert run(github) == 1 and github.writes == []
    assert "::error::" in capsys.readouterr().out


def test_parent_outside_main_is_never_signed():
    github = FakeGitHub()
    github.status = "diverged"
    assert run(github) == 1 and github.writes == []


def test_branch_does_not_move_to_an_unsigned_commit():
    github = FakeGitHub()
    github.signed = False
    assert run(github) == 1
    assert [path for _, path, _ in github.writes] == [f"repos/{REPO}/git/commits"]


def test_branch_that_changed_meanwhile_fails():
    github = FakeGitHub()
    github.errors = [{"message": "beforeOid does not match"}]
    assert run(github) == 1


def test_workflow_signs_after_release_please_with_separate_tokens():
    job = FLOW["jobs"]["sign-release-commits"]
    assert job["needs"] == "maintain-release-pr"
    assert job["permissions"] == {"contents": "write", "pull-requests": "read"}
    assert job["steps"][0]["with"]["persist-credentials"] is False
    step = job["steps"][-1]
    assert step["run"] == "python3 -B scripts/ci/sign_release_commits.py"
    assert step["env"] == {
        "SIGNING_TOKEN": "${{ github.token }}",
        "PUSH_TOKEN": "${{ secrets.RELEASE_PLEASE_TOKEN }}",
    }
    # Publishing a merged release must not wait for the other release PRs.
    assert "sign-release-commits" not in json.dumps(
        [other.get("needs") for other in FLOW["jobs"].values()]
    )


def test_regression_release_token_jobs_run_only_from_main():
    # A manual run on another branch would hand that branch's script both tokens.
    for name in ("maintain-release-pr", "sign-release-commits"):
        assert FLOW["jobs"][name]["if"] == "github.ref == 'refs/heads/main'"
    checkout = FLOW["jobs"]["sign-release-commits"]["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {"ref": "${{ github.sha }}", "persist-credentials": False}
