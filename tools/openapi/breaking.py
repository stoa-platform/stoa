# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Match every breaking change to one reviewed reason."""

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from tools.openapi.lint import HELP, SPEC, base_for, git, local_only

LOG = "tools/openapi/breaking.txt"


def compare(old, new):
    binary = shutil.which("oasdiff")
    if not binary:
        raise SystemExit(f"oasdiff not found on PATH. {HELP}")
    with tempfile.TemporaryDirectory() as cwd:
        for name, spec in (("base.json", old), ("head.json", new)):
            data = json.dumps(spec)
            json.loads(data, object_hook=local_only)
            (Path(cwd) / name).write_text(data, encoding="utf-8")
        raw = subprocess.check_output(
            [
                binary,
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


def enforce(changes, log, history=""):
    old = set(history.splitlines())
    current = log.splitlines()
    if len(set(current)) != len(current):
        raise SystemExit(f"Duplicate exception. Give each recurrence a new reason. {HELP}")
    # Rewording an old reason is housekeeping. A repeat needs an additional line.
    removed = Counter(line.rpartition(" | ")[0] for line in old.difference(current))
    reviewed = set()
    for line in set(current) - old:
        key, _, reason = line.rpartition(" | ")
        if not reason.strip() or not key or key in reviewed:
            raise SystemExit(f"Duplicate or incomplete exception: {line}\n{HELP}")
        if removed[key]:
            removed[key] -= 1
            continue
        reviewed.add(key)
    if reviewed and len(current) - len(old) < len(reviewed):
        raise SystemExit(f"Append approvals separately from history cleanup. {HELP}")
    if changes != reviewed:
        for item in sorted(changes - reviewed):
            print("Unreviewed:", item)
        for item in sorted(reviewed - changes):
            print("Stale:", item)
        raise SystemExit(HELP)
    print(f"Matched {len(changes)} intentional changes")


if __name__ == "__main__":
    try:
        base = base_for(sys.argv[1] if len(sys.argv) > 1 else "HEAD")
        history = git("show", f"{base}:{LOG}") if git("ls-tree", base, "--", LOG) else ""
        old = json.loads(git("show", f"{base}:{SPEC}"))
        new = json.loads(git("show", f"HEAD:{SPEC}"))
        enforce(compare(old, new), git("show", f"HEAD:{LOG}"), history)
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"{exc}\n{HELP}")
