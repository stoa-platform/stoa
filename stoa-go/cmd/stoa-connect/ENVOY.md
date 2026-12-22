# Envoy mode

Select explicitly with `STOA_GATEWAY_TYPE=envoy`; automatic detection never
selects Envoy. ADS starts only in this mode and stops with the agent context.
The same server instance is used for route synchronization. No gateway admin
URL is required: the runtime supplies an internal target for the sync loops.

Configuration:

- `STOA_ENVOY_ADS_ADDR`: ADS bind address, default `127.0.0.1:18000`.
  Only loopback IP literals are accepted, including when overridden.
- `STOA_ENVOY_NODE_URI`: required URI SAN of the authorized Envoy client.
- `STOA_ENVOY_TLS_CERT`, `STOA_ENVOY_TLS_KEY`: server certificate and key paths.
- `STOA_ENVOY_CLIENT_CA`: client trust bundle path. Mutual TLS is mandatory.
  Clients must have exactly one URI SAN in a verified certificate chain.
  The verified URI determines the snapshot key; declared node IDs are ignored.
- `STOA_ENVOY_LISTENER_PORT`: required generated data listener port (loopback).

## External authorization

Set `STOA_ENVOY_AUTH_ADDRESS` to the required gRPC endpoint, for example
`auth.internal:9443` or `[::1]:9000`. The legacy `STOA_ENVOY_AUTH_ADDR` is
used only when the new variable is empty. Invalid endpoints prevent startup.
The ext_authz filter denies requests on errors and times out after one second.

- `STOA_ENVOY_AUTH_TLS` defaults to true except for loopback IPs and
  `localhost`. Explicit `true` or `false` overrides detection. Setting it to
  `false` sends authorization requests in cleartext. Invalid booleans stop startup.
- `STOA_ENVOY_AUTH_CA_FILE` selects the PEM trust bundle. Envoy reads
  `/etc/ssl/certs/ca-certificates.crt` by default. With TLS enabled, an explicit
  bundle must also be readable and contain certificates in stoa-connect at
  startup. Mount it at the same path in both containers.
- `STOA_ENVOY_AUTH_SNI` sets the server name and exact certificate SAN to
  verify. The default is the endpoint host. DNS names require a DNS SAN and
  IP literals require an IP SAN. TLS advertises HTTP/2 via ALPN `h2`.

## Health and operations

The admin listener uses `STOA_CONNECT_PORT` (default `8090`). It serves only
these GET endpoints.

| Path | Behavior |
| --- | --- |
| `/healthz` | Liveness returns HTTP 200 with `status: alive`, version and commit even during a CP outage. |
| `/readyz` | HTTP 503 until registration, the first successful policy and route cycles, and initial ADS publication. HTTP 200 once ready. |
| `/health` | Compatibility endpoint, always HTTP 200 with status, version, commit, gateway ID, discovered API count, `registered` and `ready`. |
| `/metrics` | Prometheus metrics. |

Inspect `curl -i http://127.0.0.1:8090/readyz` before restarting the process.
The response includes `registered`, `initial_sync` and `xds_ready`. The last
flag indicates a published snapshot or that ADS is disabled. Managed Envoy
sync also waits for CDS, LDS and RDS ACKs, even for an empty inventory.

| 503 reason | What to check |
| --- | --- |
| `registration_pending` | Check `STOA_CONTROL_PLANE_URL`, `STOA_GATEWAY_API_KEY` and CP availability. Failed registration retries at the heartbeat interval. |
| `snapshot_pending` | Check CP config fetches, deployment payloads and ADS startup logs. |
| `initial_sync_pending` | Check policy validation, route reconciliation and CP acknowledgements. Inspect `stoa_xds_streams_active` and `stoa_connect_envoy_xds_snapshots_total` for missing peers, NACKs and timeouts. |

Readiness tracks initial success for the current registration. A purged
registration clears that state. Later sync failures are visible in metrics.
With **both** CP variables empty, standalone mode skips registration and CP
sync and publishes an empty snapshot before serving probes in Envoy mode.
A partial CP configuration stays unready.

## Webhook and shutdown

`POST /webhook/events` returns 404 on the admin listener. To enable the
separate HTTP listener, set `STOA_WEBHOOK_ADDR` (for example `:8091`) and
supply `STOA_WEBHOOK_SECRET` from the deployment's secret store. An empty
address disables it. An address without a secret prevents startup. Restrict
access to trusted senders and terminate TLS before the listener.

Send either `Authorization: Bearer <secret>` or
`X-Stoa-Webhook-Secret: <secret>`. Missing or incorrect credentials return
401 before body parsing. A valid JSON event batch up to 1 MiB returns 200
with the accepted count. The webhook listener exposes no admin endpoints.

SIGTERM, SIGINT and runtime context cancellation stop ADS, cancel CP requests
and background loops, and drain both HTTP servers (five seconds before
forced close). The runtime waits for workers and gives OpenTelemetry up to
five more seconds to flush spans.

## Route and policy reconciliation

Activated routes are published as a complete snapshot and wait up to five
seconds for CDS, LDS and RDS ACKs. NACKs and deadlines return deployment errors.
Without `path_prefix`, the path is `/apis/{api_id}`. SSE payloads use
`api_catalog_id` as the route resource ID when `id` is absent.

With `STOA_SSE_ENABLED=true`, the agent retries a failed initial route sync
with backoff before subscribing. Losing registration cancels the old stream.
SSE publications merge into the last acknowledged complete route table. Explicit
deletion tombstones may remove the final route; unexplained route loss is rejected.
The first SSE heartbeat certifies subscription, then the agent reconciles the full
CP deployment config, including deletion tombstones and generations. Older queued
events cannot restore a removed generation. CP retains tombstones until `removed`.

Policy inventory must include `scope`, `api_catalog_ids`, `tenant_id` and
`applicable`, derived from enabled CP bindings. Empty API bindings never broaden
to gateway scope. Display names do not identify routes or policies. The agent
atomically reconciles the complete applicable enabled set; disappearance, disabled
bindings and disabled policies remove previously applied configurations. Missing
attribution, unsupported types, conflicting same-type rules on a route, unknown
API targets, NACKs and timeouts fail explicitly and retain acknowledged state.

Translated v1 policies (no functional parity claim):

- `cors`: the six contract keys, emitted per route using the CORS filter.
  Method-constrained routes also accept OPTIONS for preflight; ext_authz still
  runs before CORS and may deny the preflight without contacting the upstream.
- `rate_limit`: `maxRequests` and `intervalSeconds`, as a local token bucket per
  route and Envoy process. This is not a distributed or fixed-window quota.
- `ip_filter`: allow/deny against the direct peer address, without trusting
  forwarded address headers; CIDR and single-address entries are supported.

Scopes `gateway` and `tenant` expand onto matching routes; API scope uses exact
catalogue resource IDs. Same-type rules on overlapping scopes are rejected rather
than implicitly combined or overridden by priority. Policies also survive route
resynchronization. An API policy arriving before its route fails and is retried
on the next config cycle. A rejected inventory prevents partial application of
the batch. Normal policy polling remains the recovery path for dropped SSE events.

`jwt_validation` (including deprecated `jwt`), `logging`, `caching`, `transform`
and OIDC policies remain explicitly unsupported by this translator. STOA's real
authorization service is a separate prerequisite; the Envoy ext_authz filter
remains fail-closed and precedes CORS, local rate limiting, RBAC and routing.

Detect, Discover and InjectCredentials still return typed `UnsupportedError`.
Discovery is skipped in Envoy mode; credential injection fails explicitly.
