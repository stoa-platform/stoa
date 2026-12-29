# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Offline tests for the commit and squash trailer validator."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
SCRIPT_PATH = SCRIPTS_DIR / "check_commit_trailers.py"


def _load_validator():
    spec = importlib.util.spec_from_file_location("check_commit_trailers", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


validator = _load_validator()


class CommitTrailerValidationTests(unittest.TestCase):
    def test_valid_message_with_contiguous_trailers_passes(self) -> None:
        message = (
            "feat(scripts): add commit trailer validator\n"
            "\n"
            "## Summary\n"
            "- Validate commit and squash trailer blocks.\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "Human-Verified-By: Jane Doe\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
        )
        result = validator.validate_message(message)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(
            result.trailers,
            (
                ("AI-Generated-By", "Codex"),
                ("Human-Verified-By", "Jane Doe"),
                ("Signed-off-by", "Jane Doe <jane@example.org>"),
            ),
        )

    def test_broken_trailer_block_split_by_blank_line_fails(self) -> None:
        message = (
            "feat(scripts): add commit trailer validator\n"
            "\n"
            "Validate trailer placement before merge.\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
        )
        result = validator.validate_message(message)
        self.assertFalse(result.ok)
        joined = "\n".join(result.errors)
        self.assertIn("AI-Generated-By", joined)
        self.assertIn("outside the final contiguous trailer block", joined)
        self.assertIn("git interpret-trailers --parse", joined)

    def test_trailing_body_text_after_trailers_fails(self) -> None:
        message = (
            "feat(scripts): squash preview example\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
            "\n"
            "Additional notes left after trailers.\n"
        )
        result = validator.validate_message(message)
        self.assertFalse(result.ok)
        joined = "\n".join(result.errors)
        self.assertIn("AI-Generated-By", joined)
        self.assertIn("Signed-off-by", joined)

    def test_non_trailer_line_inside_final_paragraph_fails(self) -> None:
        message = (
            "feat(scripts): mixed final paragraph\n"
            "\n"
            "Body text.\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "Stray note breaking contiguity\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
        )
        result = validator.validate_message(message)
        self.assertFalse(result.ok)
        self.assertTrue(
            any("outside the final contiguous trailer block" in err for err in result.errors)
        )

    def test_duplicate_trailer_outside_final_block_in_squash_fails(self) -> None:
        message = (
            "feat(scripts): squashed branch\n"
            "\n"
            "* first commit\n"
            "\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
            "\n"
            "* second commit\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
        )
        result = validator.validate_message(message)
        self.assertFalse(result.ok)
        joined = "\n".join(result.errors)
        self.assertIn("Line 5", joined)
        self.assertIn("Signed-off-by", joined)

    def test_human_verified_with_human_verification_pending_fails(self) -> None:
        for phrase in (
            "human verification pending",
            "Human Verification Pending",
            "HUMAN VERIFICATION PENDING.",
        ):
            with self.subTest(phrase=phrase):
                message = (
                    "feat(scripts): add trailer validator\n"
                    "\n"
                    f"Status: {phrase}\n"
                    "\n"
                    "AI-Generated-By: Codex\n"
                    "Human-Verified-By: Jane Doe\n"
                    "Signed-off-by: Jane Doe <jane@example.org>\n"
                )
                result = validator.validate_message(message)
                self.assertFalse(result.ok)
                self.assertTrue(
                    any("Human-Verified-By" in err for err in result.errors),
                    result.errors,
                )

    def test_human_verified_with_review_pending_fails(self) -> None:
        for phrase in ("review pending", "Review Pending", "REVIEW PENDING"):
            with self.subTest(phrase=phrase):
                message = (
                    "feat(scripts): add trailer validator\n"
                    "\n"
                    f"Initial patch ({phrase}).\n"
                    "\n"
                    "AI-Generated-By: Codex\n"
                    "Human-Verified-By: Jane Doe\n"
                    "Signed-off-by: Jane Doe <jane@example.org>\n"
                )
                result = validator.validate_message(message)
                self.assertFalse(result.ok)
                self.assertTrue(
                    any("Human-Verified-By" in err for err in result.errors),
                    result.errors,
                )

    def test_clean_message_without_contradiction_passes(self) -> None:
        # Pending wording is allowed when Human-Verified-By is not asserted.
        pending_without_human_trailer = (
            "feat(scripts): add trailer validator\n"
            "\n"
            "Automated checks passed; human verification pending.\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
        )
        result_pending = validator.validate_message(pending_without_human_trailer)
        self.assertTrue(result_pending.ok, result_pending.errors)

        # Plain commit message with no trailers also passes.
        plain_message = (
            "docs(scripts): clarify local workflow\n"
            "\n"
            "Keep instructions concise and offline.\n"
        )
        result_plain = validator.validate_message(plain_message)
        self.assertTrue(result_plain.ok, result_plain.errors)

    def test_git_comments_and_scissors_are_ignored(self) -> None:
        message = (
            "feat(scripts): validate trailers\n"
            "\n"
            "Summary of changes.\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
            "\n"
            "# Please enter the commit message for your changes.\n"
            "# ------------------------ >8 ------------------------\n"
            "Signed-off-by: Diff Context <diff@example.org>\n"
            "human verification pending\n"
        )
        result = validator.validate_message(message)
        self.assertTrue(result.ok, result.errors)

    def test_cli_accepts_stdin_and_file_path(self) -> None:
        valid_msg = (
            "feat(scripts): cli check\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
        )
        invalid_msg = (
            "feat(scripts): cli check\n"
            "\n"
            "AI-Generated-By: Codex\n"
            "\n"
            "Signed-off-by: Jane Doe <jane@example.org>\n"
        )

        # Stdin pass
        proc_ok = subprocess.run(
            [sys.executable, str(SCRIPT_PATH)],
            input=valid_msg,
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)

        # Stdin fail
        proc_fail = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "-"],
            input=invalid_msg,
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertNotEqual(proc_fail.returncode, 0)
        self.assertIn("AI-Generated-By", proc_fail.stderr)

        # File path pass and fail
        with tempfile.TemporaryDirectory() as tmpdir:
            msg_file = Path(tmpdir) / "COMMIT_EDITMSG"
            msg_file.write_text(valid_msg, encoding="utf-8")
            proc_file_ok = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), str(msg_file)],
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(proc_file_ok.returncode, 0, proc_file_ok.stderr)

            msg_file.write_text(invalid_msg, encoding="utf-8")
            proc_file_fail = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), str(msg_file)],
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertNotEqual(proc_file_fail.returncode, 0)
            self.assertIn("AI-Generated-By", proc_file_fail.stderr)


