"""Regression tests: a pull request cannot replace the checkers that judge it.

The shell under test is read from the workflow and run on real Git repositories,
with a local server in place of the GitHub API.
"""

import json
import os
import re
import subprocess
import tempfile
import textwrap
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/required-checks.yml"
SIGNED = ".github/scripts/check-signed-commits.py"
TRAILERS = "scripts/check_commit_trailers.py"
SIGNOFF = "\n\nSigned-off-by: Jane Doe <jane@example.org>"
CHECKOUT, EXTRACT, SIGNATURES, DCO, SELF_TEST = (
    "Checkout repository",
    "Extract trusted checkers",
    "Verify commit signatures",
    "Verify DCO sign-off",
    "Self-test signed-commits and sign-off checkers",
)


def job_text():
    text = WORKFLOW.read_text(encoding="utf-8")
    return re.search(r"^  verify-signatures:\n(?:(?:    .*| *#.*)?\n)+", text, re.M).group()


def read_steps():
    """Return {name: {"if", "env", "run", "text"}} in order. Avoids a YAML dependency."""
    steps = {}
    for text in re.split(r"^      - ", job_text(), flags=re.M)[1:]:
        name = re.match(r"name: (.+)", text).group(1)
        condition = re.search(r"^        if: (.+)$", text, re.M)
        env = re.search(r"^        env:\n((?:          .+\n)+)", text, re.M)
        run = re.search(r"^        run: \|\n((?:(?:          .*)?\n)+)", text, re.M)
        steps[name] = {
            "text": text,
            "if": condition.group(1) if condition else None,
            "env": dict(re.findall(r"^ +(\w+): (.+)$", env.group(1), re.M)) if env else {},
            "run": textwrap.dedent(run.group(1)) if run else None,
        }
    return steps


class WorkflowTests(unittest.TestCase):
    def test_regression_decisions_only_run_trusted_checkers(self):
        steps = read_steps()
        # Nothing else in the job: a new step before the decisions needs a review here.
        self.assertEqual(list(steps), [CHECKOUT, EXTRACT, SIGNATURES, DCO, SELF_TEST])
        self.assertNotIn("python", steps[EXTRACT]["run"])
        self.assertNotIn("GITHUB_WORKSPACE", steps[EXTRACT]["run"])
        self.assertIn('mktemp -d "$RUNNER_TEMP/', steps[EXTRACT]["run"])
        for name in (SIGNATURES, DCO):
            run = steps[name]["run"]
            with self.subTest(step=name):
                self.assertTrue(run.startswith('set -euo pipefail\ncd "${TRUSTED_DIR:?}"\n'))
                self.assertEqual(run.count("cd "), 1)
                self.assertEqual(
                    steps[name]["env"]["TRUSTED_DIR"], "${{ steps.trusted.outputs.dir }}"
                )
                calls = re.findall(r"python3 (.*?\.py)", run)
                self.assertGreater(len(calls), 0)
                self.assertEqual(run.count("python"), len(calls))
                self.assertLessEqual(
                    set(calls), {"-I check-signed-commits.py", "-I check_commit_trailers.py"}
                )
                self.assertNotIn(".github/", run)
                self.assertNotIn("scripts/", run)

    def test_regression_failures_still_fail_the_required_check(self):
        steps = read_steps()
        self.assertNotIn("continue-on-error", job_text())
        self.assertIsNone(steps[EXTRACT]["if"])
        self.assertIsNone(steps[SIGNATURES]["if"])
        self.assertIn("steps.trusted.outcome == 'success'", steps[DCO]["if"])
        self.assertEqual(steps[SELF_TEST]["if"], "${{ !cancelled() }}")
        self.assertIn(Path(__file__).name, steps[SELF_TEST]["run"])

    def test_regression_job_has_no_write_access(self):
        self.assertNotRegex(WORKFLOW.read_text(encoding="utf-8"), r"(?m)^  pull_request_target:")
        self.assertIn("    permissions:\n      contents: read\n    steps:", job_text())
        self.assertIn("persist-credentials: false", read_steps()[CHECKOUT]["text"])
        self.assertNotIn("secrets.", job_text())


