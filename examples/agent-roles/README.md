# Agent Roles Demo (Preview)

> **Status: Preview.** Local, self-contained proof of concept running `stoa-gateway`, a simulated refund backend, and isolated agent containers over Docker Compose. No external IdP, no cloud account, and no provider API key required.

## What the base scenario covers

1. **Key-free agents.** The upstream API key stays out of both agent containers. `stoa-gateway` injects the backend credential on allowed calls, and the demo checks `caller_auth_headers_seen=0` in the upstream mock's counters.
2. **Signed role with an argument cap.** The parent agent bootstraps an Ed25519-signed `refund_operator` role with a `500 EUR` cap and delegates a child token limited to `refunds_create` for `C-1042` with a `50 EUR` cap.
3. **Policy enforcement.** The gateway refuses `80 EUR` for `C-1042` and `50 EUR` for `C-2077` before calling the simulated backend. It allows `50 EUR` for `C-1042` and refuses the child's retry after the parent revokes the chain.
4. **Local cleanup.** The script removes the Compose containers, volumes, and temporary fixtures on exit. The prepared images can be reused.

## Prerequisites

- Docker Engine + Docker Compose v2
- `openssl` and `python3` with the `cryptography` package installed on the host

## Run it

From the repository root, prepare the images and run the base scenario.

```bash
cd examples/agent-roles
unset STOA_POC_DECISIONS_EXPORT_DIR
./scripts/run_demo.sh --prepare
./scripts/run_demo.sh
```

The `make demo` target requires caller-visible `decision_id` values and a
gateway-written `decisions.ndjson` journal. Both are unavailable with the
current gateway.

## Known limits (Preview)

- Simulated refunds against a local mock backend (`upstream_mock.py`).
- Chain and root-caller budgets live in gateway memory and reset on gateway restart.
- Local no-IdP bootstrap is for evaluation only; production deployments authenticate behind an enterprise IdP (see [`quickstart/`](../../quickstart/README.md) and [`docs/platform.md`](../../docs/platform.md)).
- [`OPERATOR.md`](OPERATOR.md) documents the operator scripts and the prerequisites for journal-dependent workflows.
