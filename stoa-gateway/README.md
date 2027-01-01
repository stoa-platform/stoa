# STOA Gateway

Rust implementation of the unified STOA gateway. Implements the 4-mode architecture (ADR-024): edge-mcp, sidecar, proxy, shadow.

## Tech Stack

- Rust 2021 edition, Tokio 1 (async runtime), Axum 0.7 (web framework)
- serde/serde_json, Figment (layered config: YAML + env)
- jsonwebtoken 10, reqwest 0.12 (HTTP client)
- moka 0.12 (in-memory cache), prometheus 0.13

## Prerequisites

- Rust stable toolchain
- Optional: `librdkafka` (`brew install librdkafka`) for Kafka feature
- `cmake` is required for `cargo test --all-features` (the Kafka dependency builds native code).
  Install with `brew install cmake` on macOS, or your Linux package manager
  (for example, `sudo apt-get install cmake` on Debian/Ubuntu).

## Quick Start

```bash
cp .env.example .env           # Edit STOA_KEYCLOAK_URL, STOA_CONTROL_PLANE_URL
cargo run                      # Runs on http://localhost:8080
```

## Commands

```bash
cargo check              # Fast compile check
cargo test               # Run tests (default features)
cargo test --all-features # Run tests including kafka (requires cmake)
cargo clippy             # Lint
cargo fmt --check        # Format check
cargo run                # Run server
```

From the repository root, run `make test-gateway-all-features` to check that
`cmake` is installed before running `cargo test --all-features`.
Use `make test-gateway` for default-feature tests, which do not require `cmake`.

## Project Structure

```
src/
├── main.rs              # Entry point + Axum router setup
├── config.rs            # Figment-based layered configuration
├── state.rs             # AppState (shared application state)
├── auth/                # API key auth, OAuth2, Keycloak OIDC
├── control_plane/       # Client for control-plane-api
├── mcp/                 # MCP protocol (discovery, session, SSE, tools)
├── proxy/               # Dynamic proxy, SSRF protection
├── routes/              # Route definitions
└── uac/                 # Universal API Contract
tests/
├── integration/         # TestApp-based integration tests
├── contract/            # Snapshot-based contract tests (insta)
├── resilience/          # Circuit breaker, fault injection
├── security/            # Auth, headers, SSRF tests
└── e2e/                 # Docker-based end-to-end tests
```

## Feature Flags

| Feature | Crate | Purpose | Build Dep |
|---------|-------|---------|-----------|
| `kafka` | rdkafka | Kafka metering, announced subscription revocations and suspensions | cmake, libsasl2-dev |
| `k8s` | kube, k8s-openapi | K8s CRD watcher | None |

Default features: **none** (lean community build).

The published gateway image enables `kafka,pingora,k8s` to support the Helm
environment profiles. Policy evaluation is always compiled in; it does not
require a `tenant-policy` Cargo feature. Helm CI checks rendered capability
switches against the image build arguments and verifies Rust CI coverage.

```bash
cargo build --release                          # Community
cargo build --release --features "kafka,k8s"   # Enterprise
```

## Deployment Modes

The gateway ships as one Rust binary with route profiles selected by
`STOA_GATEWAY_MODE`.

| Mode | Routes | Intended topology |
|------|--------|-------------------|
| `edge-mcp` | MCP/SSE/tool routes plus health/admin/metrics | STOA native gateway |
| `sidecar` | `POST /authz` plus health/admin/metrics | Same-pod sidecar for Kong, Envoy, webMethods, Apigee |
| `proxy` | Inline proxy routes | Micro-gateway path |
| `shadow` | Passive capture routes | Mesh/tap analysis |

Sidecar mode does not mount MCP routes. It adapts third-party gateway authz
calls into the shared `mode::decision::DecisionEngine`, so sidecar,
micro-gateway, and mesh adapters can reuse identity, tenant, quota, and scope
decisions instead of duplicating policy logic.

For a lean sidecar image, build with the default feature set unless Kafka or
Kubernetes watchers are required. The Helm sidecar defaults reserve a small
runtime envelope (`50m` CPU / `64Mi` memory request, `200m` / `256Mi` limit)
and should be re-measured for each release image.

## Configuration

All settings via `STOA_*` env vars or `config.yaml`. See `.env.example` for the full list.

