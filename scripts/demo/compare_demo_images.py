# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Compare product pins offline: compare_demo_images.py MODEL.json OBSERVATIONS.json.

Both files must contain only revision, architecture (amd64 or arm64) and
services, a nonempty array of objects with service and image fields.
Each image must include a SHA-256 digest. Example entry with a synthetic pin:
{"service": "api", "image": "sentinel.invalid:5000/demo/api@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}

Supply all product services, including completed init containers, for one run.
This checks equality only. It cannot establish completeness, provenance or health.

Exit codes: 0 equal, 1 different, 2 invalid input.
"""

import json
import re
import sys
from pathlib import Path

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
HOST_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
IMAGE = re.compile(
    rf"(?P<name>(?:{HOST_LABEL}(?:\.{HOST_LABEL})*(?::(?P<port>[0-9]{{1,5}}))?/)?"
    rf"{COMPONENT}(?:/{COMPONENT})*)"
    r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?"
    r"(?P<pin>@sha256:[0-9a-f]{64})"
)


def unique_object(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError
    return obj


def image_pin(image: str) -> str:
    """Keep the original registry, port, repository and digest verbatim."""
    match = IMAGE.fullmatch(image)
    if not match or len(match["name"]) > 255:
        raise ValueError
    if match["port"] and not 1 <= int(match["port"]) <= 65535:
        raise ValueError
    return match["name"] + match["pin"]


def load_projection(path: str) -> tuple[str, str, dict[str, str]]:
    with Path(path).open(encoding="utf-8") as source:
        data = json.load(source, object_pairs_hook=unique_object)
    fields = {"revision", "architecture", "services"}
    if not isinstance(data, dict) or data.keys() != fields:
        raise ValueError
    if not IDENTIFIER.fullmatch(data["revision"]):
        raise ValueError
    if data["architecture"] not in ("amd64", "arm64"):
        raise ValueError
    if not isinstance(data["services"], list) or not data["services"]:
        raise ValueError

    images = {}
    for row in data["services"]:
        if not isinstance(row, dict) or row.keys() != {"service", "image"}:
            raise ValueError
        service = row["service"]
        if not IDENTIFIER.fullmatch(service):
            raise ValueError
        pin = image_pin(row["image"])
        if images.setdefault(service, pin) != pin:
            raise ValueError
    return data["revision"], data["architecture"], images


def main(args: list[str]) -> int:
    try:
        model, observations = args
        revision, architecture, expected = load_projection(model)
        run_revision, run_architecture, observed = load_projection(observations)
    except (OSError, ValueError, TypeError, RecursionError):
        # Parser and filesystem errors may contain input values or paths.
        print("INVALID")
        return 2

    if (revision, architecture) != (run_revision, run_architecture):
        print("MISMATCH")
        return 1

    for service in sorted(expected.keys() | observed.keys()):
        if service not in observed:
            verdict = "MISSING"
        elif service not in expected:
            verdict = "EXTRA"
        elif expected[service] != observed[service]:
            verdict = "MISMATCH"
        else:
            verdict = "MATCH"
        print(service, verdict)
    return int(expected != observed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
