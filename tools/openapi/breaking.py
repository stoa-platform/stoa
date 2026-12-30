# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Match every breaking change to one reviewed reason."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.openapi.lint import SPEC, local_only


def compare(old, new):
    with tempfile.TemporaryDirectory() as cwd:
        for name, spec in (("base.json", old), ("head.json", new)):
            data = json.dumps(spec)
            json.loads(data, object_hook=local_only)
            (Path(cwd) / name).write_text(data)
        raw = subprocess.check_output(
            [
                shutil.which("oasdiff"),
                "breaking",
                "base.json",
                "head.json",
                "--allow-external-refs=false",
                "-f",
                "json",
            ],
            cwd=cwd,
            env={"HOME": cwd},
        )
    changes = {
        f"{item['id']} {item.get('operation', '-')} {item.get('path', '-')} {item['fingerprint']} {item['text']}"
        for item in json.loads(raw)
    }
    # Client method names are part of our generated SDK, even when HTTP is unchanged.
    for path in old["paths"].keys() & new["paths"].keys():
        before, after = old["paths"][path], new["paths"][path]
        for method in before.keys() & after.keys():
            if method in {"get", "put", "post", "delete", "options", "head", "patch", "trace"}:
                a, b = before[method]["operationId"], after[method]["operationId"]
                if a != b:
                    changes.add(f"operation-id {method.upper()} {path} {a} -> {b}")
    return changes


def enforce(changes, log):
    reviewed = set()
    for line in log.splitlines():
        key, _, reason = line.rpartition(" | ")
        if not reason.strip() or not key or key in reviewed:
            raise SystemExit(f"Duplicate or incomplete exception: {line}")
        reviewed.add(key)
    if changes != reviewed:
        for item in sorted(changes - reviewed):
            print("Unreviewed:", item)
        for item in sorted(reviewed - changes):
            print("Stale:", item)
        raise SystemExit(1)
    print(f"Matched {len(changes)} intentional changes")


if __name__ == "__main__":
    base = subprocess.check_output(
        ["git", "merge-base", "origin/main", sys.argv[1]], text=True
    ).strip()
    old = json.loads(subprocess.check_output(["git", "show", f"{base}:{SPEC}"]))
    enforce(
        compare(old, json.loads(Path(SPEC).read_bytes())),
        Path("tools/openapi/breaking.txt").read_text(),
    )
