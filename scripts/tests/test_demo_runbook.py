# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = ROOT / "docs/runbooks/demo-local.md"
ENTRY_POINTS = ("README.md", "DEVELOPMENT.md", "deploy/docker-compose/README.md", "quickstart/README.md")
STEP = re.compile(r"(?m)^(\d+)\. (\S[^\n]*)$")
COMMAND = re.compile(r"(?ms)^ {3}```bash\n(.*?)^ {3}```$")
EXPECTED = re.compile(r"(?m)^ {3}\*\*Expected output\*\* +\S")
MARKDOWN_LINK = re.compile(r"\[([^\]\n]+)\]\(<?([^\s)>]+)>?(?: \"[^\"\n]*\")?\)")
HTML_LINK = re.compile(r"<a\b[^>]*\bhref=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
HEADING = re.compile(r"(?m)^#{1,6} +(.+)$")
DEMO_COMMAND = re.compile(r"\bmake\s+demo-(?:up|down)\b|\b(?:demo_users\.py|seed-all\.sh|check-health\.sh|run_demo\.sh)\b")
SIGN_UP = re.compile(r"\bsign[\s-]*up\b", re.I)
SIGN_UP_DISABLED = re.compile(r"\bsign[\s-]*up\s+is\s+(?:disabled|unavailable|not available)\b", re.I)


def test_regression_runbook_steps_have_commands_and_expected_output():
    content = RUNBOOK.read_text(encoding="utf-8")
    steps = list(STEP.finditer(content))
    assert 1 <= len(steps) <= 15
    for index, step in enumerate(steps, start=1):
        assert int(step[1]) == index, step[0]
        end = steps[index].start() if index < len(steps) else len(content)
        body = content[step.end() : end]
        command = COMMAND.search(body)
        assert command and command[1].strip(), f"Missing command in {step[0]}"
        syntax = subprocess.run(["bash", "-n"], input=command[1], text=True, capture_output=True, check=False)
        assert syntax.returncode == 0, f"{step[0]}: {syntax.stderr}"
        assert EXPECTED.search(body, command.end()), f"Missing expected output in {step[0]}"


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_regression_demo_links_resolve(entry_point):
    document = ROOT / entry_point
    content = document.read_text(encoding="utf-8")
    links = MARKDOWN_LINK.findall(content)
    links.extend((label, target) for target, label in HTML_LINK.findall(content))
    runbook_links = 0
    for label, target in links:
        if "demo" not in f"{label} {target}".lower():
            continue
        url = urlsplit(target)
        if url.scheme or url.netloc or url.path.startswith("/"):
            continue
        path = (document.parent / unquote(url.path)).resolve() if url.path else document
        assert path.exists(), f"{entry_point}: {target} does not resolve"
        if url.fragment and path.suffix == ".md":
            anchors = {
                re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
                for title in HEADING.findall(path.read_text(encoding="utf-8"))
            }
            assert unquote(url.fragment) in anchors, f"{entry_point}: {target} has no matching heading"
        if path == RUNBOOK:
            runbook_links += 1
    assert runbook_links == 1, f"{entry_point} must link once to the local demo runbook"


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_regression_demo_entry_points_do_not_repeat_setup(entry_point):
    content = (ROOT / entry_point).read_text(encoding="utf-8")
    assert not DEMO_COMMAND.search(content), f"{entry_point} must leave demo commands in the runbook"
    assert not SIGN_UP.search(SIGN_UP_DISABLED.sub("", content)), entry_point
