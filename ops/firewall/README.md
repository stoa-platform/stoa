# CI cluster firewall baseline

Run `./ops/firewall/generate.sh <role>` from the repository root with Bash and Python 3.9 or later.
The generator writes a complete nftables table to stdout in flow order. It never applies rules.
Invalid input produces a diagnostic on stderr, a nonzero exit status and empty stdout.
For the stage E1 tunnel-only administrative SSH policy, see
[ADMIN_SSH_TUNNEL_E1.md](ADMIN_SSH_TUNNEL_E1.md).

All roles drop inbound traffic by default. Each managed chain accepts loopback and
established or related traffic. New connections require explicit flows on the tunnel interface.

| Role | Managed chains |
| --- | --- |
| `controller` | Input only |
| `agent` | Input and output, both with a drop policy for IPv4 and IPv6 |
| `admin` | Input only |

## Parameters

- `TUN_IF` is required and must match `^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}$`.
- `TUN_CIDRS` is required. List one or more comma-separated networks within
  RFC 1918 IPv4 private ranges, RFC 4193 IPv6 ULA ranges, or IPv6 link-local ranges.
- `INPUT_FLOWS` defaults to empty. Each `source_cidr|proto|port` allows inbound traffic
  from that source on `TUN_IF`. Sources can be outside the tunnel ranges.
- `AGENT_EGRESS_FLOWS` must be set for agents. Set it to `""` for no outbound exceptions.
  Each `dest_cidr|proto|port` must fit entirely inside one network in `TUN_CIDRS`.
  Other roles ignore this parameter.

Separate flows with commas and omit spaces. Use lowercase `tcp` or `udp` and a decimal
port from 1 to 65535. Use network addresses with numeric prefixes, including `/32` or
`/128` for single hosts. Default routes, host bits, zone identifiers, empty list entries
and extra syntax are rejected.

## Local examples

```bash
bash -n ops/firewall/generate.sh

export TUN_IF=tun0 TUN_CIDRS='10.10.0.0/24,fd00::/48'
INPUT_FLOWS='10.10.0.5/32|tcp|443' ./ops/firewall/generate.sh controller
INPUT_FLOWS='' AGENT_EGRESS_FLOWS='10.10.0.2/32|udp|53,fd00::1/128|tcp|443' ./ops/firewall/generate.sh agent
INPUT_FLOWS='' ./ops/firewall/generate.sh admin
```

## Related documents

- [ADMIN_SSH_TUNNEL_E1.md](ADMIN_SSH_TUNNEL_E1.md): tunnel-only administrative SSH policy,
  traffic matrix, local and human verification steps, and rollback and non-regression
  checklists for stage E1.
- [examples/README.md](examples/README.md): preparation-only rollback plans with
  `apply-firewall.sh`.
