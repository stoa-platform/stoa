<p align="center">
  <img src="docs/assets/logo.svg" alt="STOA logo" width="96">
</p>

<h1 align="center">STOA</h1>

<p align="center">
  <strong>STOA is an open-source API and MCP gateway for AI agents.</strong>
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

You choose which tools each agent can call. STOA adds your API key only to
approved requests, keeping it out of the agent's configuration. The audit log
shows why STOA allowed or denied each call.

Signed roles and credential brokering for agent tools are in `preview`.

## Local demo

Follow the [local demo runbook](docs/runbooks/demo-local.md).

## Contribute

Read the [contributing guide](CONTRIBUTING.md) and pick an
[open good first issue](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22).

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
