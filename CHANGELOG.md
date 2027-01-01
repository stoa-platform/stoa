# Changelog

All notable changes to STOA Platform are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Each pull request that changes user-facing behaviour adds a line under
**Unreleased**. A version section is cut at release time; see
[RELEASING.md](RELEASING.md) for the procedure.

## [Unreleased]

Changes merged to `main` since the component releases of 2026-05-13. Earlier
changes are covered by the version sections below and by the per-component
`CHANGELOG.md` files.

### Changed

- **Breaking** — [MCP tool calls with `Idempotency-Key`](stoa-gateway/docs/mcp-idempotency.md) require an explicit store. PostgreSQL shares reservations across replicas. Single `POST /mcp` calls keep HTTP 200 for conflicts (`-32009`) and return HTTP 503 with JSON-RPC for store failures (`-32054`). Batches stay HTTP 200. PostgreSQL setup includes transactional tenant counters and reserved connection capacity for active calls.
- The Keycloak pages follow the STOA brand: its logo, its emerald and violet colours, and a light and a dark mode that follow the browser. This covers every login page, such as password reset, one-time codes, registration, errors and profile updates, and the account console.
- Rework the README first screen: the existing logo, a one-line pitch aligned with the repository description (access control, credential brokering, audit logging), and plainer wording. The local starting point remains the local demo runbook.
- Publish when a maintainer can delegate a merge to AI agents, and what a
  maintainer always reads: see `CONTRIBUTING.md`, Review Before Merge.
- Add a short "Your first contribution" path to `CONTRIBUTING.md`, a first-response target to `SUPPORT.md`, and replace expired or wrong Discord invite links with `discord.gostoa.dev`.
- Clarify the public README with the API and agent gateway positioning, a focused access-control quickstart, deployment limits, and current CAB/Labs links.
- The control plane reads the keys accepted in `X-Operator-Key` from the new `OPERATOR_API_KEYS` variable, separate from `GATEWAY_API_KEYS`. Set it before upgrading if you run the STOA operator or the gateway telemetry probe, and give them one of these keys.
- The control plane requires `INTERNAL_AUDIT_HMAC_SECRET` in production and does not start without a private value. Add it to the control-plane secrets before upgrading. In other environments the internal audit ingest route answers 503 until it is set.
- The control plane keeps an incoming `X-Correlation-ID` when it is 1 to 36 visible ASCII characters without spaces, and otherwise generates a UUID. The response header always carries the value recorded in the audit trail.
- The PostgreSQL audit trail stores the request path up to 1024 characters and the resource id up to 255, with a NUL character written as `%00`.
- Remove the deprecated configuration value for per-operation tool expansion. Use `STOA_TOOL_EXPANSION_MODE=per-op` to enable it (CAB-2729).
- Clarify the platform release procedure in `RELEASING.md` and document container image tags as `X.Y.Z` without the `v` prefix.

### Added

