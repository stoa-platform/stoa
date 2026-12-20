# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the CAB-3128 tunnel-only admin SSH notice (stage E1)."""

from __future__ import annotations

import ipaddress
import os
import re
import subprocess
from pathlib import Path

import pytest

FIREWALL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = FIREWALL_DIR.parents[1]
NOTICE = FIREWALL_DIR / "ADMIN_SSH_TUNNEL_E1.md"
README = FIREWALL_DIR / "README.md"
GENERATOR = FIREWALL_DIR / "generate.sh"
WRAPPER = FIREWALL_DIR / "apply-firewall.sh"
ROLLBACK_LIB = FIREWALL_DIR / "lib" / "rollback.sh"

SECTIONS = (
    "1. E1 objectives and scope",
    "2. Tunnel-only admin SSH policy and prerequisites",
    "3. Allowed and forbidden traffic matrix",
    "4. Local verification and human intervention",
    "5. Pre-application review procedure",
    "6. Operational rollback checklist",
    "7. Non-regression checklist",
)
MATRIX_PLACEHOLDERS = frozenset(
    {"<ADMIN_TUNNEL_ENDPOINT>", "<TARGET_HOST>", "<ADMIN_CIDR>", "<TUN_IF>", "<SSH_PORT>"}
)
GENERATOR_PARAMETERS = ("TUN_IF", "TUN_CIDRS", "INPUT_FLOWS", "AGENT_EGRESS_FLOWS")
# Fragments the rollback checklist quotes from the plan that lib/rollback.sh renders.
PLAN_FRAGMENTS = (
    "install -d -m 0700",
    "{ printf 'flush ruleset\\n'; nft list ruleset; }",
    "chmod 0600",
    "nft -c -f",
    "nft -f",
    "systemd-run --unit=",
    "--on-active=",
    "--timer-property=AccuracySec=1s -- /usr/sbin/nft -f",
    "nft list ruleset >/dev/null",
    "ss -tln",
    "systemctl stop",
    "systemctl reset-failed",
    "systemctl status",
    "backup_target:",
    "rollback_unit:",
    "rules_sha256:",
    "execution_policy:",
    "Rollback Restoration Instructions",
    "Manual immediate restoration",
)
# Commands that act on a host. None may appear in the local verification code blocks.
HOST_COMMANDS = frozenset(
    {"nft", "systemctl", "systemd-run", "ss", "ssh", "scp", "install", "chmod", "sudo", "iptables"}
)


@pytest.fixture(scope="module")
def notice() -> str:
    assert NOTICE.is_file(), f"Missing operator notice: {NOTICE}"
    return NOTICE.read_text(encoding="utf-8")


def section(text: str, title: str, level: int = 2) -> str:
    """Return the body of a Markdown section, ignoring headings inside code fences."""
    lines = text.splitlines()
    heading = f"{'#' * level} {title}"
    assert heading in lines, f"Missing heading: {heading!r}"
    body: list[str] = []
    fenced = False
    for line in lines[lines.index(heading) + 1 :]:
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and re.match(rf"#{{1,{level}}} ", line):
            break
        body.append(line)
    return "\n".join(body)


def code_lines(text: str) -> list[str]:
    """Return the lines inside fenced code blocks."""
    lines: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif fenced:
            lines.append(line)
    return lines


def table_rows(text: str) -> list[list[str]]:
    """Return the cells of each Markdown table row, without the separator row."""
    rows = []
    for line in text.splitlines():
        if line.startswith("|") and not re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", line):
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def run(command: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False
    )


def lib_constant(name: str) -> str:
    match = re.search(
        rf"^readonly {name}='?([^'\n]*)'?$", ROLLBACK_LIB.read_text(encoding="utf-8"), re.M
    )
    assert match, f"{name} not found in {ROLLBACK_LIB}"
    return match.group(1)


