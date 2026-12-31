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
HELP = "See docs/openapi-checks.md"
METHODS = set("get put post delete options head patch trace".split())


def local_only(obj):
    for key in ("$ref", "$dynamicRef", "$recursiveRef"):
        if key in obj and (not isinstance(obj[key], str) or not obj[key].startswith("#/")):
            raise ValueError("Only local contract references are supported")
    return obj


def security_errors(spec):
    errors = set()
    components = spec.get("components", {})
    if not isinstance(components, dict) or not isinstance(components.get("securitySchemes", {}), dict):
        raise ValueError("Expected objects for components and securitySchemes")
    schemes = components.get("securitySchemes", {})

    def requirements(obj, label, default):
        if obj.get("security") == {}:
            return []  # Leave the invalid object intact for Redocly struct.
        values = obj.get("security", default)
        if not isinstance(values, list) or not all(isinstance(v, dict) for v in values):
            raise ValueError(f"Invalid security at {label}")
        for value in values:
            for name in value.keys() - schemes.keys():
                errors.add(f"Unknown security scheme {name} at {label}")
        return values

    root = requirements(spec, "root", [])
    count = 0
    for section in ("paths", "webhooks"):
        for path, methods in spec.get(section, {}).items():
            if "$ref" in methods:
                raise ValueError(f"Declare the operations of {path} in place, not by reference")
            for method in METHODS.intersection(methods):
                label = f"{method.upper()} {path if section == 'paths' else 'webhooks/' + path}"
                values = requirements(methods[method], label, root)
                if not values or {} in values:
                    errors.add(f"security-defined {label}")
                count += section == "paths"
    if not count:
        raise ValueError("Expected at least one HTTP operation in paths")
    return errors


def diagnostic(problem):
    rule = problem["ruleId"]
    location = (problem.get("location") or [{}])[0]
    pointer = location.get("pointer") or "#"
    parts = pointer.split("/")
    if len(parts) >= 4 and parts[1] in ("paths", "webhooks") and parts[3] in METHODS:
        path = parts[2].replace("~1", "/").replace("~0", "~")
        if parts[1] == "webhooks":
            path = "webhooks/" + path
        if rule in {"operation-description", "operation-4xx-response", "security-defined", "rule/operation-name"}:
            return f"{rule} {parts[3].upper()} {path}"
    return f"{rule} {pointer} {problem['message']}"


def findings(spec):
    spec = json.loads(json.dumps(spec), object_hook=local_only)
    errors = security_errors(spec)
    with tempfile.TemporaryDirectory() as cwd:
        source = Path(cwd) / "contract.json"
        source.write_text(json.dumps(spec), encoding="utf-8")
        env = {
            "PATH": os.environ["PATH"],
            "HOME": cwd,
            "REDOCLY_TELEMETRY": "off",
            "REDOCLY_SUPPRESS_UPDATE_NOTICE": "true",
            "REDOCLY_SUPPRESS_NOTIFICATIONS": "true",
        }
        cli = ROOT / "tools/openapi/node_modules/.bin/redocly"
        flags = "--lint-config error --format json --max-problems 10000".split()
        run = subprocess.run(
            [cli, "lint", source, "--config", ROOT / "redocly.yaml", *flags],
            env=env,
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            timeout=45,
        )
        if not run.stdout:
            raise ValueError(run.stderr)
        result = json.loads(run.stdout)
    problems = result["problems"]
    if (
        run.returncode != int(bool(problems))
        or result["totals"]["errors"] != len(problems)
        or result["totals"]["ignored"]
    ):
        raise ValueError("Incomplete Redocly results")
    return errors | {diagnostic(problem) for problem in problems}


def entries(text):
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        key, marker, reason = line.partition(" # public:")
        if key in result:
            raise SystemExit(f"Duplicate entry: {key}\n{HELP}")
        if marker and (not key.startswith("security-defined ") or not reason.strip()):
            raise SystemExit(f"Invalid justification for {key}\n{HELP}")
        result[key] = reason.strip()
    return result


def validate(actual, allowed, previous):
    reasons = allowed if isinstance(allowed, dict) else {}
    public = {key for key, reason in reasons.items() if key.startswith("security-defined ") and reason}
    required = {key for key, reason in previous.items() if reason} if isinstance(previous, dict) else set()
    rejected = (set(allowed) - set(previous) | required.intersection(allowed)) - public
    groups = [
        ("New findings — fix the operation", actual - set(allowed)),
        ("Rejected additions — remove these lines", rejected),
        ("Stale entries — delete these lines from debt.txt", set(allowed) - actual),
    ]
    messages = [f"{title}:\n" + "\n".join(sorted(items)) for title, items in groups if items]
    if messages:
        if any(key.startswith("security-defined ") for key in rejected | (actual - set(allowed))):
            messages.append("For deliberate anonymous access use security-defined METHOD PATH # public: reason")
        raise SystemExit("\n".join([*messages, HELP]))
    print(f"Lint passed with {len(actual)} tracked findings")


def opened(declared, spec):
    """Return the declared public entries of operations that this earlier contract protects."""
    known = {
        f"security-defined {method.upper()} {prefix}{path}"
        for section, prefix in (("paths", ""), ("webhooks", "webhooks/"))
        for path, item in spec.get(section, {}).items()
        for method in METHODS & set(item)
    }
    return {key for key, reason in declared.items() if reason} & known - security_errors(spec)


def git(*args):
    return subprocess.check_output(["git", *args], encoding="utf-8")


def base_for(head):
    if git("rev-parse", "--verify", "--end-of-options", head + "^{commit}") != git("rev-parse", "HEAD"):
        raise ValueError("Revision must match the checked-out HEAD")
    return git("merge-base", "origin/main", "HEAD").strip()


if __name__ == "__main__":
    try:
        base = base_for(sys.argv[1] if len(sys.argv) > 1 else "HEAD")
        if git("ls-tree", base, "--", DEBT):
            previous = entries(git("show", f"{base}:{DEBT}"))
        else:
            previous = findings(json.loads(git("show", f"{base}:{SPEC}")))
        actual = findings(json.loads(git("show", f"HEAD:{SPEC}")))
        allowed = entries(git("show", f"HEAD:{DEBT}"))
        if keys := opened(allowed, json.loads(git("show", f"{base}:{SPEC}"))) & actual:
            raise ValueError("Protected in main, a reason cannot open them:\n" + "\n".join(sorted(keys)))
        validate(actual, allowed, previous)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"{exc}\n{HELP}")