Key variables:
- `STOA_KEYCLOAK_URL` / `STOA_KEYCLOAK_REALM` — Authentication
- `STOA_CONTROL_PLANE_URL` — Control Plane API for tool sync
- `STOA_SUBSCRIPTION_CACHE_TTL_SECS` — Maximum age of a successful API key check
  (default 5 seconds, range 5–300). The same limit applies to OAuth2 subscription
  checks when snapshots are disabled. The clock starts when the lookup begins.
  With the `kafka` feature and `STOA_KAFKA_ENABLED=true`, revocation and suspension
  events invalidate cached decisions immediately.
  After expiry, the next request waits for a new check and fails closed if the
  control plane is unavailable. The 5-second HTTP timeout is separate, so the
  default cache lifetime plus a timed-out check can reach 10 seconds.
- `STOA_GATEWAY_MODE` — Deployment mode (edge-mcp, sidecar, proxy, shadow)
- `STOA_MCP_AUDIENCE` — Audience required on MCP tokens. No default; the gateway refuses to start in `prod` without it
- `STOA_MCP_ANONYMOUS_HANDSHAKE` — Answer `initialize` and `ping` without a token (default `false`: they return 401 like every MCP method)
- `STOA_KEYCLOAK_CLIENT_KEY_PATH` / `STOA_KEYCLOAK_CLIENT_KEY_ID` — Service identity using `private_key_jwt` (RFC 7523). Mount the key file from a Kubernetes Secret; its content is never logged
- `STOA_SERVICE_TOKEN_MAX_TTL_SECS` — Upper bound on the cached service-token lifetime (default 300)

Tools are denied by default: a tenant can call a tool only when the Control Plane
returns an explicit allow for it. Without a `private_key_jwt` service identity, the
gateway cannot read tool permissions and every tool call is denied.

Tools federated from an upstream MCP server need `stoa:write` unless the upstream declares
`readOnlyHint: true`. See [Federated MCP tools](docs/mcp-federation.md) for the scopes, the
migration of unannotated tools and the listing rules.

### Memory backpressure

| Variable | Behavior |
| --- | --- |
| `STOA_MEMORY_LIMIT_MB` | Optional memory budget in MiB. The gateway uses the finite Linux cgroup limit when the budget is omitted and caps an explicit budget at that limit. If neither provides a budget, it uses 512 MiB. The YAML key `memory_limit_mb` can also set an explicit budget. |
| `STOA_MEMORY_BACKPRESSURE_HIGH_RATIO` | Starts shedding when process RSS reaches this fraction of the effective budget. Defaults to `0.80`. |
| `STOA_MEMORY_BACKPRESSURE_LOW_RATIO` | Stops shedding when process RSS falls below this fraction of the effective budget. Defaults to `0.70`. |
| `STOA_BACKPRESSURE_LIVENESS_FAIL_AFTER_SECS` | `/health/live` returns `503` after this many continuous seconds of shedding. Defaults to `300`. Set to `0` to disable the memory check on liveness. |

Leave the memory budget unset on Kubernetes to use the container limit. The
startup log records the effective budget, its source and both RSS thresholds.
`/health` answers `200` while the process can respond. `/health/ready` (alias
`/ready`) returns `503` as soon as shedding starts, in addition to its existing
readiness checks. Recovery below the low watermark resets the liveness timer.

### Standalone contract publishing

Set `STOA_STANDALONE=true` to disable control plane registration, heartbeats,
remote API key validation, and remote route reload. Leave `STOA_CONTROL_PLANE_URL`
unset or blank. The gateway refuses to start when both are configured. The admin
contract endpoints remain available through the usual admin authentication. The
standalone flag defaults to `false`.

`STOA_CONTRACT_STATE_PATH` sets the contract snapshot file. In standalone mode it
defaults to `contracts.json` in the working directory. Setting the path also
enables persistence in connected mode. Use a writable directory on a persistent
volume and give each gateway process its own snapshot file. The gateway saves
contract changes atomically and restores bindings before listening. A missing
file starts with an empty registry. An unreadable or invalid snapshot prevents
startup.

### Concurrent contract updates

Each contract has a strong entity tag that changes with every write. The `ETag`
header of `GET /admin/contracts/:key` and of a successful `POST /admin/contracts`
carries it. Send it back to avoid overwriting a change you have not seen.

| Request header | Effect |
| --- | --- |
| `If-None-Match: *` | `POST` creates the contract and never replaces one. |
| `If-Match: "<tag>"` | `POST` or `DELETE` applies only while the contract still has this tag. |

