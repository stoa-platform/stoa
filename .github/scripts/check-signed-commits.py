#!/usr/bin/env python3
"""Verify signed commits policy, based on GitHub's own commit verification.

Each commit is looked up through the GitHub REST API
(``GET /repos/{repo}/commits/{sha}``) and classified as:

  - verified        : GitHub reports ``verification.verified == true``
                      (GPG/SSH/S/MIME signature, or a commit created and
                      signed by GitHub for an app or the web UI). Passes.
  - bot-unverified  : not verified, made by an automation identity
                      (GitHub account type ``Bot``, ``[bot]`` name, or a
                      known service account). Always fails, whatever the
                      author date: automation must create its commits
                      through the GitHub API so GitHub signs them.
  - grandfathered   : not verified, human, already in the history of the
                      baseline commit, and grandfathering explicitly allowed
                      for this run (``--allow-grandfather``). Passes.
  - unverified      : any other unverified human commit. Failure in
                      ``enforce`` mode (default), warning in ``warn`` mode.

No identity is exempt by name any more: the only way for a recent commit to
pass silently is GitHub's verification. Names and emails are only used to
decide how strict the failure is.

Grandfathering is off by default. It rests on Git history: a commit
is old only if it is an ancestor of BASELINE_COMMIT, which nobody can arrange
afterwards. The author date is chosen by whoever writes the commit, so it is
displayed but never used. The workflow only passes ``--allow-grandfather`` on
``push`` events, and even then automation commits are never grandfathered.

Exit codes: 0 ok (warnings allowed), 1 policy failure, 2 usage/API error.

Usage:
  check-signed-commits.py <sha1> [<sha2> ...] [--summary-file PATH]
                          [--mode warn|enforce] [--allow-grandfather]
  check-signed-commits.py --event EVENT [--list-commits] [...]
      Needs GITHUB_REPOSITORY and GITHUB_TOKEN (or GH_TOKEN) in the
      environment; GITHUB_API_URL is honoured when set.
  check-signed-commits.py --self-test
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import NamedTuple

# Baseline: the last commit of main before the policy started (2026-04-25).
# Human commits in its history are grandfathered, only when the caller allows
# it (push events). This never applies to automation nor to PR/merge-queue
# ranges.
BASELINE_COMMIT = "0b12b49c7bb0c70b9a4b24c8d6dd7c4c3ad8d08d"

# Automation identities that are not GitHub "Bot" accounts. Used only to
# make an unverified commit fail hard; never to exempt it.
SERVICE_ACCOUNT_EMAILS = frozenset(
    {
        "hegemon-worker@gostoa.dev",
    }
)

_BOT_NAME_RE = re.compile(r"\[bot\]$")
_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")

VERDICTS = ("verified", "grandfathered", "bot-unverified", "unverified")


class CommitInfo(NamedTuple):
    sha: str
    authored_at: dt.datetime
    author_name: str
    author_email: str
    author_login: str | None
    account_type: str | None  # GitHub account type of author or committer
    verified: bool
    reason: str


def is_automation(info: CommitInfo) -> bool:
    if info.account_type == "Bot":
        return True
    if _BOT_NAME_RE.search(info.author_name or ""):
        return True
    if info.author_login and _BOT_NAME_RE.search(info.author_login):
        return True
    return info.author_email in SERVICE_ACCOUNT_EMAILS


def in_baseline(sha: str) -> bool:
    """Tell from Git history whether the commit predates the policy."""
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", sha, BASELINE_COMMIT],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"cannot compare {sha[:8]} with the baseline: {result.stderr.strip()}")
    return result.returncode == 0


def classify(
    info: CommitInfo,
    *,
    allow_grandfather: bool = False,
    is_old: Callable[[str], bool] = in_baseline,
) -> str:
    if info.verified:
        return "verified"
    # Automation first: a bot is never exempt, whatever its age.
    if is_automation(info):
        return "bot-unverified"
    if allow_grandfather and is_old(info.sha):
        return "grandfathered"
    return "unverified"


def is_failure(verdict: str, mode: str) -> bool:
    if verdict == "bot-unverified":
        return True
    return verdict == "unverified" and mode == "enforce"


def parse_commit(sha: str, payload: dict) -> CommitInfo:
    commit = payload["commit"]
    git_author = commit["author"]
    verification = commit.get("verification") or {}
    author = payload.get("author") or {}
    committer = payload.get("committer") or {}
    types = {author.get("type"), committer.get("type")}
    account_type = "Bot" if "Bot" in types else (author.get("type") or None)
    authored_at = dt.datetime.fromisoformat(git_author["date"].replace("Z", "+00:00"))
    return CommitInfo(
        sha=payload.get("sha") or sha,
        authored_at=authored_at,
        author_name=git_author.get("name") or "",
        author_email=git_author.get("email") or "",
        author_login=author.get("login"),
        account_type=account_type,
        verified=verification.get("verified") is True,
        reason=verification.get("reason") or "unknown",
    )


def github_fetch(sha: str) -> dict:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    if not repo or not token:
        raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")
    if not _SHA_RE.match(sha):
        raise RuntimeError(f"invalid commit sha: {sha!r}")
    req = urllib.request.Request(
        f"{api}/repos/{repo}/commits/{sha}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (fixed https host)
        return json.load(resp)


def render_summary(
    rows: list[tuple[CommitInfo, str]], mode: str, allow_grandfather: bool = False
) -> str:
    buf = io.StringIO()
    buf.write("## Commit Signature Verification\n\n")
    buf.write("| Commit | Author | Authored | GitHub verification | Verdict |\n")
    buf.write("|--------|--------|----------|---------------------|---------|\n")
    badge = {
        "verified": ":white_check_mark: Verified",
        "grandfathered": ":clock1: Grandfathered",
        "bot-unverified": ":x: Automation commit not verified",
        "unverified": ":x: Unverified" if mode == "enforce" else ":warning: Unverified",
    }
    counts = dict.fromkeys(VERDICTS, 0)
    for info, verdict in rows:
        counts[verdict] += 1
        author = (info.author_login or info.author_name).replace("|", "\\|")
        buf.write(
            f"| `{info.sha[:8]}` | {author} | {info.authored_at.isoformat()} "
            f"| {info.reason} | {badge[verdict]} |\n"
        )
    grandfather = "on" if allow_grandfather else "off"
    buf.write(
        "\n"
        + ", ".join(f"{k}={v}" for k, v in counts.items())
        + f" (mode={mode}, grandfather={grandfather})\n"
    )
    if allow_grandfather:
        rule = f"human commits outside the history of {BASELINE_COMMIT[:8]} must be signed"
    else:
        rule = "every human commit in this range must be signed (no grandfathering)"
    buf.write(
        "\n_Commits must be verified by GitHub. Automation must create commits "
        f"through the GitHub API, whatever their date; {rule}._\n"
    )
    return buf.getvalue()


def evaluate(
    commits: list[str],
    summary_file: str | None = None,
    mode: str = "enforce",
    fetch: Callable[[str], dict] = github_fetch,
    allow_grandfather: bool = False,
    is_old: Callable[[str], bool] = in_baseline,
) -> int:
    try:
        infos = [parse_commit(sha, fetch(sha)) for sha in commits]
        rows = [
            (info, classify(info, allow_grandfather=allow_grandfather, is_old=is_old))
            for info in infos
        ]
    except (urllib.error.URLError, RuntimeError, KeyError, ValueError) as exc:
        print(f"::error::Cannot establish commit verification: {exc}")
        return 2
    summary = render_summary(rows, mode, allow_grandfather)
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(summary)
    else:
        sys.stdout.write(summary)

    failures = 0
    for info, verdict in rows:
        who = info.author_login or info.author_name
        if verdict == "bot-unverified":
            failures += 1
            print(
                f"::error::Automation commit {info.sha[:8]} by {who} is not verified "
                f"by GitHub ({info.reason}); create it through the GitHub API."
            )
        elif verdict == "unverified":
            level = "error" if mode == "enforce" else "warning"
            failures += mode == "enforce"
            print(
                f"::{level}::Unverified commit {info.sha[:8]} by {who} "
                f"at {info.authored_at.isoformat()} ({info.reason})"
            )
    return 1 if failures else 0


# ---------------------------------------------------------------- self-test

_AFTER = dt.datetime(2026, 5, 1, 12, 0, tzinfo=dt.UTC)
_BEFORE = dt.datetime(2026, 4, 24, 23, 59, tzinfo=dt.UTC)
_OLD_SHA = "0" * 39 + "1"  # The only commit the self-test puts in the baseline.


def _is_old(sha: str) -> bool:
    return sha == _OLD_SHA


def _ci(
    name, email, *, login=None, kind=None, verified=False, at=_AFTER, reason=None, sha="a" * 40
):
    return CommitInfo(
        sha,
        at,
        name,
        email,
        login,
        kind,
        verified,
        reason or ("valid" if verified else "unsigned"),
    )


_FIXTURES = [
    (
        "dependabot verified passes",
        _ci(
            "dependabot[bot]",
            "49699333+dependabot[bot]@users.noreply.github.com",
            login="dependabot[bot]",
            kind="Bot",
            verified=True,
        ),
        "verified",
    ),
    (
        "lock bot commit created via API (verified) passes",
        _ci(
            "stoa-requirements-locks[bot]",
            "x[bot]@users.noreply.github.com",
            login="stoa-requirements-locks[bot]",
            kind="Bot",
            verified=True,
        ),
        "verified",
    ),
    (
        "lock bot unsigned git push fails",
        _ci(
            "stoa-requirements-locks[bot]",
            "x[bot]@users.noreply.github.com",
            login="stoa-requirements-locks[bot]",
            kind="Bot",
        ),
        "bot-unverified",
    ),
    (
        "[bot] name without GitHub account is not exempt",
        _ci("dependabot[bot]", "someone@example.com"),
        "bot-unverified",
    ),
    (
        "bot account behind a human-looking name is not exempt",
        _ci("Jane Dev", "jane@example.com", login="tool[bot]", kind="Bot"),
        "bot-unverified",
    ),
    (
        "service account unsigned fails",
        _ci("HEGEMON Worker", "hegemon-worker@gostoa.dev"),
        "bot-unverified",
    ),
    (
        "human unsigned in baseline history is unverified without grandfathering",
        _ci("Jane Dev", "jane@example.com", at=_BEFORE, sha=_OLD_SHA),
        "unverified",
    ),
    (
        "human unsigned backdated is unverified without grandfathering (PR range)",
        _ci("Jane Dev", "jane@example.com", at=_BEFORE),
        "unverified",
    ),
    (
        "backdated unsigned bot fails (PR range)",
        _ci(
            "stoa-requirements-locks[bot]",
            "x[bot]@users.noreply.github.com",
            login="stoa-requirements-locks[bot]",
            kind="Bot",
            at=_BEFORE,
        ),
        "bot-unverified",
    ),
    (
        "backdated verified dependabot passes",
        _ci(
            "dependabot[bot]",
            "49699333+dependabot[bot]@users.noreply.github.com",
            login="dependabot[bot]",
            kind="Bot",
            verified=True,
            at=_BEFORE,
        ),
        "verified",
    ),
    (
        "human signature with unverified email is unverified",
        _ci("Jane Dev", "jane@example.com", login="jane", kind="User", reason="bad_email"),
        "unverified",
    ),
    (
        "human verified passes",
        _ci("Jane Dev", "jane@example.com", login="jane", kind="User", verified=True),
        "verified",
    ),
]

# Classified with allow_grandfather=True (push events only).
_GRANDFATHER_FIXTURES = [
    (
        "push: human unsigned in baseline history is grandfathered",
        _ci("Jane Dev", "jane@example.com", sha=_OLD_SHA),
        "grandfathered",
    ),
    (
        "push: backdated human unsigned outside baseline history is unverified",
        _ci("Jane Dev", "jane@example.com", at=_BEFORE),
        "unverified",
    ),
    (
        "push: old unsigned Bot account is never grandfathered",
        _ci(
            "stoa-requirements-locks[bot]",
            "x[bot]@users.noreply.github.com",
            login="stoa-requirements-locks[bot]",
            kind="Bot",
            sha=_OLD_SHA,
        ),
        "bot-unverified",
    ),
    (
        "push: old unsigned [bot] name is never grandfathered",
        _ci("dependabot[bot]", "someone@example.com", sha=_OLD_SHA),
        "bot-unverified",
    ),
    (
        "push: old unsigned service account is never grandfathered",
        _ci("HEGEMON Worker", "hegemon-worker@gostoa.dev", sha=_OLD_SHA),
        "bot-unverified",
    ),
    (
        "push: old verified bot passes",
        _ci(
            "dependabot[bot]",
            "49699333+dependabot[bot]@users.noreply.github.com",
            login="dependabot[bot]",
            kind="Bot",
            verified=True,
            sha=_OLD_SHA,
        ),
        "verified",
    ),
]


def _api_payload(
    verified: bool,
    author_type: str | None,
    committer_type: str | None,
    date: str = "2026-11-25T10:00:00Z",
):
    return {
        "sha": "b" * 40,
        "commit": {
            "author": {"name": "n", "email": "e@example.com", "date": date},
            "verification": {"verified": verified, "reason": "valid" if verified else "unsigned"},
        },
        "author": {"login": "l", "type": author_type} if author_type else None,
        "committer": {"login": "c", "type": committer_type} if committer_type else None,
    }


def _self_test() -> int:
    failed = 0

    def check(label: str, got, expected) -> None:
        nonlocal failed
        ok = got == expected
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}: {label} -> {got!r} (expected {expected!r})")

    for label, info, expected in _FIXTURES:
        check(label, classify(info, is_old=_is_old), expected)
    for label, info, expected in _GRANDFATHER_FIXTURES:
        got = classify(info, allow_grandfather=True, is_old=_is_old)
        check(label, got, expected)
    check("bot-unverified fails in warn mode", is_failure("bot-unverified", "warn"), True)
    check("unverified warns in warn mode", is_failure("unverified", "warn"), False)
    check("unverified fails in enforce mode", is_failure("unverified", "enforce"), True)
    check("verified never fails", is_failure("verified", "enforce"), False)
    check(
        "parse: committer Bot marks automation",
        parse_commit("x", _api_payload(False, None, "Bot")).account_type,
        "Bot",
    )
    check(
        "parse: verified flag read from GitHub",
        parse_commit("x", _api_payload(True, "User", "User")).verified,
        True,
    )
    check(
        "parse: missing account is None",
        parse_commit("x", _api_payload(False, None, None)).account_type,
        None,
    )

    payloads = {
        "1" * 40: _api_payload(True, "Bot", "User"),
        "2" * 40: _api_payload(False, "User", "User"),
        "3" * 40: _api_payload(False, "Bot", "Bot"),
        "5" * 40: _api_payload(False, "Bot", "Bot", date="2020-01-01T00:00:00Z"),
        "6" * 40: _api_payload(False, "User", "User", date="2020-01-01T00:00:00Z"),
    }
    fetch = payloads.__getitem__
    sink = io.StringIO()
    real_stdout, sys.stdout = sys.stdout, sink
    try:
        rc_ok = evaluate(["1" * 40], mode="warn", fetch=fetch)
        rc_warn = evaluate(["1" * 40, "2" * 40], mode="warn", fetch=fetch)
        rc_enforce = evaluate(["2" * 40], mode="enforce", fetch=fetch)
        rc_bot = evaluate(["3" * 40], mode="warn", fetch=fetch)
        rc_err = evaluate(["4" * 40], fetch=fetch)
        rc_old_bot_warn = evaluate(["5" * 40], mode="warn", fetch=fetch)
        old = {"mode": "enforce", "fetch": fetch, "allow_grandfather": True}
        rc_old_bot_push = evaluate(["5" * 40], **old, is_old=lambda _: True)
        rc_old_human_pr = evaluate(["6" * 40], mode="enforce", fetch=fetch)
        rc_old_human_push = evaluate(["6" * 40], **old, is_old=lambda _: True)
        rc_backdated_human_push = evaluate(["6" * 40], **old, is_old=lambda _: False)
    finally:
        sys.stdout = real_stdout
    check("evaluate: verified only -> 0", rc_ok, 0)
    check("evaluate: human unverified in warn mode -> 0", rc_warn, 0)
    check("evaluate: human unverified in enforce mode -> 1", rc_enforce, 1)
    check("evaluate: bot unverified -> 1", rc_bot, 1)
    check("evaluate: API lookup error -> 2", rc_err, 2)
    check("evaluate: backdated unsigned bot in warn mode -> 1", rc_old_bot_warn, 1)
    check("evaluate: old unsigned bot on push (grandfather on) -> 1", rc_old_bot_push, 1)
    check("evaluate: backdated unsigned human on PR range, enforce -> 1", rc_old_human_pr, 1)
    check("evaluate: unsigned human in baseline on push, enforce -> 0", rc_old_human_push, 0)
    check("evaluate: backdated unsigned human on push -> 1", rc_backdated_human_push, 1)
    check(
        "summary: grandfathering off by default",
        "grandfather=off" in sink.getvalue(),
        True,
    )

    if failed:
        print(f"\n{failed} self-test check(s) failed", file=sys.stderr)
        return 1
    print("\nAll self-test checks passed")
    return 0


ZERO_SHA = "0" * 40
MODES = ("warn", "enforce")


def _sha(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{40}", value):
        raise ValueError("invalid event commit SHA")
    return value


def event_commits(name: str, payload: dict) -> list[str]:
    """Return only commits introduced by this event."""
    if name == "pull_request":
        # The event's base SHA may be older than the base branch, and base..head
        # would then include commits already merged. The first parent of the
        # checked-out merge commit is the base the pull request merges into.
        head = _sha(payload["pull_request"]["head"]["sha"])
        parents = subprocess.check_output(
            ["git", "show", "-s", "--format=%P", "HEAD"], text=True
        ).split()
        if len(parents) != 2 or parents[1] != head:
            raise ValueError("HEAD is not the merge commit of this pull request")
        base = parents[0]
    elif name == "merge_group":
        group = payload["merge_group"]
        base, head = group["base_sha"], group["head_sha"]
    elif name == "push":
        base, head = _sha(payload["before"]), _sha(payload["after"])
        if head == ZERO_SHA and base != ZERO_SHA:
            return []  # Ref deletion
        if base == ZERO_SHA and head != ZERO_SHA:
            # New ref: there is no previous tip. GitHub caps push payloads at 2048.
            commits = payload["commits"]
            if not isinstance(commits, list) or len(commits) >= 2048:
                raise ValueError("incomplete new-ref commit list")
            ids = [_sha(commit["id"]) for commit in commits]
            if ZERO_SHA in ids or payload.get("size", len(ids)) != len(ids):
                raise ValueError("invalid new-ref commit list")
            return ids
    else:
        raise ValueError("unsupported event")

    if ZERO_SHA in (base, head):
        raise ValueError("missing range endpoint")
    revision = f"{_sha(base)}..{_sha(head)}"
    return subprocess.check_output(["git", "rev-list", revision], text=True).splitlines()


def _main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="check-signed-commits.py",
        description="Signed-commits policy based on GitHub commit verification.",
    )
    parser.add_argument("commits", nargs="*", help="commit SHAs to evaluate")
    parser.add_argument("--summary-file", help="append the markdown summary here")
    parser.add_argument(
        "--mode",
        choices=MODES,
        default=os.environ.get("SIGNED_COMMITS_MODE", "enforce"),
        help="enforce (default): unverified human commits fail; warn: they only warn",
    )
    parser.add_argument(
        "--allow-grandfather",
        action="store_true",
        help=(
            "grandfather unverified human commits in the history of the baseline. "
            "Only for push events: never pass it for pull_request or merge_group "
            "ranges, whose commits are new by definition. Never applies to automation."
        ),
    )
    parser.add_argument("--self-test", action="store_true", help="run fixture suite")
    parser.add_argument("--event", choices=("pull_request", "merge_group", "push"))
    parser.add_argument(
        "--list-commits",
        action="store_true",
        help="with --event: print the commits of the event and exit, without any check",
    )
    args = parser.parse_args(argv)
    # argparse does not apply choices to a default read from the environment.
    if args.mode not in MODES:
        parser.error("SIGNED_COMMITS_MODE must be warn or enforce")

    if args.self_test:
        return _self_test()
    if args.list_commits and not args.event:
        parser.error("--list-commits needs --event")
    if args.event:
        if args.commits:
            parser.error("cannot combine --event with explicit commits")
        try:
            with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as event:
                args.commits = event_commits(args.event, json.load(event))
        except (KeyError, OSError, TypeError, ValueError, subprocess.CalledProcessError):
            parser.error("could not determine the event commit range")
        if args.list_commits:
            print("\n".join(args.commits))
            return 0
        if not args.commits:
            if args.summary_file:
                with open(args.summary_file, "a", encoding="utf-8") as summary:
                    summary.write("## Commit Signature Verification\n\n_No commits in range._\n")
            return 0
    if not args.commits:
        parser.print_usage(sys.stderr)
        print("error: no commits given", file=sys.stderr)
        return 2
    return evaluate(
        args.commits,
        summary_file=args.summary_file,
        mode=args.mode,
        allow_grandfather=args.allow_grandfather,
    )


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
