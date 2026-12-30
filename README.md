<p align="center">
  <img src="docs/assets/logo.svg" alt="STOA logo" width="96">
</p>

<h1 align="center">STOA</h1>

<p align="center">
  <strong>STOA is an open-source API and MCP gateway for AI agents.</strong>
</p>

<p align="center">
  <img src="docs/assets/agent-roles-demo.gif" alt="Terminal recording: the gateway allows a 50 EUR refund, then refuses one above the cap, one for another customer, and one after the agent's access is revoked" width="900"><br>
  <sub>Agent roles preview: a run of <code>make demo</code>, recorded in December 2026 with the build wait shortened. To run it yourself, see the <a href="examples/agent-roles/README.md">example README</a>.</sub>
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

## Quick Start

Run the gateway, the control plane and an identity provider locally, then check
that a call without a valid token is refused. You need Bash, curl, openssl and
Docker Compose 2.1.1 or newer, with ports 8000, 8080 and 8081 free.

```bash
git clone https://github.com/stoa-platform/stoa.git
cd stoa/quickstart

# Random local credentials, in a file ignored by Git
umask 077
{
  for name in POSTGRES_PASSWORD KC_BOOTSTRAP_ADMIN_PASSWORD KEYCLOAK_CLIENT_SECRET \
              KEYCLOAK_ADMIN_CLIENT_SECRET STOA_ADMIN_API_TOKEN; do
    printf '%s=%s\n' "$name" "$(openssl rand -hex 24)"
  done
} > .env

docker compose up --wait   # the first run compiles the gateway: allow about 10 minutes
./verify.sh
```

The last lines show the result of each call:

```text
GET without token 401
GET with invalid token 401
GET with token 200
VERIFY_OK
```

Stop the stack with `docker compose down`. Details and limits are in the [quickstart guide](quickstart/README.md).
To try the Console and the Portal, follow the [local demo runbook](docs/runbooks/demo-local.md).

## Project status

[Latest releases](https://github.com/stoa-platform/stoa/releases) ·
[Changelog](CHANGELOG.md) ·
[Roadmap](ROADMAP.md) ·
[Discussions](https://github.com/stoa-platform/stoa/discussions) ·
[Free training modules (in French)](https://learn.gostoa.dev)

## Contribute

- Start with the [contributing guide](CONTRIBUTING.md) and pick a
  [`good first issue`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22).
- For larger work, browse [`help wanted`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22),
  [`difficulty:intermediate`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22difficulty%3Aintermediate%22),
  [`difficulty:advanced`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22difficulty%3Aadvanced%22) and
  [`community`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22community%22).
- Ask questions in [Discussions](https://github.com/stoa-platform/stoa/discussions) or on
  [Discord](https://discord.gostoa.dev). [GOVERNANCE.md](GOVERNANCE.md) explains how decisions are made.

## Go further

| Area | Start here |
| --- | --- |
| Full platform (Control Plane, Portal, Console, Kubernetes, Helm) | [`docs/platform.md`](docs/platform.md) |
| Enterprise OIDC access-control check (Keycloak) | [`quickstart/README.md`](quickstart/README.md) |
| Official Go CLI (`stoactl`, single CLI for STOA) | [`stoa-go/README.md`](stoa-go/README.md) |
| Local development, tests, and linting | [`DEVELOPMENT.md`](DEVELOPMENT.md) |
| Contributing and security reporting | [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) |

## AI Usage & Commit Provenance

AI-assisted contributions are welcome when AI involvement is transparent and a named person stays accountable for the change.
A maintainer reads every structural change and every outside contribution before merge; routine changes may rely on independent AI reviews. See [Review Before Merge](CONTRIBUTING.md#review-before-merge).
Commits must be signed and carry the DCO sign-off: see the [AI usage policy and commit trailers](CONTRIBUTING.md#ai-usage-policy).

## License

The published STOA code is open source, under the [Apache License 2.0](LICENSE).
