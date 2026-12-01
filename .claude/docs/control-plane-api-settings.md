# Control Plane API settings and migration gotchas

## BASE_DOMAIN — derived URLs recompute on Settings instantiation

The module-level `_BASE_DOMAIN = os.getenv(...)` was
removed. `BASE_DOMAIN` is now a normal Pydantic field, and derived URLs
(`KEYCLOAK_URL`, `GATEWAY_URL`, `GATEWAY_ADMIN_PROXY_URL`, `ARGOCD_URL`,
`ARGOCD_EXTERNAL_URL`, `GRAFANA_URL`, `PROMETHEUS_URL`, `LOGS_URL`,
`VAULT_ADDR`, `CORS_ORIGINS`) are filled in by `_derive_urls_from_base_domain`
— a `model_validator(mode="before")` that uses `setdefault` (presence-based,
not truthiness-based).

**Implication for tests**: `Settings(BASE_DOMAIN="other.tld").KEYCLOAK_URL`
now returns `"https://auth.other.tld"`. Previously frozen at import time at
`"https://auth.gostoa.dev"` — silent test isolation bug.

**Behavior expansion**: an explicit empty-string override
(`Settings(KEYCLOAK_URL="")`) is now **preserved**, where the prior
frozen-default code would have always returned the f-string value. Other
explicit overrides (e.g. `KEYCLOAK_URL="https://kc.foo.io"`) win over
BASE_DOMAIN derivation as before.

If you add a new derived URL field, register it in the validator's `derived`
dict. **Do NOT add new `gostoa.dev` literals** outside the `BASE_DOMAIN`
default and the validator's fallback — Q6 multi-env-ready rule.

**Phase 3-A — empty BASE_DOMAIN rejected**: `Settings(BASE_DOMAIN="")`
(or whitespace-only) now raises a `ValidationError` instead of falling
back silently to `gostoa.dev`. The pre-Phase-3-A behavior masked
mis-templated Helm values (`baseDomain: ""`).

## ENVIRONMENT — fail-closed alias map (Phase 3-A)

The `_normalize_environment` validator
is fail-closed:

- Whitespace-strip + casefold the input.
- If it matches a documented alias
  (`dev` | `development` | `staging` | `test` | `prod` | `production`),
  return the canonical form. `prod` and `development` map to
  `production` and `dev` respectively. Case variations are accepted —
  `PROD`, `Prod`, `Staging`, `PRODUCTION` are all normalized.
- Otherwise raise `ValidationError("ENVIRONMENT=… is not recognized")`.

**Why fail-closed**: `ENVIRONMENT` drives four security gates
(`_gate_sensitive_debug_flags_in_prod`, `_gate_auth_bypass_in_prod`,
`_hydrate_and_validate_git`, `cors_origins_list`) which all
literal-check `== "production"`. Pre-Phase-3-A, any unknown value
(typo `produciton`, alias `live`, case variation `PROD`) silently
bypassed every gate. The fail-closed validator ensures unknown values
never reach the gates with a non-prod meaning.

An `INFO` ops-signal log fires whenever the input differs from the
canonical output (e.g., `prod` → `production`, `Prod` → `production`).

## OpenSearch — audit endpoint vs docs/embedding endpoint

The former standalone `OpenSearchSettings` class (lived in
`src/opensearch/opensearch_integration.py`) is now `Settings.opensearch_audit`
— an `OpenSearchAuditConfig` sub-model in main Settings, mirroring the
`GitProviderConfig` pattern. Hydrated from flat env vars
(`OPENSEARCH_HOST/USER/PASSWORD/VERIFY_CERTS/CA_CERTS/TIMEOUT` + `AUDIT_*`)
by the `_hydrate_opensearch_audit` validator (mode="after").

This is the **audit-logger / search-service endpoint** (currently
`https://opensearch.gostoa.dev` in prod via Helm chart `env.OPENSEARCH_HOST`).

`Settings.OPENSEARCH_URL` (default `http://opensearch.stoa-system.svc...:9200`)
is a **separate** field for docs/embedding search. The two endpoints can —
and in prod often do — point at different OpenSearch clusters. **Do not
conflate.**