def test_regression_cab3128_notice_has_required_sections_in_order(notice: str) -> None:
    lines = notice.splitlines()
    assert lines[0].startswith("# "), "The notice must start with a level-1 title"
    positions = []
    for title in SECTIONS:
        heading = f"## {title}"
        assert heading in lines, f"Missing section: {heading!r}"
        positions.append(lines.index(heading))
    assert positions == sorted(positions), "Sections are out of order"


def test_regression_cab3128_scope_excludes_hermes_and_later_stages(notice: str) -> None:
    scope = section(notice, SECTIONS[0])
    in_scope = section(scope, "In scope", level=3).lower()
    for item in ("tunnel-only", "prerequisites", "off-production validation"):
        assert item in in_scope, f"In-scope list must mention {item!r}"
    out_of_scope = section(scope, "Out of scope", level=3).lower()
    for item in (
        "hermes tunnel integration",
        "live access changes",
        "account changes",
        "formal operational approval",
        "e2 and later stages",
    ):
        assert item in out_of_scope, f"Out-of-scope list must mention {item!r}"
    assert "hermes" not in in_scope


def test_regression_cab3128_policy_documents_generator_parameters(notice: str) -> None:
    policy = section(notice, SECTIONS[1])
    assert "tunnel-only" in policy.lower()
    for name in ("Policy", "Required parameters", "Preconditions"):
        assert section(policy, name, level=3).strip(), f"Empty subsection: {name!r}"
    parameters = section(policy, "Required parameters", level=3)
    documented = {row[0].strip("`") for row in table_rows(parameters)[1:]}
    assert documented == set(GENERATOR_PARAMETERS)
    generator = GENERATOR.read_text(encoding="utf-8")
    for name in GENERATOR_PARAMETERS:
        assert f'"{name}"' in generator, f"{name} is no longer read by generate.sh"


def test_regression_cab3128_matrix_uses_symbolic_placeholders_only(notice: str) -> None:
    rows = table_rows(section(notice, SECTIONS[2]))
    header, body = rows[0], rows[1:]
    assert "Decision" in header
    assert body, "The traffic matrix has no rows"
    assert all(len(row) == len(header) for row in body), "Matrix rows have inconsistent columns"
    decisions = {row[header.index("Decision")].strip("*") for row in body}
    assert decisions == {"Allowed", "Forbidden"}
    used = set(re.findall(r"<[A-Za-z_]+>", "\n".join("|".join(row) for row in rows)))
    assert used == MATRIX_PLACEHOLDERS


def test_regression_cab3128_local_and_human_checks_are_separated(notice: str) -> None:
    verification = section(notice, SECTIONS[3])
    local = section(verification, "Local offline verification", level=3)
    human = section(verification, "Human operator intervention and approval", level=3)
    for command in (
        "bash -n ops/firewall/generate.sh",
        "./ops/firewall/generate.sh admin",
        "./ops/firewall/apply-firewall.sh",
        "pytest -q ops/firewall/tests",
    ):
        assert command in local, f"Local verification must show {command!r}"
    for line in code_lines(local):
        words = [word for word in line.split() if not re.fullmatch(r"[A-Z_]+=\S*", word)]
        assert not words or words[0] not in HOST_COMMANDS, f"Host command in local checks: {line!r}"
    lowered = human.lower()
    for item in ("applying", "ssh session continuity", "rollback cancellation", "formal approval"):
        assert item in lowered, f"Human intervention list must mention {item!r}"


def test_regression_cab3128_review_and_checklists_are_actionable(notice: str) -> None:
    review = section(notice, SECTIONS[4])
    assert len(re.findall(r"^\d+\. ", review, re.M)) >= 8
    for title in SECTIONS[5:]:
        items = re.findall(r"^- \[ \] ", section(notice, title), re.M)
        assert len(items) >= 8, f"{title!r} needs at least 8 checklist items"


def test_regression_cab3128_readme_links_notice() -> None:
    readme = README.read_text(encoding="utf-8")
    assert "](ADMIN_SSH_TUNNEL_E1.md)" in readme
    for heading in ("# CI cluster firewall baseline", "## Parameters", "## Local examples"):
        assert heading in readme.splitlines(), f"README lost heading {heading!r}"