On `POST`, the conditions apply to the contract in the body. When one does not
hold, the gateway answers `412 Precondition Failed` and changes nothing. Read the
contract again before retrying. By default, replacing or deleting a served contract
without `If-Match` is refused with `428 Precondition Required`: see
[Contract write preconditions](#contract-write-preconditions).

A tag is valid for one gateway process. Another replica or a restarted gateway
refuses it, so send the read and the write to the same replica.

### Per-consumer REST quotas

In `edge-mcp` mode, the gateway always enforces a published REST contract's
`consumer_quota` policy. `STOA_QUOTA_ENFORCEMENT_ENABLED` controls the generic
quota middleware independently. When pushing a contract to `/admin/contracts`,
include `inbound_auth: "jwt"` (or a JWT policy) and a `consumer_quota` policy
in `policies`. Configure the JWT issuer through `STOA_KEYCLOAK_URL` and set the
expected audience with `inbound_auth_audience` on the contract. The default REST
audience uses `STOA_KEYCLOAK_CLIENT_ID`, which defaults to `stoa-mcp-gateway`.

```json
{
  "type": "consumer_quota",
  "config": {
    "consumers": [
      {"consumer_id": "catalog-reader", "rate_limit_per_minute": 5}
    ]
  }
}
```

Each consumer ID must be unique and each cap must be a positive integer.
The gateway matches the verified JWT `azp` claim to `consumer_id` after checking
the JWT and tenant. Missing or unlisted consumer IDs receive `403`.

All endpoints of a published REST contract share a fixed 60-second window for
each tenant, contract, JWT issuer, and consumer. The first admission opens the
window. Responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and
`X-RateLimit-Reset` (Unix seconds). Calls above the cap receive `429` with
`Retry-After` in seconds. Contract updates keep the current window's usage.
Restarting restores contracts and caps and starts fresh counters. Each replica
counts requests independently.

### Published REST concurrency

Set `STOA_MAX_INFLIGHT_PER_API` and `STOA_MAX_INFLIGHT_PER_CONSUMER` independently.
Both default to zero (disabled). Each gateway counts admitted requests to `/apis/`
until the response body ends or is dropped. All endpoints of a contract share the
same API limit. Other routes use the catalog ID. Both keys are tenant-scoped.

The consumer limit applies within each API. JWT callers share a slot pool by issuer
and client (subject if no client is present), API keys by subscription. Anonymous
requests share one pool. Leave headroom between the consumer and API limits for
other callers. Admission follows authentication and quota checks, so a rejected
attempt can count toward a rate limit. Excess requests receive 429 and
`Retry-After: 1` without waiting for a slot.

`stoa_bulkhead_in_flight` counts requests holding a slot only when at least one
limit is enabled. With both limits disabled, the gauge stays at zero even while
the gateway serves traffic. `stoa_bulkhead_rejections_total` counts refusals by
scope (api or consumer).

### MCP tool call idempotency

**Breaking change.** Requests with `Idempotency-Key` return 503 unless
`STOA_IDEMPOTENCY_STORE` is set. Use PostgreSQL across replicas. See
[configuration, migration and retry behavior](docs/mcp-idempotency.md).

### Rate limits and quotas on MCP tool calls

Two independent limits apply to tool calls:

| Limit | Settings | Counted per |
| --- | --- | --- |
| Tenant rate limit | `STOA_RATE_LIMIT_DEFAULT`, `STOA_RATE_LIMIT_WINDOW_SECONDS` | Tenant, or federated sub-account |
| User quota | `STOA_QUOTA_*`, off unless `STOA_QUOTA_ENFORCEMENT_ENABLED=true` | JWT `sub` |

The user quota has one set of counters for every transport. On the MCP REST routes
each authenticated request counts, listings such as `GET /mcp/v1/tools` and
`POST /mcp/tools/list` included. Sub-accounts whose tokens carry the same `sub` share this
quota and keep their own tool allowlists. On `POST /mcp`, `POST /mcp/sse` and `/mcp/ws`
only `tools/call` counts: the gateway answers the handshake, notifications and catalogue methods itself,
and MCP clients send them on their own. Each `tools/call` entry of a batch counts.

A refused call gets HTTP `429` with `Retry-After` in seconds. The tenant rate limit and
the per-minute user quota also set `X-RateLimit-Limit`, `X-RateLimit-Remaining` and
`X-RateLimit-Reset`. On `POST /mcp` and `POST /mcp/sse` the body is the JSON-RPC error
`-32029`, always as `application/json`. Token and department budgets use the same status
and code, without `Retry-After`. A batch stays HTTP `200` and a WebSocket has no status:
read `error.code` and `error.data.retry_after_secs` of each response.

### LLM provider concurrency

**Upgrade impact.** With the LLM router enabled, the default `max_concurrent` limit
of 50 takes effect immediately on upgrade. If a gateway already sends more than
50 concurrent calls to the same provider, excess calls will receive HTTP 429.
Set `max_concurrent: 0` for unlimited concurrency or `enabled: false` to disable
the provider.

Each enabled provider entry has its own limit per gateway process. Subscription
mappings to the same backend share capacity. Static requests use the first enabled entry of
the same provider type matching the configured base URL, allowing a trailing
`/v1` on the provider. Unregistered static endpoints retain their previous behavior.

Saturation returns 429 with `Retry-After: 1` before token reservation and dispatch.
A buffered response releases the slot after the upstream body is read. An SSE
response holds it while forwarding. If the HTTP body takes 30 seconds to accept
a ready chunk, the gateway terminates the stream, cancels the upstream call and
releases capacity. Each delivery resets the deadline. Waiting for the provider
does not start this timer. The upstream request timeout still applies.

Set `max_concurrent_per_subscription` below the provider limit to reserve room
for other subscriptions. It defaults to 0 (unlimited). The gateway checks the
validated tenant and subscription together before taking a provider slot.
Local validation bypass uses one shared identity. The counter
`stoa_llm_concurrency_rejections_total` reports the provider type and reason
(`provider` or `subscription`) only.

### Decision journal

`STOA_DECISIONS_DIR` enables an append-only JSON Lines journal with one record per
decided tool call. The `x-stoa-decision-id` response header names the record.

Requests refused before the tool pipeline are recorded too, as `"outcome": "deny"`:

| `reason` | Refusal |
| --- | --- |
| `authentication_required`, `invalid_token`, `subject_required`, `authentication_unavailable` | 401 |
| `tenant_required`, `tenant_validation_failed`, `client_certificate_refused` | 403 |
| `quota_rate_exceeded`, `quota_daily_exceeded`, `quota_monthly_exceeded` | 429, user quota |

- Authentication refusals leave `tenant_id`, `user` and `client` empty. The gateway never
  copies claims from a token or a certificate it refused. Quota refusals carry the
  verified identity, or none when the token holds a delegation the gateway does not accept.
- `tool` is what the caller asked for, without control characters and cut to 255
  characters. It is empty when unknown: another method, a batch with several calls, an
  unreadable or large REST body, a refused client certificate, or a REST call refused for
  its DPoP or mTLS binding. Arguments appear only as a hash.
- A batch refused during authentication gets one record.
- `POST /mcp` and `POST /mcp/sse` record authentication refusals for every method. REST
  records them for `/mcp/tools/call` and `/mcp/v1/tools/invoke`. Refused WebSocket
  connections are not recorded, nor are supervision and security profile refusals.

Anyone can trigger an authentication refusal, and each record is flushed to disk. The
gateway therefore writes at most 60 of these records per minute for unauthenticated tool
calls, 60 for other unauthenticated requests, and 60 per user for quota refusals.

These records also have a fixed disk cap of 256 MiB per journal directory. They go to
their own `decisions-refused-*.seg` files, next to the `decisions-*.seg` files of the tool
pipeline, and the cap counts only them, including those of earlier runs. At the cap the
gateway stops recording these refusals until you move or delete old
`decisions-refused-*.seg` files. Size the volume for the pipeline records plus 256 MiB.
Replicas that share a directory share the cap, and each extra replica can exceed it by
one 16 MiB segment.

When a record is skipped, the caller still gets the original 401, 403 or 429, without a
decision ID, and `stoa_decision_journal_skipped_total` increases with `reason` set to
`budget` (rate), `capacity` (disk cap or full volume) or `write_failed`. Calls that reach
the tool pipeline use neither limit and still fail with `503` when their decision cannot
be written.

## Dependencies

- **Depends on**: control-plane-api (config/tool sync), Keycloak (JWT verification)
- **Depended on by**: portal (MCP API consumer)

### Signed tool permissions

Tool calls require an explicit allow from the Control Plane's complete signed
policy (`GET /v1/tenants/{tenant}/tool-permissions/artifact`). Configure
`STOA_POLICY_TRUST_JWKS_FILE` with the pinned Ed25519 public keys and use
`STOA_POLICY_EXPECTED_ISSUER` / `STOA_POLICY_AUDIENCE` to bind the policy to
this gateway. The signed `expires_at` timestamp is required and must be in the
future; it also bounds cache validity and policy readiness. Policies are renewed
before expiry using a 30-second margin and the endpoint's `reissue=true` option.
Cached artifacts are reverified against the loaded trust set. The trust file is
loaded at startup; changing its keys requires a gateway restart. An absent or invalid artifact or
trust set denies calls; the unsigned permissions listing is never a fallback.
The gateway remembers the tenant UUID and highest accepted version for its
process lifetime (at most 10,000 tenants); it refuses version rollback or
replacement under the same tenant name. Issuance times may differ between
Control Plane replicas serving the same or a newer version; signed lifetime and
future clock-skew bounds still apply. These checks do not establish an initial
version floor and do not survive a restart. Use authenticated transport and
environment-specific issuer/audience values when connecting to the Control Plane.
Artifacts are limited to 1 MiB and at most one hour of signed validity.

Use `STOA_MCP_SERVER_ID` for a single catalog server, or set
`STOA_MCP_TOOL_SERVER_IDS` to a JSON object mapping each exact canonical tool name
to its server ID. In YAML, use the `mcp_tool_server_ids` mapping. Use one setting
per gateway. An alias uses its canonical tool's server and needs an explicit
allow for both names on that server. Missing scope denies the tool. A gateway
serving MCP with signed permissions and no configured scope also fails `/ready`
and logs `server_id_not_configured`.

Each catalog exposes one tool per exact name. Keep the catalogs separately
addressable when two servers expose the same tool name.

Use the server UUID from the Control Plane catalog. The gateway trims IDs and
canonicalizes UUIDs at startup. Local signed PoC fixtures use case-sensitive slugs
such as `poc-payments` and `poc-access`.

Before rollout, provision the Control Plane signing key and key identifier,
mount the corresponding gateway trust file, and configure startup policy tenants.
The signing endpoint and an initial signed policy must be available to the gateway.
Without those inputs the gateway deliberately remains unready and denies calls.

### OAuth subscription snapshots

When enabled, JWT subscription checks use only the last valid snapshot. Missing or stale
snapshots return 503. Missing, revoked or expired grants return 403. Changes made during
an outage become visible on the next successful pull. API key validation is unchanged.

| Variable | Default | When enabled |
| --- | --- | --- |
| `STOA_SUBSCRIPTION_SNAPSHOT_ENABLED` | false | Requires a control plane URL and API key, incompatible with standalone |
| `STOA_SUBSCRIPTION_SNAPSHOT_GATEWAY_ID` | unset | Stable, non-nil gateway UUID |
| `STOA_SUBSCRIPTION_SNAPSHOT_INTERVAL_SECS` | 5 | Positive and strictly below grace |
| `STOA_SUBSCRIPTION_SNAPSHOT_GRACE_SECS` | 900 | 1–86400 seconds from production |
| `STOA_SUBSCRIPTION_SNAPSHOT_PATH` | unset | Dedicated absolute path without `..`, separate from contract state |

Use HTTPS for `STOA_CONTROL_PLANE_URL` to protect the gateway key and subscription
data in transit. With snapshots enabled, URLs containing a username or password
prevent startup. HTTP remains supported for cluster deployments. The gateway warns
at startup for HTTP destinations outside localhost and loopback addresses.

Only gateways listening to Kafka lifecycle events refresh immediately on revocation
or suspension. A failed event refresh retries after one second. Without an announcement,
allow up to one period plus download time (normally under ten seconds at the five-second
default). A slow or unreachable control plane can extend access until the current
snapshot's grace expires. At expiry the gateway denies access with 503.

Use a private writable directory and a file owned by the gateway (0600).
On Kubernetes persistent volumes with `fsGroup`, set `fsGroupChangePolicy: OnRootMismatch`
to prevent permission changes on restart.

Watch `stoa_subscription_snapshot_sync_failures_total` and
`stoa_subscription_snapshot_age_seconds`. A repeated or older generation counts as
a failure and cannot renew grace. Check the logs for a generation warning and
`stoa_subscription_snapshot_generation` on all gateways. After restoring the control plane database,
advance `subscription_snapshot_generation_seq` beyond every generation already published.
A failed save increments the sync failure counter. Memory keeps the new generation,
but a restart can only recover the last saved copy within its original grace period.

### Contract write preconditions

`STOA_CONTRACT_REQUIRE_PRECONDITION` defaults to true. To replace or delete a
served contract, read its ETag and send it in `If-Match`. Without `If-Match`,
the gateway returns 428 even with a different tag in `If-None-Match`.
The create-only condition `If-None-Match: *` still returns 412 if the contract
is served. Creation remains allowed. Use `If-None-Match: *` for creation or to
target an unserved quarantined entry. Setting the flag to false temporarily
accepts unconditional writes, which can overwrite concurrent changes. Explicit
conditions still apply and can return 412.
