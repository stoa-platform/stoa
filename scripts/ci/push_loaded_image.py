#!/usr/bin/env python3
"""Push a locally loaded and already verified image; export its registry digest."""

from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

Runner = Callable[..., subprocess.CompletedProcess[str]]

# Docker also prints image references, where e.g. /timeout:503 is not a registry error.
_TRANSIENT_PUSH_ERROR = re.compile(
    r"(?<![\w./:-])(?:unknown blob|manifest unknown|too many requests|timeout|temporary failure|"
    r"connection reset|EOF|TLS handshake|429|502|503|504)(?![\w/-])",
    re.IGNORECASE,
)
_PERMANENT_PUSH_ERROR = re.compile(
    r"\b(?:denied|unauthorized|forbidden|invalid reference|authentication required|"
    r"insufficient scope|401|403)\b",
    re.IGNORECASE,
)


def parse_image_tags(image_tags: str) -> list[str]:
    tags = [line.strip() for line in image_tags.splitlines() if line.strip()]
    if not tags:
        raise ValueError("IMAGE_TAGS did not contain an image tag")
    return tags


def tag_name_from_ref(tag: str) -> str:
    """Return the tag name after the last colon of a tagged image reference."""
    ref = tag.strip()
    if "@" in ref:
        raise ValueError(f"Expected a tagged image reference, not a digest: {tag!r}")
    last_segment = ref.rsplit("/", 1)[-1]
    if ":" not in last_segment:
        raise ValueError(f"Image reference is missing a tag name: {tag!r}")
    name = last_segment.rsplit(":", 1)[1]
    if not name:
        raise ValueError(f"Image reference has an empty tag name: {tag!r}")
    return name


def digest_from_push_output(output: str, tag: str) -> str:
    tag_name = tag_name_from_ref(tag)
    pattern = re.compile(
        rf"^{re.escape(tag_name)}: digest: (sha256:[0-9a-f]{{64}}) size: [0-9]+$"
    )
    matches: list[str] = []
    for line in output.splitlines():
        match = pattern.fullmatch(line.strip())
        if match is not None:
            matches.append(match.group(1))
    if not matches:
        raise RuntimeError(f"docker push {tag} did not report a sha256 digest")
    unique = set(matches)
    if len(unique) != 1:
        raise RuntimeError(f"docker push {tag} reported divergent digests: {matches}")
    return matches[-1]


def default_runner(argv: Sequence[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(argv), check=False, text=True, capture_output=True, **kwargs)


def push_loaded_image(
    image_tags: str,
    runner: Runner | None = None,
    *,
    max_attempts: int = 3,
    base_delay: float = 2.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Push each tag up to max_attempts times, doubling the delay on transient failures."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    if not math.isfinite(base_delay) or base_delay < 0:
        raise ValueError("base_delay must be finite and non-negative")
    runner = runner or default_runner
    tags = parse_image_tags(image_tags)
    digests: list[str] = []
    for tag in tags:
        delay = base_delay
        for attempt in range(1, max_attempts + 1):
            result = runner(["docker", "push", tag])
            output = f"{result.stdout or ''}\n{result.stderr or ''}"
            if result.returncode == 0:
                digests.append(digest_from_push_output(output, tag))
                break
            if (
                attempt == max_attempts
                or _PERMANENT_PUSH_ERROR.search(output)
                or not _TRANSIENT_PUSH_ERROR.search(output)
            ):
                detail = (result.stderr or result.stdout or "").strip()
                raise RuntimeError(f"docker push {tag} failed ({result.returncode}): {detail}")
            print(
                f"Retrying docker push {tag} (attempt {attempt + 1}/{max_attempts}) in {delay:g}s",
                file=sys.stderr,
            )
            sleep_fn(delay)
            delay *= 2
    unique = set(digests)
    if len(unique) != 1:
        raise RuntimeError(f"Pushed tags reported divergent digests: {digests}")
    return digests[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-tags", default=os.environ.get("IMAGE_TAGS", ""))
    args = parser.parse_args(argv)
    try:
        digest = push_loaded_image(args.image_tags)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as handle:
            handle.write(f"digest={digest}\n")
    else:
        print(f"digest={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
