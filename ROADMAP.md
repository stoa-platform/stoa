# STOA Roadmap

_Last updated: 2026-12-24_

What you can use today, what is being worked on, and where help is welcome. There are no delivery dates: work ships when it is merged and released. The detailed history is in [CHANGELOG.md](CHANGELOG.md).

## Latest published releases

| Component | Version | Date |
| --- | --- | --- |
| Platform | [2.3.0](https://github.com/stoa-platform/stoa/releases/tag/v2.3.0) | 2026-03-06 |
| STOA Gateway | [0.9.65](https://github.com/stoa-platform/stoa/releases/tag/stoa-gateway-v0.9.65) | 2026-12-22 |
| Control Plane API | [1.24.0](https://github.com/stoa-platform/stoa/releases/tag/control-plane-api-v1.24.0) | 2026-12-22 |
| Console | [1.17.0](https://github.com/stoa-platform/stoa/releases/tag/control-plane-ui-v1.17.0) | 2026-12-22 |
| Developer Portal | [1.8.0](https://github.com/stoa-platform/stoa/releases/tag/portal-v1.8.0) | 2026-12-22 |
| `stoactl` and `stoa-connect` | [0.3.12](https://github.com/stoa-platform/stoa/releases/tag/stoa-go-v0.3.12) | 2026-12-22 |

Components are released more often than the platform. All versions are on the [releases page](https://github.com/stoa-platform/stoa/releases).

## Added since platform 2.3.0

- **Signed tool policies.** The control plane can publish signed policies per tenant. A gateway configured with the matching keys verifies them.
- **Durable audit events.** The gateway can keep audit events on disk while the control plane is unreachable.
- **Envoy support.** Envoy can serve as a data plane, with access decisions made by STOA.
- **Access-control quickstart.** A local [Docker Compose stack](quickstart/README.md) shows a call refused without a valid token and accepted with one.
- **Agent roles (preview).** Signed roles, argument limits and delegation for agents, with a [local example](examples/agent-roles/README.md).

## In progress (open pull requests)

- `stoactl apply` that can be run again safely for every resource kind.
- Route synchronization with Kong, with and without a database.
- A shorter Console menu that can be used from the keyboard.
- End-to-end and accessibility tests for the Developer Portal.
- Prometheus counters for circuit breaker state changes.

## Where help is welcome

- [`good first issue`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) for a first contribution.
- [`help wanted`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22) for larger work, for example gateway load balancing, streaming negotiation and API documentation in the Developer Portal.

## Influence the roadmap

Share a use case in [Discussions → Ideas](https://github.com/stoa-platform/stoa/discussions/categories/ideas).
Breaking changes go through the RFC process described in [GOVERNANCE.md](GOVERNANCE.md#breaking-changes).
