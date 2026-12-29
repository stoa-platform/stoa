#!/usr/bin/env python3
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Replace the unsigned commit of open release pull requests by a signed one.

Release Please writes its commits with a user token, and GitHub only signs API
commits made by an app. This script recreates the same commit (same tree, same
parent) with the workflow's own GITHUB_TOKEN, so GitHub signs it, then moves
the release branch with the release token, so the pull request checks run.

Only a commit that looks exactly like Release Please output is recreated: one
parent already on the base branch, the pull request title as subject, and only
the release files of its component. Anything else is reported and left as is.
The branch moves only if GitHub reports the new commit as verified, and only
if the branch still points to the commit that was read.

Environment: GITHUB_REPOSITORY, SIGNING_TOKEN (GITHUB_TOKEN), PUSH_TOKEN.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

BASE = "main"
MANIFEST = ".release-please-manifest.json"
VERSION_FILES = frozenset(
    {"pyproject.toml", "package.json", "package-lock.json", "Cargo.toml", "Cargo.lock"}
)
MOVE_BRANCH = """
mutation($repo: ID!, $ref: GitRefname!, $before: GitObjectID!, $after: GitObjectID!) {
  updateRefs(input: {repositoryId: $repo, refUpdates: [
    {name: $ref, beforeOid: $before, afterOid: $after, force: true}
  ]}) { clientMutationId }
}
"""

# api(token, path, body): GET when body is None, POST otherwise.
Api = Callable[[str, str, "dict | None"], object]


class Refused(Exception):
    """The branch does not hold a plain Release Please commit."""


def gh_api(token: str, path: str, body: dict | None = None) -> object:
    command = ["gh", "api", path]
    if body is not None:
        command += ["--method", "POST", "--input", "-"]
    result = subprocess.run(
        command,
        input=None if body is None else json.dumps(body),
        env={**os.environ, "GH_TOKEN": token},
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"gh api {path} failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def is_release_file(path: str, component_path: str) -> bool:
    if path == MANIFEST:
        return True
    if not path.startswith(component_path + "/"):
        return False
    return path == f"{component_path}/CHANGELOG.md" or path.rsplit("/", 1)[1] in VERSION_FILES


def check_release_commit(commit: dict, title: str, component_path: str) -> None:
    """Refuse a commit whose content is not what Release Please produces."""
    if commit["commit"]["verification"]["reason"] != "unsigned":
        raise Refused("the commit carries a signature that GitHub does not accept")
    if len(commit["parents"]) != 1:
        raise Refused("the commit is a merge")
    if commit["commit"]["message"].splitlines()[0] != title:
        raise Refused("the commit subject is not the pull request title")
    files = commit.get("files") or []
    if not files or len(files) >= 300:  # GitHub returns at most 300 files a page.
        raise Refused("the list of changed files is empty or incomplete")
    for item in files:
        for path in (item["filename"], item.get("previous_filename")):
            if path and not is_release_file(path, component_path):
                raise Refused(f"{path} is not a release file")


def with_signoff(message: str, signoff: str) -> str:
    trailer = f"Signed-off-by: {signoff}"
    if trailer in message.splitlines():
        return message
    return f"{message.rstrip()}\n\n{trailer}"


def sign_pull(
    api: Api, repo: str, signing: str, push: str, pull: dict, component_path: str, signoff: str
) -> str:
    head = pull["head"]
    old = head["sha"]
    commit = api(signing, f"repos/{repo}/commits/{old}", None)
    if commit["commit"]["verification"]["verified"] is True:
        return "already verified"
    check_release_commit(commit, pull["title"], component_path)
    parent = commit["parents"][0]["sha"]
    status = api(signing, f"repos/{repo}/compare/{parent}...{BASE}?per_page=1", None)["status"]
    if status not in ("ahead", "identical"):
        raise Refused(f"the parent commit is not on {BASE}")

    # No author, committer or signature: GitHub signs only when it sets them.
    created = api(
        signing,
        f"repos/{repo}/git/commits",
        {
            "message": with_signoff(commit["commit"]["message"], signoff),
            "tree": commit["commit"]["tree"]["sha"],
            "parents": [parent],
        },
    )
    if created["verification"]["verified"] is not True:
        raise RuntimeError(f"GitHub did not sign the new commit ({created['verification']['reason']})")
    moved = api(
        push,
        "graphql",
        {
            "query": MOVE_BRANCH,
            "variables": {
                "repo": head["repo"]["node_id"],
                "ref": f"refs/heads/{head['ref']}",
                "before": old,
                "after": created["sha"],
            },
        },
    )
    if moved.get("errors"):
        raise RuntimeError(f"cannot move {head['ref']}: {moved['errors']}")
    return f"{old[:8]} replaced by {created['sha'][:8]}"


def run(api: Api, repo: str, signing: str, push: str, config: dict) -> int:
    branches = {
        f"release-please--branches--{BASE}--components--{package['component']}": path
        for path, package in config["packages"].items()
    }
    owner = repo.split("/")[0]
    failures = 0
    for branch, component_path in branches.items():
        pulls = api(
            signing, f"repos/{repo}/pulls?state=open&base={BASE}&head={owner}:{branch}", None
        )
        for pull in pulls:
            if (pull["head"]["repo"] or {}).get("full_name") != repo:
                continue
            label = f"#{pull['number']} ({component_path})"
            try:
                outcome = sign_pull(
                    api, repo, signing, push, pull, component_path, config["signoff"]
                )
                print(f"{label}: {outcome}")
            except (Refused, RuntimeError) as exc:
                failures += 1
                print(f"::error::Release pull request {label} left unsigned: {exc}")
    return 1 if failures else 0


def main() -> int:
    config = json.loads(Path("release-please-config.json").read_text(encoding="utf-8"))
    env = os.environ
    return run(gh_api, env["GITHUB_REPOSITORY"], env["SIGNING_TOKEN"], env["PUSH_TOKEN"], config)


if __name__ == "__main__":
    sys.exit(main())
