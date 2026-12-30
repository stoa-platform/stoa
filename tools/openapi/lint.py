# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Run the pinned Redocly CLI offline and ratchet per-operation findings."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = "control-plane-api/openapi-snapshot.json"
DEBT = "tools/openapi/debt.txt"


def local_only(obj):
    for key in ("$ref", "$dynamicRef", "$recursiveRef"):
        if key in obj and not obj[key].startswith("#/"):
            raise ValueError("Only local contract references are supported")
    return obj


def findings(spec):
    for path, methods in spec.get("paths", {}).items():
        for method, op in methods.items():
            if "security" in op and (not op["security"] or {} in op["security"]):
                raise ValueError(f"Explicit anonymous access: {method} {path}")
    data = json.dumps(spec)
    json.loads(data, object_hook=local_only)
    with tempfile.TemporaryDirectory() as cwd:
        source = Path(cwd) / "contract.json"
        source.write_text(data)
        env = dict(PATH=os.environ["PATH"], HOME=cwd, REDOCLY_TELEMETRY="off",
                   REDOCLY_SUPPRESS_UPDATE_NOTICE="true", REDOCLY_SUPPRESS_NOTIFICATIONS="true")
        run = subprocess.run(
            [ROOT / "tools/openapi/node_modules/.bin/redocly", "lint", source,
             "--config", ROOT / "redocly.yaml", "--lint-config", "error",
             "--format", "json", "--max-problems", "10000"],
            env=env, cwd=cwd, capture_output=True,
        )
        result = json.loads(run.stdout or sys.exit(run.stderr.decode()))
    problems = result["problems"]
    if (run.returncode != int(bool(problems)) or result["totals"]["errors"] != len(problems)
            or result["totals"]["ignored"]):
        raise SystemExit("Incomplete Redocly results")
    errors = set()
    for problem in problems:
        _, section, path, method, *_ = problem["location"][0]["pointer"].split("/")
        if section != "paths":
            raise SystemExit(problem["message"])
        path = path.replace("~1", "/").replace("~0", "~")
        errors.add(f"{problem['ruleId']} {method.upper()} {path}")
    return errors


def validate(actual, allowed, previous):
    if actual != allowed or allowed - previous:
        raise SystemExit(f"New: {sorted(actual - allowed | (allowed - previous))}\nStale: {sorted(allowed - actual)}")
    print(f"Lint passed with {len(actual)} tracked findings")


def entries(text):
    return {line.split(" #")[0] for line in text.splitlines()}


if __name__ == "__main__":
    base = subprocess.check_output(["git", "merge-base", "origin/main", sys.argv[1]], text=True).strip()
    if subprocess.check_output(["git", "ls-tree", base, "--", DEBT]):
        previous = entries(subprocess.check_output(["git", "show", f"{base}:{DEBT}"], text=True))
    else:
        previous = findings(json.loads(subprocess.check_output(["git", "show", f"{base}:{SPEC}"])))
    validate(findings(json.loads(Path(SPEC).read_bytes())), entries(Path(DEBT).read_text()), previous)
