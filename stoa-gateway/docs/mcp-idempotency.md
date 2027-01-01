# MCP tool call idempotency

**Breaking change.** A valid `Idempotency-Key` now requires an explicit store.
With no store, the gateway returns 503 before human approval or execution.
Unkeyed calls continue to work, including during a database outage. The gateway
starts without a live database, retries connections automatically and never
falls back to memory.

Before upgrading, provision PostgreSQL and configure every replica identically.
Drain keyed traffic and reconcile outstanding calls before switching. Old
in-memory keys cannot be imported. Avoid mixing stores or routing retries to
old replicas during rollout.

| Environment variable | Setting |
| --- | --- |
| `STOA_IDEMPOTENCY_STORE` | Unset, `postgres`, or `memory` |
| `STOA_IDEMPOTENCY_DATABASE_URL` | Required for postgres only. Use a Secret containing a PostgreSQL TCP URL for one host. |
| `STOA_IDEMPOTENCY_CA_FILE` | Optional PEM trust bundle in place of public roots for PostgreSQL TLS |
| `STOA_IDEMPOTENCY_RETENTION_SECS` | Integer from 600 to 2592000 seconds, default 86400 (24 hours), from completion |

TLS verifies the certificate and hostname with `sslmode=verify-full`,
`require`, `prefer` or no mode. Only explicit `sslmode=disable` permits
plaintext. Startup rejects `verify-ca`, `sslnegotiation=direct`,
`target_session_attrs=read-only`, multiple host addresses or ports, `options`,
and plaintext with a CA file or required channel binding. An invalid CA file
or database settings without `postgres` also prevent startup. TCP keepalives
start after 30 seconds idle. A silently dropped socket can still cost one
failed operation before the pool discards it.

Memory is for one replica only and loses all reservations on restart.

## Operator setup

Use a dedicated database with a trusted `public` schema. The gateway can
initialize missing tables under a transaction advisory lock. To avoid granting
CREATE, run the embedded [versioned migration](../src/mcp/idempotency/001.sql)
as the schema owner first. From `stoa-gateway`, with libpq connection settings
for that database and an existing runtime role named `gateway`, run

```sh
psql -X -v ON_ERROR_STOP=1 -1 -f src/mcp/idempotency/001.sql
psql -X -v ON_ERROR_STOP=1 <<'SQL'
GRANT USAGE ON SCHEMA public TO gateway;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.stoa_mcp_calls_v1, public.stoa_mcp_tenants_v1 TO gateway;
GRANT SELECT, UPDATE ON public.stoa_mcp_capacity_v1 TO gateway;
SQL
```

The role also needs CONNECT. Keep all three tables together when backing up and
restoring. The gateway updates tenant entry and byte counts and the global
entry count in the same transaction as each change. Do not edit rows directly.
A partial or incompatible schema fails closed. Provision a fresh schema for
this unreleased version after draining and reconciling any trial deployment.

Tool results are **cleartext** in the database. Restrict access to
the tables, backups and database logs. Use durable commits and one writable
primary. Failover to an asynchronous replica can lose acknowledged dispatches
and allow duplicate execution. Transaction-mode poolers must keep one server
connection per transaction. Queries use unnamed statements, transaction-local
settings and transaction-scoped locks. Statement pooling is unsupported.

Helm example using existing Secrets (omit `caSecretRef` for public roots)

```yaml
stoaGateway:
  idempotency:
    store: postgres
    databaseUrlSecretRef: {name: gateway-db, key: url}
    caSecretRef: {name: gateway-db-ca, key: ca.crt}
    retentionSecs: 86400
```

When NetworkPolicy is enabled, add a `networkPolicy.gatewayEgress` rule for
the database or pooler destination and TCP port (typically 5432). The chart
cannot infer a destination from a Secret. Memory requires `stoaGateway.replicas: 1`
and `autoscaling.enabled: false`.

## Retries and recovery

Send one header of 1–256 visible ASCII characters. Each key is scoped to tenant,
subject, client and canonical tool. The store receives hashes of this identity
and the arguments. Different arguments conflict in every retained state.
The [issuer digest rule and rollout procedure](mcp-tool-authorization.md)
apply to these arguments. Changing `100.00` to `100.0` conflicts even when
the amounts are numerically equal. Drain keyed calls before the upgrade
and reconcile conflicts before considering a new key.
Each request passes authorization before lookup. Replay checks the tool's
caller policy again. Waiting does not refresh
the JWT or re-fetch tool permissions. A revocation or JWT expiry during that
wait can therefore take effect only on the next request.

Disconnecting cancels a waiter immediately. Once reserved, the owner continues
through approval, a single execution attempt and result storage even on HTTP
disconnect. It bypasses semantic caching and fallback.

* **Reserved** uses a random owner and a renewable 30-second database lease,
  including during approval. Before dispatch, a decline or early exit releases
  the key. If cleanup is interrupted, the same request may take over an expired
  reservation. The old owner cannot dispatch. If the reservation commit
  succeeds but its reply is lost, the key can remain reserved for 30 seconds.
