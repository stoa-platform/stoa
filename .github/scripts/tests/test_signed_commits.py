"""Offline regression tests for the signature check's CI inputs."""

import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "check-signed-commits.py"
spec = importlib.util.spec_from_file_location("signed_commits", SCRIPT)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
BASE, HEAD, ZERO = "a" * 40, "b" * 40, "0" * 40


class ModeTests(unittest.TestCase):
    def test_unknown_environment_mode_is_rejected_before_fetch(self):
        with (
            patch.dict(os.environ, SIGNED_COMMITS_MODE="invalid"),
            patch.object(checker, "evaluate", return_value=0) as evaluate,
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as error:
                checker._main([HEAD])
            self.assertEqual(error.exception.code, 2)
            evaluate.assert_not_called()

    def test_supported_modes(self):
        for mode in ("warn", "enforce"):
            with (
                patch.dict(os.environ, SIGNED_COMMITS_MODE=mode),
                patch.object(checker, "evaluate", return_value=0) as evaluate,
            ):
                self.assertEqual(checker._main([HEAD]), 0)
                self.assertEqual(evaluate.call_args.kwargs["mode"], mode)


class RangeTests(unittest.TestCase):
    def test_event_boundaries_and_no_count_limit(self):
        commits = [f"{i:040x}" for i in range(1, 15)]
        events = {
            "merge_group": {"merge_group": {"base_sha": BASE, "head_sha": HEAD}},
            "push": {"before": BASE, "after": HEAD},
        }
        for name, payload in events.items():
            with (
                self.subTest(name=name),
                patch.object(subprocess, "check_output", return_value="\n".join(commits)) as git,
            ):
                self.assertEqual(checker.event_commits(name, payload), commits)
                git.assert_called_once_with(["git", "rev-list", f"{BASE}..{HEAD}"], text=True)

    def test_missing_or_unresolved_range_fails(self):
        for name, payload in [
            ("other", {}),
            ("merge_group", {}),
            ("push", {"before": "not-a-sha", "after": HEAD}),
            ("pull_request", {"pull_request": {"base": {"sha": BASE}}}),
            # HEAD of this checkout is not the merge commit of that pull request.
            ("pull_request", {"pull_request": {"base": {"sha": BASE}, "head": {"sha": HEAD}}}),
        ]:
            with self.subTest(name=name), self.assertRaises((KeyError, ValueError)):
                checker.event_commits(name, payload)
        with patch.object(
            subprocess, "check_output", side_effect=subprocess.CalledProcessError(1, "git")
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                checker.event_commits("push", {"before": BASE, "after": HEAD})

    def test_push_ref_creation_and_deletion(self):
        push = {"before": ZERO, "after": HEAD, "commits": [{"id": HEAD}]}
        self.assertEqual(checker.event_commits("push", push), [HEAD])
        self.assertEqual(checker.event_commits("push", {"before": HEAD, "after": ZERO}), [])
        with self.assertRaises(ValueError):
            checker.event_commits("push", {**push, "commits": [{"id": HEAD}] * 2048})

    def test_incomplete_creation_event_is_rejected(self):
        for commits in ([], [{"id": ZERO}]):
            with self.subTest(commits=commits), self.assertRaises(ValueError):
                checker.event_commits(
                    "push", {"before": ZERO, "after": HEAD, "commits": commits, "size": 1}
                )

    def test_empty_range_still_validates_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            event = Path(tmp) / "event.json"
            event.write_text(json.dumps({"before": HEAD, "after": ZERO}))
            with patch.dict(os.environ, GITHUB_EVENT_PATH=str(event), SIGNED_COMMITS_MODE="warn"):
                self.assertEqual(checker._main(["--event", "push"]), 0)
                with (
                    patch.dict(os.environ, SIGNED_COMMITS_MODE="invalid"),
                    redirect_stderr(io.StringIO()),
                ):
                    with self.assertRaises(SystemExit):
                        checker._main(["--event", "push"])


if __name__ == "__main__":
    unittest.main()
