"""Regression tests: commit ranges, history-based exemption and DCO, on real Git."""

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
SIGNED = ROOT / ".github/scripts/check-signed-commits.py"
TRAILERS = ROOT / "scripts/check_commit_trailers.py"
spec = importlib.util.spec_from_file_location("signed_commits", SIGNED)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

SIGNOFF = "\n\nSigned-off-by: Jane Doe <jane@example.org>"


def job(name):
    text = (ROOT / ".github/workflows/required-checks.yml").read_text(encoding="utf-8")
    return re.search(rf"^  {name}:\n(?:(?:    .*| *#.*)?\n)+", text, re.M).group()


class WorkflowTests(unittest.TestCase):
    def test_regression_self_tests_come_from_the_commit_that_defines_the_workflow(self):
        # With the pull request head checked out, a branch older than a script
        # ran a workflow that calls it, and failed on the missing file. The trusted
        # checkers also come from the first parent of this commit.
        checkout = job("verify-signatures").split("uses: actions/checkout@")[1].split("- name:")[0]
        self.assertNotIn("ref:", checkout)
        self.assertIn("fetch-depth: 0", checkout)

    def test_regression_checks_block_by_default(self):
        text = job("verify-signatures")
        self.assertIn("vars.SIGNED_COMMITS_MODE || 'enforce'", text)
        self.assertIn("name: Verify Signed Commits\n", text)  # Required check name.
        self.assertIn("check_commit_trailers.py --signoff-commits", text)
        self.assertNotIn("continue-on-error", text)
        with patch.dict(os.environ), patch.object(checker, "evaluate", return_value=0) as run:
            os.environ.pop("SIGNED_COMMITS_MODE", None)
            checker._main(["a" * 40])
        self.assertEqual(run.call_args.kwargs["mode"], "enforce")


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        # Keep the caller's Git configuration (signing, hooks) out of the fixtures.
        env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        for role in ("AUTHOR", "COMMITTER"):
            env |= {f"GIT_{role}_NAME": "Jane Doe", f"GIT_{role}_EMAIL": "jane@example.org"}
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git("init", "-q", "-b", "main")
        self.root = self.commit("root")

    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def commit(self, message, **env):
        with patch.dict(os.environ, env):
            self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def merge(self, ref, message="Merge"):
        self.git("merge", "-q", "--no-ff", "-m", message, ref)
        return self.git("rev-parse", "HEAD")

    def pull_request(self):
        """A branch that merged main after its base SHA was recorded."""
        self.git("checkout", "-q", "-b", "topic")
        first = self.commit("fix: first" + SIGNOFF)
        self.git("checkout", "-q", "main")
        self.commit("chore: unsigned commit already on main")
        self.git("checkout", "-q", "topic")
        update = self.merge("main", "Merge main into topic")
        last = self.commit("fix: last" + SIGNOFF)
        self.git("checkout", "-q", "main")
        self.merge("topic", "Merge pull request")
        payload = {"pull_request": {"base": {"sha": self.root}, "head": {"sha": last}}}
        return payload, {first, update, last}

    def signoff(self, commits):
        return subprocess.run(
            [sys.executable, str(TRAILERS), "--signoff-commits"],
            input="\n".join(commits),
            text=True,
            capture_output=True,
            check=False,
        )

    def test_regression_stale_base_does_not_bring_commits_of_main(self):
        payload, expected = self.pull_request()
        commits = checker.event_commits("pull_request", payload)
        self.assertEqual(set(commits), expected)
        self.assertEqual(self.signoff(commits).returncode, 0)

    def test_pull_request_range_needs_its_merge_commit(self):
        payload, _ = self.pull_request()
        self.git("checkout", "-q", "topic")
        with self.assertRaises(ValueError):
            checker.event_commits("pull_request", payload)

    def test_regression_backdated_commit_is_not_exempt(self):
        backdated = self.commit("late", GIT_AUTHOR_DATE="2020-01-01T00:00:00Z")
        with patch.object(checker, "BASELINE_COMMIT", self.root):
            self.assertTrue(checker.in_baseline(self.root))
            self.assertFalse(checker.in_baseline(backdated))
        with patch.object(checker, "BASELINE_COMMIT", "f" * 40):
            with self.assertRaises(RuntimeError):
                checker.in_baseline(self.root)

    def test_regression_merge_queue_reports_only_commits_without_signoff(self):
        self.git("checkout", "-q", "-b", "topic")
        good = self.commit("fix: good" + SIGNOFF)
        self.git("checkout", "-q", "main")
        group = self.merge("topic", "Merge pull request")
        payload = {"merge_group": {"base_sha": self.root, "head_sha": group}}
        event = self.repo / "event.json"
        event.write_text(json.dumps(payload), encoding="utf-8")
        listed = subprocess.check_output(
            [sys.executable, str(SIGNED), "--event", "merge_group", "--list-commits"],
            env={**os.environ, "GITHUB_EVENT_PATH": str(event)},
            text=True,
        ).split()
        self.assertEqual(set(listed), {good, group})
        self.assertEqual(self.signoff(listed).returncode, 0)

        # A merge title does not make a merge: only the parents count.
        bad = self.commit("Merge pull request #1 from topic")
        result = self.signoff([*listed, bad])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.count("::error::"), 1)
        self.assertIn(bad[:8], result.stdout)

    def record(self, message):
        """Store a message as is: `git commit` would clean it up."""
        tree = self.git("rev-parse", "HEAD^{tree}")
        result = subprocess.run(
            ["git", "commit-tree", tree, "-p", "HEAD"], input=message, capture_output=True, check=True
        )
        return result.stdout.decode().strip()

    def test_regression_signoff_check_agrees_with_git_on_recorded_messages(self):
        signoff = SIGNOFF.strip().encode()
        coauthor = b"fix: a\n\nCo-Authored-By: X"
        cut = b"# ------------------------ >8 ------------------------"
        cases = {
            "plain": (b"fix: a\n\n" + signoff + b"\n", True),
            "CRLF": (b"fix: a\r\n\r\n" + signoff + b"\r\n", True),
            "invalid UTF-8 in the body": (b"fix: a\n\nCaf\xe9.\n\n" + signoff + b"\n", True),
            "sign-off after a short cut line": (b"fix: a\n\nBody.\n# -- >8 --\n\n" + signoff + b"\n", True),
            "text after a short cut line": (b"fix: a\n\n" + signoff + b"\n# -- >8 --\n\nText.\n", False),
            "U+2028": (coauthor + "\u2028".encode() + signoff + b"\n", False),
            "U+2029": (coauthor + "\u2029".encode() + signoff + b"\n", False),
            "bare CR in a trailer": (coauthor + b"\r" + signoff + b"\n", False),
            "bare CR in the body": (b"fix: a\n\nBody.\r\r" + signoff + b"\n", False),
            # Git itself decides what its own cut line hides.
            "text after the Git cut line": (b"fix: a\n\n" + signoff + b"\n" + cut + b"\n\nText.\n", None),
            "sign-off after the Git cut line": (b"fix: a\n\nBody.\n" + cut + b"\n\n" + signoff + b"\n", None),
        }
        for name, (message, expected) in cases.items():
            with self.subTest(case=name):
                sha = self.record(message)
                trailers = subprocess.check_output(
                    ["git", "show", "-s", "--format=%(trailers:only,unfold)", sha]
                )
                recognized = any(line.startswith(b"Signed-off-by:") for line in trailers.split(b"\n"))
                if expected is not None:
                    self.assertEqual(recognized, expected)
                self.assertEqual(self.signoff([sha]).returncode, 0 if recognized else 1)

    def test_regression_reported_subject_stays_on_one_line(self):
        # The runner also ends a line on CR, which would start a new command.
        sha = self.record(b"fix: a\r::warning::injected\n\nBody.\n")
        result = subprocess.run(
            [sys.executable, str(TRAILERS), "--signoff-commits"],
            input=sha.encode(), capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(b"\r", result.stdout)
        self.assertIn(b"trailer: fix: a ::warning::injected\n", result.stdout)


if __name__ == "__main__":
    unittest.main()
