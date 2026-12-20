# Firewall Deployment Examples (Preparation-Only)

This directory contains example `nftables` role templates for use with
`ops/firewall/apply-firewall.sh`.

All templates use RFC 5737 documentation address ranges (TEST-NET-1
192.0.2.0/24, TEST-NET-2 198.51.100.0/24 and TEST-NET-3 203.0.113.0/24) and
`.example.invalid` host placeholders.
Replace these values with environment-specific addresses in a local rules file
before operator review.

## Scope

`ops/firewall/apply-firewall.sh` is a local preparation-only wrapper. It does
not open SSH sessions, modify host firewall rules, or register live scheduler
timers. It validates inputs, renders an ordered 5-stage deployment and
anti-lockout rollback plan, and writes a local rollback plan artifact.

## Templates

- `gateway.nft.example` — template for the `gateway` role
- `control-plane.nft.example` — template for the `control-plane` role

## Usage in `--dry-run` Mode

Review the 5-stage plan for the `gateway` role using the bundled example template:

```bash
ops/firewall/apply-firewall.sh \
  --dry-run \
  --role gateway \
  --timeout-rollback 120
```

Review the plan for the `control-plane` role and write the artifact to a custom
directory:

```bash
ops/firewall/apply-firewall.sh \
  --dry-run \
  --role control-plane \
  --timeout-rollback 180 \
  --output-dir /tmp/firewall-plans
```

Use a custom rules file and an explicit plan artifact path:

```bash
ops/firewall/apply-firewall.sh \
  --dry-run \
  --role edge-node \
  --timeout-rollback 90 \
  --rules-file ops/firewall/examples/gateway.nft.example \
  --plan-file /tmp/firewall-plans/edge-node-plan.log
```

## Prepared Stages

Every generated plan lists the following 5 stages in exact order:

1. **Backup** — save the active `nftables` ruleset for atomic restoration.
2. **Apply** — syntax-check (`nft -c -f`) and atomically load (`nft -f`) the target ruleset.
3. **Schedule rollback** — schedule a transient timer using `--timeout-rollback` to restore the backup ruleset automatically if connectivity is lost.
4. **Validate** — verify ruleset health and active listening sockets.
5. **Cancel rollback** — stop and clean up the rollback timer after validation succeeds.

## Exit Codes

- `0` — Plan prepared and artifact written successfully
- `2` — Usage or argument validation error (missing option, unknown flag, invalid `--role`, or invalid `--timeout-rollback`)
- `3` — Rules file error (missing, unreadable, or empty rules file)
- `4` — Output error (unable to create output directory or write plan artifact)