class SignoffTests(unittest.TestCase):
    SIGNOFF = "Signed-off-by: Jane Doe <jane@example.org>"

    def test_signoff_needs_a_recognized_trailer_with_name_and_email(self) -> None:
        accepted = (
            f"fix: a\n\n{self.SIGNOFF}\n",
            f"fix: a\n\nBody.\n\nCo-Authored-By: X <x@example.org>\n{self.SIGNOFF}\n",
            "chore: a\n\nSigned-off-by: dependabot[bot] <support@github.com>\n",
        )
        refused = (
            "fix: a\n",
            f"fix: a\n\n{self.SIGNOFF}\n\nMore text after the sign-off.\n",
            "fix: a\n\nSigned-off-by: Jane Doe\n",
            "fix: a\n\nSigned-off-by: <jane@example.org>\n",
            "fix: a\n\nSigned-off-by:\n",
            "fix: a\n\nReviewed-by: Jane Doe <jane@example.org>\n",
        )
        for message in accepted:
            with self.subTest(message=message):
                self.assertTrue(validator.has_signoff(message))
        for message in refused:
            with self.subTest(message=message):
                self.assertFalse(validator.has_signoff(message))

    def test_regression_unicode_separator_does_not_start_a_trailer(self) -> None:
        # Git ends a line on LF only: this is one Co-Authored-By trailer.
        for name, separator in (("U+2028", "\u2028"), ("U+2029", "\u2029"), ("U+0085", "\u0085")):
            with self.subTest(separator=name):
                message = f"fix: a\n\nCo-Authored-By: X{separator}{self.SIGNOFF}\n"
                self.assertFalse(validator.has_signoff(message))
                self.assertEqual(
                    validator.parse_trailers(message),
                    [("Co-Authored-By", f"X{separator}{self.SIGNOFF}")],
                )

    def test_regression_recorded_message_is_not_cleaned_up_like_an_editor_file(self) -> None:
        cut = "# -- >8 --"
        cases = (
            ("text after a cut line", f"fix: a\n\n{self.SIGNOFF}\n{cut}\n\nMore text.\n", False),
            ("sign-off after a cut line", f"fix: a\n\nBody.\n{cut}\n\n{self.SIGNOFF}\n", True),
            ("bare CR in a trailer", f"fix: a\n\nCo-Authored-By: X\r{self.SIGNOFF}\n", False),
            ("bare CR in the body", f"fix: a\n\nBody.\r\r{self.SIGNOFF}\n", False),
            ("CRLF line endings", f"fix: a\r\n\r\n{self.SIGNOFF}\r\n", True),
        )
        for name, message, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(validator.has_signoff(message), expected)

    def test_unreadable_commit_is_an_error(self) -> None:
        for sha in ("0" * 40, "main", "--all"):
            with self.subTest(sha=sha):
                result = subprocess.run(
                    [sys.executable, str(SCRIPT_PATH), "--signoff-commits"],
                    input=sha,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