- The agent roles PoC exposes `stoa_security` with `get_my_limits` so callers can inspect their signed role, effective tools, argument constraints, and remaining budgets (CAB-2682).
- Signed tool-policy artifacts: the control plane publishes per-tenant tool policy snapshots with a monotonic version, a compact signature, validated policy bounds, and the issuer, audience and tenant identity bound into the artifact (#3026, #3030, #3031, #3036, #3038, #3040).
- The gateway loads pinned policy-signer trust sets, verifies tool-policy artifacts against them, and refuses tool calls and readiness when the signer is not trusted (#3032, #3033, #3037).
- Durable audit spool in the gateway and an audit ingest endpoint in the control plane, so audit events survive a control-plane outage (#2792, #2793).
- The `stoa-platform` chart gives the gateway audit queue a writable folder. `stoaGateway.auditSpool.persistence.enabled` keeps it on one persistent volume per pod.
- Audit trail integrity chain and pseudonymising erasure of personal data in audit records, initial implementation (#2780, #2781).
- Envoy data-plane support: an ext_authz adapter in the gateway, with denial reasons recorded in the decision trace (#2893, #2941).
- stoa-connect exposes an xDS server and an Envoy adapter that enforce the policy contract; API lifecycle changes propagate to Envoy over SSE and xDS (#2883, #2884, #2902).
- Opt-in isolated public demo deployment for Kubernetes, with a single TLS termination point and per-client rate limiting that answers HTTP 429 (#3042, #3044, #3046, #3047).
- Quickstart: a Docker Compose stack that starts the control plane and the gateway, declares an API through the gateway admin contract API, and proves access control: rejected without a token or with an invalid one, accepted with a valid token (#2858).
- Console Live Calls view: success-first layout, clearer status semantics and a traffic heatmap (#2770, #2772, #2775).
- Accessibility improvements across the Console and the Developer Portal, including form labels bound to their controls (#2870, #2895).

### Fixed
- Undeploying an API from webMethods deletes it from the gateway. The `stoa-connect` agent used to ignore removals, so the gateway kept serving the API. Upgrade `stoa-connect` with the control plane: until then, the deployment stays in `deleting` with an error that asks for this upgrade.
- Enabling a protocol binding no longer empties a contract that a STOA gateway already serves. The control plane does not send a contract without endpoints and stores the reason in the `generation_error` field of the binding. It sends no contract to the gateways until it can include the endpoints; publish them with `stoactl`.
- The control plane API keeps answering other requests while Vault does not answer. Each call to Vault used to block the whole process until its timeout, 3 seconds by default, and calls for several gateways added up.
- The gateway keeps trying to reach the upstream MCP server of a `ToolSet`, with a delay growing from 1 to 60 seconds. An upstream that was down when the gateway started used to leave the `ToolSet` without tools until it was edited. Up to 16 `ToolSet` resources connect at the same time, so a slow upstream no longer holds up all the others.
- Deleting an API requests route removal on every gateway and revokes open subscriptions. Deletion returns HTTP 409 if a gateway cannot process the removal or the control plane cannot verify which gateway owns an application. For existing applications, [verify the gateway binding after migration 115](docs/api-lifecycle.md#delete-an-api). To clean up an API deleted earlier, remove its deployments with `DELETE /v1/admin/deployments/{id}`, which now accepts them. For a live lifecycle API, this route and `POST /v1/admin/deployments/{id}/sync` answer 409 with the endpoint to use, no longer 404.
- The gateway no longer connects to the upstream of a `ToolSet` without the credential configured in `upstream.auth`. It used to connect anonymously when it could not read the Secret; it now registers no tool and tries again. Before upgrading, allow the gateway to `get` each referenced Secret, which the chart does not do: see [ToolSet credentials](charts/stoa-platform/README.md#toolset-credentials).
- The gateway warns at startup that `STOA_FEDERATION_UPSTREAMS` is not applied, and `GET /admin/federation/upstreams` returns `"applied": false`. No tool was ever registered from this setting: use `ToolSet` resources.
- The `stoa-platform` chart ships the `GuardrailPolicy` CRD and lets the gateway read these policies. Helm does not add CRDs on upgrade: apply `charts/stoa-platform/crds/guardrailpolicies.gostoa.dev.yaml` first.
- The Keycloak account console uses the STOA theme. Keycloak used to ignore it and show its default theme, because the theme extended `keycloak.v2`, which Keycloak 26 does not include.
- The Keycloak pages no longer request fonts from Google.
- "Try another way" and the registration of security keys work on the STOA login pages.
- The `stoa-platform` chart ships the current gateway authorization policy instead of an outdated copy. Behind the chart, `tenant-admin` and `devops` callers now need `stoa:audit` for audit tools, and `devops` needs `stoa:execute` for subscription tools.
- The gateway starts again after a write to its audit queue failed halfway, for example on a full disk. The partial line no longer corrupts the next event.
- The control plane writes mutating requests to the PostgreSQL audit trail whether or not OpenSearch is connected, and once the request is finished. OpenSearch is best-effort.
- Clients with an OAuth subscription created in the Portal can call the API through the gateway. The control plane answered 404 because it compared the catalog UUID sent by the gateway with the slug stored in the subscription, so the gateway refused the call with HTTP 403.
- The Keycloak login form now prompts for a username when the realm disables email login (CAB-3276).
- The gateway now distributes round-robin requests evenly across healthy backends when it skips an unhealthy backend.
- The gateway now bounds upstream requests sent through the Pingora connection pool, which the published image uses: 5 seconds to connect and 30 seconds in total, then HTTP 504. An unreachable backend used to hold a request for more than two minutes, and a silent one had no limit.
- The gateway now reaches `https://` upstreams of its dynamic routes with its certificate-verifying client when it is built with Pingora, as the published image is. POST, PUT and PATCH requests to these upstreams used to fail with HTTP 502 without being sent. Routes published from a contract were not affected.
- The gateway now answers HTTP 502 when the host name of a dynamic route's upstream does not resolve and it is built with Pingora, as the published image is. The request handler used to panic. Name resolution no longer blocks other requests and counts towards the 5-second connection limit.
- The Developer Portal now shows an alert when copying credentials fails after service account creation.
- Aggressive token optimization now preserves both fields when a JSON object contains a long key and its short form, such as `properties` and `props`.
- The gateway keeps enforcing the last valid OPA policy after a failed reload. Staging and production report ready only when policy enforcement is enabled and a policy is loaded.
- The MCP catalog, A2A bridge and local agents now check both the requested alias and the canonical tool name against each applicable tool allowlist (CAB-2531).
- With access logging enabled, the gateway returns `X-Stoa-Request-Id` on `/apis/` requests and records the same ID in the access log.
- The gateway defaults to `info` logging and honors `STOA_LOG_LEVEL` when `RUST_LOG` does not supply a valid filter (CAB-2917).
- Give the refresh button on the Console API Deployments dashboard an accessible name (CAB-2866).
- After a contract is deleted, the Console warns when a STOA gateway still serves a contract with the same tenant and name, or could not be checked. Nothing is deleted on the gateways.
- Gateways evaluate signed MCP permissions by serving server and exact tool name. A deny on server B no longer blocks the same name on server A when A explicitly allows it. Configure `STOA_MCP_SERVER_ID` or `STOA_MCP_TOOL_SERVER_IDS` before rollout (CAB-2749).
- Mask backend credentials and sensitive diagnostics in MCP connector administration. To edit a masked URL, enter its full replacement or leave the field blank to keep it (CAB-2395).
- The gateway can start locally in development without a control plane or identity provider. When `STOA_ENVIRONMENT=dev` is set and no Keycloak or control-plane URL is configured, MCP tool listing is available under a restricted local identity. Staging and production stay fail-closed. `STOA_ENVIRONMENT` accepts only the literals `dev`, `staging`, and `prod`.
- Deleting a contract with the control plane API now tells which STOA gateways still serve a contract with the same tenant and name. The API deletes nothing on the gateways, because it cannot prove that it published the contract. `DELETE /v1/tenants/{tenant_id}/contracts/{contract_id}` answers 200 with the `name` of the deleted contract and a `gateways` object, and no longer 204 without a body. The state of a gateway is `served`, `not_found` on the replica that answered, or `not_checked` when the API cannot read it. Gateways that the caller cannot see are not listed.

- Webhooks are emitted when a subscription is suspended or reactivated (#2784).
- Gateway deprovisioning retries transient failures and records a distinct `DEPROVISIONING_FAILED` state, so revoked subscriptions no longer keep live gateway routes indefinitely (#2782).
- Subscription TTL extensions are committed to the database instead of only flushed (#2778).
- Tenant provisioning recovers when the identity provider realm already exists (#2940).
- Gateway adapters wait for required credential reads; health and import operations return a consistent service-unavailable response when a read cannot complete, and failed subscription provisioning is recorded with a sanitised error (#3002).
- Database migrations select the installed psycopg2 driver (#2973).
- Server-sent event listeners are closed when streams end (#2881).
- Helm-created realms declare a single-valued `tenant_id` attribute with the same token mapper as the Console and Portal clients (#2997).
- The GatewayInstance custom resource definition schema can be applied again (#2811).
- `stoactl delete contract` warns when a STOA gateway still serves a contract with the same tenant and name, or could not be checked. Nothing is deleted on the gateways. An API that does not give this information shows no warning.
- Install guides match what the Helm chart actually ships (#2981).
- npm package manifests declare the Apache-2.0 license (#2889).

### Security

- The gateway applies the security profile of the calling application on published routes that require authentication. `fapi_baseline` applications must send a DPoP header, and `fapi_advanced` applications must also present a client certificate, which needs `STOA_MTLS__ENABLED=true`. Calls without them were served and now get HTTP 403.
- MCP calls require both the requested and canonical tool names to be allowed by the same federation or GuardrailPolicy allowlist snapshot. Signed agent role policies require both names too. A2A resolves tools and aliases within the authenticated tenant (CAB-2430).
- The gateway builds MCP WebSocket identity headers from the verified JWT and counts discarded client identity headers, including the `X-Tenant` alias in any capitalization (CAB-2427).
- Tenant access decisions are centralised in the control plane and applied to resources, policies, subscriptions, federation, tenant certificate authorities, billing and quota, MCP servers and tool permissions (#2878, #2918, #2921, #2936, #3009, #3018, #3021, #3022, #3024, #3025, #3029).
- Tenant claims are validated, and tenant administrators without a tenant are rejected before repository access (#2917, #3014).
- The gateway ignores client-supplied tenant headers in MCP transports and ext-authz input, and derives the SOAP tenant and A2A ownership from verified claims (#3010, #3011, #3013, #3016).
- A2A task ownership is bound to the validated tenant and subject across token renewal; unverified bindings are rejected and federated owners are kept separate (#2929, #2930, #2931).
- Proxy hardening: identity is validated before edge policies, protected-route and MCP REST policies run after JWT validation, backend access requirements are explicit and enforced, and path segment boundaries are enforced (#2922, #2923, #2924, #2925, #2926, #2932, #2933).
- A2A and protected API proxy routes require a JWT, and published REST routes enforce JWT validation when the contract requires it (#2856, #2864, #2879).
- Internal gateway reads are protected, the internal gateway key is forwarded, and operator and gateway keys are compared with timing-safe digest comparisons (#2910, #2911, #2912, #2920).
- Audit records minimise network identifiers, bound metadata size and tenant attribution, and distinguish operator calls (#2913, #2914, #2915, #2916).
- Sender-constrained proof verification is stricter (#3003).
- The control plane verifies JWTs with PyJWT instead of python-jose; the related advisory exemption was dropped and the verification contract is locked by tests (#3019, #3028, #3039).
- Vulnerable dependencies were updated, including kafka-python, python-multipart, wasmtime, and pip and setuptools in the Python image; error responses no longer expose stack traces (#2812, #2863, #2898, #2982, #2983, #2995, #2998).
- Landing API invite, event, metrics and API key routes require an API key, an allowed role and the caller's tenant; API keys are returned once and stored hashed (#2990).
- Demo documentation no longer publishes a default password (#3027).

### Breaking changes

- The unused `POST /v1/tenants/provision` endpoint was removed without a compatibility handler; use the standard tenant creation workflow (#3045).
- Tool calls require an explicit permission and are denied otherwise. Permission checks use the canonical tool name and also cover fallback targets and sub-account allowlists (#3012, #3015, #3017, #3041).
- The gateway fails closed: tool permission lookups deny when the control plane is unreachable, policy boot fails in regulated profiles when the policy cannot be loaded, and readiness is reported only after the startup tool-policy load succeeds (#2787, #2789, #2796, #3020).
- Continuous-integration container images are published only under full commit SHA tags and auxiliary floating tags were dropped; Kubernetes manifests, the Helm chart, runbooks and templates pin images by digest.

## [2.3.0](https://github.com/stoa-platform/stoa/compare/v2.2.0...v2.3.0) (2026-03-06)


### Features

* **ai-ops:** add coprocessor benchmark T1 — Mistral Small vs Claude Sonnet (CAB-1574) ([#1405](https://github.com/stoa-platform/stoa/issues/1405)) ([324e895](https://github.com/stoa-platform/stoa/commit/324e8958aa75f3c0436b94fe759d9a0041dcae28))
* **ai-ops:** add STOA Certified Operator exam framework (CAB-1603) ([#1409](https://github.com/stoa-platform/stoa/issues/1409)) ([a0a4b9c](https://github.com/stoa-platform/stoa/commit/a0a4b9ce94bac55cbaab7d4b973730cb46693320))
* **api,e2e:** multi-environment verification + CronJob (CAB-1663) ([#1434](https://github.com/stoa-platform/stoa/issues/1434)) ([8d2b82f](https://github.com/stoa-platform/stoa/commit/8d2b82f842da63ba7d35ccc36c34b703972328a6))
* **api,portal:** RBAC taxonomy v2 with persona roles and My APIs page (CAB-1634) ([#1353](https://github.com/stoa-platform/stoa/issues/1353)) ([0dd7998](https://github.com/stoa-platform/stoa/commit/0dd799888f265cf1443ef6d18cb3b9e68465e616))
* **api,ui:** add AI Factory dashboard — Hegemon observability (CAB-1666) ([#1442](https://github.com/stoa-platform/stoa/issues/1442)) ([8afd9dc](https://github.com/stoa-platform/stoa/commit/8afd9dcc982e736cae8936b607c99715754a4592))
* **api,ui:** environment scoping for Console — traces, policies, deployments (CAB-1664) ([#1439](https://github.com/stoa-platform/stoa/issues/1439)) ([c21f988](https://github.com/stoa-platform/stoa/commit/c21f988be608e62f45034e044bd96595db725e65))
* **api,ui:** full environment scoping (CAB-1665) ([#1443](https://github.com/stoa-platform/stoa/issues/1443)) ([4dcf132](https://github.com/stoa-platform/stoa/commit/4dcf13241837327cd76d093fb0f4df1bb9335c4d))
* **api,ui:** Subscription Approval Dashboard with reject, bulk, and stats (CAB-1635) ([#1363](https://github.com/stoa-platform/stoa/issues/1363)) ([f475e7b](https://github.com/stoa-platform/stoa/commit/f475e7b0d23d1c6cda64ec4e8496c9fd24ceb726))
* **api,ui:** surface cost/token metrics in AI Factory dashboard (CAB-1666) ([#1487](https://github.com/stoa-platform/stoa/issues/1487)) ([9d385a1](https://github.com/stoa-platform/stoa/commit/9d385a16f0b11f5fc6c62abb563dde4664cde02d))
* **api,ui:** wire FloatingChat to chat backend API (CAB-286) ([#1352](https://github.com/stoa-platform/stoa/issues/1352)) ([01d3b07](https://github.com/stoa-platform/stoa/commit/01d3b0794a5a6c6437083eae599d813fa71735eb))
* **api:** add adapter metrics instrumentation + universal health polling (CAB-1635) ([#1366](https://github.com/stoa-platform/stoa/issues/1366)) ([f914396](https://github.com/stoa-platform/stoa/commit/f914396d537d2bca43701238b2124bb8f4cf6e4b))
* **api:** add AI session demo endpoint for Hegemon dashboard ([#1449](https://github.com/stoa-platform/stoa/issues/1449)) ([a389033](https://github.com/stoa-platform/stoa/commit/a389033b10d6f279691655ee6a747f6f6b525253))
* **api:** add API/MCP Discovery — Smart Connector Catalog (CAB-1637) ([#1397](https://github.com/stoa-platform/stoa/issues/1397)) ([f5d8cf2](https://github.com/stoa-platform/stoa/commit/f5d8cf2baa3d3a016987165cc11632c10a94d6d6))
* **api:** add audit logging for chat tool calls (CAB-1654) ([#1425](https://github.com/stoa-platform/stoa/issues/1425)) ([fa6b9a5](https://github.com/stoa-platform/stoa/commit/fa6b9a58149ea5a29bfb80cac18ae58c54a43e26))
* **api:** add gateway telemetry adapters (CAB-1683) ([#1497](https://github.com/stoa-platform/stoa/issues/1497)) ([279b504](https://github.com/stoa-platform/stoa/commit/279b5047b5e5d993c3157eaa1ca5d29a6e0b6a2f))
* **api:** add OS gateway templates + provisioner (CAB-1684, CAB-1685) ([#1499](https://github.com/stoa-platform/stoa/issues/1499)) ([eb1e62e](https://github.com/stoa-platform/stoa/commit/eb1e62e99381d7e3b00a1264e318ac8b21e40ec1))
* **api:** add per-tool RBAC enforcement for chat agent (CAB-1652) ([#1410](https://github.com/stoa-platform/stoa/issues/1410)) ([e6c4be7](https://github.com/stoa-platform/stoa/commit/e6c4be7b39d4e68fd44e2ada24677fbbef652ee4))
* **api:** add prompt injection defense + input/output sanitization (CAB-1656) ([#1412](https://github.com/stoa-platform/stoa/issues/1412)) ([d2d916d](https://github.com/stoa-platform/stoa/commit/d2d916dcc0e48f5bace23ee40574991333e88b62))
* **api:** add session binding + conversation timeout (CAB-1653) ([#1413](https://github.com/stoa-platform/stoa/issues/1413)) ([66ebb76](https://github.com/stoa-platform/stoa/commit/66ebb76278c10a17526b8dc5e37173102581e082))
* **api:** add telemetry subsystem (CAB-1682) ([#1493](https://github.com/stoa-platform/stoa/issues/1493)) ([dabc777](https://github.com/stoa-platform/stoa/commit/dabc777af541fe6044e01d085e54fcf5c138ccb9))
* **api:** environment registry with connection URLs (CAB-1658 Phase 1) ([#1428](https://github.com/stoa-platform/stoa/issues/1428)) ([c3c5e04](https://github.com/stoa-platform/stoa/commit/c3c5e043f08f84d04b394f0a86a059e17d8fc754))
* **api:** MCP connector catalog with OAuth flow (Phase 1) ([#1356](https://github.com/stoa-platform/stoa/issues/1356)) ([5f0b201](https://github.com/stoa-platform/stoa/commit/5f0b2015c99acbd57790f078a6574648311a1b20))
* **api:** per-tenant metrics + enriched observability API (CAB-1635) ([#1368](https://github.com/stoa-platform/stoa/issues/1368)) ([18b0201](https://github.com/stoa-platform/stoa/commit/18b02018987931934a596b9df1b90866efc1b8cf))
* **api:** replace demo monitoring with OpenSearch-backed analytics ([#1358](https://github.com/stoa-platform/stoa/issues/1358)) ([cb0415e](https://github.com/stoa-platform/stoa/commit/cb0415ec21be2cf189693b812a0912b1a6cab8c7))
* **api:** seed gateway instances for multi-env platform ([#1485](https://github.com/stoa-platform/stoa/issues/1485)) ([51f0543](https://github.com/stoa-platform/stoa/commit/51f0543f1226d14b1bdbabe15eaee7ecc3385111))
* **api:** type response schemas + clean operationIds (CAB-1680) ([#1486](https://github.com/stoa-platform/stoa/issues/1486)) ([7c4b5d1](https://github.com/stoa-platform/stoa/commit/7c4b5d128d49bc50232de468117a146c67221c7d))
* **api:** wire OTel distributed tracing with per-tenant spans (CAB-1635) ([#1391](https://github.com/stoa-platform/stoa/issues/1391)) ([69be3f9](https://github.com/stoa-platform/stoa/commit/69be3f94db9126e5661d059ba99fb0b189cb17f2))
* **arena:** add OpenAI/Mistral format to LLM routing benchmark ([#1313](https://github.com/stoa-platform/stoa/issues/1313)) ([640b8d1](https://github.com/stoa-platform/stoa/commit/640b8d157f865cce6636ff1c3f01361a6ac26ea9))
* **ci:** add --all flag to heg-state queue flush ([#1315](https://github.com/stoa-platform/stoa/issues/1315)) ([99933cc](https://github.com/stoa-platform/stoa/commit/99933ccb92b64dcf199737393925ac0e569e304b))
* **ci:** add linear ticket sync to session brief pipeline ([#1482](https://github.com/stoa-platform/stoa/issues/1482)) ([3e1fa8d](https://github.com/stoa-platform/stoa/commit/3e1fa8d7148b33fedbff153d03cbb805611b7e71))
* **ci:** autonomous metrics + model analysis (CAB-1696 Phase 3) ([#1500](https://github.com/stoa-platform/stoa/issues/1500)) ([bd19e5b](https://github.com/stoa-platform/stoa/commit/bd19e5b0a37a0f4c996b8dbcaf69bb8fc7c84dde))
* **ci:** Phase 2 — coverage gate, contract testing, mocked E2E (CAB-1696) ([#1498](https://github.com/stoa-platform/stoa/issues/1498)) ([833c184](https://github.com/stoa-platform/stoa/commit/833c184bd1a1c38dae2fe34fa9dd5076905b594c))
* **ci:** queue-driven AI Factory — Linear → Council → Contabo ([#1321](https://github.com/stoa-platform/stoa/issues/1321)) ([e07434d](https://github.com/stoa-platform/stoa/commit/e07434d4752a18926550725b72db07b4354481b8))
* **gateway:** add skip_validation flag for local LLM proxy dogfood (CAB-1633) ([#1339](https://github.com/stoa-platform/stoa/issues/1339)) ([cae6670](https://github.com/stoa-platform/stoa/commit/cae6670d8b5e9a4325ed23b45cfce0ee4f8772b4))
* **gateway:** HEGEMON Runtime × STOA Gateway Integration (CAB-1636) ([#1393](https://github.com/stoa-platform/stoa/issues/1393)) ([01373b8](https://github.com/stoa-platform/stoa/commit/01373b8d36cf8bc8c0cb26d9ce5d8f639e5ffeb4))
* **gateway:** wire AI Factory through STOA Gateway LLM proxy (CAB-1633) ([#1336](https://github.com/stoa-platform/stoa/issues/1336)) ([4638d3e](https://github.com/stoa-platform/stoa/commit/4638d3ebc64a0df5fc0b50548c79cbadb761e18c))
* **hegemon:** add circuit breaker, stale cleanup, metrics push + Grafana dashboard (CAB-1642) ([#1406](https://github.com/stoa-platform/stoa/issues/1406)) ([2675477](https://github.com/stoa-platform/stoa/commit/2675477457284430b1b01ecad761b7cb7173630e))
* **hegemon:** add cost tracking + daily budget enforcement (CAB-1643) ([#1407](https://github.com/stoa-platform/stoa/issues/1407)) ([ce5029a](https://github.com/stoa-platform/stoa/commit/ce5029a1f4aad323b788bbac0923afe099ffb885))
* **hooks:** push real session traces to STOA Console (CAB-1666) ([#1455](https://github.com/stoa-platform/stoa/issues/1455)) ([33811e7](https://github.com/stoa-platform/stoa/commit/33811e71c636ce0812d001ca689fd1572e6627a1))
* LLM cost-aware routing + Console monitoring (Phases 1-3) ([#1316](https://github.com/stoa-platform/stoa/issues/1316)) ([87e0437](https://github.com/stoa-platform/stoa/commit/87e04371b3b1abfdcb8a934346571e4fee1987d3))
* **observability:** alert pipeline gap-fill — portal, LLM cost, RBAC anomaly, SLO burn-rate (CAB-1543) ([#1398](https://github.com/stoa-platform/stoa/issues/1398)) ([1147a9e](https://github.com/stoa-platform/stoa/commit/1147a9ea35286d0a736899d9344b876017428977))
* **portal:** multi-environment UI with env selector + read-only mode (CAB-1704) ([#1501](https://github.com/stoa-platform/stoa/issues/1501)) ([ebd3060](https://github.com/stoa-platform/stoa/commit/ebd30602ca0d967814788c0a617d0475a6c6d617))
* subscription OAuth2 overhaul — remove API keys, use client_credentials flow ([#1458](https://github.com/stoa-platform/stoa/issues/1458)) ([705859f](https://github.com/stoa-platform/stoa/commit/705859f81b357f955fca1fe537d701a3bc20c80c))
* **ui:** add Contracts/UAC management page (CAB-1649) ([#1424](https://github.com/stoa-platform/stoa/issues/1424)) ([708decb](https://github.com/stoa-platform/stoa/commit/708decbc267e908fc08afa069f98f4160ee78160))
* **ui:** add Credential Mappings management page (CAB-1648) ([#1411](https://github.com/stoa-platform/stoa/issues/1411)) ([ae80e14](https://github.com/stoa-platform/stoa/commit/ae80e142e87b19c522a89d3de94a8926d36ce0b1))
* **ui:** add role display names to console sidebar (CAB-1634) ([#1396](https://github.com/stoa-platform/stoa/issues/1396)) ([51e8e95](https://github.com/stoa-platform/stoa/commit/51e8e95835239acaea0592876a42d1f5435e81b9))
* **ui:** add Webhooks management page to Console (CAB-1647) ([#1408](https://github.com/stoa-platform/stoa/issues/1408)) ([18192ff](https://github.com/stoa-platform/stoa/commit/18192fff9962470d463b7c9e91ca92ddbc4331c3))
* **ui:** environment registry integration in Console + Portal (CAB-1661, CAB-1662) ([#1432](https://github.com/stoa-platform/stoa/issues/1432)) ([afca552](https://github.com/stoa-platform/stoa/commit/afca55248168ea90ee4b34a2b0557a928682b759))
* **ui:** MCP connector catalog gallery with OAuth flow (Phase 2) ([#1360](https://github.com/stoa-platform/stoa/issues/1360)) ([0107784](https://github.com/stoa-platform/stoa/commit/0107784e5ab4fb88135edb358ae36262434598d6))
* **ui:** unify MCP Servers into single tabbed page ([#1365](https://github.com/stoa-platform/stoa/issues/1365)) ([c817134](https://github.com/stoa-platform/stoa/commit/c817134df555212996641a4eb1b411c68efeb6c9))


### Bug Fixes

* **api,portal:** harden API subscription flow with OAuth2 validation ([#1466](https://github.com/stoa-platform/stoa/issues/1466)) ([94126a7](https://github.com/stoa-platform/stoa/commit/94126a7809d995e6a778077dc5d806be4b70ad2b))
* **api,ui:** fix AI Factory dashboard data quality (CAB-1666) ([#1457](https://github.com/stoa-platform/stoa/issues/1457)) ([f4864b8](https://github.com/stoa-platform/stoa/commit/f4864b8f613c80a1a1d384c385fda72e05c94ad4))
* **api,ui:** Keycloak password grant + stabilize flaky tests ([#1447](https://github.com/stoa-platform/stoa/issues/1447)) ([ee65c09](https://github.com/stoa-platform/stoa/commit/ee65c09518fe2382debdf7efc48061a796adb5a3))
* **api,ui:** point MCP proxy to stoa-gateway and handle flat response ([e354fbf](https://github.com/stoa-platform/stoa/commit/e354fbf45a0b2893d5dad96c4b4209b9b43e4889))
* **api,ui:** point MCP proxy to stoa-gateway and handle flat response ([#1351](https://github.com/stoa-platform/stoa/issues/1351)) ([e354fbf](https://github.com/stoa-platform/stoa/commit/e354fbf45a0b2893d5dad96c4b4209b9b43e4889))
* **api:** add GITLAB_PROJECT_ID to k8s ConfigMap ([#1453](https://github.com/stoa-platform/stoa/issues/1453)) ([147f517](https://github.com/stoa-platform/stoa/commit/147f51710537a4079ce7f72058efa781cbf853e0))
* **api:** add missing avg_approval_time mock in subscription stats tests ([#1390](https://github.com/stoa-platform/stoa/issues/1390)) ([9b85780](https://github.com/stoa-platform/stoa/commit/9b85780eab74cb7b270eabc2aa1b07d2e42f94ff))
* **api:** auto-reconnect Keycloak admin on stale token ([#1348](https://github.com/stoa-platform/stoa/issues/1348)) ([4fe07e0](https://github.com/stoa-platform/stoa/commit/4fe07e0c00779f45a9ad5e92059838b862975e10))
* **api:** create tenants table if missing in migration 030 ([#1362](https://github.com/stoa-platform/stoa/issues/1362)) ([fdfb1bf](https://github.com/stoa-platform/stoa/commit/fdfb1bf26a0c18871b28e7c9045b7bfa2f01a892))
* **api:** fix chat test mock_db coroutine leak ([#1354](https://github.com/stoa-platform/stoa/issues/1354)) ([b1f4576](https://github.com/stoa-platform/stoa/commit/b1f4576889fb95301dedbcda8e606f86ba30b774))
* **api:** mock session.commit as AsyncMock in traces ingest tests ([#1460](https://github.com/stoa-platform/stoa/issues/1460)) ([b38a572](https://github.com/stoa-platform/stoa/commit/b38a5722a89953a5c6d48bd95a92fdcde2ab6615))
* **api:** PII middleware was destroying Authorization header, causing global 401 ([#1328](https://github.com/stoa-platform/stoa/issues/1328)) ([4e6c283](https://github.com/stoa-platform/stoa/commit/4e6c28327278cf986f316de02a880871a0c2b75c))
* **api:** prevent duplicate personal tenants + Prometheus NetworkPolicy ([#1332](https://github.com/stoa-platform/stoa/issues/1332)) ([f8078f2](https://github.com/stoa-platform/stoa/commit/f8078f2d59602b159b089125b6e646c9f2a9957f))
* **api:** prevent duplicate personal tenants via unique index + row lock ([#1347](https://github.com/stoa-platform/stoa/issues/1347)) ([762cffd](https://github.com/stoa-platform/stoa/commit/762cffdd9becc1b78a2b2abc567659fb140b1868))
* **api:** read chat API key from platform vault (CAB-286) ([#1367](https://github.com/stoa-platform/stoa/issues/1367)) ([e8caece](https://github.com/stoa-platform/stoa/commit/e8caecec230f3cac910188fdb0e76bcdbb5374c5))
* **api:** resolve pre-existing mypy errors blocking CP API deploy ([#1463](https://github.com/stoa-platform/stoa/issues/1463)) ([47cdd29](https://github.com/stoa-platform/stoa/commit/47cdd296ca9edf51b921bf0c31ab6908d9fc9e00))
* **api:** set environment on app create (CAB-1667) ([#1448](https://github.com/stoa-platform/stoa/issues/1448)) ([1754ea7](https://github.com/stoa-platform/stoa/commit/1754ea726a17665028cf18eef2919ca31f26cf54))
* **api:** support KEYCLOAK_ADMIN_PASSWORD env var fallback ([#1444](https://github.com/stoa-platform/stoa/issues/1444)) ([add2c97](https://github.com/stoa-platform/stoa/commit/add2c974313f43130daef0c3424388af69989ee5))
* **api:** update deployment flags in GitLab on deploy ([#1454](https://github.com/stoa-platform/stoa/issues/1454)) ([d20a7e8](https://github.com/stoa-platform/stoa/commit/d20a7e8dfb6e33190ebee497599b0b4350bc6917))
* **api:** use CAST() for jsonb in migration 057 ([#1491](https://github.com/stoa-platform/stoa/issues/1491)) ([e17dcc6](https://github.com/stoa-platform/stoa/commit/e17dcc61c6b1398c1f3c0b6d107f347ea470de45))
* **api:** use full revision slug in migration 057 ([#1488](https://github.com/stoa-platform/stoa/issues/1488)) ([81ecce3](https://github.com/stoa-platform/stoa/commit/81ecce36dbe380f7164e638cb9558b1630b4620d))
* **api:** use internal ArgoCD URL and add NetworkPolicies ([#1456](https://github.com/stoa-platform/stoa/issues/1456)) ([1026e18](https://github.com/stoa-platform/stoa/commit/1026e1858a68c380e958a01cca343c473581b1e4))
* **api:** use static ArgoCD API token for platform status ([#1459](https://github.com/stoa-platform/stoa/issues/1459)) ([9ec2bfb](https://github.com/stoa-platform/stoa/commit/9ec2bfb5b6d295ab027f13511b857ced1f2b9808))
* **api:** use user.id instead of user.sub in chat router ([#1359](https://github.com/stoa-platform/stoa/issues/1359)) ([397cc8d](https://github.com/stoa-platform/stoa/commit/397cc8d9d7de02077bf8141d83bf7606267434d8))
* **arena:** route LLM benchmark to mock backend ([#1317](https://github.com/stoa-platform/stoa/issues/1317)) ([aa66668](https://github.com/stoa-platform/stoa/commit/aa66668b3b1cfd89cbdf81f1329b50707aa07357))
* **ci:** harden Verify Signed Commits for edge cases (CAB-1676) ([#1481](https://github.com/stoa-platform/stoa/issues/1481)) ([4231efe](https://github.com/stoa-platform/stoa/commit/4231efe1f960c6a97fd14523873ee2408d979d81))
* **ci:** hide docs from release changelog, reduce overflow risk ([#1471](https://github.com/stoa-platform/stoa/issues/1471)) ([b1272f1](https://github.com/stoa-platform/stoa/commit/b1272f124af847d8fc8e57fdf6c10c38a7a21271))
* **ci:** patch staging ingress for portal and console (CAB-1601) ([#1311](https://github.com/stoa-platform/stoa/issues/1311)) ([fb80fa3](https://github.com/stoa-platform/stoa/commit/fb80fa3ae4aec50a024c8fc46282bf315c52962a))
* **ci:** remove mcp-gateway from docker matrix and fix SBOM upload ([#1314](https://github.com/stoa-platform/stoa/issues/1314)) ([eaaceb4](https://github.com/stoa-platform/stoa/commit/eaaceb49f379843a575cbbc1a557c593dd0eefb6))
* **ci:** remove package-name to fix Release Please component mismatch ([#1312](https://github.com/stoa-platform/stoa/issues/1312)) ([5d19849](https://github.com/stoa-platform/stoa/commit/5d198495e2ed3029535000ab48aad8d0ef6c0c10))
* **ci:** silence 4 noisy CI workflows spamming notifications ([#1467](https://github.com/stoa-platform/stoa/issues/1467)) ([45383c3](https://github.com/stoa-platform/stoa/commit/45383c3b2e492107df18c5357e70aa427933ea53))
* **ci:** use GITHUB_API overflow handler for release-please ([#1468](https://github.com/stoa-platform/stoa/issues/1468)) ([29eeda9](https://github.com/stoa-platform/stoa/commit/29eeda9f82c6db7da64701f80a8fde13ca875eb9))
* **ci:** use ubuntu-latest for CP API CI (CAB-1668) ([#1450](https://github.com/stoa-platform/stoa/issues/1450)) ([b00e696](https://github.com/stoa-platform/stoa/commit/b00e6966b8c7a60ec3a1b95f9ebecf12cb0942e7))
* **gateway:** correct CP API URL and curl flags in stoa-dogfood verify (CAB-1633) ([#1345](https://github.com/stoa-platform/stoa/issues/1345)) ([f270c9e](https://github.com/stoa-platform/stoa/commit/f270c9ea2157cdf1bb7bb6459ef7f80074b47d44))
* **gateway:** use internal Keycloak URL for OIDC token endpoint (CAB-1690) ([#1492](https://github.com/stoa-platform/stoa/issues/1492)) ([7781e7a](https://github.com/stoa-platform/stoa/commit/7781e7a7848be9da0b3fe717e0e0d22dbe365873))
* **portal:** align Application types with backend snake_case API ([#1350](https://github.com/stoa-platform/stoa/issues/1350)) ([9dd37c5](https://github.com/stoa-platform/stoa/commit/9dd37c5e467708339cb627ede49d5f108c1ecf26))
* **portal:** fix i18n labels and null credentials display ([#1440](https://github.com/stoa-platform/stoa/issues/1440)) ([09f40c0](https://github.com/stoa-platform/stoa/commit/09f40c0dd91130cfd2148b6247810d7f093f67ab))
* **portal:** prevent AuthContext infinite loop on login ([#1349](https://github.com/stoa-platform/stoa/issues/1349)) ([1e58931](https://github.com/stoa-platform/stoa/commit/1e589313080bee770acec7b7422bced8e38ce5ae))
* **portal:** register i18n namespace for workspace page (CAB-1626) ([#1325](https://github.com/stoa-platform/stoa/issues/1325)) ([4a976b0](https://github.com/stoa-platform/stoa/commit/4a976b04106f9b9a5c2a0ae2a7b74f87a083f527))
* **portal:** remove API key from subscribe flow, use OAuth2 only ([#1465](https://github.com/stoa-platform/stoa/issues/1465)) ([b23a820](https://github.com/stoa-platform/stoa/commit/b23a820999520735947ef39faced1df215c9ba91))
* **portal:** skeleton loaders stuck on 401 errors (CAB-1630) ([#1322](https://github.com/stoa-platform/stoa/issues/1322)) ([ac6d12b](https://github.com/stoa-platform/stoa/commit/ac6d12bcf870bc7f027da3c5e166dbbe9291b274))
* **portal:** update stale /tools links to /servers ([#1437](https://github.com/stoa-platform/stoa/issues/1437)) ([cdabf16](https://github.com/stoa-platform/stoa/commit/cdabf166f1f8f86e93103d07f92aa4add30b7a72))
* **ui,portal:** resolve React version conflict from shared/ peer deps ([#1477](https://github.com/stoa-platform/stoa/issues/1477)) ([32d3f58](https://github.com/stoa-platform/stoa/commit/32d3f58d480668a805721f9d6b2c1d21382fd662))
* **ui:** add ErrorBoundary to Console for blank page protection (CAB-1625) ([#1330](https://github.com/stoa-platform/stoa/issues/1330)) ([2e0a885](https://github.com/stoa-platform/stoa/commit/2e0a8855bad6c63579933e300d56d5ab384fd231))
* **ui:** auto-select tenant for cpi-admin chat ([#1362](https://github.com/stoa-platform/stoa/issues/1362)) ([#1364](https://github.com/stoa-platform/stoa/issues/1364)) ([c0a50f8](https://github.com/stoa-platform/stoa/commit/c0a50f8933a1b68112f9160b44d2c62db5136e73))
* **ui:** breadcrumb shows correct page names instead of 'Details' (CAB-1628) ([#1323](https://github.com/stoa-platform/stoa/issues/1323)) ([87b6a94](https://github.com/stoa-platform/stoa/commit/87b6a9471ad4058c0681d7197217db9a11386332))
* **ui:** normalize CRLF in chat SSE parser (CAB-286) ([#1361](https://github.com/stoa-platform/stoa/issues/1361)) ([0b94e43](https://github.com/stoa-platform/stoa/commit/0b94e439e1901948574f7030db3cf00d99a56ae7))
* **ui:** redesign Gateway Registry with environment tabs ([#1495](https://github.com/stoa-platform/stoa/issues/1495)) ([f2d610c](https://github.com/stoa-platform/stoa/commit/f2d610ca373a3c0342db89f295cc1d315435c03a))
* **ui:** replace raw HTTP status codes with user-friendly error messages (CAB-1629) ([#1326](https://github.com/stoa-platform/stoa/issues/1326)) ([08a93dd](https://github.com/stoa-platform/stoa/commit/08a93ddcadb6b97ff7c45a1befb167be9531d4f2))
* **ui:** stabilize flaky ProxyOwner test on CI runner ([#1446](https://github.com/stoa-platform/stoa/issues/1446)) ([77e3273](https://github.com/stoa-platform/stoa/commit/77e327339a7dfea747813838356c9e77e497cf92))
* **ui:** use selected tenant for chat instead of Keycloak claim ([#1357](https://github.com/stoa-platform/stoa/issues/1357)) ([1bf0b8b](https://github.com/stoa-platform/stoa/commit/1bf0b8be3fe171be93cf80a7ccf10b70bc823935))

## [2.2.0](https://github.com/stoa-platform/stoa/compare/v2.1.0...v2.2.0) (2026-03-01)


### Features

* **api,ai-ops:** chat docs search tool + n8n v3 workflow consolidation ([#912](https://github.com/stoa-platform/stoa/issues/912)) ([7b94c7f](https://github.com/stoa-platform/stoa/commit/7b94c7ff0a18bb5a3988d312a0445a30e56c3b0c))
* **api,gateway,ui:** self-diagnostic engine + hop detection (CAB-1316) ([#906](https://github.com/stoa-platform/stoa/issues/906)) ([e2ebe35](https://github.com/stoa-platform/stoa/commit/e2ebe358a7597173771b537ff1ece8c50416ab71))
* **api,gateway:** add Kafka policy propagation events (CAB-1347) ([#1032](https://github.com/stoa-platform/stoa/issues/1032)) ([f6ff176](https://github.com/stoa-platform/stoa/commit/f6ff1768b693c3a92c30e8ac5f60254659cd1c6c))
* **api,gateway:** credential mapping — API + gateway integration (CAB-1432) ([#899](https://github.com/stoa-platform/stoa/issues/899)) ([a4087ea](https://github.com/stoa-platform/stoa/commit/a4087eab0ccb646ea37dd8a4805dbd4a0a887dc0))
* **api,portal:** add onboarding funnel analytics + dashboard (CAB-1325 Phase 3) ([#732](https://github.com/stoa-platform/stoa/issues/732)) ([5dccc97](https://github.com/stoa-platform/stoa/commit/5dccc9742d392066b21121b28b6518af822b9fbf))
* **api,ui,portal:** add execution view with error taxonomy dashboard (CAB-1318) ([#762](https://github.com/stoa-platform/stoa/issues/762)) ([c868e00](https://github.com/stoa-platform/stoa/commit/c868e007a60ef87ac20d33d802978c4f81b2c167))
* **api,ui:** add audience governance admin UI (CAB-1323) ([#719](https://github.com/stoa-platform/stoa/issues/719)) ([b610a13](https://github.com/stoa-platform/stoa/commit/b610a13f59e3b10c00b982158dcbae05920f9654))
* **api:** add AWS API Gateway adapter (CAB-1427) ([#855](https://github.com/stoa-platform/stoa/issues/855)) ([b34cb98](https://github.com/stoa-platform/stoa/commit/b34cb98e1d9a0601a1c1af9696b1ed695e659be9))
* **api:** add Azure APIM adapter (CAB-1428) ([#873](https://github.com/stoa-platform/stoa/issues/873)) ([f4db265](https://github.com/stoa-platform/stoa/commit/f4db2654c564267b90944429d1476d0c5cfcc92b))
* **api:** add billing consumer + CRUD endpoints (CAB-1458) ([#1005](https://github.com/stoa-platform/stoa/issues/1005)) ([0ab6de4](https://github.com/stoa-platform/stoa/commit/0ab6de422da3f9d1450650e9bd1aaf88259e1801))
* **api:** add billing models + budget check endpoint (CAB-1457) ([#1000](https://github.com/stoa-platform/stoa/issues/1000)) ([b622cb5](https://github.com/stoa-platform/stoa/commit/b622cb5c8307d3544e03d4b14111c31217cbc8ae))
* **api:** add cache token columns to usage metering (CAB-1601) ([#1303](https://github.com/stoa-platform/stoa/issues/1303)) ([681a7d9](https://github.com/stoa-platform/stoa/commit/681a7d9f539857755e8f178754b6fbe2256f4a3e))
* **api:** add Chat Agent backend with Anthropic streaming (CAB-286) ([#889](https://github.com/stoa-platform/stoa/issues/889)) ([9112662](https://github.com/stoa-platform/stoa/commit/91126623969f201f36ad2ff1e22fec2e26bba4cf))
* **api:** add chat agent tool injection with agentic loop (CAB-287) ([#894](https://github.com/stoa-platform/stoa/issues/894)) ([676b5f0](https://github.com/stoa-platform/stoa/commit/676b5f071b2b82079f120f55d615be63689f5f19))
* **api:** add chat conversation history + GDPR purge (CAB-289) ([#930](https://github.com/stoa-platform/stoa/issues/930)) ([d39b871](https://github.com/stoa-platform/stoa/commit/d39b871ea43638e202a969d615d4cb4e4cd587d4))
* **api:** add contract lifecycle management (CAB-1335) ([#1148](https://github.com/stoa-platform/stoa/issues/1148)) ([92dd37b](https://github.com/stoa-platform/stoa/commit/92dd37b0107114bd3444887669fe2e0cad4f8bd3))
* **api:** add data governance endpoints (CAB-1324) ([#1026](https://github.com/stoa-platform/stoa/issues/1026)) ([77d47fc](https://github.com/stoa-platform/stoa/commit/77d47fcc76407c0cc04e900ca5a76afaa5c17af7))
* **api:** add demo tenant automation (CAB-1304) ([#1052](https://github.com/stoa-platform/stoa/issues/1052)) ([656983c](https://github.com/stoa-platform/stoa/commit/656983c3d0b52229990309100dd037bd1a31a22e))
* **api:** add docs search endpoint with Algolia + llms.txt boost (CAB-1327) ([#910](https://github.com/stoa-platform/stoa/issues/910)) ([d13d5d9](https://github.com/stoa-platform/stoa/commit/d13d5d9747ec9047ce38a589f9b529a5d3937b2a))
* **api:** add docs semantic search with embedding pipeline (CAB-1327) ([#923](https://github.com/stoa-platform/stoa/issues/923)) ([5cc5512](https://github.com/stoa-platform/stoa/commit/5cc5512721bf33d2ce14a3b340fdfa1be331c1d6))
* **api:** add dynamic MCP tool generation from UAC contracts (CAB-605) ([#937](https://github.com/stoa-platform/stoa/issues/937)) ([ff3134f](https://github.com/stoa-platform/stoa/commit/ff3134fcadf10b77683357c88c15a9bbef8df6ea))
* **api:** add LLM budget service + provider config API (CAB-1491) ([#1126](https://github.com/stoa-platform/stoa/issues/1126)) ([c81700e](https://github.com/stoa-platform/stoa/commit/c81700e0ac8e009a0099a660d7cf3daeebdc0fce))
* **api:** add PII masking middleware + admin endpoints (CAB-430) ([#1024](https://github.com/stoa-platform/stoa/issues/1024)) ([be8063f](https://github.com/stoa-platform/stoa/commit/be8063fa0b14256049a8027e2d58b822e13c0633))
* **api:** add SCIM↔Gateway reconciliation service (CAB-1484) ([#1131](https://github.com/stoa-platform/stoa/issues/1131)) ([384e42a](https://github.com/stoa-platform/stoa/commit/384e42ac8c2e1cee8972331148cfe0d967f3eb6c))
* **api:** add security posture scanner service (CAB-1461 P1) ([#1093](https://github.com/stoa-platform/stoa/issues/1093)) ([cd769e0](https://github.com/stoa-platform/stoa/commit/cd769e0b0dfcf98c4e81ecb34e68a99b449c0b02))
* **api:** add self-service signup service (CAB-1541) ([#1190](https://github.com/stoa-platform/stoa/issues/1190)) ([2827a69](https://github.com/stoa-platform/stoa/commit/2827a695a2b8258b0959368554a17e3b1bb84204))
* **api:** add self-service TTL extension endpoint (CAB-86) ([#780](https://github.com/stoa-platform/stoa/issues/780)) ([da3f27c](https://github.com/stoa-platform/stoa/commit/da3f27ca8a2fb9846041c2d8cd5918dc987d85dd))
* **api:** add system info endpoint with edition/licensing model (CAB-1311) ([#1157](https://github.com/stoa-platform/stoa/issues/1157)) ([6610975](https://github.com/stoa-platform/stoa/commit/6610975a7d4221507dfdd6cd7871993569aaa8de))
* **api:** add tenant export endpoint for DR (CAB-1474) ([#1152](https://github.com/stoa-platform/stoa/issues/1152)) ([dcf80c9](https://github.com/stoa-platform/stoa/commit/dcf80c9450bd4e938619e52c5b67b5335495d3e4))
* **api:** add tenant import/restore endpoint (CAB-1474 P2) ([#1155](https://github.com/stoa-platform/stoa/issues/1155)) ([acd27b3](https://github.com/stoa-platform/stoa/commit/acd27b3ded331da67f72b6406aa229673d6f94fc))
* **api:** add tenant usage limits and rate limiting (CAB-1549) ([#1213](https://github.com/stoa-platform/stoa/issues/1213)) ([74718c4](https://github.com/stoa-platform/stoa/commit/74718c4b2ae61f81a57b85a14e8725af97da091a))
* **api:** add trial limits enforcement (CAB-1549) ([#1219](https://github.com/stoa-platform/stoa/issues/1219)) ([7023fc6](https://github.com/stoa-platform/stoa/commit/7023fc6f877b482b342c1f69cad266dfef14652e))
* **api:** add UAC → OpenAPI reverse transform + round-trip tests (CAB-1349) ([#1147](https://github.com/stoa-platform/stoa/issues/1147)) ([bd836b6](https://github.com/stoa-platform/stoa/commit/bd836b65e9edce8d637dd2c1612f4ebb97a60cc8))
* **api:** add UAC v1.0 JSON Schema + validator library (CAB-1350) ([#1146](https://github.com/stoa-platform/stoa/issues/1146)) ([0b5436c](https://github.com/stoa-platform/stoa/commit/0b5436c1cea05694e34fe056ca0eeb308829a457))
* **api:** add usage metering pipeline (CAB-1334) ([#991](https://github.com/stoa-platform/stoa/issues/991)) ([4a05e8f](https://github.com/stoa-platform/stoa/commit/4a05e8f79905a13b8c283d9eb2753b4af3ca9b15))
* **api:** chat token metering + budget enforcement (CAB-288) ([#915](https://github.com/stoa-platform/stoa/issues/915)) ([5ed4ccb](https://github.com/stoa-platform/stoa/commit/5ed4ccbaec01231e83a6913902100cf8e3b19554))
* **api:** deploy log streaming + SSE event fan-out (CAB-1420) ([#850](https://github.com/stoa-platform/stoa/issues/850)) ([58d765f](https://github.com/stoa-platform/stoa/commit/58d765f2f41cf1a517ce72cc64dcb5a883fbc2bb))
* **api:** deployment notification service — Kafka → Slack (CAB-1413) ([#814](https://github.com/stoa-platform/stoa/issues/814)) ([edf91d1](https://github.com/stoa-platform/stoa/commit/edf91d1c8f012293750336ecf3f0eed88026dda3))
* **api:** enhance Apigee adapter with app support (CAB-1426) ([#879](https://github.com/stoa-platform/stoa/issues/879)) ([2ba5ce1](https://github.com/stoa-platform/stoa/commit/2ba5ce1e080246ab39e3474a73e172da2d4a8960))
* **api:** PG audit trail with dual-write (CAB-1475) ([#1094](https://github.com/stoa-platform/stoa/issues/1094)) ([e25301a](https://github.com/stoa-platform/stoa/commit/e25301acbead59d2003eb60ea69b8be2b3b4d5ad))
* **api:** replace 20 TODO stubs with real implementations (CAB-1381) ([#718](https://github.com/stoa-platform/stoa/issues/718)) ([7baf893](https://github.com/stoa-platform/stoa/commit/7baf89388944753c88e6c243ba417377f11bdea1))
* **api:** seed Chat Completions API and 2 subscription plans (CAB-1616) ([#1272](https://github.com/stoa-platform/stoa/issues/1272)) ([873cd65](https://github.com/stoa-platform/stoa/commit/873cd65ee6560f2648fddf85a8297e492f32c718))
* **api:** stoa.yaml spec model + deployment event producer (CAB-1410) ([#808](https://github.com/stoa-platform/stoa/issues/808)) ([f3234e3](https://github.com/stoa-platform/stoa/commit/f3234e345599105e6013598086d903ebe1c804a3))
* **api:** wire UAC gateway dispatch in enable_binding (Gap [#1](https://github.com/stoa-platform/stoa/issues/1)) ([#802](https://github.com/stoa-platform/stoa/issues/802)) ([467e5f2](https://github.com/stoa-platform/stoa/commit/467e5f2931a071a3032ab6e721c7761cc0ff8058))
* **arena:** Gateway Arena v2 — Enterprise AI-Native Benchmark ([#770](https://github.com/stoa-platform/stoa/issues/770)) ([2c7d1a3](https://github.com/stoa-platform/stoa/commit/2c7d1a38b5987e80e70789de2cbb418afae38cb6))
* **arena:** Gravitee 4.8 MCP + Kong 3.9.1 + multi-protocol benchmark ([#779](https://github.com/stoa-platform/stoa/issues/779)) ([3da43ad](https://github.com/stoa-platform/stoa/commit/3da43addcc402fff89e1238c42adfff98ff96795))
* **auth:** add SCIM→Roles protocol mapper + DCR onboarding API (CAB-1483) ([#1113](https://github.com/stoa-platform/stoa/issues/1113)) ([9a8c1ca](https://github.com/stoa-platform/stoa/commit/9a8c1ca2d17680d9e7e29ae2e4574a65030b5188))
* Boris audit + competitive watch 3-level veille ([#1019](https://github.com/stoa-platform/stoa/issues/1019)) ([3eb9738](https://github.com/stoa-platform/stoa/commit/3eb973815e288cf5499be550cb4541bd8efddab2))
* **ci:** /stoa slash command, access tiers, progress streaming (CAB-1398) ([#795](https://github.com/stoa-platform/stoa/issues/795)) ([25e2b82](https://github.com/stoa-platform/stoa/commit/25e2b822713480dd6e90a15ab52ce0bda2bf0923))
* **ci:** add n8n blog publish workflow for Google Indexing (CAB-1460) ([#1053](https://github.com/stoa-platform/stoa/issues/1053)) ([fc3c774](https://github.com/stoa-platform/stoa/commit/fc3c774f04b23c5bf7a72f3d02dd091cadd078ec))
* **ci:** add performance regression gate for gateway PRs (CAB-1490) ([#1121](https://github.com/stoa-platform/stoa/issues/1121)) ([0af0865](https://github.com/stoa-platform/stoa/commit/0af086593fc49aa2c5f183ab4ca6e4e0066bb16e))
* **ci:** add PR Hygiene pipeline with Slack close button (CAB-1433) ([#916](https://github.com/stoa-platform/stoa/issues/916)) ([c8d1509](https://github.com/stoa-platform/stoa/commit/c8d15094934b035237803bc5a2b0390a13b0ba54))
* **ci:** add priority FIFO queue to HEGEMON dispatch ([#1277](https://github.com/stoa-platform/stoa/issues/1277)) ([527c628](https://github.com/stoa-platform/stoa/commit/527c6284baba8411c672439c68893968757718b0))
* **ci:** add progressive permission allowlist hooks (CAB-1481) ([940fb06](https://github.com/stoa-platform/stoa/commit/940fb0628b9f2b333f9f647944d264f2fc078e7e))
* **ci:** add Slack Bot API threading to AI Factory notifications ([#775](https://github.com/stoa-platform/stoa/issues/775)) ([4573775](https://github.com/stoa-platform/stoa/commit/45737754ade8757ca5f790643db5c7ae38c15125))
* **ci:** add Slack reminders for pending autopilot approvals ([#1086](https://github.com/stoa-platform/stoa/issues/1086)) ([217b2e5](https://github.com/stoa-platform/stoa/commit/217b2e5da75e41e09f51f62bde0437bfe3d34a11))
* **ci:** add Slack threading + reactions to AI Factory notifications (CAB-1398) ([#781](https://github.com/stoa-platform/stoa/issues/781)) ([38b171a](https://github.com/stoa-platform/stoa/commit/38b171a425d3de560493d26ff4830bf58f5fc3f2))
* **ci:** AI Factory Phase 2+3 — alerting rules, afternoon scan, docs fix (CAB-1386) ([#750](https://github.com/stoa-platform/stoa/issues/750)) ([31d812d](https://github.com/stoa-platform/stoa/commit/31d812db07e2a898336e4a8957b09037a734f4d1))
* **ci:** AI Factory Pushgateway observability + Grafana dashboard (CAB-1386) ([#747](https://github.com/stoa-platform/stoa/issues/747)) ([b367457](https://github.com/stoa-platform/stoa/commit/b367457f1c27d3fc8efb8014afb90379f087e700))
* **ci:** automated staging pipeline & parity tooling (CAB-1303) ([#908](https://github.com/stoa-platform/stoa/issues/908)) ([cec3a26](https://github.com/stoa-platform/stoa/commit/cec3a2652b26d50afdd1f9151af7f955c9aa040a))
* **ci:** enrich AI Factory notifications with metrics (CAB-1377) ([#720](https://github.com/stoa-platform/stoa/issues/720)) ([eade296](https://github.com/stoa-platform/stoa/commit/eade296fc0a7018c58b3911cc390280660a2dbd8))
* **ci:** HEGEMON Phase 2 — agent service + Slack + PocketBase (CAB-1514) ([#1119](https://github.com/stoa-platform/stoa/issues/1119)) ([c65d481](https://github.com/stoa-platform/stoa/commit/c65d48194088445e57a393c4f8747d69b491d353))
* **ci:** HEGEMON Runtime VPS provisioning + cost analysis (CAB-1514 P1) ([#1118](https://github.com/stoa-platform/stoa/issues/1118)) ([24c4542](https://github.com/stoa-platform/stoa/commit/24c4542736d9c3c8142ce9624cadd4b1b41389d4))
* **ci:** stoa-parallel v2 PocketBase state (CAB-1513) ([#1114](https://github.com/stoa-platform/stoa/issues/1114)) ([b60f9e1](https://github.com/stoa-platform/stoa/commit/b60f9e18f2b9a4466fb768fc4705c62008d5cafb))
* **ci:** upgrade L1 veille to accumulation mode ([#1033](https://github.com/stoa-platform/stoa/issues/1033)) ([7b0a24e](https://github.com/stoa-platform/stoa/commit/7b0a24e46db5449cef8bd45e4d43b88714c3bd2e))
* **ci:** wire PocketBase state push into 8 claude-* workflows (CAB-1482 P4) ([#1110](https://github.com/stoa-platform/stoa/issues/1110)) ([b6429ca](https://github.com/stoa-platform/stoa/commit/b6429ca9e64450a7b4bd43c901e449d292ac4d76))
* community launch preparation (CAB-1326) ([#1048](https://github.com/stoa-platform/stoa/issues/1048)) ([398fb33](https://github.com/stoa-platform/stoa/commit/398fb332d1af796523b6adc6540ee090e6f45ff1))
* dashboard components, analytics pages & Keycloak 26.5.3 upgrade ([#1080](https://github.com/stoa-platform/stoa/issues/1080)) ([6e0f383](https://github.com/stoa-platform/stoa/commit/6e0f3838fc52c4be068a869370ff901a4a981d0c))
* **demo:** add Citadelle + Middle-Earth Banking demo scenarios (CAB-1329) ([#902](https://github.com/stoa-platform/stoa/issues/902)) ([5ca8b1a](https://github.com/stoa-platform/stoa/commit/5ca8b1a3b99556f6d47ff8276ebae5c07b7205e7))
* **docs:** add verification matrix and Helm post-upgrade notes (CAB-1622) ([#1281](https://github.com/stoa-platform/stoa/issues/1281)) ([6fa8b0b](https://github.com/stoa-platform/stoa/commit/6fa8b0b4331efdaf65db7d73e2d665bac1503c64))
* **gateway,api:** self-diagnostic engine with auto-RCA + hop detection (CAB-1316) ([#981](https://github.com/stoa-platform/stoa/issues/981)) ([84ff0e6](https://github.com/stoa-platform/stoa/commit/84ff0e6c7a33342f595995aa41ccb8e4a8021fec))
* **gateway:** add --verify and --hegemon to stoa-dogfood (CAB-1601) ([#1305](https://github.com/stoa-platform/stoa/issues/1305)) ([672427c](https://github.com/stoa-platform/stoa/commit/672427c4f6a24ddd7f440432c53eb514c50312be))
* **gateway:** add Anthropic cache token tracking (CAB-1601) ([#1292](https://github.com/stoa-platform/stoa/issues/1292)) ([0679a90](https://github.com/stoa-platform/stoa/commit/0679a9043dcc973a17a91a4a829842ac271aa696))
* **gateway:** add arena observability — metrics, OpenSearch export, PV (CAB-1558) ([#1231](https://github.com/stoa-platform/stoa/issues/1231)) ([4c51604](https://github.com/stoa-platform/stoa/commit/4c516048ed598bc4ca61f96c9a72498a6e76e97e))
* **gateway:** add bench OpenSearch + LLM dim (CAB-1601) ([#1242](https://github.com/stoa-platform/stoa/issues/1242)) ([b1f3d8f](https://github.com/stoa-platform/stoa/commit/b1f3d8f343a5ee4dbe11b1c87fdf6e49eb5dd55e))
* **gateway:** add DPoP cnf.jkt token-to-proof binding (CAB-1605) ([#1237](https://github.com/stoa-platform/stoa/issues/1237)) ([eba20fa](https://github.com/stoa-platform/stoa/commit/eba20faeb3afb7e613eb3a8a08b1689b13797022))
* **gateway:** add lazy MCP discovery with cache-first pattern (CAB-1552) ([#1209](https://github.com/stoa-platform/stoa/issues/1209)) ([bbd21b0](https://github.com/stoa-platform/stoa/commit/bbd21b0ae8ac95890e5713261834aa965f3a3217))
* **gateway:** add LLM API proxy for STOA dogfood (CAB-1568) ([#1205](https://github.com/stoa-platform/stoa/issues/1205)) ([0920302](https://github.com/stoa-platform/stoa/commit/09203021fe3418cd3f471bc680f73791d11c1d1b))
* **gateway:** add LLM contract types for UAC (CAB-709) ([#895](https://github.com/stoa-platform/stoa/issues/895)) ([416e9bb](https://github.com/stoa-platform/stoa/commit/416e9bb79669605f4054f6dde03e9e65beda983a))
* **gateway:** add LLM token tracking Grafana dashboard (CAB-1617) ([#1273](https://github.com/stoa-platform/stoa/issues/1273)) ([ca0f6dd](https://github.com/stoa-platform/stoa/commit/ca0f6dd2dc8a4dcfae8a7248885947b4e47aff7c))
* **gateway:** add MCP spec compliance methods (CAB-1472) ([#1077](https://github.com/stoa-platform/stoa/issues/1077)) ([07edc50](https://github.com/stoa-platform/stoa/commit/07edc509cd2e919d85d82d74450a89c2e8ed275f))
* **gateway:** add metering enrichment + budget enforcement (CAB-1456) ([#998](https://github.com/stoa-platform/stoa/issues/998)) ([7b662e1](https://github.com/stoa-platform/stoa/commit/7b662e154057390d9f31635eebec2884e2553fbc))
* **gateway:** add Mistral co-processor with multi-provider LLM proxy (CAB-1601) ([#1247](https://github.com/stoa-platform/stoa/issues/1247)) ([7778bed](https://github.com/stoa-platform/stoa/commit/7778bed21ad20889a728f2a268c634551061c8c9))
* **gateway:** add prompt cache endpoints + MCP tools (CAB-1123) ([#878](https://github.com/stoa-platform/stoa/issues/878)) ([fd3ac23](https://github.com/stoa-platform/stoa/commit/fd3ac237cb0d0a1fbb8a004eccb2566c11075d56))
* **gateway:** add proxy hardening with CB + retry for OAuth & CP calls (CAB-1542) ([#1208](https://github.com/stoa-platform/stoa/issues/1208)) ([11a5ab0](https://github.com/stoa-platform/stoa/commit/11a5ab021d9c8b0827a636c346c48ccabe497dfe))
* **gateway:** add RFC 7592 DCR management endpoints (CAB-1606) ([#1239](https://github.com/stoa-platform/stoa/issues/1239)) ([e9a85c6](https://github.com/stoa-platform/stoa/commit/e9a85c6d764c2bd6a54bfbadb3080295e7c81a45))
* **gateway:** add sender-constraint middleware (CAB-1607) ([#1248](https://github.com/stoa-platform/stoa/issues/1248)) ([2fcd9c2](https://github.com/stoa-platform/stoa/commit/2fcd9c2b5f0f7fe9c65729cfa08260a1235f4616))
* **gateway:** add skills CRUD + circuit breaker health tracking (CAB-1551) ([#1199](https://github.com/stoa-platform/stoa/issues/1199)) ([46ee849](https://github.com/stoa-platform/stoa/commit/46ee849aa94451202f813b797b7bac687ce7ed25))
* **gateway:** add skills system, proxy hardening & auto-RCA (CAB-1542) ([#1189](https://github.com/stoa-platform/stoa/issues/1189)) ([63d3604](https://github.com/stoa-platform/stoa/commit/63d36048e38ed8fdb32166fb6b58ae7cf62a2e1a))
* **gateway:** add token budget management (CAB-1337 Phase 2) ([#813](https://github.com/stoa-platform/stoa/issues/813)) ([bf9c1be](https://github.com/stoa-platform/stoa/commit/bf9c1beab399a8d0e5f1822e4f041e6251de51a6))
* **gateway:** add tool schema validation at registration (CAB-1551) ([#1223](https://github.com/stoa-platform/stoa/issues/1223)) ([2236019](https://github.com/stoa-platform/stoa/commit/2236019d3c52fba89b49e4a7c1eeb3d2e7a623c0))
* **gateway:** add W3C trace context middleware (CAB-1455) ([#1143](https://github.com/stoa-platform/stoa/issues/1143)) ([e1313a4](https://github.com/stoa-platform/stoa/commit/e1313a438b0be2ca01f38ad4a89d13e65668c113))
* **gateway:** Azure OpenAI multi-namespace subscription routing (CAB-1610) ([#1255](https://github.com/stoa-platform/stoa/issues/1255)) ([c1956b5](https://github.com/stoa-platform/stoa/commit/c1956b53494eab4b336bfd0dd970538d7d274a17))
* **gateway:** bump MCP protocol to 2025-11-25 + add handler tests (CAB-1472) ([#1104](https://github.com/stoa-platform/stoa/issues/1104)) ([5cd3b20](https://github.com/stoa-platform/stoa/commit/5cd3b20cc952476185ae53f444cab91d7784b76c))
* **gateway:** complete skill context injection into tool calls (CAB-1365) ([#721](https://github.com/stoa-platform/stoa/issues/721)) ([91c1acb](https://github.com/stoa-platform/stoa/commit/91c1acbdb63b7ca3e018f02a1dbbe965ed03ea5d))
* **gateway:** content filtering guardrail V2 Phase 1 (CAB-1337) ([#809](https://github.com/stoa-platform/stoa/issues/809)) ([f5474eb](https://github.com/stoa-platform/stoa/commit/f5474eb90fd7caa48eeca95d38ebb81375fd3b7c))
* **gateway:** deploy progress telemetry — structured events (CAB-1421) ([#852](https://github.com/stoa-platform/stoa/issues/852)) ([5e1349b](https://github.com/stoa-platform/stoa/commit/5e1349bea94dc7e32a992b90c75964eead7903df))
* **gateway:** GuardrailPolicy CRD — per-tenant guardrail engine (CAB-1337 Phase 3) ([#825](https://github.com/stoa-platform/stoa/issues/825)) ([5580655](https://github.com/stoa-platform/stoa/commit/55806556e8f534d0ad23ef2fe13981365258c3c0))
* **gateway:** implement shadow capture + federation polish (CAB-1380) ([#713](https://github.com/stoa-platform/stoa/issues/713)) ([e964e97](https://github.com/stoa-platform/stoa/commit/e964e97a2a390eb51268acadfa07837f341d66be))
* **gateway:** LLM provider router + cost tracking (CAB-1487) ([#1125](https://github.com/stoa-platform/stoa/issues/1125)) ([2d50eb8](https://github.com/stoa-platform/stoa/commit/2d50eb83227ec767f44d603c4cb30e139d9e22d5))
* **gateway:** MCP hot-reload — push tools/list_changed on CRD mutations (CAB-1330) ([#727](https://github.com/stoa-platform/stoa/issues/727)) ([c3831a6](https://github.com/stoa-platform/stoa/commit/c3831a6812fb2e00ce5bd9f9f1790091a94a1823))
* **gateway:** MCP resources, prompts, completion REST endpoints (CAB-1472) ([ab2255b](https://github.com/stoa-platform/stoa/commit/ab2255b2c930a88b07bedc37b3b30cbdf0c3dfa7))
* **gateway:** mcp spec parity — prompts, logging, resources/read + 16 conformance tests (CAB-1333) ([#831](https://github.com/stoa-platform/stoa/issues/831)) ([e2818b4](https://github.com/stoa-platform/stoa/commit/e2818b451696289cdf4cbba676951e895bf8ef06))
* **gateway:** migrate existing tools to new schema with alias support (CAB-606) ([#967](https://github.com/stoa-platform/stoa/issues/967)) ([c6726c5](https://github.com/stoa-platform/stoa/commit/c6726c56b6abf09b62efb3aff18bdaeb518768bd))
* **gateway:** propagate W3C traceparent through proxy hops (CAB-1455) ([#1151](https://github.com/stoa-platform/stoa/issues/1151)) ([02ba924](https://github.com/stoa-platform/stoa/commit/02ba924b63ed328bf0a82dc6db0059eb2c610b7b))
* **gateway:** WebSocket transport + bidirectional MCP (CAB-1345) ([#890](https://github.com/stoa-platform/stoa/issues/890)) ([bba6a98](https://github.com/stoa-platform/stoa/commit/bba6a984f5e7b7b962cc874e9cbaf53fd50b5e71))
* **gateway:** wire OTel sampling + UAC spans + Tempo (CAB-1331) ([#870](https://github.com/stoa-platform/stoa/issues/870)) ([8706b72](https://github.com/stoa-platform/stoa/commit/8706b7288ec0abf00c87e55986b29ebeebf86dfe))
* **gateway:** wire OTel sampling + UAC spans + Tempo (CAB-1424, CAB-1425) ([#871](https://github.com/stoa-platform/stoa/issues/871)) ([9c7dedf](https://github.com/stoa-platform/stoa/commit/9c7dedf0396a538d1492e0d2e22938ebdb2c5dfe))
* **gateway:** wire subscription-aware Azure OpenAI routing (CAB-1615) ([#1268](https://github.com/stoa-platform/stoa/issues/1268)) ([5204b7c](https://github.com/stoa-platform/stoa/commit/5204b7c4060790a1887f19da7da3838ea22a6bed))
* **gateway:** wire typed fields + extract JWT user_id in proxy (CAB-1389 P2) ([#811](https://github.com/stoa-platform/stoa/issues/811)) ([ade043e](https://github.com/stoa-platform/stoa/commit/ade043ee73655808c11a35a185f7d1131402ddee))
* **grafana:** add UAC debug dashboard with drill-down (CAB-1375) ([#763](https://github.com/stoa-platform/stoa/issues/763)) ([db29b88](https://github.com/stoa-platform/stoa/commit/db29b888209556f734543638d7d9c32739935b8e))
* **hegemon:** add PocketBase remote tier + sync (CAB-1482 P3) ([#1099](https://github.com/stoa-platform/stoa/issues/1099)) ([ab9710d](https://github.com/stoa-platform/stoa/commit/ab9710d419a2a997da680cac4d9e325957786ad2))
* **hegemon:** Agent State Store with auto-tracking hooks (CAB-1482) ([#1098](https://github.com/stoa-platform/stoa/issues/1098)) ([79c31dd](https://github.com/stoa-platform/stoa/commit/79c31ddc7d4a06ef74e4a1f6c5546147b73e2d28))
* **hegemon:** notification throttle, retry cap + digest mode ([#1156](https://github.com/stoa-platform/stoa/issues/1156)) ([01164e9](https://github.com/stoa-platform/stoa/commit/01164e933a9cfe28afff7a099b599c42339f0db6))
* **hegemon:** v8 executor — Opus-only + env hints + turn budget (CAB-1514) ([#1161](https://github.com/stoa-platform/stoa/issues/1161)) ([52b9546](https://github.com/stoa-platform/stoa/commit/52b95468e0888e0cd5a1d00d17acdb11df53c189))
* **helm,k8s:** add HPA and PDB for all runtime components (CAB-1379) ([#715](https://github.com/stoa-platform/stoa/issues/715)) ([3d1f3b7](https://github.com/stoa-platform/stoa/commit/3d1f3b7def68726f564837f1de6ee9f43ffbaab8))
* **helm:** add HPA + PDB for all components (CAB-1438) ([#970](https://github.com/stoa-platform/stoa/issues/970)) ([dc2d85f](https://github.com/stoa-platform/stoa/commit/dc2d85fceaceb7a4019ce439b927aa86f1d09f88))
* **helm:** add hybrid multi-cluster observability dashboard (CAB-1426) ([#884](https://github.com/stoa-platform/stoa/issues/884)) ([70b7cb3](https://github.com/stoa-platform/stoa/commit/70b7cb39a213752c0a4870542cb4124aa6bfa324))
* **helm:** add infisical secret sync + multi-staging (CAB-1342) ([#990](https://github.com/stoa-platform/stoa/issues/990)) ([6a42f2a](https://github.com/stoa-platform/stoa/commit/6a42f2af9f0841024841b034389c274f7f3163be))
* **helm:** add ServiceMonitor for control-plane-api (Gap [#5](https://github.com/stoa-platform/stoa/issues/5)) ([#788](https://github.com/stoa-platform/stoa/issues/788)) ([0bbe876](https://github.com/stoa-platform/stoa/commit/0bbe8768c81d88c03544ce970883e34038029a71))
* **infra:** add Kafka topics for audit, catalog, and errors (CAB-498) ([#742](https://github.com/stoa-platform/stoa/issues/742)) ([c8f5e0b](https://github.com/stoa-platform/stoa/commit/c8f5e0bcc665f9ba0a006764d35709cead053bca))
* **infra:** default-deny NetworkPolicy for 4 namespaces (CAB-1401) ([#797](https://github.com/stoa-platform/stoa/issues/797)) ([d88bdfb](https://github.com/stoa-platform/stoa/commit/d88bdfb933e2f0633feba0315b79d8b65bb1ac62))
* **infra:** Event Backbone — Kafka/Redpanda Ops & SLOs (CAB-497) ([#745](https://github.com/stoa-platform/stoa/issues/745)) ([781453b](https://github.com/stoa-platform/stoa/commit/781453b2af9c3a73afcd453807b83165d12e831b))
* **infra:** Gateway API CRDs + NGINX Gateway Fabric (CAB-1399) ([#785](https://github.com/stoa-platform/stoa/issues/785)) ([cc347f5](https://github.com/stoa-platform/stoa/commit/cc347f5bd6aae318e010a011f0ae2fcda9be0c20))
* **infra:** Ingress → HTTPRoute migration with NGINX Gateway Fabric (CAB-1400) ([#791](https://github.com/stoa-platform/stoa/issues/791)) ([3275055](https://github.com/stoa-platform/stoa/commit/3275055f3e859c330edcd8c6fe2ba2017e3f22b1))
* **infra:** Kafka multi-tenant quotas for noisy neighbor prevention (CAB-499) ([#740](https://github.com/stoa-platform/stoa/issues/740)) ([6d567a7](https://github.com/stoa-platform/stoa/commit/6d567a78036b4d943dec0a8133fc99c0871bac46))
* **observability:** add AI FinOps Grafana dashboard (CAB-1612) ([#1259](https://github.com/stoa-platform/stoa/issues/1259)) ([eb93659](https://github.com/stoa-platform/stoa/commit/eb93659b4eb95616912019d0ca66e2eea6241d0d))
* **observability:** add LLM token tracking dashboard (CAB-1617) ([#1263](https://github.com/stoa-platform/stoa/issues/1263)) ([7014247](https://github.com/stoa-platform/stoa/commit/7014247e8240ea29ae58528bad2851280c4b46d5))
* **observability:** add stoa-gateway alerts + request journey dashboard (CAB-1455) ([#1153](https://github.com/stoa-platform/stoa/issues/1153)) ([3a836e3](https://github.com/stoa-platform/stoa/commit/3a836e30920054254480367c0e7100c226d75d3f))
* **observability:** ArgoCD drift monitoring and GitOps sync SLO (CAB-402) ([#1059](https://github.com/stoa-platform/stoa/issues/1059)) ([028d433](https://github.com/stoa-platform/stoa/commit/028d4332c8e74885d34e1d187430f7ac95eb8f74))
* **ops:** add impact analysis — reverse deps + /impact skill (CAB-1469) ([#1043](https://github.com/stoa-platform/stoa/issues/1043)) ([0530143](https://github.com/stoa-platform/stoa/commit/05301435559e17c942fd2dea9f06708def653afd))
* **ops:** add Token Observatory cost tracking (CAB-1433) ([#914](https://github.com/stoa-platform/stoa/issues/914)) ([75d1c66](https://github.com/stoa-platform/stoa/commit/75d1c66e634b1dab6d9d494c34e4fda7ad507d39))
* **ops:** HEGEMON Go daemon orchestrator (CAB-1519) ([#1135](https://github.com/stoa-platform/stoa/issues/1135)) ([97d6b2e](https://github.com/stoa-platform/stoa/commit/97d6b2e9e4ad5a96a421886645410f0dcc59f463))
* **ops:** instance-based permission enforcement + Slack notify (CAB-1481) ([#1087](https://github.com/stoa-platform/stoa/issues/1087)) ([8ccd173](https://github.com/stoa-platform/stoa/commit/8ccd1733733a8beee939184f2dab79766d341bc4))
* **ops:** instance-based ticket dispatch for parallel tmux (CAB-1480) ([#1084](https://github.com/stoa-platform/stoa/issues/1084)) ([1e91ccc](https://github.com/stoa-platform/stoa/commit/1e91ccce26df49fed96ecf8c6149c62e3f1ed544))
* **ops:** platform service catalog + /carto skill (CAB-1467) ([#1039](https://github.com/stoa-platform/stoa/issues/1039)) ([5dd875c](https://github.com/stoa-platform/stoa/commit/5dd875c224931f5f6032255f603f8a92b29b0668))
* **portal:** add advanced features (CAB-1470) ([#1176](https://github.com/stoa-platform/stoa/issues/1176)) ([73bbcb3](https://github.com/stoa-platform/stoa/commit/73bbcb382a5eb0f1bd52ad932df8388a98764e03))
* **portal:** add Chat Completions API enrichment panel (CAB-1611) ([#1254](https://github.com/stoa-platform/stoa/issues/1254)) ([2034ff9](https://github.com/stoa-platform/stoa/commit/2034ff9d284d90d246fa700d1e009603d5055efa))
* **portal:** add execution taxonomy filters + 4-persona tests (CAB-1554) ([#1229](https://github.com/stoa-platform/stoa/issues/1229)) ([1a5bb45](https://github.com/stoa-platform/stoa/commit/1a5bb450995b58968301b2e22e17b67ba0ea86bc))
* **portal:** add i18n quality gate + shared glossary (CAB-1444) ([#976](https://github.com/stoa-platform/stoa/issues/976)) ([6d483df](https://github.com/stoa-platform/stoa/commit/6d483df814d980febe366bf77e66e231f8e6f60b))
* **portal:** add self-service signup page (CAB-1548) ([#1230](https://github.com/stoa-platform/stoa/issues/1230)) ([cf57e3d](https://github.com/stoa-platform/stoa/commit/cf57e3daa2321969e4cf0df3cc341a60af0ee581))
* **portal:** add unified Marketplace page (CAB-1453) ([#1172](https://github.com/stoa-platform/stoa/issues/1172)) ([00ab9a5](https://github.com/stoa-platform/stoa/commit/00ab9a537708e6509cdb3b66ea8974a17b7505e2))
* **portal:** credential mapping management UI (CAB-1432) ([#903](https://github.com/stoa-platform/stoa/issues/903)) ([215b7e0](https://github.com/stoa-platform/stoa/commit/215b7e0ff3fe0ae9993182d60189c77780d72189))
* **portal:** MCP Developer Self-Service — tenant-scoped servers (CAB-1319) ([#898](https://github.com/stoa-platform/stoa/issues/898)) ([74cffdd](https://github.com/stoa-platform/stoa/commit/74cffddc9b31b709f96d7ae283884fba13f55fde))
* **portal:** RBAC widget visibility for dashboard (CAB-1323) ([#714](https://github.com/stoa-platform/stoa/issues/714)) ([df63d2f](https://github.com/stoa-platform/stoa/commit/df63d2f1731f7f92b2456a0b983868a092f9a356))
* **portal:** wire Chat Completions plans into subscription flow (CAB-1616) ([#1267](https://github.com/stoa-platform/stoa/issues/1267)) ([2510d6e](https://github.com/stoa-platform/stoa/commit/2510d6e239d248fc61ba299426f311221ca0e49d))
* **portal:** wire ChatCompletionsEnrichment into API detail page (CAB-1611) ([#1260](https://github.com/stoa-platform/stoa/issues/1260)) ([2f22da3](https://github.com/stoa-platform/stoa/commit/2f22da3545a75d390747642e99efdec7efcbf6cf))
* **security:** add cloudflare access for infisical + multi-device SSH (CAB-1537) ([#1165](https://github.com/stoa-platform/stoa/issues/1165)) ([89e1c5a](https://github.com/stoa-platform/stoa/commit/89e1c5a64a612dee811a046470e3c6289bf9ae3a))
* **security:** add security scanner CronJob + Prometheus alerts (CAB-1492) ([#1122](https://github.com/stoa-platform/stoa/issues/1122)) ([aff84e1](https://github.com/stoa-platform/stoa/commit/aff84e18077d26c62983946ba581296c7d641415))
* **security:** add sender-constrained token validation (CAB-438) ([#1092](https://github.com/stoa-platform/stoa/issues/1092)) ([182ddfe](https://github.com/stoa-platform/stoa/commit/182ddfef6eb0e0eb74e395081168e674abe81f0b))
* **ui:** add Access Review Dashboard (CAB-1485) ([#1132](https://github.com/stoa-platform/stoa/issues/1132)) ([dcc2b06](https://github.com/stoa-platform/stoa/commit/dcc2b0653c51ac4f0ea4e3b0a04be66e1e3af151))
* **ui:** add admin access requests page (CAB-1468) ([#1042](https://github.com/stoa-platform/stoa/issues/1042)) ([39069b7](https://github.com/stoa-platform/stoa/commit/39069b761a4768e4844a8bc9161f621b85b82482))
* **ui:** add admin users, settings & roles pages (CAB-1454) ([#1175](https://github.com/stoa-platform/stoa/issues/1175)) ([413d9e3](https://github.com/stoa-platform/stoa/commit/413d9e32641b7f9652101b02702092a6abbf5120))
* **ui:** add i18n framework with react-i18next (CAB-1429) ([#876](https://github.com/stoa-platform/stoa/issues/876)) ([4236dd3](https://github.com/stoa-platform/stoa/commit/4236dd38a01a17f08a18a1ebda660fb37f2f238f))
* **ui:** add i18n key-check script + CI guard (CAB-1431) ([#885](https://github.com/stoa-platform/stoa/issues/885)) ([ffe5540](https://github.com/stoa-platform/stoa/commit/ffe55400b3026aa693e7354c1408ba735a09da56))
* **ui:** add LLM Cost Management Dashboard (CAB-1495) ([#1133](https://github.com/stoa-platform/stoa/issues/1133)) ([cea558f](https://github.com/stoa-platform/stoa/commit/cea558f458c6310f9b87f2358951995f57e4cdd5))
* **ui:** add PermissionGate + ProxyOwner dashboard (CAB-1545) ([#1184](https://github.com/stoa-platform/stoa/issues/1184)) ([058ab23](https://github.com/stoa-platform/stoa/commit/058ab23a89a7eb369f6dc13c419eefd3619aed49))
* **ui:** add shared Button component + Console focus-visible (CAB-1322) ([#892](https://github.com/stoa-platform/stoa/issues/892)) ([f6f5c0a](https://github.com/stoa-platform/stoa/commit/f6f5c0ac87cb04ca88562aa8a0aa829236fa92c1))
* **ui:** add token binding status to security posture dashboard (CAB-438 W4) ([#1101](https://github.com/stoa-platform/stoa/issues/1101)) ([c17ef2e](https://github.com/stoa-platform/stoa/commit/c17ef2ec63c83bbbb9723089daf82ce9c80df388))
* **ui:** add token usage dashboard widget (CAB-288) ([#919](https://github.com/stoa-platform/stoa/issues/919)) ([38e7b3d](https://github.com/stoa-platform/stoa/commit/38e7b3d9b4ac874cbb18332598061da0c9d0d122))
* **ui:** enhance Security Posture Dashboard (CAB-1497) ([#1130](https://github.com/stoa-platform/stoa/issues/1130)) ([701d7b1](https://github.com/stoa-platform/stoa/commit/701d7b1071d1fb06c56d6fa2ddd1f2a4ee84119a))
* **ui:** expand i18n translations + wire Tenants page (CAB-1430) ([#888](https://github.com/stoa-platform/stoa/issues/888)) ([58d4978](https://github.com/stoa-platform/stoa/commit/58d49787f01cb2627402676e509013c2c123836f))
* **ui:** floating AI assistant chat widget (CAB-285) ([#877](https://github.com/stoa-platform/stoa/issues/877)) ([ca78f99](https://github.com/stoa-platform/stoa/commit/ca78f995b0c736c4ddaf7ca8a13d909d9e3aa791))
* **ui:** i18n Layout.tsx — extract 39+ nav strings (CAB-1430) ([#882](https://github.com/stoa-platform/stoa/issues/882)) ([420ec9a](https://github.com/stoa-platform/stoa/commit/420ec9a534760da36e39d74b7e4d7b633b58c395))
* **ui:** live deployment dashboard — SSE logs + step progress (CAB-1422) ([#856](https://github.com/stoa-platform/stoa/issues/856)) ([7a4efeb](https://github.com/stoa-platform/stoa/commit/7a4efebb439a614563fce22efc248162d17a8280))


### Bug Fixes

* **ai-factory:** drop Haiku tier from implementation routing ([#737](https://github.com/stoa-platform/stoa/issues/737)) ([b37ca36](https://github.com/stoa-platform/stoa/commit/b37ca366847f2da51f7f2e639b6f3a041a19bc31))
* **ai-factory:** partial success detection for max_turns hits ([#739](https://github.com/stoa-platform/stoa/issues/739)) ([9a66eac](https://github.com/stoa-platform/stoa/commit/9a66eac2339c4c1f228e0098858ae3b9a8e3d461))
* **ai-factory:** prevent Haiku routing for unknown estimates ([#735](https://github.com/stoa-platform/stoa/issues/735)) ([2caea88](https://github.com/stoa-platform/stoa/commit/2caea88c35694262086eb72302ea429d34496249))
* **api,gateway:** send API key in body to bypass PII middleware (CAB-1601) ([#1250](https://github.com/stoa-platform/stoa/issues/1250)) ([e8f6cda](https://github.com/stoa-platform/stoa/commit/e8f6cda139c3accce72735d5421ecffce5055321))
* **api:** add pytest-httpx to dev deps — fixes httpx_mock fixture not found ([#827](https://github.com/stoa-platform/stoa/issues/827)) ([d7b1798](https://github.com/stoa-platform/stoa/commit/d7b17987c5bd1042a49792eea506a55dbf141e8d))
* **api:** credential mapping mypy type ignores (CAB-1432) ([#911](https://github.com/stoa-platform/stoa/issues/911)) ([1433a83](https://github.com/stoa-platform/stoa/commit/1433a83c84f1e270af876995789137e88f68c980))
* **api:** filter caplog by logger in billing tests ([#1046](https://github.com/stoa-platform/stoa/issues/1046)) ([f548d4b](https://github.com/stoa-platform/stoa/commit/f548d4b65c035c485f3b579c581991e30b34eaf1))
* **api:** fix 7 pre-existing test failures blocking CI/CD (CAB-1601) ([#1252](https://github.com/stoa-platform/stoa/issues/1252)) ([d8dd386](https://github.com/stoa-platform/stoa/commit/d8dd386156fb81ad2271a15d5cd823f2d09502ef))
* **api:** fix pre-existing test failures blocking CD pipeline ([#821](https://github.com/stoa-platform/stoa/issues/821)) ([2de81cb](https://github.com/stoa-platform/stoa/commit/2de81cb54f366038a42071be29f7d08c2a9b768e))
* **api:** make migration 026 idempotent for partial-apply recovery (CAB-1601) ([#1279](https://github.com/stoa-platform/stoa/issues/1279)) ([fe85956](https://github.com/stoa-platform/stoa/commit/fe859564eb7b2e7159bf500f45429f00718f64d5))
* **api:** make migration 035 idempotent for pre-existing columns (CAB-1601) ([#1286](https://github.com/stoa-platform/stoa/issues/1286)) ([c3347c7](https://github.com/stoa-platform/stoa/commit/c3347c7d43599fa7d6e13717e9d88297d15b05c7))
* **api:** mark test_import_endpoint_exists as integration test (CAB-1474) ([#1253](https://github.com/stoa-platform/stoa/issues/1253)) ([2f6f552](https://github.com/stoa-platform/stoa/commit/2f6f552548dd6c2e74b4b7d23659b6c882d9ef74))
* **api:** pass REGISTRY to openmetrics generate_latest (/metrics returns 500) ([#793](https://github.com/stoa-platform/stoa/issues/793)) ([5040a2e](https://github.com/stoa-platform/stoa/commit/5040a2e30083c4a2cdd2ed30879977cf06390b3c))
* **api:** prevent enum double-create in 5 alembic migrations (CAB-1601) ([#1284](https://github.com/stoa-platform/stoa/issues/1284)) ([d788db8](https://github.com/stoa-platform/stoa/commit/d788db8df4662ec87877b356be3521148d3a319f))
* **api:** remove 20 type-ignore suppressions in credential mapping (CAB-1437) ([#966](https://github.com/stoa-platform/stoa/issues/966)) ([7fb5db5](https://github.com/stoa-platform/stoa/commit/7fb5db56915db421c6c3e56d1aea276c1c05f866))
* **api:** rename mcp_generated_tools indexes to avoid collision (CAB-1601) ([#1287](https://github.com/stoa-platform/stoa/issues/1287)) ([f477355](https://github.com/stoa-platform/stoa/commit/f477355d665072db73314f2eb483d4eb5784fe1d))
* **api:** resolve 51 pre-existing CI test failures ([#1045](https://github.com/stoa-platform/stoa/issues/1045)) ([52bd3cb](https://github.com/stoa-platform/stoa/commit/52bd3cbb58142c7b2213e837c0d9f47d8f26db9d))
* **api:** resolve remaining alembic chain breaks (CAB-1601) ([#1275](https://github.com/stoa-platform/stoa/issues/1275)) ([d450237](https://github.com/stoa-platform/stoa/commit/d450237036682c3e8b200c444e682349c13db136))
* **api:** update OpenAPI snapshot + mypy fixes for demo endpoints (CAB-1304) ([#1056](https://github.com/stoa-platform/stoa/issues/1056)) ([de6f01d](https://github.com/stoa-platform/stoa/commit/de6f01d8cd58a0b65ac33bf7895fa34bdd073e82))
* **api:** update OpenAPI snapshot for billing endpoint (CAB-1457) ([#1002](https://github.com/stoa-platform/stoa/issues/1002)) ([1d281c9](https://github.com/stoa-platform/stoa/commit/1d281c9360be3fb86701a1620f2cb36053910037))
* **api:** update OpenAPI snapshot for data governance + PII endpoints ([#1030](https://github.com/stoa-platform/stoa/issues/1030)) ([e538d08](https://github.com/stoa-platform/stoa/commit/e538d08e2cddbd48bdfadf2b773d1960899384a7))
* **api:** update OpenAPI snapshot for validate-key body param (CAB-1601) ([#1251](https://github.com/stoa-platform/stoa/issues/1251)) ([e732844](https://github.com/stoa-platform/stoa/commit/e7328442766903d3c8c413032ef2d106e8e7ea68))
* **api:** use async for instead of async with for get_db in background tasks ([#1011](https://github.com/stoa-platform/stoa/issues/1011)) ([9292d7e](https://github.com/stoa-platform/stoa/commit/9292d7ea45414f56f6789da119ff994334581db1))
* **api:** use CAST() instead of :: for jsonb/json in migration 048 (CAB-1601) ([#1289](https://github.com/stoa-platform/stoa/issues/1289)) ([6e7c00f](https://github.com/stoa-platform/stoa/commit/6e7c00f437a844750ae266d6e1c348b3fe4928e8))
* **api:** use conn.execute for parameterized seed migration (CAB-1601) ([#1288](https://github.com/stoa-platform/stoa/issues/1288)) ([162f5d6](https://github.com/stoa-platform/stoa/commit/162f5d6d3ba9df50a58b33874312fb19d445fc8c))
* **api:** use postgresql.ENUM for create_type=False in migrations (CAB-1601) ([#1285](https://github.com/stoa-platform/stoa/issues/1285)) ([ab135f6](https://github.com/stoa-platform/stoa/commit/ab135f6bad688227cd0470362a4fbdc6698bada2))
* **arena:** add echo route to Kong VPS declarative config ([#1258](https://github.com/stoa-platform/stoa/issues/1258)) ([96d6ef1](https://github.com/stoa-platform/stoa/commit/96d6ef15b3f37831e6397d23e589308b76ff93bd))
* **arena:** add runAsUser to Gravitee init Job curl containers ([#782](https://github.com/stoa-platform/stoa/issues/782)) ([f4051c8](https://github.com/stoa-platform/stoa/commit/f4051c8fd81e020fd1f444388f09e039383c7ec2))
* **arena:** correct OpenSearch namespace and add auth support (CAB-1601) ([#1245](https://github.com/stoa-platform/stoa/issues/1245)) ([a50203a](https://github.com/stoa-platform/stoa/commit/a50203abcb159d462abb1106e87d0e6f9d3bce2b))
* **arena:** correct service names and auth for Arena L2 verify (CAB-1567) ([#1201](https://github.com/stoa-platform/stoa/issues/1201)) ([af28bbb](https://github.com/stoa-platform/stoa/commit/af28bbb132e9e037558b39a2fc4dad486cb6a220))
* **arena:** correct stoa-k8s port in enterprise CronJob (CAB-1558) ([#1234](https://github.com/stoa-platform/stoa/issues/1234)) ([099a357](https://github.com/stoa-platform/stoa/commit/099a3572bf21a119c7b7ec2fbf7784fd94139ab1))
* **arena:** downgrade OSD saved objects for 2.11.0 compatibility (CAB-1601) ([#1246](https://github.com/stoa-platform/stoa/issues/1246)) ([9937b41](https://github.com/stoa-platform/stoa/commit/9937b410e2a026fc2a766209745405d9646d1109))
* **arena:** increase Gravitee 4.8 resources + probe delays ([#784](https://github.com/stoa-platform/stoa/issues/784)) ([eca53ee](https://github.com/stoa-platform/stoa/commit/eca53ee349e244a5cd3073824d0999ae04b87ca3))
* **arena:** prevent Pushgateway metric overwrites between pushers ([#866](https://github.com/stoa-platform/stoa/issues/866)) ([9bbf7d5](https://github.com/stoa-platform/stoa/commit/9bbf7d56f2fb5340dd8f56b1c92179b1404a434e))
* **ci:** 5-tier model routing + autopilot infra exclusion ([#1057](https://github.com/stoa-platform/stoa/issues/1057)) ([eb48500](https://github.com/stoa-platform/stoa/commit/eb48500d7d53849062fc574534042586154fdd91))
* **ci:** add --insecure flag for staging smoke tests (CAB-1303) ([#909](https://github.com/stoa-platform/stoa/issues/909)) ([ea5e4cf](https://github.com/stoa-platform/stoa/commit/ea5e4cf753d98a4275f790766082d598f28622c0))
* **ci:** add actions:read permission to self-improve workflow ([#824](https://github.com/stoa-platform/stoa/issues/824)) ([3ea7dfb](https://github.com/stoa-platform/stoa/commit/3ea7dfb880c55bb7040f74d1ac558c68cecb262e))
* **ci:** add apply-manifest step to stoa-gateway-ci.yml ([#835](https://github.com/stoa-platform/stoa/issues/835)) ([4011683](https://github.com/stoa-platform/stoa/commit/4011683a87c48fb3d66aa337310bc55bd36f4168))
* **ci:** add Bash to council allowed tools — fixes Mark Council skip ([#826](https://github.com/stoa-platform/stoa/issues/826)) ([#837](https://github.com/stoa-platform/stoa/issues/837)) ([eb3c963](https://github.com/stoa-platform/stoa/commit/eb3c963c686dc5a98c87d569d0ebe3c58f6a2c77))
* **ci:** add Bash to L3 plan-validate allowedTools (CAB-1450) ([#983](https://github.com/stoa-platform/stoa/issues/983)) ([90ca519](https://github.com/stoa-platform/stoa/commit/90ca519c8a094460c015cd8de6000c850e91c9e8))
* **ci:** add Bash to plan-validate allowed tools (same root cause as [#837](https://github.com/stoa-platform/stoa/issues/837)) ([#839](https://github.com/stoa-platform/stoa/issues/839)) ([56dcbf1](https://github.com/stoa-platform/stoa/commit/56dcbf1b00f7777313834d9670d07ad972a4a305))
* **ci:** add docker to deploy-staging needs for image-tag access ([#920](https://github.com/stoa-platform/stoa/issues/920)) ([02df197](https://github.com/stoa-platform/stoa/commit/02df1978138a469a3f1c87e4a57f0387aae52581))
* **ci:** add merge instructions to Ask-mode Slack notification (CAB-1387) ([#746](https://github.com/stoa-platform/stoa/issues/746)) ([7154f22](https://github.com/stoa-platform/stoa/commit/7154f227d690d8919959c7651379546609b937f6))
* **ci:** add trailing newline for pushgateway metrics (CAB-1433) ([#927](https://github.com/stoa-platform/stoa/issues/927)) ([3a5ff38](https://github.com/stoa-platform/stoa/commit/3a5ff38bb7394f158dc6dead0eb12812188d564b))
* **ci:** AI Factory hook efficiency — fix paths + instance guards + log rotation ([#1040](https://github.com/stoa-platform/stoa/issues/1040)) ([b0af0d4](https://github.com/stoa-platform/stoa/commit/b0af0d4fbf3e017421c65831bb19188b565787f7))
* **ci:** allow bot actors in scheduled workflows + n8n dedup filter ([#757](https://github.com/stoa-platform/stoa/issues/757)) ([a922cb0](https://github.com/stoa-platform/stoa/commit/a922cb0905dc4fad967f789c311ba904b4777d45))
* **ci:** auto-close GitHub Council issues on PR merge ([#748](https://github.com/stoa-platform/stoa/issues/748)) ([ecaa0d5](https://github.com/stoa-platform/stoa/commit/ecaa0d5d9434b6afd1f02fcb5c2781e863002537))
* **ci:** autopilot scan reports accurate counts and existing issue links ([#743](https://github.com/stoa-platform/stoa/issues/743)) ([573a88c](https://github.com/stoa-platform/stoa/commit/573a88c0f0c5c887dba0e0d706864dc4ba933b93))
* **ci:** consolidate n8n approve-ticket + merge-pr to single Code node (CAB-1319) ([#965](https://github.com/stoa-platform/stoa/issues/965)) ([32ec127](https://github.com/stoa-platform/stoa/commit/32ec12798766872125d84a4b86cf8941d9cebd23))
* **ci:** dispatch gap fixes — 4 gaps (CAB-1398) ([#792](https://github.com/stoa-platform/stoa/issues/792)) ([3e906ea](https://github.com/stoa-platform/stoa/commit/3e906ead5106dcd04facbd8955d50ca68130e8ff))
* **ci:** dispatch gap fixes for AI Factory (CAB-1388) ([#768](https://github.com/stoa-platform/stoa/issues/768)) ([3aef7c3](https://github.com/stoa-platform/stoa/commit/3aef7c337354d2c19ec6356ce50c4f41e88e42be))
* **ci:** fix HMAC error path in n8n approve-ticket and merge-pr workflows ([#924](https://github.com/stoa-platform/stoa/issues/924)) ([734b959](https://github.com/stoa-platform/stoa/commit/734b9596e11d8aa5a66a955a7edbb011f0fe57f1))
* **ci:** guard set -e in pr-hygiene label checks (CAB-1433) ([#918](https://github.com/stoa-platform/stoa/issues/918)) ([5f6bb5e](https://github.com/stoa-platform/stoa/commit/5f6bb5ed6242e7d0928bdc36eb2599b249af5b6f))
* **ci:** harden Close the Loop PR search to prevent false positives ([#758](https://github.com/stoa-platform/stoa/issues/758)) ([b1b4a61](https://github.com/stoa-platform/stoa/commit/b1b4a614a6e06f0eaf52bcd6e4f42e468a554405))
* **ci:** harden hegemon daemon — tilde expansion, prompt file, retry ([#1144](https://github.com/stoa-platform/stoa/issues/1144)) ([484ec12](https://github.com/stoa-platform/stoa/commit/484ec12cda8c6fc80d6c29d16eeaee4d05d8bf6e))
* **ci:** hegemon tmux session dies on startup ([#1186](https://github.com/stoa-platform/stoa/issues/1186)) ([8545fd2](https://github.com/stoa-platform/stoa/commit/8545fd271a258dd9c41a1e7681877322a91fa79e))
* **ci:** ignore CVE-2024-23342 in pip-audit (ecdsa, no upstream fix) ([#843](https://github.com/stoa-platform/stoa/issues/843)) ([12819df](https://github.com/stoa-platform/stoa/commit/12819df7d678be0ae937b7181c6568f72091f518))
* **ci:** model router estimate from comments (CAB-1450) ([#985](https://github.com/stoa-platform/stoa/issues/985)) ([23b5f57](https://github.com/stoa-platform/stoa/commit/23b5f5714c483dd1dea4d0917b058adf2e92ca72))
* **ci:** move log_json before JWT auto-fetch in arena script (CAB-1558) ([#1216](https://github.com/stoa-platform/stoa/issues/1216)) ([671ba40](https://github.com/stoa-platform/stoa/commit/671ba40124c1b46fc15bf4515797b3914282ca7b))
* **ci:** pass issue body/title via env vars to prevent bash injection ([#829](https://github.com/stoa-platform/stoa/issues/829)) ([aef73b5](https://github.com/stoa-platform/stoa/commit/aef73b562813930a3e1c10af8688078dc19f7a64))
* **ci:** read Slack raw body from binary data in n8n v2 webhooks ([#933](https://github.com/stoa-platform/stoa/issues/933)) ([6ee7707](https://github.com/stoa-platform/stoa/commit/6ee7707d00a0fccb0a78771d9d432f1b3f90c42d))
* **ci:** remove pkill self-match in hegemon deploy ([#1174](https://github.com/stoa-platform/stoa/issues/1174)) ([44fdcfe](https://github.com/stoa-platform/stoa/commit/44fdcfe07bfaddd6c95fdb196112e7cf575f6d18))
* **ci:** replace mismatched SSH key + use printf for hegemon deploy ([#1171](https://github.com/stoa-platform/stoa/issues/1171)) ([8e671d9](https://github.com/stoa-platform/stoa/commit/8e671d947bfde0112b8ce3aa5ed62b76374642eb))
* **ci:** restore pane grid layout in stoa-parallel docs ([#1117](https://github.com/stoa-platform/stoa/issues/1117)) ([cb73839](https://github.com/stoa-platform/stoa/commit/cb73839ad3f6aa31e40d0c74b61a5955836eec48))
* **ci:** retry pushgateway without auth on 400 (CAB-1433) ([#922](https://github.com/stoa-platform/stoa/issues/922)) ([a304092](https://github.com/stoa-platform/stoa/commit/a304092f1924da9870c38ea17d17be7e9678d767))
* **ci:** simplify heg-state PocketBase auth (admin endpoint) ([#1141](https://github.com/stoa-platform/stoa/issues/1141)) ([7338659](https://github.com/stoa-platform/stoa/commit/7338659e7c57e884de0c726d39c2a2d457b970f5))
* **ci:** stoa-parallel reliability — 3 root causes (CAB-1608) ([#1244](https://github.com/stoa-platform/stoa/issues/1244)) ([281e076](https://github.com/stoa-platform/stoa/commit/281e07664a71fb74e5c6815d3f23cdf8d2bcf6b4))
* **ci:** stop hegemon before scp to avoid ETXTBSY ([#1167](https://github.com/stoa-platform/stoa/issues/1167)) ([806dfce](https://github.com/stoa-platform/stoa/commit/806dfceb4deff71f4fb111e676798ebbbc0b8f03))
* **ci:** use correct allowed_bots param for Claude Code Action ([#760](https://github.com/stoa-platform/stoa/issues/760)) ([bafc990](https://github.com/stoa-platform/stoa/commit/bafc9900bf94c810743326d4293e302ca0ab571d))
* **ci:** use correct K8s deployment name for API deploy ([#913](https://github.com/stoa-platform/stoa/issues/913)) ([24cea42](https://github.com/stoa-platform/stoa/commit/24cea42a5ce0491206427de7a98db8c9dc85663d))
* **ci:** use correct Linear GraphQL endpoint in close-on-merge ([#1063](https://github.com/stoa-platform/stoa/issues/1063)) ([f316d2b](https://github.com/stoa-platform/stoa/commit/f316d2b9d4c046b2e81f2ad25945b2c108a8f687))
* **ci:** use env var for SSH key in hegemon deploy ([#1173](https://github.com/stoa-platform/stoa/issues/1173)) ([613e0ab](https://github.com/stoa-platform/stoa/commit/613e0ab429efef1dc5d87e913650bcd0c36325f8))
* **ci:** use parameter expansion fallback for TICKET var ([#826](https://github.com/stoa-platform/stoa/issues/826)) ([#832](https://github.com/stoa-platform/stoa/issues/832)) ([1b49e80](https://github.com/stoa-platform/stoa/commit/1b49e800f62121bba80d2671ac505dcf33cb14ce))
* **ci:** use PAT for Release Please to bypass enterprise PR restriction ([#1309](https://github.com/stoa-platform/stoa/issues/1309)) ([2234899](https://github.com/stoa-platform/stoa/commit/22348990e6f433c122fac7ce9565932cbc2ffc49))
* **ci:** use printf format for pr-hygiene pushgateway metrics (CAB-1433) ([#921](https://github.com/stoa-platform/stoa/issues/921)) ([a0a4c43](https://github.com/stoa-platform/stoa/commit/a0a4c43f45b0a2aade61e00b789b705970f25ff8))
* **ci:** use SSH config alias for hegemon deploy ([#1169](https://github.com/stoa-platform/stoa/issues/1169)) ([550a6ab](https://github.com/stoa-platform/stoa/commit/550a6abbb2ccb2b857c079fa15c96417f84307dd))
* competitive-watch grep -P macOS compat ([#1020](https://github.com/stoa-platform/stoa/issues/1020)) ([fb11502](https://github.com/stoa-platform/stoa/commit/fb11502d517553851d5b330d805ed01c37c5acaa))
* **demo:** source persona passwords from Infisical vault (CAB-1151) ([#716](https://github.com/stoa-platform/stoa/issues/716)) ([5af9c18](https://github.com/stoa-platform/stoa/commit/5af9c18c933147de355bb6d0c9b5739fa813d1e2))
* **docker:** add tsconfig.base.json to CP UI and Portal builds ([#1090](https://github.com/stoa-platform/stoa/issues/1090)) ([2170b5f](https://github.com/stoa-platform/stoa/commit/2170b5fdddf8d73874e49e38417abf27311ae52a))
* **docs:** correct quickstart URL in tests and rules ([#936](https://github.com/stoa-platform/stoa/issues/936)) ([adff9bb](https://github.com/stoa-platform/stoa/commit/adff9bbf8f4d1e86e79cce7dde6b6ae3107b26a1))
* **docs:** reset CHANGELOG for Release Please + v2.2.0 release docs ([#1290](https://github.com/stoa-platform/stoa/issues/1290)) ([1f53ccf](https://github.com/stoa-platform/stoa/commit/1f53ccfdda52b68bc9e44de1941d9a97f6e5050e))
* **docs:** update Grafana LLM dashboard for cache tokens (CAB-1601) ([#1304](https://github.com/stoa-platform/stoa/issues/1304)) ([51ac30c](https://github.com/stoa-platform/stoa/commit/51ac30ccf3dc17832982322635fad89a9146f769))
* **e2e:** unblock 4 [@wip](https://github.com/wip) features with step definitions (CAB-1382) ([#728](https://github.com/stoa-platform/stoa/issues/728)) ([209ac42](https://github.com/stoa-platform/stoa/commit/209ac4225ae8aa7911c5fe210bfec86633105137))
* enable Linear MCP server ([#1021](https://github.com/stoa-platform/stoa/issues/1021)) ([6729486](https://github.com/stoa-platform/stoa/commit/6729486facb7af3b005c0a46b09f90f2082f7a45))
* **gateway,api:** resolve 3 post-deploy issues (CAB-1601) ([#1265](https://github.com/stoa-platform/stoa/issues/1265)) ([1f60ac1](https://github.com/stoa-platform/stoa/commit/1f60ac1ecd8950acf5d03b8d62627ac1949bdf70))
* **gateway:** add missing secret_key field in UpstreamAuth test (CAB-1382) ([#725](https://github.com/stoa-platform/stoa/issues/725)) ([4062037](https://github.com/stoa-platform/stoa/commit/40620370ec595ab9ee97ff98448d3ae8de812f9d))
* **gateway:** bump Dockerfile to rust:1.93-bookworm (floor_char_boundary stable) ([#830](https://github.com/stoa-platform/stoa/issues/830)) ([dbd88ea](https://github.com/stoa-platform/stoa/commit/dbd88ea1f6785d58355dd6fc61b52b63ff262c2e))
* **gateway:** bypass hairpin NAT for OIDC discovery via internal Keycloak URL ([#819](https://github.com/stoa-platform/stoa/issues/819)) ([7837825](https://github.com/stoa-platform/stoa/commit/7837825b756b6060ef0595e4351d2ba57ffdabcc))
* **gateway:** correct API key validation endpoint URL (CAB-1601) ([#1249](https://github.com/stoa-platform/stoa/issues/1249)) ([fca4f77](https://github.com/stoa-platform/stoa/commit/fca4f772f68450abe3e16b1830aa0bac01a70c44))
* **gateway:** correct Keycloak internal URL port + extend startup probe ([#840](https://github.com/stoa-platform/stoa/issues/840)) ([6071ab6](https://github.com/stoa-platform/stoa/commit/6071ab641ea8147b6e3c3992aa6d7993a804e0a5))
* **gateway:** increase startup probe to 53s — covers CP registration timeout ([#834](https://github.com/stoa-platform/stoa/issues/834)) ([5e33f5f](https://github.com/stoa-platform/stoa/commit/5e33f5fc10505566fa0dc0ba939839ce170f027b))
* **gateway:** prevent retry storm on tool discovery failure (CAB-1558) ([#1228](https://github.com/stoa-platform/stoa/issues/1228)) ([92d844c](https://github.com/stoa-platform/stoa/commit/92d844cf3269a9cf9203f0e62fba23db61a5fabc))
* **gateway:** remove duplicate default_token_budget_* fns in config.rs (CAB-1337) ([#816](https://github.com/stoa-platform/stoa/issues/816)) ([b49b2da](https://github.com/stoa-platform/stoa/commit/b49b2da77d929bded986cbda82e39d7b2a574a51))
* **gateway:** remove duplicate default_token_budget_* functions (CAB-1337) ([#817](https://github.com/stoa-platform/stoa/issues/817)) ([51359d5](https://github.com/stoa-platform/stoa/commit/51359d552a6bc993b229a49d17d59ddc3f4bc7a9))
* **gateway:** replace floor_char_boundary with stable is_char_boundary scan ([#828](https://github.com/stoa-platform/stoa/issues/828)) ([8fd3be4](https://github.com/stoa-platform/stoa/commit/8fd3be41b0da660ef7808305ab42f71a8077169e))
* **gateway:** reuse HTTP client in budget cache + document assumptions (CAB-1456) ([#1001](https://github.com/stoa-platform/stoa/issues/1001)) ([59a011d](https://github.com/stoa-platform/stoa/commit/59a011da1ba19ccbdc8e41c2aa3ba7f26b1eab5d))
* **gateway:** trim trailing slash from LLM proxy upstream base URL (CAB-1601) ([#1256](https://github.com/stoa-platform/stoa/issues/1256)) ([dafe0c1](https://github.com/stoa-platform/stoa/commit/dafe0c105e1640b14f3b543ecb2c3fcae10e1192))
* **gateway:** update MCP capabilities snapshot for policy notifications ([#1034](https://github.com/stoa-platform/stoa/issues/1034)) ([0cfd17c](https://github.com/stoa-platform/stoa/commit/0cfd17c0b8ced3dc51034291e5c52ce605156ca6))
* **hegemon:** add SSL context to remote-ls urlopen call ([#1106](https://github.com/stoa-platform/stoa/issues/1106)) ([1bae6b5](https://github.com/stoa-platform/stoa/commit/1bae6b535d5ab08ba7a8fac6f00717628aeed8cf))
* **hegemon:** force IPv4 + CF Access headers in infisical-loader ([#1200](https://github.com/stoa-platform/stoa/issues/1200)) ([071cffe](https://github.com/stoa-platform/stoa/commit/071cffe57a142e474249579ef10686a4c677ffac))
* **hegemon:** migrate PocketBase scripts to v0.23 API (CAB-1482) ([5aa379b](https://github.com/stoa-platform/stoa/commit/5aa379b54324897191127e29707e24a2b07f8c98))
* **helm:** persist Arena L2 verify NetworkPolicy (CAB-1567) ([#1202](https://github.com/stoa-platform/stoa/issues/1202)) ([cc93bef](https://github.com/stoa-platform/stoa/commit/cc93befc1fe8b8343905d096c659f31e50a7ed06))
* **infra:** add file tools to hegemon permissions.allow (CAB-1601) ([#1264](https://github.com/stoa-platform/stoa/issues/1264)) ([022a7aa](https://github.com/stoa-platform/stoa/commit/022a7aaa15258b6e27b327e319ad4b15b5647b66))
* **infra:** stoa-parallel reliability — 3 root causes (CAB-1608) ([#1271](https://github.com/stoa-platform/stoa/issues/1271)) ([39e9ecb](https://github.com/stoa-platform/stoa/commit/39e9ecbca609c12afd7f51299cb402a868999622))
* **k8s,api,portal:** resolve portal 502 + harden access-requests endpoint ([#1038](https://github.com/stoa-platform/stoa/issues/1038)) ([cff3703](https://github.com/stoa-platform/stoa/commit/cff37039185957ebc9ca470e21b49a01ad083d8d))
* **k8s:** add port 8000 to Prometheus NetworkPolicies for CP API scraping ([#799](https://github.com/stoa-platform/stoa/issues/799)) ([ec8bfa9](https://github.com/stoa-platform/stoa/commit/ec8bfa9e4a731dbf92de0290add4e35eac1b4a9f))
* **observability:** align metrics with Rust gateway — fix SLO 'No data' ([#786](https://github.com/stoa-platform/stoa/issues/786)) ([c0d0c57](https://github.com/stoa-platform/stoa/commit/c0d0c57a0b5490f16fad2173d78220354acb702a))
* **ops:** fix Pushgateway push in Token Observatory ([#931](https://github.com/stoa-platform/stoa/issues/931)) ([efc8957](https://github.com/stoa-platform/stoa/commit/efc89579cf31c9e80a779355bc6c8a38f1f4dc8a))
* **ops:** handle empty EXTRA_HOSTS array with nounset ([#1168](https://github.com/stoa-platform/stoa/issues/1168)) ([ea58cdc](https://github.com/stoa-platform/stoa/commit/ea58cdc76056b90ff8413753acb5f50d6a3fca98))
* **portal:** eliminate all ESLint warnings, ratchet to zero (CAB-1382) ([#726](https://github.com/stoa-platform/stoa/issues/726)) ([b228876](https://github.com/stoa-platform/stoa/commit/b228876301bdf123d397f1c455a1aedb4d038ce2))
* **portal:** load onboarding i18n namespace on wizard mount ([#769](https://github.com/stoa-platform/stoa/issues/769)) ([94ea9b6](https://github.com/stoa-platform/stoa/commit/94ea9b63167c6ae24e1da0ce9cb673a2ae08c4b6))
* **portal:** make number formatting tests locale-agnostic ([#1050](https://github.com/stoa-platform/stoa/issues/1050)) ([cdef54f](https://github.com/stoa-platform/stoa/commit/cdef54f9a4fbf7c4a6cc021d9e7b806b0af203be))
* **portal:** polish dashboard dark-mode, a11y & focus styles (CAB-1471) ([#1180](https://github.com/stoa-platform/stoa/issues/1180)) ([2ef8f42](https://github.com/stoa-platform/stoa/commit/2ef8f4229af862e7e990f5e691f26f31378d320a))
* **portal:** pre-load onboarding and catalog i18n namespaces at startup ([#812](https://github.com/stoa-platform/stoa/issues/812)) ([a7489ab](https://github.com/stoa-platform/stoa/commit/a7489abf9dcb6c5775bce98aff0fda94da67c11d))
* **portal:** remove mock data fallback from MCP server pages ([#771](https://github.com/stoa-platform/stoa/issues/771)) ([3425342](https://github.com/stoa-platform/stoa/commit/3425342c22301dbf42b6df44ba722d30137eaa7d))
* **security:** add clientId to DCR service account template ([#1085](https://github.com/stoa-platform/stoa/issues/1085)) ([bf9cf8e](https://github.com/stoa-platform/stoa/commit/bf9cf8e7b7a9a72c084d7f6ad4c559f065d8d6f7))
* **security:** DDoS mitigation — rate limiting and endpoint hardening ([#736](https://github.com/stoa-platform/stoa/issues/736)) ([250c526](https://github.com/stoa-platform/stoa/commit/250c526082c46d6b9c9faf9550b360786fb1bcb0))
* **security:** resolve symlink in heg-state schema path ([#1178](https://github.com/stoa-platform/stoa/issues/1178)) ([94540d1](https://github.com/stoa-platform/stoa/commit/94540d10703e740d82b1a187fa4018624af24169))
* **ui,portal:** await i18n translations before React render ([#917](https://github.com/stoa-platform/stoa/issues/917)) ([99de16d](https://github.com/stoa-platform/stoa/commit/99de16da28d2b60fe658b21fb3524f6a1a3f81b2))
* **ui:** add missing fireEvent import in FederationAccountDetail test (CAB-1378) ([#722](https://github.com/stoa-platform/stoa/issues/722)) ([9521c35](https://github.com/stoa-platform/stoa/commit/9521c3578539f82c190f5150771421500f1eb48a))
* **ui:** gate PlatformStatus actions by RBAC permission (CAB-1553) ([#1198](https://github.com/stoa-platform/stoa/issues/1198)) ([8b98f30](https://github.com/stoa-platform/stoa/commit/8b98f30f1201710a523a5a7eaccebad0376b6193))
* **ui:** wire dead buttons in 3 console dashboards ([#1149](https://github.com/stoa-platform/stoa/issues/1149)) ([fc1ed38](https://github.com/stoa-platform/stoa/commit/fc1ed38cdde83c109ce5c1b36090e2a8c43b36ec))


### Performance

* **gateway:** optimize proxy hot path — Arc routes, zero-alloc comparisons (CAB-1332) ([#730](https://github.com/stoa-platform/stoa/issues/730)) ([a851b64](https://github.com/stoa-platform/stoa/commit/a851b64aba73b795915e9c4d445b7c4456352e26))
* **gateway:** pre-serialize capabilities + arena L1 optimization (CAB-1558) ([#1215](https://github.com/stoa-platform/stoa/issues/1215)) ([b9f6d98](https://github.com/stoa-platform/stoa/commit/b9f6d987d708ed7006eaf5b751f2fd760269401f))
* **gateway:** prevent thundering herd on tool registry refresh (CAB-1558) ([#1236](https://github.com/stoa-platform/stoa/issues/1236)) ([50eca20](https://github.com/stoa-platform/stoa/commit/50eca209f452455fa451817bbf0372b36872f431))
* **gateway:** skip sync refresh for loaded tenants on tool-not-found (CAB-1558) ([#1233](https://github.com/stoa-platform/stoa/issues/1233)) ([5b831da](https://github.com/stoa-platform/stoa/commit/5b831da8a442abc900407698472fd66af7996f97))
* token optimization — reduce session baseline from 63K to ~15K tokens ([#1163](https://github.com/stoa-platform/stoa/issues/1163)) ([7263fa2](https://github.com/stoa-platform/stoa/commit/7263fa2c21e884edc55856e4f7f143a122859cc4))


### Documentation

* add DEVELOPER.md + update PR template + fix lint thresholds (CAB-1450) ([#987](https://github.com/stoa-platform/stoa/issues/987)) ([8f177ed](https://github.com/stoa-platform/stoa/commit/8f177ed656a4787f896fc395f9a98935e2de1eaf))
* add license header check documentation to CONTRIBUTING.md (CAB-1557) ([#1222](https://github.com/stoa-platform/stoa/issues/1222)) ([5b40bf6](https://github.com/stoa-platform/stoa/commit/5b40bf6c08f25604e7731a66f1f53054a488dd4d))
* add OSS community files and clean internal refs (CAB-1540) ([#1191](https://github.com/stoa-platform/stoa/issues/1191)) ([9043ec1](https://github.com/stoa-platform/stoa/commit/9043ec1ba60e92656944bbf65cb804111b8f8ba9))
* add Q1 2026 competitive benchmark report ([#1025](https://github.com/stoa-platform/stoa/issues/1025)) ([6361e03](https://github.com/stoa-platform/stoa/commit/6361e03d4bb62edefae63ff1b510ead8af25b70d))
* add READMEs + PR template + DEVELOPER.md (CAB-1450) ([#989](https://github.com/stoa-platform/stoa/issues/989)) ([842b3f9](https://github.com/stoa-platform/stoa/commit/842b3f9feb9dcdb58e935f3c5f3fb8504835efa1))
* add REX AI Factory — impact analysis with verified sources ([#1196](https://github.com/stoa-platform/stoa/issues/1196)) ([03c289f](https://github.com/stoa-platform/stoa/commit/03c289fe68ab6fa709715f79b735883f099773a0))
* add roadmap visibility system (CAB-1569) ([#1210](https://github.com/stoa-platform/stoa/issues/1210)) ([081c847](https://github.com/stoa-platform/stoa/commit/081c8478cdc245b834ecf495eb737ed34b9545b7))
* add security pipeline showcase to README (CAB-1330) ([#729](https://github.com/stoa-platform/stoa/issues/729)) ([ab7c97f](https://github.com/stoa-platform/stoa/commit/ab7c97f754c150736f22c4d6dea30792210cbda4))
* **api:** update memory.md with CAB-1601 completion ([#1307](https://github.com/stoa-platform/stoa/issues/1307)) ([8403ab0](https://github.com/stoa-platform/stoa/commit/8403ab0ada8e380dc66990cce329f1b19ead6517))
* **ci:** add release notes system (CAB-1619) ([#1274](https://github.com/stoa-platform/stoa/issues/1274)) ([d93abb0](https://github.com/stoa-platform/stoa/commit/d93abb04b86b1c9a52972240bcd828d8f1065b7a))
* **ci:** fix stale thresholds + add Release Please and Rust toolchain docs ([#842](https://github.com/stoa-platform/stoa/issues/842)) ([7e0bfef](https://github.com/stoa-platform/stoa/commit/7e0bfef6089ce736144dfe61d9904b34e9cb4ae9))
* **ci:** update instance-dispatch with billing split and tmux gotchas ([#1140](https://github.com/stoa-platform/stoa/issues/1140)) ([f55e048](https://github.com/stoa-platform/stoa/commit/f55e048730d55035a0b92f00a1f569dd305bbb43))
* **ci:** update model IDs in autonomous-factory.md to 4.6 ([#806](https://github.com/stoa-platform/stoa/issues/806)) ([8566f6b](https://github.com/stoa-platform/stoa/commit/8566f6b4ee694f4dd1ca7d3191475ce669dfd770))
* **ci:** update model IDs in cost-guardrails.md to 4.6 ([#805](https://github.com/stoa-platform/stoa/issues/805)) ([37c22d5](https://github.com/stoa-platform/stoa/commit/37c22d56ebca0dc880a8f372d06b49577fabe9d6))
* **content:** add post-milestone content update checklist (CAB-371) ([#1066](https://github.com/stoa-platform/stoa/issues/1066)) ([8592ef2](https://github.com/stoa-platform/stoa/commit/8592ef256e3c4845ae8b8027e2cb7c9081084b1e)), closes [#1065](https://github.com/stoa-platform/stoa/issues/1065)
* fix lint threshold docs + add CLI CI note (CAB-1450) ([#975](https://github.com/stoa-platform/stoa/issues/975)) ([d1180a3](https://github.com/stoa-platform/stoa/commit/d1180a3dbc715593b030fbff8840dc6e67b11d0c))
* fix state drift — CAB-1330 and CAB-1367 already Done ([#767](https://github.com/stoa-platform/stoa/issues/767)) ([b34fb24](https://github.com/stoa-platform/stoa/commit/b34fb24155f034ad5148bf5b067af6d06e993c3f))
* fix state drift — CAB-1398 + CAB-86 marked Done ([#803](https://github.com/stoa-platform/stoa/issues/803)) ([e8ab68b](https://github.com/stoa-platform/stoa/commit/e8ab68bc5d30eed7a08c442244a501979a362ada))
* **ops:** add public benchmark methodology + results (CAB-1493) ([8e6f3d0](https://github.com/stoa-platform/stoa/commit/8e6f3d039b25d7712cf40a7972b24d232c848898))
* **ops:** add public benchmark methodology + results (CAB-1493) ([#1123](https://github.com/stoa-platform/stoa/issues/1123)) ([8e6f3d0](https://github.com/stoa-platform/stoa/commit/8e6f3d039b25d7712cf40a7972b24d232c848898))
* polish README + CONTRIBUTING for OSS readiness (CAB-1555) ([#1235](https://github.com/stoa-platform/stoa/issues/1235)) ([8e3d741](https://github.com/stoa-platform/stoa/commit/8e3d741193c2cf83e2ce08648b84a261aac6bab0))
* **process:** add post-milestone public content update checklist (CAB-371) ([#1067](https://github.com/stoa-platform/stoa/issues/1067)) ([97cfe76](https://github.com/stoa-platform/stoa/commit/97cfe76ff789f019df35a135592e09b463b8a8a2))
* sync plan.md + memory.md after Cycle 11 completion ([#1192](https://github.com/stoa-platform/stoa/issues/1192)) ([d1eb68e](https://github.com/stoa-platform/stoa/commit/d1eb68e6a65fd46dfe543a89c54e76bba4eb9fc7))
* sync state files — Cycle 8 close-out + Cycle 9 open ([#772](https://github.com/stoa-platform/stoa/issues/772)) ([d58a1a6](https://github.com/stoa-platform/stoa/commit/d58a1a6020c598864876da4791417098984d4650))
* update memory.md — Gap [#5](https://github.com/stoa-platform/stoa/issues/5) CP API metrics complete ([#800](https://github.com/stoa-platform/stoa/issues/800)) ([2d7cc43](https://github.com/stoa-platform/stoa/commit/2d7cc436f6adf11631f3e72fccd70f7e70abdfc2))
* update memory.md — PR [#771](https://github.com/stoa-platform/stoa/issues/771) portal mock data fix ([#774](https://github.com/stoa-platform/stoa/issues/774)) ([83c2185](https://github.com/stoa-platform/stoa/commit/83c218547aa687e28d80c52e1c0d54652fbc5478))
* update memory.md — PR [#780](https://github.com/stoa-platform/stoa/issues/780) CAB-86 TTL extension done ([#783](https://github.com/stoa-platform/stoa/issues/783)) ([0b4b570](https://github.com/stoa-platform/stoa/commit/0b4b5701b807ba2de0f1b1ce9c37d9cfc94edad1))
* update memory.md + plan.md — PR [#781](https://github.com/stoa-platform/stoa/issues/781) CAB-1398 Phase 3 done ([#787](https://github.com/stoa-platform/stoa/issues/787)) ([8403111](https://github.com/stoa-platform/stoa/commit/8403111eda44db3ac6322fea1f5a0cac1795cbda))
* update memory.md for CAB-1552 completion ([#1212](https://github.com/stoa-platform/stoa/issues/1212)) ([e09fdee](https://github.com/stoa-platform/stoa/commit/e09fdee1ffcae28b81d716226e6c11a4aef267a5))
* update memory.md with CAB-1614 completion ([#1282](https://github.com/stoa-platform/stoa/issues/1282)) ([e0510bd](https://github.com/stoa-platform/stoa/commit/e0510bda9796063b0d877ce696f6e02494be3ed2))
* update memory.md with laptop bootstrap + CF Access setup ([#1177](https://github.com/stoa-platform/stoa/issues/1177)) ([af8fd7e](https://github.com/stoa-platform/stoa/commit/af8fd7ee692100019225394ec69fd1fabf8c02f4))
* update memory.md with PR [#775](https://github.com/stoa-platform/stoa/issues/775) + [#771](https://github.com/stoa-platform/stoa/issues/771) ([#777](https://github.com/stoa-platform/stoa/issues/777)) ([e3470a2](https://github.com/stoa-platform/stoa/commit/e3470a2cd7ea94cded6d7140043292eae2ac3af0))
* update ROADMAP.md with live theme progress ([#1214](https://github.com/stoa-platform/stoa/issues/1214)) ([b6b63c8](https://github.com/stoa-platform/stoa/commit/b6b63c8473a8835621c1840062f0b1042410ac18))
* update state files — CAB-1301 MEGA complete ([#798](https://github.com/stoa-platform/stoa/issues/798)) ([bade94a](https://github.com/stoa-platform/stoa/commit/bade94a12902a1b8d6ff4ab44cac566784a1b39f))
* update state files — CAB-1398 Phase 4 done ([#792](https://github.com/stoa-platform/stoa/issues/792), [#795](https://github.com/stoa-platform/stoa/issues/795)) ([#796](https://github.com/stoa-platform/stoa/issues/796)) ([30cde6a](https://github.com/stoa-platform/stoa/commit/30cde6afcc0a518bd572946fa181b8abebe12aa3))
* update state files — CAB-1399 done ([#789](https://github.com/stoa-platform/stoa/issues/789)) ([8eed953](https://github.com/stoa-platform/stoa/commit/8eed953f7aa798227bbdfa1e0932b2f69b459fc6))
* update state files — CAB-1400 done ([#794](https://github.com/stoa-platform/stoa/issues/794)) ([159b1d3](https://github.com/stoa-platform/stoa/commit/159b1d366132150c3aa29274c8a8afe64eef1f3c))
* update state files — Cycle 8 close-out + demo date March 17 ([#766](https://github.com/stoa-platform/stoa/issues/766)) ([d55e4a3](https://github.com/stoa-platform/stoa/commit/d55e4a33c23803fec5b4be823d008e05c799e207))
* update state files after CAB-1386 Phase 1 merge ([#749](https://github.com/stoa-platform/stoa/issues/749)) ([74086c3](https://github.com/stoa-platform/stoa/commit/74086c3eb455df131ab8bb1465aafaae7b31db77))
* update state files after CAB-1386 Phase 2+3 merge ([#750](https://github.com/stoa-platform/stoa/issues/750)) ([#751](https://github.com/stoa-platform/stoa/issues/751)) ([d1c13f4](https://github.com/stoa-platform/stoa/commit/d1c13f4b56dad0a6139706fbce9bd30f1e5fcebb))

## [2.1.0](https://github.com/stoa-platform/stoa/compare/v0.2.1...v2.1.0-consolidated) (2026-01-24)

See [GitHub Release](https://github.com/stoa-platform/stoa/releases/tag/v2.1.0-consolidated) for details.

## [0.2.1](https://github.com/stoa-platform/stoa/compare/v0.2.0...v0.2.1) (2026-01-08)

Initial public release with Portal subscription API, demo validation script, and MCP gateway integration.

## [0.2.0](https://github.com/stoa-platform/stoa/releases/tag/v0.2.0) (2025-12-15)

Initial release.
