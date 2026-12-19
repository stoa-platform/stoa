<p align="center">
  <img src="docs/assets/logo.svg" alt="STOA logo" width="96">
</p>

<h1 align="center">STOA</h1>

<p align="center">
  <strong>Open-source API and MCP gateway for AI agents</strong><br>
  Access control, credential brokering, and audit logging between your agents and the APIs they call.
</p>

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

## Keep your coding agents, take their API keys away

Coding agents such as **Claude Code, Codex, Vibe, and Gemini CLI** often keep
plaintext API keys in local config files, with no per-tool limit on what those
keys can do. STOA sits between the agents and your APIs:

- **Access control** — each agent gets a signed role that limits which tools it
  can call and with which arguments (for example, refunds capped at 50 EUR).
- **Credential brokering** — agents never hold the upstream API key; the gateway
  adds it to allowed calls only.
- **Audit logging** — allowed and refused calls stay visible, including why a
  request was allowed or denied.

Signed roles and credential brokering for agent tools are in `preview`.

## Local demo

Follow the [local demo runbook](docs/runbooks/demo-local.md).

## Go further

| Area | Start here |
| --- | --- |
| Full platform (Control Plane, Portal, Console, Kubernetes, Helm) | [`docs/platform.md`](docs/platform.md) |
| Enterprise OIDC access-control check (Keycloak) | [`quickstart/README.md`](quickstart/README.md) |
| Official Go CLI (`stoactl`, single CLI for STOA) | [`stoa-go/README.md`](stoa-go/README.md) |
| Local development, tests, and linting | [`DEVELOPMENT.md`](DEVELOPMENT.md) |
| Contributing and security reporting | [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) |

## AI Usage & Commit Provenance

AI-assisted contributions are welcome when AI involvement is transparent and a
human verifies the final change. Contributors remain responsible for every
submitted change, including keeping credentials and private data out of prompts.

Commits declare provenance in a single contiguous trailer block (with no blank
lines between trailers) at the end of the commit message:

- `AI-Generated-By: <tool>` — when an AI tool produced any submitted content
  (code, tests, or documentation).
- `Signed-off-by: <name> <email>` — required Developer Certificate of Origin
  (DCO) sign-off.
- `Human-Verified-By: <name>` — added only after the named human has verified
  the final change (omit while review is pending).

See the [AI and Human Verification Trailers](CONTRIBUTING.md#ai-and-human-verification-trailers)
section of `CONTRIBUTING.md` for the full policy and rules, and
[`scripts/commit-provenance.md`](scripts/commit-provenance.md) for optional
local commit-hook tooling.

## License

The published STOA code is open source, under the [Apache License 2.0](LICENSE).