def test_regression_cab3128_rollback_stages_match_library(notice: str) -> None:
    rollback = section(notice, SECTIONS[5])
    stages = re.findall(
        r"^Stage (\d): ([A-Za-z ]+?) \(", ROLLBACK_LIB.read_text(encoding="utf-8"), re.M
    )
    assert [number for number, _ in stages] == ["1", "2", "3", "4", "5"]
    positions = []
    for number, name in stages:
        marker = f"Stage {number}: {name}"
        assert marker in rollback, f"Rollback checklist must name {marker!r}"
        positions.append(rollback.index(marker))
    assert positions == sorted(positions)


def test_regression_cab3128_rollback_values_match_scripts(notice: str) -> None:
    rollback = section(notice, SECTIONS[5])
    lib = ROLLBACK_LIB.read_text(encoding="utf-8")
    wrapper = WRAPPER.read_text(encoding="utf-8")

    backup_dir = lib_constant("FW_REMOTE_BACKUP_DIR")
    assert "printf '%s/%s-%s.nft'" in lib
    assert f"{backup_dir}/<role>-<timestamp>.nft" in rollback

    unit = re.search(r"fw_rollback_unit\(\) \{.*?printf '([a-z-]+)%s-%s'", lib, re.S)
    assert unit, "Rollback unit name format not found in lib/rollback.sh"
    assert f"{unit.group(1)}<role>-<timestamp>" in rollback

    artifact = re.search(r'/(rollback-plan-)\$\{role\}-\$\{timestamp\}(\.log)"', wrapper)
    assert artifact, "Plan artifact name format not found in apply-firewall.sh"
    assert f"{artifact.group(1)}<role>-<timestamp>{artifact.group(2)}" in rollback
    assert '"${tmp_base}/stoa-firewall-plans"' in wrapper
    assert "${TMPDIR:-/tmp}/stoa-firewall-plans" in rollback

    low, high = lib_constant("FW_TIMEOUT_MIN"), lib_constant("FW_TIMEOUT_MAX")
    assert f"{low} to {high} seconds" in notice

    for name in ("FW_EXIT_OK", "FW_EXIT_USAGE", "FW_EXIT_RULES", "FW_EXIT_OUTPUT"):
        value = lib_constant(name)
        assert re.search(rf"^\| `{value}` \|", rollback, re.M), (
            f"Exit code {value} ({name}) is undocumented"
        )


def test_regression_cab3128_documented_flags_exist_in_scripts(notice: str) -> None:
    wrapper = WRAPPER.read_text(encoding="utf-8")
    lib = ROLLBACK_LIB.read_text(encoding="utf-8")
    wrapper_flags = set(re.findall(r"^\s+(--[a-z][a-z-]*)\)$", wrapper, re.M))
    assert {
        "--dry-run",
        "--role",
        "--timeout-rollback",
        "--rules-file",
        "--output-dir",
        "--plan-file",
    } <= wrapper_flags
    documented = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*[a-z]", notice))
    unknown = sorted(flag for flag in documented if flag not in wrapper and flag not in lib)
    assert not unknown, f"Flags absent from apply-firewall.sh and lib/rollback.sh: {unknown}"
    assert wrapper_flags <= documented, (
        f"Undocumented wrapper flags: {sorted(wrapper_flags - documented)}"
    )


def test_regression_cab3128_referenced_tests_exist(notice: str) -> None:
    # File names such as the module of this suite are not test citations.
    referenced = set(re.findall(r"\btest_regression_cab\d+_\w+(?!\w|\.py)", notice))
    assert referenced, "The non-regression checklist cites no tests"
    defined = set()
    for path in Path(__file__).parent.glob("test_*.py"):
        defined.update(
            re.findall(
                r"^\s*def (test_regression_cab\d+_\w+)\(", path.read_text(encoding="utf-8"), re.M
            )
        )
    missing = sorted(referenced - defined)
    assert not missing, f"Cited tests do not exist: {missing}"


