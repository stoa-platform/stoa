#!/usr/bin/env python3
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Validate commit and squash message trailers with `git interpret-trailers --parse`.

Checks that provenance and sign-off trailers (`AI-Generated-By`, `Signed-off-by`,
`Human-Verified-By`) appear only inside the final contiguous trailer block, that
every `AI-Generated-By` and `Signed-off-by` line is recognized by Git, and that
`Human-Verified-By` does not contradict pending verification wording in the body.

With `--signoff-commits`, only checks the DCO: each commit listed on stdin needs a
`Signed-off-by: Name <email>` trailer. Merge commits are skipped, on the number of
parents recorded by Git and not on their message: GitHub and the merge queue create
them without a sign-off, and the commits they bring in are checked one by one.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

MANAGED_TRAILER_KEYS: tuple[str, ...] = (
    "AI-Generated-By",
    "Signed-off-by",
    "Human-Verified-By",
)

RECOGNIZED_TRAILER_KEYS: tuple[str, ...] = (
    "AI-Generated-By",
    "Signed-off-by",
)

_MANAGED_TRAILER_RE = re.compile(
    r"^(AI-Generated-By|Signed-off-by|Human-Verified-By)[ \t]*:(.*)$",
    re.IGNORECASE,
)
_GENERIC_TRAILER_RE = re.compile(r"^([A-Za-z0-9-]+)[ \t]*:(.*)$")
_CONTINUATION_RE = re.compile(r"^[ \t]+\S")
_SCISSORS_RE = re.compile(r"^# -+ >8 -+[ \t]*$")
_GIT_COMMENT_RE = re.compile(r"^#(?:[ \t]|$)")
_COMMIT_SHA_RE = re.compile(r"[0-9a-f]{40}")
_SIGNOFF_VALUE_RE = re.compile(r"[^<>]*[^<>\s][^<>]* <[^<>\s@]+@[^<>\s@]+>")
_PENDING_VERIFICATION_RE = re.compile(
    r"\b(?:human\s+verification\s+pending|review\s+pending)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _TrailerOccurrence:
    line_number: int
    line_index: int
    key: str
    value: str


@dataclass(frozen=True)
class ValidationResult:
    """Result of validating a commit or squash message."""

    ok: bool
    errors: tuple[str, ...]
    trailers: tuple[tuple[str, str], ...]


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _strip_scissors(text: str) -> str:
    lines = _normalize_newlines(text).split("\n")
    for idx, line in enumerate(lines):
        if _SCISSORS_RE.match(line):
            return "\n".join(lines[:idx])
    return "\n".join(lines)


def _effective_lines(message: str) -> list[str]:
    """Return message lines excluding Git scissors and trailing comments/blanks."""
    lines = _strip_scissors(message).split("\n")
    while lines and (not lines[-1].strip() or _GIT_COMMENT_RE.match(lines[-1])):
        lines.pop()
    return lines


def _normalize_value(value: str) -> str:
    return " ".join(value.split())


def _git_trailers(message: str) -> list[tuple[str, str]]:
    """Return the trailers Git recognizes in exactly this message.

    Git ends a line on LF only. Exchange bytes with it and split on LF: text mode
    turns a bare CR into LF, and `splitlines()` also splits on U+2028 and others.
    """
    result = subprocess.run(
        ["git", "interpret-trailers", "--parse", "--no-divider"],
        input=message.encode("utf-8", "surrogateescape"),
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace").strip()
        stderr = stderr or f"exit status {result.returncode}"
        raise RuntimeError(f"git interpret-trailers --parse failed: {stderr}")

    trailers: list[tuple[str, str]] = []
    for raw_line in result.stdout.decode("utf-8", "surrogateescape").split("\n"):
        if ":" not in raw_line:
            continue
        key, value = raw_line.split(":", 1)
        trailers.append((key.strip(), value.strip()))
    return trailers


def parse_trailers(message: str) -> list[tuple[str, str]]:
    """Parse the final trailer block of a message file, as left by the commit editor."""
    return _git_trailers(_strip_scissors(message))


def _find_final_trailer_block(lines: Sequence[str]) -> tuple[int, int] | None:
    """Locate the final contiguous trailer block as `(start_idx, end_idx)` (exclusive).

    Returns `None` if the final paragraph is not a contiguous block of trailers
    separated from a preceding subject/body paragraph by a blank line.
    """
    if not lines:
        return None

    end_idx = len(lines)
    start_idx = end_idx
    while start_idx > 0 and lines[start_idx - 1].strip():
        start_idx -= 1

    # A trailer block must be separated from at least one earlier non-blank line.
    if start_idx == 0 or not any(line.strip() for line in lines[:start_idx]):
        return None

    saw_trailer = False
    for line in lines[start_idx:end_idx]:
        if _GENERIC_TRAILER_RE.match(line):
            saw_trailer = True
        elif saw_trailer and _CONTINUATION_RE.match(line):
            continue
        else:
            return None

    return (start_idx, end_idx) if saw_trailer else None


def _collect_managed_trailers(
    lines: Sequence[str],
    final_block: tuple[int, int] | None,
) -> list[_TrailerOccurrence]:
    """Find all managed trailer-like lines across the message."""
    occurrences: list[_TrailerOccurrence] = []
    block_start, block_end = final_block if final_block is not None else (-1, -1)

    idx = 0
    while idx < len(lines):
        match = _MANAGED_TRAILER_RE.match(lines[idx])
        if match:
            key = match.group(1)
            parts = [match.group(2).strip()]
            in_final_block = block_start <= idx < block_end
            next_idx = idx + 1
            if in_final_block:
                while next_idx < block_end and _CONTINUATION_RE.match(lines[next_idx]):
                    parts.append(lines[next_idx].strip())
                    next_idx += 1
            value = " ".join(part for part in parts if part)
            occurrences.append(
                _TrailerOccurrence(
                    line_number=idx + 1,
                    line_index=idx,
                    key=key,
                    value=value,
                )
            )
            idx = next_idx
            continue
        idx += 1

    return occurrences


def validate_message(message: str) -> ValidationResult:
    """Validate trailers and pending-verification consistency in a commit/squash message."""
    parsed_trailers = parse_trailers(message)
    lines = _effective_lines(message)
    final_block = _find_final_trailer_block(lines)
    occurrences = _collect_managed_trailers(lines, final_block)

    errors: list[str] = []

    # 1. Every managed trailer-like line must be inside the final contiguous trailer block.
    for occ in occurrences:
        in_final_block = (
            final_block is not None and final_block[0] <= occ.line_index < final_block[1]
        )
        if not in_final_block:
            errors.append(
                f"Line {occ.line_number}: trailer '{occ.key}' appears outside the final "
                "contiguous trailer block."
            )

    # 2. Every AI-Generated-By and Signed-off-by line must be recognized by git interpret-trailers.
    required_keys_lower = {key.lower() for key in RECOGNIZED_TRAILER_KEYS}
    parsed_counts: Counter[tuple[str, str]] = Counter(
        (key.lower(), _normalize_value(value)) for key, value in parsed_trailers
    )
    for occ in occurrences:
        key_lower = occ.key.lower()
        if key_lower not in required_keys_lower:
            continue
        signature = (key_lower, _normalize_value(occ.value))
        if parsed_counts[signature] > 0:
            parsed_counts[signature] -= 1
        else:
            errors.append(
                f"Line {occ.line_number}: trailer '{occ.key}' was not recognized by "
                "'git interpret-trailers --parse'."
            )

    # 3. Human-Verified-By must not contradict pending verification wording in the message body.
    has_human_verified = any(
        key.lower() == "human-verified-by" for key, _ in parsed_trailers
    ) or any(occ.key.lower() == "human-verified-by" for occ in occurrences)

    if has_human_verified:
        if final_block is not None:
            body_lines = lines[: final_block[0]]
        else:
            managed_indices = {occ.line_index for occ in occurrences}
            body_lines = [
                line for idx, line in enumerate(lines) if idx not in managed_indices
            ]
        body_text = "\n".join(body_lines)
        pending_match = _PENDING_VERIFICATION_RE.search(body_text)
        if pending_match:
            matched_phrase = _normalize_value(pending_match.group(0))
            errors.append(
                f"Contradictory message: 'Human-Verified-By' trailer is present while the "
                f"message body contains '{matched_phrase}'."
            )

    return ValidationResult(
        ok=not errors,
        errors=tuple(errors),
        trailers=tuple(parsed_trailers),
    )


def validate_file(path: Path) -> ValidationResult:
    """Read a commit or squash message file and validate its trailers."""
    content = path.read_text(encoding="utf-8")
    return validate_message(content)


def has_signoff(message: str) -> bool:
    """Tell whether Git recognizes a `Signed-off-by: Name <email>` trailer.

    The message is a recorded one: no editor cleanup (scissors, newlines) applies.
    """
    return any(
        key.lower() == "signed-off-by" and _SIGNOFF_VALUE_RE.fullmatch(value)
        for key, value in _git_trailers(message)
    )


def check_signoffs(commits: Sequence[str]) -> int:
    """Require a DCO sign-off on every commit that is not a merge."""
    missing = merges = 0
    for sha in commits:
        if not _COMMIT_SHA_RE.fullmatch(sha):
            raise RuntimeError(f"invalid commit SHA: {sha!r}")
        raw = subprocess.run(
            ["git", "show", "-s", "--format=%P%n%s%n%B", sha],
            capture_output=True,
            check=False,
        )
        if raw.returncode != 0:
            stderr = raw.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError(f"cannot read commit {sha}: {stderr}")
        parents, subject, message = raw.stdout.split(b"\n", 2)
        if len(parents.split()) > 1:
            merges += 1
        elif not has_signoff(message.decode("utf-8", "surrogateescape")):
            missing += 1
            # A workflow command is one line, and the runner also ends lines on CR.
            title = _normalize_value(subject.decode("utf-8", "replace"))
            print(f"::error::Commit {sha[:8]} has no Signed-off-by trailer: {title}")
    print(f"DCO: {len(commits)} commit(s), {merges} merge(s) skipped, {missing} without sign-off")
    if missing:
        print("Fix with: git rebase --signoff origin/main (see CONTRIBUTING.md)")
    return 1 if missing else 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Validate commit or squash message trailers using "
            "'git interpret-trailers --parse'."
        )
    )
    parser.add_argument(
        "path",
        nargs="?",
        default="-",
        help="Path to the commit or squash message file, or '-' to read from stdin (default).",
    )
    parser.add_argument(
        "--signoff-commits",
        action="store_true",
        help="Read commit SHAs from stdin and only require a DCO sign-off on each of them.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.signoff_commits and args.path != "-":
        parser.error("--signoff-commits reads the commits from stdin")

    try:
        if args.signoff_commits:
            return check_signoffs(sys.stdin.read().split())
        if args.path == "-":
            result = validate_message(sys.stdin.read())
        else:
            result = validate_file(Path(args.path))
    except (OSError, UnicodeDecodeError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not result.ok:
        for error in result.errors:
            print(f"error: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
