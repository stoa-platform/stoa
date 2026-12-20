#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

if [[ $# != 1 || ! $1 =~ ^(controller|agent|admin)$ ]]; then
    echo "Usage: $0 <controller|agent|admin>" >&2
    exit 2
fi

exec python3 -I - "$0" "$1" <<'PY'
import os
import re
import sys
from ipaddress import ip_network
from pathlib import Path
from string import Template

_, script, role = sys.argv
internal = list(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7", "fe80::/10")))


def cidr(value, name):
    # Require a numeric prefix and exclude zone identifiers and dotted netmasks.
    if not re.fullmatch(r"[0-9a-fA-F:.]+/[0-9]{1,3}", value):
        sys.exit(f"{name}: expected an address with a numeric CIDR prefix")
    try:
        network = ip_network(value, strict=True)
    except ValueError:
        sys.exit(f"{name}: invalid CIDR or host bits set")
    if network.prefixlen == 0:
        sys.exit(f"{name}: default routes are not allowed")
    return network


def contained(network, ranges):
    return any(network.version == block.version and network.subnet_of(block) for block in ranges)


def flows(name, *, outbound=False):
    value = os.environ.get(name, "")
    if not value:
        return ""
    interface, address = ("oifname", "daddr") if outbound else ("iifname", "saddr")
    rules = []
    for entry in value.split(","):
        fields = entry.split("|")
        if len(fields) != 3:
            sys.exit(f"{name}: expected CIDR|protocol|port")
        raw, proto, port = fields
        network = cidr(raw, name)
        if outbound and not contained(network, tunnels):
            sys.exit(f"{name}: destination must be within TUN_CIDRS")
        if proto not in ("tcp", "udp"):
            sys.exit(f"{name}: expected tcp or udp")
        if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
            sys.exit(f"{name}: expected a port from 1 to 65535")
        family = "ip" if network.version == 4 else "ip6"
        rules.append(
            f'        ct state new {interface} "{tun_if}" {family} {address} {network} '
            f'{proto} dport {int(port)} accept'
        )
    return "\n".join(rules)


tun_if = os.environ.get("TUN_IF", "")
if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", tun_if):
    sys.exit("TUN_IF: missing or invalid interface name")
tunnels = [cidr(item, "TUN_CIDRS") for item in os.environ.get("TUN_CIDRS", "").split(",")]
if not all(contained(network, internal) for network in tunnels):
    sys.exit("TUN_CIDRS: expected RFC 1918, IPv6 ULA or IPv6 link-local networks")

params = {"INPUT_FLOWS": flows("INPUT_FLOWS")}
if role == "agent":
    if "AGENT_EGRESS_FLOWS" not in os.environ:
        sys.exit("AGENT_EGRESS_FLOWS must be set for agent (may be empty)")
    params["AGENT_EGRESS_FLOWS"] = flows("AGENT_EGRESS_FLOWS", outbound=True)

template = Path(script).resolve().parent / "templates" / f"{role}.nft"
sys.stdout.write(Template(template.read_text(encoding="utf-8")).substitute(params))
PY