def test_regression_cab3128_generator_roles_need_explicit_rules_file(
    notice: str, tmp_path: Path
) -> None:
    roles = re.search(r"\^\(([a-z|]+)\)\$", GENERATOR.read_text(encoding="utf-8"))
    assert roles, "Role list not found in generate.sh"
    for role in roles.group(1).split("|"):
        result = run(
            [
                str(WRAPPER),
                "--role",
                role,
                "--timeout-rollback",
                "120",
                "--output-dir",
                str(tmp_path),
            ]
        )
        assert result.returncode == int(lib_constant("FW_EXIT_RULES")), result.stderr
    assert not any(tmp_path.iterdir())
    assert "`--rules-file` is required" in notice


def test_regression_cab3128_documented_offline_flow_renders_plan(
    notice: str, tmp_path: Path
) -> None:
    # Built from integers so that this file holds no literal address.
    tunnel = ipaddress.IPv6Network((0xFD00 << 112, 48))
    env = {
        "PATH": os.environ["PATH"],
        "TUN_IF": "tun0",
        "TUN_CIDRS": str(tunnel),
        "INPUT_FLOWS": f"{tunnel}|tcp|22",
    }
    generated = run([str(GENERATOR), "admin"], env=env)
    assert generated.returncode == 0, generated.stderr
    assert f'ct state new iifname "tun0" ip6 saddr {tunnel} tcp dport 22 accept' in generated.stdout
    assert "policy drop;" in generated.stdout
    assert "flush ruleset" not in generated.stdout
    assert "do not start with `flush ruleset`" in notice

    rules_file = tmp_path / "admin-e1.nft"
    rules_file.write_text(generated.stdout, encoding="utf-8")
    plan_dir = tmp_path / "plans"
    prepared = run(
        [
            str(WRAPPER),
            "--role",
            "admin",
            "--timeout-rollback",
            "120",
            "--rules-file",
            str(rules_file),
            "--output-dir",
            str(plan_dir),
        ]
    )
    assert prepared.returncode == 0, prepared.stderr
    assert prepared.stdout.splitlines()[0] in notice

    artifacts = list(plan_dir.glob("rollback-plan-admin-*.log"))
    assert len(artifacts) == 1, artifacts
    plan = artifacts[0].read_text(encoding="utf-8")
    assert "mode:             prepare-only" in plan
    assert str(rules_file) in plan

    rollback = section(notice, SECTIONS[5])
    for fragment in PLAN_FRAGMENTS:
        assert fragment in plan, f"Rendered plan no longer contains {fragment!r}"
        assert fragment in rollback, f"Rollback checklist does not quote {fragment!r}"


def test_regression_cab3128_notice_has_no_addresses_hostnames_or_keys(notice: str) -> None:
    ipv4 = re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", notice)
    assert not ipv4, f"Literal IPv4 addresses: {ipv4}"

    ipv6 = []
    for candidate in re.findall(r"[0-9A-Fa-f]*:[0-9A-Fa-f:]*:[0-9A-Fa-f]*", notice):
        try:
            ipaddress.IPv6Address(candidate)
        except ValueError:
            continue
        ipv6.append(candidate)
    assert not ipv6, f"Literal IPv6 addresses: {ipv6}"

    hostnames = re.findall(
        r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|dev|io|app|cloud|invalid|example|test|local|internal|lan|eu|fr|de)\b",
        notice,
        re.I,
    )
    assert not hostnames, f"Hostnames: {hostnames}"
    assert "localhost" not in notice.lower()

    for pattern in (
        r"-----BEGIN",
        r"\bssh-(?:rsa|ed25519|dss)\b",
        r"\becdsa-sha2-",
        r"\bAKIA[0-9A-Z]{16}\b",
        r"[A-Za-z0-9+/]{40,}={0,2}",
        r"\b[0-9a-fA-F]{32,}\b",
        r"\bssh\b[^\n]*\s-i\b",
        r"\b[\w.-]+@[\w-]+\b",
    ):
        assert not re.search(pattern, notice), (
            f"Key-like or credential-like token matches {pattern!r}"
        )
