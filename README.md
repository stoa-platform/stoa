# STOA — keep your coding agents, take their API keys away

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="License"></a>
  <a href="https://github.com/stoa-platform/stoa/actions/workflows/ci-gate.yml"><img src="https://github.com/stoa-platform/stoa/actions/workflows/ci-gate.yml/badge.svg" alt="CI Gate"></a>
  <a href="https://github.com/stoa-platform/stoa/stargazers"><img src="https://img.shields.io/github/stars/stoa-platform/stoa?style=social" alt="GitHub Stars"></a>
  <a href="https://discord.gostoa.dev"><img src="https://img.shields.io/badge/Discord-Join%20us-5865F2?logo=discord&logoColor=white" alt="Discord"></a>
</p>

<p align="center">
  <a href="docs/platform.md">Platform Overview</a> ·
  <a href="examples/agent-roles/README.md">Agent Roles Preview</a> ·
  <a href="stoa-go/README.md">stoactl CLI</a> ·
  <a href="DEVELOPMENT.md">Development</a> ·
  <a href="https://docs.gostoa.dev">Docs</a> ·
  <a href="SUPPORT.md">Support</a>
</p>

## The problem

Coding agents such as **Claude Code, Codex, Vibe, and Gemini CLI** commonly store
plaintext API keys in local config files and environment variables. Provider
credentials alone do not enforce tool-specific argument limits.

## How STOA solves it

- **Key-free agents (`preview`)** — keep provider and upstream API keys out of
  agent configs. The local scenario runs key-free agent containers while
  `stoa-gateway` injects the simulated backend credential
  (`caller_auth_headers_seen=0`). The gateway also includes Rust unit tests for
  the AES-256-GCM operator vault format (local `stoactl` vault commands are not
  yet shipped in `stoa-go/`).
- **Signed roles with argument caps (`preview`)** — Ed25519-signed roles restrict
  which tools agents can call and what arguments they can pass. The gateway
  refuses refunds above the example `50 EUR` cap before calling the upstream
  service.
- **Local without an IdP, enterprise IdP ready** — evaluate agent roles locally
  without an IdP or cloud account. For enterprise deployments, the same Rust
  gateway binary runs behind Keycloak / OIDC
  ([`quickstart/`](quickstart/README.md), [`docs/platform.md`](docs/platform.md)).

## Try it (`preview`)

The base local scenario checks refund policy against a simulated backend.
It requires Docker Engine, Docker Compose v2, `openssl`, and `python3` with
the `cryptography` package installed on the host.

```bash
git clone https://github.com/stoa-platform/stoa.git
cd stoa/examples/agent-roles
unset STOA_POC_DECISIONS_EXPORT_DIR
./scripts/run_demo.sh --prepare
./scripts/run_demo.sh
```

The `make demo` target requires caller-visible `decision_id` values and a
gateway-written `decisions.ndjson` journal. Both are unavailable with the
current gateway.

See [`examples/agent-roles/README.md`](examples/agent-roles/README.md) for the
step-by-step scenario and preview limits.

## Go further

| Area | Start here |
| --- | --- |
| Full platform (Control Plane, Portal, Console, Kubernetes, Helm) | [`docs/platform.md`](docs/platform.md) |
| Enterprise OIDC access-control check (Keycloak) | [`quickstart/README.md`](quickstart/README.md) |
| Official Go CLI (`stoactl`, single CLI for STOA) | [`stoa-go/README.md`](stoa-go/README.md) |
| Local development, tests, and linting | [`DEVELOPMENT.md`](DEVELOPMENT.md) |
| Contributing and security reporting | [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) |

## License

Released under the [Apache License 2.0](LICENSE).