* **Dispatched** must commit with a valid lease and matching owner before the
  gateway sends anything. An unconfirmed dispatch commit stops execution
  and returns 503. If PostgreSQL committed before the reply was lost, the
  key can remain uncertain for the full retention period even though nothing
  went upstream. The audit trail retains the admission and adds a denial.
  The response identifies the denial. A crash or lease loss after dispatch
  gives retries an **uncertain** outcome. The
  original owner can still save the result after lease loss while its token
  matches and the row remains dispatched. Replacement, purge or an explicit
  uncertain marker prevents a late write. A failed result save is retried
  twice and the original caller still receives the tool response. Reconcile
  unknown outcomes with the backend before retrying.
* **Completed** replays the saved status and body until retention ends.
  Oversized results or those exceeding the tenant budget leave a conflict
  marker. Live owners renew leases every 10 seconds. Abandoned rows expire
  after the lease plus retention. After expiry the key is reusable, even with
  different arguments. Maintenance purges 512 rows at a time, waiting 25 ms
  after a full batch and 10 seconds otherwise. Before refusing a new key at
  capacity, the gateway tries one tenant batch and one global batch, then
  retries admission once. If saving would exceed the byte budget, one tenant
  batch is purged before deciding whether to keep the result.

The 600-second minimum is twice the gateway's 300-second execution deadline
for PostgreSQL-backed keyed calls. Even if renewals stop at dispatch, the
lease plus retention outlasts that deadline. Native and dynamic HTTP requests
normally time out after 30 seconds each, but federated upstreams can override
`timeoutSeconds` and compositions run steps sequentially. The deadline covers
the whole execution after dispatch. Human approval happens before dispatch
and has a separate 60-second timeout. The 120-second waiter limit does not
cancel the owner. An execution timeout leaves the outcome uncertain.

The gateway cannot cancel work already accepted by a backend. Choose retention
longer than the retry window and any plausible outage or outstanding backend
work. A process or VM suspended after dispatch can resume after the lease
plus retention (630 seconds at minimum). A forward jump of the database clock
can also expire the row early. Another replica may then have dispatched the
same key. Use backend deduplication wherever duplicate effects are unsafe.

Limits are 100,000 entries globally, 10,000 entries and 8 MiB of results per
tenant, and 64 KiB per serialized result. Each replica admits up to 16 waiters
per key, 64 per tenant and 512 total for up to 120 seconds. Excess waiters get
`idempotency_in_progress`. PostgreSQL polling releases the connection between
attempts. Of eight connections per replica, five serve lookups and maintenance
and three serve owners (renewal, dispatch, completion and cleanup). Each tenant
can use at most two connections in each group. Saturated queues and database
timeouts fail closed with `idempotency_unavailable`. Only saved HTTP 200 and
500 responses can be replayed. Malformed stored responses also fail closed.

## Transport errors

REST `/mcp/tools/call` and `/mcp/v1/tools/invoke` return HTTP 409 or 503.
JSON-RPC uses `-32009` for conflicts and `-32054` for store refusals.
For example, a changed payload yields

```json
{"jsonrpc":"2.0","id":1,"error":{"code":-32009,"message":"Tool call rejected","data":{"httpStatus":409,"reason":"idempotency_key_conflict","result":{"isError":true,"content":[{"type":"text","text":"Idempotency key already used with different arguments"}]}}}}
```

Other 409 reasons are `idempotency_in_progress`, `idempotency_released`,
`idempotency_result_not_kept` and `idempotency_outcome_unknown`. The 503
reasons are `idempotency_not_configured`, `idempotency_unavailable` and
`idempotency_store_full`.

On a single `POST /mcp`, a conflict stays HTTP 200, like a per-call 403.
Several SDKs discard non-2xx bodies and need the JSON-RPC reason to decide
whether to retry. Store refusal `-32054` returns HTTP 503 with the JSON-RPC
body, including when the client prefers event streams. Existing HTTP promotions
are 401 for step-up authentication with `WWW-Authenticate`, 429 for rate limits
and 503 for journal unavailability. Batches stay HTTP 200 and can mix outcomes.

**Breaking change for non-string ACRs.** A single REST or HTTP JSON-RPC tool
call with a non-null, non-string `acr` now gets a 401
`insufficient_user_authentication` challenge after permission checks if the
tool requires a level or a maximum age, even with a recent `auth_time`.
Administrative actions still reject the token before charging the call.
A challenged attempt counts toward quotas and rate limits. When enabled,
the token budget counts the estimated input tokens and the department budget
cache tracks the department before the challenge. The call cannot reserve
a key, replay a result or request approval. Configure the identity provider to emit
a string to avoid repeated challenges. A null `acr` remains equivalent to
an absent claim. Other tools and entire batches still reject malformed tokens.

## Local regression tests

Use a disposable local PostgreSQL database with permission to create schemas
and a temporary NOLOGIN role for the least-privilege test.
Tests create separate random schemas and drop them on success. Run from
`stoa-gateway` with the server already running, adjusting the port as needed.

```sh
STOA_TEST_IDEMPOTENCY_DATABASE_URL='postgres://postgres@127.0.0.1:55432/postgres?sslmode=disable' \
  cargo test --lib regression_postgres -- --ignored
```

For TLS, use `?sslmode=verify-full`, the certificate hostname and
`STOA_TEST_IDEMPOTENCY_CA_FILE` pointing to a private CA. This also exercises
wrong-host and unknown-CA rejection. The plaintext run skips those two checks.