class Api(BaseHTTPRequestHandler):
    """The commits endpoint: a commit is verified unless the test says otherwise."""

    def do_GET(self):
        sha = self.path.rsplit("/", 1)[1]
        verified = sha not in self.server.unverified
        self.server.requested.append(sha)
        author = {"name": "Jane Doe", "email": "jane@example.org", "date": "2026-12-01T00:00:00Z"}
        verification = {"verified": verified, "reason": "valid" if verified else "unsigned"}
        body = json.dumps(
            {
                "sha": sha,
                "commit": {"author": author, "verification": verification},
                "author": {"login": "jane", "type": "User"},
                "committer": {"login": "jane", "type": "User"},
            }
        ).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class DecisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "checkout"
        self.temp = self.tmp / "runner-temp"
        self.marker = self.tmp / "pull-request-code-ran"
        self.repo.mkdir()
        self.temp.mkdir()
        self.server = HTTPServer(("localhost", 0), Api)
        self.server.unverified, self.server.requested = set(), []
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

        # Keep the caller's Git state and Python settings out of the fixtures.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTHON"))}
        self.env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        self.env |= {"NO_PROXY": "localhost", "no_proxy": "localhost"}
        for role in ("AUTHOR", "COMMITTER"):
            self.env |= {f"GIT_{role}_NAME": "Jane Doe", f"GIT_{role}_EMAIL": "jane@example.org"}
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, env=self.env, text=True
        ).strip()

    def commit(self, message, files=None):
        for name, content in (files or {}).items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def checkers(self, *, signed=True, trailers=True):
        """The checkers of this tree, or older ones without the options of the DCO check."""
        new_signed = (ROOT / SIGNED).read_text(encoding="utf-8")
        new_trailers = (ROOT / TRAILERS).read_text(encoding="utf-8")
        old_signed = re.sub(r"list([-_])commits", r"absent\1option", new_signed)
        old_trailers = re.sub(r"signoff([-_])commits", r"absent\1option", new_trailers)
        self.assertNotEqual(old_signed, new_signed)
        self.assertNotEqual(old_trailers, new_trailers)
        return {
            SIGNED: new_signed if signed else old_signed,
            TRAILERS: new_trailers if trailers else old_trailers,
        }

    def hostile_files(self):
        """Always-succeed checkers, and files Python or Git could pick up by name."""
        code = f"open({str(self.marker)!r}, 'a').close()\nraise SystemExit(0)\n"
        names = [SIGNED, TRAILERS, "check-signed-commits.py", "check_commit_trailers.py"]
        names += ["argparse.py", "json.py", "re.py", "sitecustomize.py", "usercustomize.py"]
        return dict.fromkeys(names, code) | {
            ".gitattributes": "* export-ignore export-subst ident\n"
        }

    def pull_request(self, files=None, message="fix: change"):
        """Check out the merge commit of a pull request, as the workflow does."""
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "topic")
        head = self.commit(message, files)
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge pull request", "topic")
        return {"pull_request": {"base": {"sha": base}, "head": {"sha": head}}}

    def run_step(self, step, event, payload, outputs):
        context = {
            "github.event_name": event,
            "github.event.pull_request.head.sha": payload.get("pull_request", {})
            .get("head", {})
            .get("sha", ""),
            "github.workspace": str(self.repo),
            "github.token": "test-token",
            "steps.trusted.outputs.dir": outputs.get("dir", ""),
            "vars.SIGNED_COMMITS_MODE || 'enforce'": "enforce",
        }
        event_path, output_path = self.tmp / "event.json", self.tmp / "output"
        event_path.write_text(json.dumps(payload), encoding="utf-8")
        output_path.write_text("", encoding="utf-8")
        env = self.env | {
            "GITHUB_API_URL": f"http://localhost:{self.server.server_port}",
            "GITHUB_EVENT_PATH": str(event_path),
            "GITHUB_OUTPUT": str(output_path),
            "GITHUB_REPOSITORY": "example/repository",
            "GITHUB_STEP_SUMMARY": str(self.tmp / "summary.md"),
            "GITHUB_WORKSPACE": str(self.repo),
            "RUNNER_TEMP": str(self.temp),
        }
        for key, value in step["env"].items():
            env[key] = re.sub(r"\$\{\{ (.+?) \}\}", lambda m: context[m.group(1)], value)
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
            cwd=self.repo,
            env=env,
            text=True,
            capture_output=True,
            check=False,
            timeout=60,
        )
        outputs.update(
            line.split("=", 1) for line in output_path.read_text(encoding="utf-8").splitlines()
        )
        return result

    def decide(self, event, payload):
        """Run the steps up to the decisions, with the conditions of the workflow."""
        steps, outputs, results = read_steps(), {}, {}
        results[EXTRACT] = self.run_step(steps[EXTRACT], event, payload, outputs)
        if results[EXTRACT].returncode == 0:
            results[SIGNATURES] = self.run_step(steps[SIGNATURES], event, payload, outputs)
            if event != "push":
                results[DCO] = self.run_step(steps[DCO], event, payload, outputs)
        self.assertFalse(self.marker.exists(), "code of the pull request ran")
        return results

    def assert_codes(self, results, **expected):
        names = {"extract": EXTRACT, "signatures": SIGNATURES, "dco": DCO}
        detail = "\n".join(f"{k}: {r.stdout}{r.stderr}" for k, r in results.items())
        got = {key: results[name].returncode for key, name in names.items() if name in results}
        self.assertEqual(got, expected, detail)

    def test_regression_pull_request_cannot_replace_its_checkers(self):
        self.commit("chore: checkers", self.checkers())
        payload = self.pull_request(self.hostile_files())
        head = payload["pull_request"]["head"]["sha"]
        self.server.unverified = {head}

        results = self.decide("pull_request", payload)
        self.assert_codes(results, extract=0, signatures=1, dco=1)
        self.assertIn(f"Unverified commit {head[:8]}", results[SIGNATURES].stdout)
        self.assertIn(f"Commit {head[:8]} has no Signed-off-by", results[DCO].stdout)

        # Control: the replaced checkers would have accepted this pull request.
        for script in (SIGNED, TRAILERS):
            subprocess.run(["python3", script], cwd=self.repo, env=self.env, check=True)
        self.assertTrue(self.marker.exists())

    def test_regression_valid_pull_request_passes(self):
        self.commit("chore: checkers", self.checkers())
        payload = self.pull_request(message="fix: change" + SIGNOFF)
        self.assert_codes(self.decide("pull_request", payload), extract=0, signatures=0, dco=0)
        self.assertEqual(self.server.requested, [payload["pull_request"]["head"]["sha"]])

    def test_regression_transition_never_falls_back_to_the_pull_request(self):
        self.commit("chore: old checkers", self.checkers(signed=False, trailers=False))
        payload = self.pull_request(self.hostile_files())
        self.server.unverified = {payload["pull_request"]["head"]["sha"]}
        results = self.decide("pull_request", payload)
        self.assert_codes(results, extract=0, signatures=1, dco=0)
        self.assertIn("::notice::DCO sign-off not checked", results[DCO].stdout)

    def test_regression_transition_ends_with_the_base_branch(self):
        # The event still has the base SHA from before the DCO check reached main.
        stale = self.commit("chore: old checkers", self.checkers(signed=False, trailers=False))
        self.commit("chore: checkers", self.checkers())
        payload = self.pull_request(self.checkers(signed=False, trailers=False))
        payload["pull_request"]["base"]["sha"] = stale
        self.assert_codes(self.decide("pull_request", payload), extract=0, signatures=0, dco=1)

    def test_regression_half_transition_fails(self):
        for present in ("signed", "trailers"):
            with self.subTest(present=present):
                options = {"signed": False, "trailers": False, present: True}
                self.commit("chore: checkers", self.checkers(**options))
                results = self.decide("pull_request", self.pull_request(message="fix: a" + SIGNOFF))
                self.git("branch", "-q", "-D", "topic")
                self.assertNotEqual(results[DCO].returncode, 0)

    def test_regression_unexpected_head_fails(self):
        self.commit("chore: checkers", self.checkers())
        payload = self.pull_request(message="fix: change" + SIGNOFF)
        other = {"pull_request": {**payload["pull_request"], "head": {"sha": "a" * 40}}}
        self.assert_codes(self.decide("pull_request", other), extract=1)
        self.git("checkout", "-q", "topic")  # The head itself, not the merge commit.
        self.assert_codes(self.decide("pull_request", payload), extract=1)

    def test_regression_missing_trusted_checker_fails(self):
        self.commit("chore: only one checker", {SIGNED: self.checkers()[SIGNED]})
        results = self.decide("pull_request", self.pull_request(self.hostile_files()))
        self.assertEqual(list(results), [EXTRACT])
        self.assertNotEqual(results[EXTRACT].returncode, 0)

    def test_regression_merge_queue_does_not_trust_another_queued_group(self):
        main = self.commit("chore: checkers", self.checkers())
        self.git("update-ref", "refs/remotes/origin/main", main)
        # The group ahead in the queue replaces the checkers and is not merged.
        group = self.commit("chore: hostile group" + SIGNOFF, self.hostile_files())
        head = self.commit("fix: next group")
        self.server.unverified = {head}
        payload = {"merge_group": {"base_sha": group, "head_sha": head}}
        self.assert_codes(self.decide("merge_group", payload), extract=0, signatures=1, dco=1)
        self.assertEqual(self.server.requested, [head])

    def test_regression_push_uses_the_pushed_checkers(self):
        before = self.commit("chore: checkers", self.checkers())
        after = self.commit("fix: change")
        payload = {"before": before, "after": after}
        self.assert_codes(self.decide("push", payload), extract=0, signatures=0)
        self.server.unverified = {after}
        # The baseline commit of the real repository is absent here, so its lookup
        # fails: an error must not pass either.
        self.assert_codes(self.decide("push", payload), extract=0, signatures=2)


if __name__ == "__main__":
    unittest.main()
