# SPDX-License-Identifier: Apache-2.0
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "generate.sh"
ROLES = ("controller", "agent", "admin")
ENV = {"PATH": os.environ["PATH"], "TUN_IF": "tun0", "TUN_CIDRS": "10.10.0.0/24,fd00:10::/48"}


def run(*args, **params):
    return subprocess.run([SCRIPT, *args], env={**ENV, **params}, capture_output=True, text=True)


def render(role, **params):
    result = run(role, **params)
    assert result.returncode == 0, result.stderr
    return result.stdout


def assert_rejected(result):
    assert result.returncode != 0
    assert result.stderr.strip()
    assert result.stdout == ""


def test_regression_cab3126_bash_syntax():
    subprocess.run(["bash", "-n", SCRIPT], check=True)


@pytest.mark.parametrize("role", ROLES)
def test_regression_cab3126_render(role):
    params = {
        "INPUT_FLOWS": "192.168.0.0/16|tcp|1,fd00:10::/64|udp|65535",
        "AGENT_EGRESS_FLOWS": "10.10.0.0/25|udp|53,fd00:10::1/128|tcp|443",
    }
    rules = render(role, **params)
    assert rules == render(role, **params)
    assert "flush ruleset" not in rules
    assert "table inet stoa_firewall {" in rules
    inbound = rules.split("chain input {")[1].split("}")[0]
    assert "type filter hook input priority 0; policy drop;" in inbound
    assert 'ct state new iifname "tun0" ip saddr 192.168.0.0/16 tcp dport 1 accept' in inbound
    assert 'ct state new iifname "tun0" ip6 saddr fd00:10::/64 udp dport 65535 accept' in inbound
    assert inbound.count("accept") == 4
    if role == "agent":
        outbound = rules.split("chain output {")[1].split("}")[0]
        assert "type filter hook output priority 0; policy drop;" in outbound
        assert 'ct state new oifname "tun0" ip daddr 10.10.0.0/25 udp dport 53 accept' in outbound
        assert 'ct state new oifname "tun0" ip6 daddr fd00:10::1/128 tcp dport 443 accept' in outbound
        assert outbound.count("accept") == 4
    else:
        assert "output" not in rules
        assert "daddr" not in rules
    assert not any(marker in rules for marker in ("$", "{{", "}}", "@", "__"))


def test_regression_cab3126_link_local():
    rules = render("agent", TUN_IF="tun.a-1", TUN_CIDRS="fe80::/10", AGENT_EGRESS_FLOWS="fe80::/10|udp|53")
    assert 'oifname "tun.a-1" ip6 daddr fe80::/10 udp dport 53 accept' in rules


@pytest.mark.parametrize("role", ROLES)
def test_regression_cab3126_empty_flows(role):
    rules = render(role, INPUT_FLOWS="", AGENT_EGRESS_FLOWS="")
    assert rules == render(role, AGENT_EGRESS_FLOWS="")
    defaults = ['iifname "lo" accept', "ct state established,related accept"]
    if role == "agent":
        defaults += ['oifname "lo" accept', "ct state established,related accept"]
    assert [line.strip() for line in rules.splitlines() if "accept" in line] == defaults


@pytest.mark.parametrize("args", [(), ("other",), ("agent",), ("admin", "controller")])
def test_regression_cab3126_required_arguments(args):
    assert_rejected(run(*args))


@pytest.mark.parametrize("name", ["TUN_IF", "TUN_CIDRS"])
def test_regression_cab3126_required_environment(name, monkeypatch):
    monkeypatch.delitem(ENV, name)
    assert_rejected(run("controller"))


@pytest.mark.parametrize("value", ["", "-tun", "a" * 16, 'tun" accept', "tun0\naccept"])
def test_regression_cab3126_invalid_interface(value):
    assert_rejected(run("admin", TUN_IF=value))


@pytest.mark.parametrize(
    "value",
    [
        "",
        "0.0.0.0/0",
        "::/0",
        "32.0.0.0/8",
        "2000::/3",
        "10.0.0.0/7",
        "10.0.0.1/24",
        "10.0.0.1",
        "fd00::/129",
        "fd00::/48,",
        "10.0.0.0/8; accept",
    ],
)
def test_regression_cab3126_invalid_tunnel(value):
    assert_rejected(run("agent", TUN_CIDRS=value, AGENT_EGRESS_FLOWS=""))


@pytest.mark.parametrize("name", ["INPUT_FLOWS", "AGENT_EGRESS_FLOWS"])
@pytest.mark.parametrize(
    "flow",
    [
        "0.0.0.0/0|tcp|80",
        "::/0|udp|53",
        "10.10.0.0/24|icmp|1",
        "10.10.0.0/24|tcp|0",
        "10.10.0.0/24|tcp|65536",
        "10.10.0.0/24|tcp|-1",
        "10.10.0.0/24|udp|1.5",
        "10.10.0.0/24|tcp|80; accept",
        "fd00:10::%scope/64|udp|53",
        "10.10.0.0/24|tcp",
        "10.10.0.0/24|tcp|80\naccept",
        "10.10.0.0/24|tcp|80|accept",
        "",
    ],
)
def test_regression_cab3126_invalid_later_flow(name, flow):
    params = {"AGENT_EGRESS_FLOWS": "", name: "10.10.0.1/32|tcp|443," + flow}
    assert_rejected(run("agent", **params))


@pytest.mark.parametrize("cidr", ["32.0.0.0/8", "2000::/3", "10.10.1.0/24", "10.10.0.0/23", "fd00:11::/48"])
def test_regression_cab3126_outside_tunnel(cidr):
    assert_rejected(run("agent", AGENT_EGRESS_FLOWS=f"{cidr}|tcp|443"))