**Precedence rule** (Phase 3-C): explicit
`Settings(opensearch_audit=OpenSearchAuditConfig(...))` wins over the
flat env fields. Detection now uses `self.model_fields_set` rather than
the Phase 2 `model_dump()` comparison — passing a default-factory
instance explicitly
(`Settings(opensearch_audit=OpenSearchAuditConfig())`) is correctly
classified as "explicit" and short-circuits the flat-env hydration.
Absence of the kwarg triggers flat-field hydration. The validator emits
a `DEBUG`-level breadcrumb on each path so operators can tell which
branch fired during boot.

**SecretStr boundary**: `opensearch_audit.password` is a `SecretStr`.
Consumer code passing it to OpenSearch client must unwrap with
`.get_secret_value()` (see `src/opensearch/opensearch_integration.py`
`OpenSearchService.connect`).

**Long-term**: rename `OPENSEARCH_URL` → `DOCS_SEARCH_OPENSEARCH_URL` for
disambiguation (deferred to a future cleanup).

**Legacy import compat**: `from src.opensearch.opensearch_integration import
get_settings` still works — the function now returns
`settings.opensearch_audit` (the sub-model) so legacy callers keep working.
The legacy class export `OpenSearchSettings` was removed from
`src/opensearch/__init__.py` — import `OpenSearchAuditConfig` from
`src.config` if you need the type.

## STOA_API_SNAPSHOT_* — error-snapshot config (renamed from STOA_SNAPSHOTS_*)

The error-snapshot Pydantic Settings env prefix was renamed from
`STOA_SNAPSHOTS_*` (plural) to `STOA_API_SNAPSHOT_*` (singular + `_API_`
namespace) to disambiguate from the unrelated `STOA_SNAPSHOT_*` (singular,
in-process ring buffer) on the Rust gateway.

**Legacy alias surface**: each field carries a per-field
`validation_alias=AliasChoices(NEW, OLD)` so the legacy `STOA_SNAPSHOTS_*`
prefix continues to resolve from process env, dotenv, or any other
pydantic-settings source. Legacy usage emits at boot:

- a `WARNING`-level deprecation log line (KEYS only, never values),
- a Prometheus Counter `stoa_deprecated_config_used_total{name="STOA_SNAPSHOTS_*"}`
  (one-shot per `(key, process)` via `_METRIC_EMITTED_KEYS` set + Lock).

**Conflict gate** (Phase 3-B hardened): setting both prefixes for the same
suffix with different values fails boot with `ValueError`. Behaviour:

- **Scoped to declared field suffixes.** The scanner enumerates
  `SnapshotSettings.model_fields` and only checks suffixes
  corresponding to real fields. Leftover env vars matching the prefix
  but no declared field (e.g. `STOA_SNAPSHOTS_FOO_REMOVED_LAST_RELEASE`)
  do NOT trigger spurious boot failures.
- **Honors the `_env_file=` runtime override.** Pydantic-Settings
  consumes that kwarg internally; `SnapshotSettings.__init__` stashes
  it in a `ContextVar` so the validator scans the same dotenv used
  for field resolution (not just the static cwd `.env`). Pass
  `_env_file=None` to disable the dotenv pass entirely.
- **Value-blind error format.** The `ValueError` message lists the
  source key names only — never the conflicting values. Eliminates the
  need for a substring-match secret heuristic at the error boundary
  (which had known false negatives like `DB_DSN`/`JWT_SIG_INPUT`).

Example error:

```
ValueError: Conflicting config for suffix 'STORAGE_BUCKET': sources
['env:STOA_API_SNAPSHOT_STORAGE_BUCKET', 'env:STOA_SNAPSHOTS_STORAGE_BUCKET']
have different values. Remove the legacy STOA_SNAPSHOTS_* key or align
both prefixes to the same value. (Values are intentionally omitted
from this message to avoid leaking secrets.)
```

**Defence-in-depth helpers** (`_is_secret_env_key`, `_redact_value`)
remain available in the module for any future log path that includes
values. They are NOT called by the Phase 3-B validator — the design
contract is "values never leave the process via this path".

**Sunset**: the alias surface (per-field
`AliasChoices`, conflict scanner, masking helpers) can be removed once the
Prometheus Counter reads 0 in prod for 30 consecutive days (evidence-driven,
no fixed calendar).

**Migration**: rename ops env vars from `STOA_SNAPSHOTS_*` to
`STOA_API_SNAPSHOT_*`. Either prefix alone works; both with matching values
work; conflicting values fail boot.

**Schema metadata**: `SnapshotSettings.DEPRECATED_PREFIX_ALIASES: ClassVar[dict[str, str]]`
declares the alias mapping for the CI config-deprecation gate to consume.
