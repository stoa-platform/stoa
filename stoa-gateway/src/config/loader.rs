//! Config loader and accessor methods.
//!
//! Figment-based layered loading (defaults → YAML file → `STOA_*` env → legacy
//! envy keys) plus read-only accessors that encode cross-cluster policy (e.g.,
//! Keycloak backend URL prefers the internal cluster DNS to bypass hairpin NAT
//! on OVH MKS).
//!
//! Env vars for **nested structs** use a double-underscore separator, e.g.
//! `STOA_MTLS__ENABLED=true` sets `mtls.enabled`. Single-underscore forms like
//! `STOA_MTLS_ENABLED` remain no-op for nested fields (historical behaviour,
//! preserved for backward compatibility with k8s manifests in flight).

use figment::{
    providers::{Env, Format, Serialized, Yaml},
    Figment,
};
use std::collections::BTreeMap;
use thiserror::Error;
use tracing::info;

use super::path_safety::is_path_outside_safe_prefixes;
use super::Config;

pub(crate) struct SnapshotSettings<'a> {
    pub url: &'a str,
    pub remote_http: bool,
    pub key: reqwest::header::HeaderValue,
    pub gateway: uuid::Uuid,
    pub path: std::path::PathBuf,
    pub interval: std::num::NonZeroU64,
    pub grace: std::time::Duration,
}

fn same_file(a: &std::path::Path, b: &std::path::Path) -> bool {
    let parent = |p: &std::path::Path| std::path::absolute(p).ok()?.parent()?.canonicalize().ok();
    std::path::absolute(b).is_ok_and(|path| path == a)
        || (a.file_name() == b.file_name() && parent(a).is_some_and(|dir| Some(dir) == parent(b)))
}

impl Config {
    pub(crate) fn snapshot_settings(&self) -> Result<Option<SnapshotSettings<'_>>, &'static str> {
        if !self.subscription_snapshot_enabled {
            return Ok(None);
        }
        let url = self
            .normalized_control_plane_url()
            .filter(|_| !self.standalone)
            .ok_or("requires a control plane URL")?;
        let parsed = url::Url::parse(url).map_err(|_| "invalid control plane URL")?;
        if !parsed.username().is_empty() || parsed.password().is_some() {
            return Err("control plane URL must not contain credentials");
        }
        if !matches!(parsed.scheme(), "http" | "https")
            || parsed.query().is_some()
            || parsed.fragment().is_some()
        {
            return Err("invalid control plane URL");
        }
        let local = match parsed.host().ok_or("requires a control plane host")? {
            url::Host::Domain(name) => matches!(name, "localhost" | "localhost."),
            url::Host::Ipv4(ip) => ip.is_loopback(),
            url::Host::Ipv6(ip) => std::net::IpAddr::V6(ip).to_canonical().is_loopback(),
        };
        let key = self
            .control_plane_api_key
            .as_deref()
            .filter(|k| !k.trim().is_empty())
            .and_then(|k| reqwest::header::HeaderValue::from_str(k).ok())
            .ok_or("requires a valid control plane key")?;
        let gateway = self
            .subscription_snapshot_gateway_id
            .as_deref()
            .and_then(|id| uuid::Uuid::parse_str(id).ok())
            .filter(|id| !id.is_nil())
            .ok_or("requires a non-nil gateway UUID")?;
        let path = self
            .subscription_snapshot_path
            .as_ref()
            .filter(|p| {
                p.is_absolute()
                    && p.file_name().is_some()
                    && !p.components().any(|c| c == std::path::Component::ParentDir)
                    && !self
                        .contract_state_path
                        .as_ref()
                        .is_some_and(|other| same_file(p, other))
            })
            .ok_or("requires a dedicated absolute file path without ..")?;
        let grace = self.subscription_snapshot_grace_secs;
        if !(1..=86400).contains(&grace) {
            return Err("grace must be 1..=86400 seconds");
        }
        let interval = std::num::NonZeroU64::new(self.subscription_snapshot_interval_secs)
            .filter(|i| i.get() < grace)
            .ok_or("interval must be positive and shorter than grace")?;
        Ok(Some(SnapshotSettings {
            url,
            remote_http: parsed.scheme() == "http" && !local,
            key,
            gateway,
            path: path.clone(),
            interval,
            grace: std::time::Duration::from_secs(grace),
        }))
    }
}

/// Errors returned by [`Config::load`] / [`Config::validate`].
///
/// Variants are exhaustive: the gateway refuses to start on any of these
/// instead of silently proceeding with an inconsistent configuration.
#[derive(Debug, Error)]
pub enum ConfigError {
    #[error("invalid idempotency configuration: {0}")]
    Idempotency(&'static str),
    #[error("invalid subscription snapshot configuration: {0}")]
    Snapshot(&'static str),
    /// Figment failed to load/parse the config (YAML syntax, type mismatch, etc.).
    #[error("configuration loading failed: {0}")]
    Load(#[from] figment::Error),

    /// Port must be a non-zero value to bind a TCP listener.
    #[error("invalid port: {0} (expected 1..=65535)")]
    InvalidPort(u16),

    #[error("STOA_STANDALONE=true requires STOA_CONTROL_PLANE_URL to be unset or blank")]
    StandaloneWithControlPlane,

    /// mTLS cannot be safely enabled with an empty trusted-proxy allow list,
    /// because `trusted_proxies: []` documents "accept all sources" (auth bypass
    /// risk). Operators must explicitly list trusted F5/ingress IPs.
    #[error(
        "mtls.enabled=true requires a non-empty mtls.trusted_proxies list \
         (empty = accept all sources = auth bypass). Set \
         `STOA_MTLS__TRUSTED_PROXIES` or the YAML field."
    )]
    MtlsEnabledWithoutTrustedProxies,

    /// `federation_enabled` requires a non-empty list, although its entries are
    /// not applied (see [`Config::warn_unapplied_settings`]).
    #[error(
        "federation_enabled=true requires at least one federation_upstream \
         (set `STOA_FEDERATION_UPSTREAMS` as a JSON array or the YAML list)"
    )]
    FederationEnabledWithoutUpstreams,

    /// `sender_constraint.enabled=true` only makes sense if at least one of
    /// mTLS or DPoP is available to carry the cnf claim.
    #[error(
        "sender_constraint.enabled=true requires mtls.enabled || dpop.enabled \
         (otherwise no binding channel is available)"
    )]
    SenderConstraintWithoutBacking,

    /// Local tool-policy artifacts are only available in autonomous PoC mode.
    #[error("policy_local_artifacts_dir requires poc_agents_enabled=true")]
    PolicyLocalArtifactsRequiresPoc,

    /// Autonomous PoC agent endpoints are not permitted in production.
    #[error("poc_agents_enabled=true is not permitted when environment=prod")]
    PocAgentsForbiddenInProd,

    /// Skipping LLM proxy subscription validation is a local-only mode.
    #[error("llm_proxy_skip_validation=true is not permitted when environment=prod")]
    LlmProxySkipValidationForbiddenInProd,

    /// Local agent admission needs positive capacities and window.
    #[error(
        "poc_agents_enabled=true requires positive poc_max_admission_entries, \
         poc_caller_budget_window_secs, and poc_max_revoked_chains"
    )]
    InvalidPocAdmissionBounds,

    /// An API proxy backend declares an inconsistent access setting.
    #[error("api_proxy backend `{backend}`: {reason}")]
    ApiProxyBackendAccess {
        backend: String,
        reason: &'static str,
    },

    /// `tcp_rate_limit_per_ip` must be a finite positive float when set.
    /// NaN / -inf / +inf would silently disable or fully-open the limiter.
    #[error("tcp_rate_limit_per_ip must be a finite positive f64 when set (got {0})")]
    TcpRateLimitNotFinite(f64),

    /// Below the 5 s validation timeout, a slow answer would already be stale.
    #[error("STOA_SUBSCRIPTION_CACHE_TTL_SECS must be between 5 and 300, got {0}")]
    InvalidSubscriptionCacheTtl(u64),

    /// The quota reset timer requires a nonzero interval.
    #[error(
        "STOA_QUOTA_SYNC_INTERVAL_SECS must be greater than 0 when quota enforcement is enabled"
    )]
    InvalidQuotaSyncInterval,

    /// Backpressure watermarks must satisfy `0 < low <= high <= 1` (finite).
    /// An inverted pair would release before activating and flap on every sample.
    #[error(
        "memory backpressure watermarks must satisfy 0 < low <= high <= 1 \
         (got high={high}, low={low})"
    )]
    InvalidBackpressureWatermarks { high: f64, low: f64 },

    /// MCP entrypoints need an explicit token audience. There is no default,
    /// and a production gateway does not start without it.
    #[error(
        "environment=prod requires mcp_audience (set `STOA_MCP_AUDIENCE` to the \
         resource audience carried by MCP access tokens)"
    )]
    McpAudienceRequired,

    #[error("configure either STOA_MCP_SERVER_ID or STOA_MCP_TOOL_SERVER_IDS")]
    ConflictingMcpToolServerIds,

    #[error("STOA_MCP_TOOL_SERVER_IDS requires non-blank tool names and server IDs")]
    InvalidMcpToolServerIds,

    #[error("ext_authz in prod requires STOA_EXT_AUTHZ_AUDIENCE and non-empty STOA_EXT_AUTHZ_REQUIRED_SCOPES")]
    ExtAuthzProfileRequired,

    /// The `private_key_jwt` key file must exist when its path is configured.
    #[error("keycloak_client_key_path does not point to a readable file: {0}")]
    ClientKeyUnreadable(String),

    /// An explicit assertion audience override must not be blank; leave it
    /// unset to sign for the token request URL.
    #[error(
        "keycloak_client_assertion_audience is set but blank (unset \
         STOA_KEYCLOAK_CLIENT_ASSERTION_AUDIENCE to use the token endpoint URL)"
    )]
    BlankClientAssertionAudience,
}

fn load_error(error: figment::Error) -> ConfigError {
    if error.clone().into_iter().any(|e| {
        e.path
            .iter()
            .any(|field| field == "idempotency_database_url")
    }) {
        ConfigError::Idempotency("expected a PostgreSQL URL")
    } else {
        ConfigError::Load(error)
    }
}

fn non_empty_trimmed(value: &Option<String>) -> Option<&str> {
    value.as_deref().map(str::trim).filter(|s| !s.is_empty())
}

fn normalize_mcp_server_id(id: &str) -> String {
    let id = id.trim();
    match uuid::Uuid::parse_str(id) {
        Ok(uuid) => uuid.to_string(),
        Err(_) => id.to_owned(),
    }
}

impl Config {
    /// Control plane URL after trimming whitespace and treating blank as unset.
    pub fn normalized_control_plane_url(&self) -> Option<&str> {
        non_empty_trimmed(&self.control_plane_url)
    }

    pub(crate) fn serves_mcp_tools(&self) -> bool {
        self.gateway_mode.supports_mcp() || self.poc_agents_enabled
    }

    pub(crate) fn has_mcp_tool_server_ids(&self) -> bool {
        non_empty_trimmed(&self.mcp_server_id).is_some() || !self.mcp_tool_server_ids.is_empty()
    }

    pub(crate) fn mcp_tool_server_id(&self, canonical_name: &str) -> Option<&str> {
        Self::resolve_mcp_tool_server_id(
            self.mcp_server_id.as_deref(),
            &self.mcp_tool_server_ids,
            canonical_name,
        )
    }

    pub(crate) fn resolve_mcp_tool_server_id<'a>(
        default_id: Option<&'a str>,
        tool_ids: &'a BTreeMap<String, String>,
        canonical_name: &str,
    ) -> Option<&'a str> {
        let id = if tool_ids.is_empty() {
            default_id?
        } else {
            tool_ids.get(canonical_name)?.as_str()
        };
        let id = id.trim();
        (!id.is_empty()).then_some(id)
    }

    /// Return the Keycloak backend URL for service-to-service calls.
    ///
    /// Prefers `keycloak_internal_url` (K8s service DNS) over `keycloak_url` (external)
    /// to bypass hairpin NAT issues on OVH MKS and similar cloud providers.
    /// Returns `None` if neither is configured (empty/whitespace counts as unset).
    pub fn keycloak_backend_url(&self) -> Option<&str> {
        non_empty_trimmed(&self.keycloak_internal_url)
            .or_else(|| non_empty_trimmed(&self.keycloak_url))
    }

    /// Return the canonical issuer: the exact value required in the `iss` claim
    /// and published in `authorization_servers`.
    ///
    /// Built from the public `keycloak_url` only. The internal URL is never an
    /// issuer. Returns `None` if the public URL is unset or blank.
    pub fn keycloak_issuer_url(&self) -> Option<String> {
        let base = non_empty_trimmed(&self.keycloak_url)?.trim_end_matches('/');
        let realm = self.keycloak_realm.as_deref().unwrap_or("stoa");
        Some(format!("{base}/realms/{realm}"))
    }

    /// True only when running in explicit local dev mode without Keycloak
    /// and without a Control Plane.
    ///
    /// Empty or whitespace-only URL values are treated as unset. Implicit
    /// `Dev` defaults (`Config::default()` or unset `STOA_ENVIRONMENT`),
    /// staging, production, and any run with a Keycloak or Control Plane URL
    /// return `false`.
    pub fn allows_explicit_local_dev_access(&self) -> bool {
        self.environment == super::Environment::Dev
            && self.environment_explicit
            && non_empty_trimmed(&self.keycloak_url).is_none()
            && non_empty_trimmed(&self.keycloak_internal_url).is_none()
            && self.normalized_control_plane_url().is_none()
    }

    /// Load configuration from file and environment.
    ///
    /// Layer order (later overrides earlier):
    /// 1. `Config::default()` as serialized baseline.
    /// 2. `config.yaml` / `config.yml` / `/etc/stoa/config.yaml` (first one found).
    /// 3. `STOA_*` env vars (`__` splits nested structs — see module-level doc).
    /// 4. Legacy flat env vars (`PORT`, `JWT_SECRET`, …) kept for envy compat.
    #[allow(clippy::result_large_err)]
    pub fn load() -> Result<Self, ConfigError> {
        let mut figment = Figment::new()
            // Start with defaults
            .merge(Serialized::defaults(Config::default()));
        // Track the winning overrides (file -> STOA_* env) without defaults.
        let mut explicit_figment = Figment::new();

        // Try config.yaml if exists. Read the file once and reuse the captured
        // contents for both extraction and environment provenance.
        let config_paths = ["config.yaml", "config.yml", "/etc/stoa/config.yaml"];
        for path in config_paths {
            match std::fs::read_to_string(path) {
                Ok(contents) => {
                    info!(path = path, "Loading config from file");
                    explicit_figment = explicit_figment.merge(Yaml::string(&contents));
                    figment = figment.merge(Yaml::string(&contents));
                    break;
                }
                Err(err) if err.kind() == std::io::ErrorKind::NotFound => continue,
                Err(err) => {
                    return Err(figment::Error::from(format!(
                        "failed to read config file {path}: {err}"
                    ))
                    .into());
                }
            }
        }

        // Environment variables override (STOA_ prefix).
        // `.split("__")` lets nested struct fields be driven via env: e.g.
        // `STOA_MTLS__ENABLED=true` → `mtls.enabled`. Single-underscore forms
        // bind to root-level flat fields only (unchanged behaviour).
        // Materialize the prefixed env provider once and reuse that snapshot
        // for both environment provenance and extraction.
        let env_figment = Figment::from(Env::prefixed("STOA_").split("__"));
        explicit_figment = explicit_figment.merge(env_figment.clone());
        figment = figment.merge(env_figment);

        // Legacy env vars (backward compat with envy)
        figment = figment.merge(Env::raw().only(&[
            "PORT",
            "HOST",
            "JWT_SECRET",
            "KEYCLOAK_URL",
            "KEYCLOAK_REALM",
            "GITLAB_URL",
            "GITLAB_TOKEN",
            "GITLAB_PROJECT_ID",
            "GITHUB_TOKEN",
            "GITHUB_ORG",
            "GITHUB_CATALOG_REPO",
            "GITHUB_GITOPS_REPO",
            "GITHUB_WEBHOOK_SECRET",
            "GIT_PROVIDER",
        ]));

        let mut config: Config = figment.extract().map_err(load_error)?;
        config.mcp_server_id =
            non_empty_trimmed(&config.mcp_server_id).map(normalize_mcp_server_id);
        for id in config.mcp_tool_server_ids.values_mut() {
            *id = normalize_mcp_server_id(id);
        }
        config.environment_explicit = explicit_figment
            .find_value("environment")
            .ok()
            .and_then(|value| value.as_str().and_then(super::Environment::parse_literal))
            .is_some();
        config.memory_limit_explicit = explicit_figment.find_value("memory_limit_mb").is_ok();
        if config.standalone && config.normalized_control_plane_url().is_none() {
            config.control_plane_url = None;
        }

        info!(
            port = config.port,
            host = %config.host,
            control_plane_configured = config.normalized_control_plane_url().is_some(),
            "Configuration loaded"
        );

        Ok(config)
    }

    /// Warn about settings that are accepted but have no effect.
    ///
    /// Call it once logging is initialized: `validate` runs before that, so its
    /// own warnings are not recorded at startup. Never logs the entries, whose
    /// URLs and tokens may be secret.
    pub fn warn_unapplied_settings(&self) {
        if !self.federation_upstreams.is_empty() {
            tracing::warn!(
                upstream_count = self.federation_upstreams.len(),
                "STOA_FEDERATION_UPSTREAMS is set but not applied: no tool is registered from it. \
                 Declare each upstream MCP server as a ToolSet resource (STOA_K8S_ENABLED=true)"
            );
        }
    }

    /// Validate configuration invariants.
    ///
    /// Returns `Err(ConfigError)` for any invariant violation that would lead
    /// to a silent misconfiguration in production (auth bypass, feature that
    /// appears enabled but is a no-op, rate limiter with non-finite values).
    /// Emits `tracing::warn!` for non-critical gaps (e.g., missing control
    /// plane URL) so the gateway can still boot in dev environments.
    #[allow(clippy::result_large_err)]
    pub fn validate(&self) -> Result<(), ConfigError> {
        crate::mcp::idempotency::validate(self).map_err(ConfigError::Idempotency)?;
        self.snapshot_settings().map_err(ConfigError::Snapshot)?;
        // --- Hard invariants (refuse boot) ---

        if self.port == 0 {
            return Err(ConfigError::InvalidPort(self.port));
        }

        if self.standalone && self.normalized_control_plane_url().is_some() {
            return Err(ConfigError::StandaloneWithControlPlane);
        }

        if self.mtls.enabled && self.mtls.trusted_proxies.is_empty() {
            return Err(ConfigError::MtlsEnabledWithoutTrustedProxies);
        }

        if self.federation_enabled && self.federation_upstreams.is_empty() {
            return Err(ConfigError::FederationEnabledWithoutUpstreams);
        }

        if self.sender_constraint.enabled && !(self.mtls.enabled || self.dpop.enabled) {
            return Err(ConfigError::SenderConstraintWithoutBacking);
        }

        if !self.poc_agents_enabled && self.policy_local_artifacts_dir.is_some() {
            return Err(ConfigError::PolicyLocalArtifactsRequiresPoc);
        }

        if self.poc_agents_enabled && self.environment == super::Environment::Prod {
            return Err(ConfigError::PocAgentsForbiddenInProd);
        }

        if self.llm_proxy_skip_validation && self.environment == super::Environment::Prod {
            return Err(ConfigError::LlmProxySkipValidationForbiddenInProd);
        }

        if self.poc_agents_enabled
            && (self.poc_max_admission_entries == 0
                || self.poc_caller_budget_window_secs == 0
                || self.poc_max_revoked_chains == 0)
        {
            return Err(ConfigError::InvalidPocAdmissionBounds);
        }

        for (backend, b) in &self.api_proxy.backends {
            if let Some(reason) = b.access_conflict() {
                return Err(ConfigError::ApiProxyBackendAccess {
                    backend: backend.clone(),
                    reason,
                });
            }
        }

        if let Some(rate) = self.tcp_rate_limit_per_ip {
            if !rate.is_finite() || rate <= 0.0 {
                return Err(ConfigError::TcpRateLimitNotFinite(rate));
            }
        }

        if !(5..=300).contains(&self.subscription_cache_ttl_secs) {
            return Err(ConfigError::InvalidSubscriptionCacheTtl(
                self.subscription_cache_ttl_secs,
            ));
        }

        if self.quota_enforcement_enabled && self.quota_sync_interval_secs == 0 {
            return Err(ConfigError::InvalidQuotaSyncInterval);
        }

        let (high, low) = (
            self.memory_backpressure_high_ratio,
            self.memory_backpressure_low_ratio,
        );
        if !(high.is_finite() && low.is_finite() && low > 0.0 && low <= high && high <= 1.0) {
            return Err(ConfigError::InvalidBackpressureWatermarks { high, low });
        }

        let mcp_audience_missing = self
            .mcp_audience
            .as_deref()
            .is_none_or(|audience| audience.trim().is_empty());
        if mcp_audience_missing && self.environment == super::Environment::Prod {
            return Err(ConfigError::McpAudienceRequired);
        }

        if !self.mcp_tool_server_ids.is_empty() && non_empty_trimmed(&self.mcp_server_id).is_some()
        {
            return Err(ConfigError::ConflictingMcpToolServerIds);
        }
        if self
            .mcp_tool_server_ids
            .iter()
            .any(|(name, id)| name.trim().is_empty() || name.trim() != name || id.trim().is_empty())
        {
            return Err(ConfigError::InvalidMcpToolServerIds);
        }

        if self.ext_authz_grpc_addr.is_some() {
            let missing = self
                .ext_authz_audience
                .as_deref()
                .is_none_or(|a| a.trim().is_empty());
            let empty_scopes = self.ext_authz_required_scopes.is_empty()
                || self
                    .ext_authz_required_scopes
                    .iter()
                    .any(|s| s.trim().is_empty());
            if self.environment == super::Environment::Prod && (missing || empty_scopes) {
                return Err(ConfigError::ExtAuthzProfileRequired);
            }
            if missing {
                tracing::warn!("ext_authz audience missing: listener will deny all requests and remain not ready");
            }
            if empty_scopes {
                tracing::warn!("ext_authz required scopes are empty or invalid");
            }
        }

        if let Some(ref key_path) = self.keycloak_client_key_path {
            let readable = std::fs::File::open(key_path)
                .and_then(|file| file.metadata())
                .is_ok_and(|metadata| metadata.is_file());
            if !readable {
                return Err(ConfigError::ClientKeyUnreadable(key_path.clone()));
            }
        }

        if self
            .keycloak_client_assertion_audience
            .as_deref()
            .is_some_and(|audience| audience.trim().is_empty())
        {
            return Err(ConfigError::BlankClientAssertionAudience);
        }

        // --- Soft warnings (proceed) ---

        if mcp_audience_missing {
            tracing::warn!(
                "STOA_MCP_AUDIENCE not set - MCP entrypoints will reject authenticated requests"
            );
        }

        let has_control_plane = self.normalized_control_plane_url().is_some();
        let has_keycloak = self.keycloak_backend_url().is_some();

        if self.keycloak_client_key_path.is_none() && has_control_plane {
            tracing::warn!(
                "STOA_KEYCLOAK_CLIENT_KEY_PATH not set - tenant tool permissions cannot be read, \
                 tool calls will be denied"
            );
        }

        if !has_control_plane {
            tracing::warn!("CONTROL_PLANE_URL not set - some features will be disabled");
        }

        if self.jwt_secret.is_none() && !has_keycloak {
            tracing::warn!("No JWT_SECRET or KEYCLOAK_URL - auth will be limited");
        }

        // CAB-2165 Bundle 2 / P2-11 GW-2 defense-in-depth: warn when a
        // filesystem path field resolves outside canonical STOA prefixes
        // (/etc/stoa, /var/stoa, /opt/stoa). Never rejects — operator keeps
        // control; the warning surfaces typos and misconfigured mounts.
        if let Some(ref p) = self.policy_path {
            super::path_safety::warn_if_unsafe("policy_path", p);
        }
        for (field, path) in [
            ("decisions_trust_jwks_file", &self.decisions_trust_jwks_file),
            ("policy_trust_jwks_file", &self.policy_trust_jwks_file),
            ("source_rights_jwks_file", &self.source_rights_jwks_file),
        ] {
            // Field only: the trust key set location never reaches the logs.
            if path.as_deref().is_some_and(is_path_outside_safe_prefixes) {
                tracing::warn!(field, "outside safe prefixes");
            }
        }
        if let Some(ref p) = self.ip_blocklist_file {
            super::path_safety::warn_if_unsafe("ip_blocklist_file", p);
        }
        if let Some(ref p) = self.prompt_cache_watch_dir {
            super::path_safety::warn_if_unsafe("prompt_cache_watch_dir", p);
        }

        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::{Config, ConfigError};
    use serde_json::json;

    #[test]
    fn regression_idempotency_redacts_chained_load_error() {
        let secret = figment::Error::from("sentinel").with_path("idempotency_database_url");
        let other = figment::Error::from("invalid port").with_path("port");
        let error = super::load_error(secret.chain(other));
        assert!(!format!("{error} {error:?}").contains("sentinel"));
        assert!(matches!(error, ConfigError::Idempotency(_)));
    }

    /// Regression test for PR #1814: OAuth proxy endpoints must use
    /// keycloak_internal_url when available, to bypass hairpin NAT on OVH MKS.
    /// Root cause: proxy.rs used config.keycloak_url (external) for backend
    /// calls, causing 502 on DCR registration from inside the cluster.
    #[test]
    fn regression_keycloak_backend_url_prefers_internal() {
        let mut config = Config::default();

        // No URLs configured → None
        assert!(config.keycloak_backend_url().is_none());

        // Only external URL → returns external
        config.keycloak_url = Some("https://auth.gostoa.dev".to_string());
        assert_eq!(
            config.keycloak_backend_url(),
            Some("https://auth.gostoa.dev")
        );

        // Both configured → internal wins (bypasses hairpin NAT)
        config.keycloak_internal_url =
            Some("http://keycloak.stoa-system.svc.cluster.local:8080".to_string());
        assert_eq!(
            config.keycloak_backend_url(),
            Some("http://keycloak.stoa-system.svc.cluster.local:8080")
        );

        // Only internal URL → returns internal
        config.keycloak_url = None;
        assert_eq!(
            config.keycloak_backend_url(),
            Some("http://keycloak.stoa-system.svc.cluster.local:8080")
        );
    }

    #[test]
    fn keycloak_issuer_url_uses_public_url_only() {
        let mut config = Config {
            keycloak_internal_url: Some("http://keycloak.internal:8080".to_string()),
            ..Config::default()
        };
        assert_eq!(config.keycloak_issuer_url(), None);

        config.keycloak_url = Some("  ".to_string());
        assert_eq!(config.keycloak_issuer_url(), None);

        config.keycloak_url = Some(" https://example.com/auth/ ".to_string());
        assert_eq!(
            config.keycloak_issuer_url().as_deref(),
            Some("https://example.com/auth/realms/stoa")
        );
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn test_load_with_defaults() {
        // Wrap in figment::Jail so this test takes the same global LOCK as
        // the enum env-var tests below (CAB-2165 Bundle 1). Without it, a
        // parallel Jail test that sets `STOA_GIT_PROVIDER=bitbucket` can
        // leak into this test's `Config::load()` call and trip the strict
        // enum parser.
        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            let config = Config::load().expect("Should load defaults");
            assert_eq!(config.port, 8080);
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail returns figment::Error
    fn regression_upstream_ca_env() {
        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_UPSTREAM_CA_CERT", "/etc/stoa/roots.pem");
            assert_eq!(
                Config::load().unwrap().upstream_ca_cert.as_deref(),
                Some("/etc/stoa/roots.pem")
            );
            Ok(())
        });
    }

    #[test]
    fn test_validate_rejects_inconsistent_public_proxy_backend() {
        for (extra, ok) in [
            (json!({ "public": true, "auth_type": "none" }), true),
            (json!({ "public": true }), false),
            (json!({ "public": true, "auth_type": "api_key" }), false),
            (
                json!({ "public": true, "auth_type": "none", "required_scopes": ["s"] }),
                false,
            ),
            (
                json!({ "public": true, "auth_type": "none", "required_roles": ["r"] }),
                false,
            ),
            (json!({ "required_scopes": ["s"] }), true),
        ] {
            let mut b = json!({ "base_url": "http://upstream.invalid" });
            b.as_object_mut()
                .unwrap()
                .extend(extra.as_object().unwrap().clone());
            let config = Config {
                api_proxy: serde_json::from_value(json!({ "backends": { "t": b } })).unwrap(),
                ..Config::default()
            };
            let r = config.validate();
            assert_eq!(r.is_ok(), ok, "{extra}");
            if !ok {
                assert!(
                    matches!(r, Err(ConfigError::ApiProxyBackendAccess { .. })),
                    "{extra}"
                );
            }
        }
    }

    #[test]
    fn test_validate_accepts_default_config() {
        let config = Config::default();
        // Default config has no CP URL and no JWT — validate logs warnings
        // but does not fail.
        config.validate().expect("default config must validate");
    }

    /// The trust key set location stays out of validation logs and of the
    /// `Config` `Debug` output, even when it sits outside the safe prefixes.
    #[test]
    fn trust_key_set_path_is_withheld_from_diagnostics() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;
        let path = "/srv/synthetic-mount/trust-keys.json";
        let config = Config {
            decisions_trust_jwks_file: Some(path.to_string()),
            policy_trust_jwks_file: Some(path.to_string()),
            source_rights_jwks_file: Some(path.to_string()),
            ..Config::default()
        };
        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_writer(logs.clone())
            .with_ansi(false)
            .finish();
        tracing::subscriber::with_default(subscriber, || config.validate().unwrap());
        let captured = String::from_utf8(logs.0.lock().clone()).unwrap();
        assert!(captured.contains("decisions_trust_jwks_file"), "{captured}");
        assert!(captured.contains("policy_trust_jwks_file"), "{captured}");
        assert!(captured.contains("source_rights_jwks_file"), "{captured}");
        assert!(!captured.contains(path), "{captured}");
        assert!(!format!("{config:?}").contains(path));
    }

    #[test]
    fn test_validate_rejects_prod_without_mcp_audience() {
        for audience in [None, Some(String::new()), Some("  ".to_string())] {
            let config = Config {
                environment: super::super::Environment::Prod,
                mcp_audience: audience,
                ..Config::default()
            };
            match config.validate() {
                Err(ConfigError::McpAudienceRequired) => {}
                other => panic!("expected McpAudienceRequired, got {:?}", other),
            }
        }
    }

    #[test]
    fn test_validate_accepts_prod_with_mcp_audience() {
        let config = Config {
            environment: super::super::Environment::Prod,
            mcp_audience: Some("stoa-mcp".to_string()),
            ..Config::default()
        };
        config
            .validate()
            .expect("prod with an explicit MCP audience must validate");
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn test_prod_startup_fails_without_mcp_audience_env() {
        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_ENVIRONMENT", "prod");
            let config = Config::load().expect("load");
            assert!(config.mcp_audience.is_none(), "no default audience");
            assert!(matches!(
                config.validate(),
                Err(ConfigError::McpAudienceRequired)
            ));

            jail.set_env("STOA_MCP_AUDIENCE", "stoa-mcp");
            let config = Config::load().expect("load");
            assert_eq!(config.mcp_audience.as_deref(), Some("stoa-mcp"));
            config.validate().expect("audience set");
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn test_tool_server_ids_from_environment() {
        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env(
                "STOA_MCP_SERVER_ID",
                "  29DC96D7-EAC0-4DC4-A775-B8B8DD1322A5  ",
            );
            let config = Config::load().expect("load default server ID");
            assert_eq!(
                config.mcp_tool_server_id("example"),
                Some("29dc96d7-eac0-4dc4-a775-b8b8dd1322a5")
            );

            jail.set_env("STOA_MCP_SERVER_ID", " ");
            jail.set_env(
                "STOA_MCP_TOOL_SERVER_IDS",
                r#"{"Case_Sensitive":" POC-Slug ","other":"29DC96D7-EAC0-4DC4-A775-B8B8DD1322A5"}"#,
            );
            let config = Config::load().expect("load tool server IDs");
            assert_eq!(
                config.mcp_tool_server_id("Case_Sensitive"),
                Some("POC-Slug")
            );
            assert_eq!(
                config.mcp_tool_server_id("other"),
                Some("29dc96d7-eac0-4dc4-a775-b8b8dd1322a5")
            );
            assert_eq!(config.mcp_tool_server_id("case_sensitive"), None);
            config.validate().expect("blank default with a tool map");

            jail.set_env("STOA_MCP_SERVER_ID", "default-server");
            let config = Config::load().expect("load conflicting server settings");
            assert!(matches!(
                config.validate(),
                Err(ConfigError::ConflictingMcpToolServerIds)
            ));
            Ok(())
        });
    }

    #[test]
    fn test_validate_rejects_missing_client_key_file() {
        let dir = tempfile::tempdir().unwrap();
        let config = Config {
            keycloak_client_key_path: Some(dir.path().join("absent.pem").display().to_string()),
            ..Config::default()
        };
        assert!(matches!(
            config.validate(),
            Err(ConfigError::ClientKeyUnreadable(_))
        ));

        let key = dir.path().join("key.pem");
        std::fs::write(&key, "placeholder").unwrap();
        let config = Config {
            keycloak_client_key_path: Some(key.display().to_string()),
            ..Config::default()
        };
        config.validate().expect("existing key file");
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn regression_blank_client_assertion_audience_fails_fast() {
        let public = "http://localhost:8080/realms/stoa/protocol/openid-connect/token";
        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            let config = Config::load().expect("load without override");
            assert!(config.keycloak_client_assertion_audience.is_none());
            config
                .validate()
                .expect("absent override keeps the default");

            jail.set_env("STOA_KEYCLOAK_CLIENT_ASSERTION_AUDIENCE", public);
            let config = Config::load().expect("load exact override");
            assert_eq!(
                config.keycloak_client_assertion_audience.as_deref(),
                Some(public)
            );
            config.validate().expect("non-blank override");

            for blank in ["", " \t "] {
                jail.set_env("STOA_KEYCLOAK_CLIENT_ASSERTION_AUDIENCE", blank);
                let config = Config::load().expect("load blank env override");
                assert!(matches!(
                    config.validate(),
                    Err(ConfigError::BlankClientAssertionAudience)
                ));
            }

            jail.clear_env();
            jail.create_file("config.yaml", "keycloak_client_assertion_audience: '  '\n")?;
            let config = Config::load().expect("load blank YAML override");
            assert!(matches!(
                config.validate(),
                Err(ConfigError::BlankClientAssertionAudience)
            ));
            Ok(())
        });
    }

    #[test]
    fn test_validate_rejects_port_zero() {
        let config = Config {
            port: 0,
            ..Config::default()
        };
        match config.validate() {
            Err(ConfigError::InvalidPort(0)) => {}
            other => panic!("expected InvalidPort(0), got {:?}", other),
        }
    }

    #[test]
    fn test_validate_poc_admission_bounds() {
        for (max_entries, window_secs) in [(0, 900), (10, 0)] {
            let mut config = Config {
                poc_agents_enabled: true,
                poc_max_admission_entries: max_entries,
                poc_caller_budget_window_secs: window_secs,
                ..Config::default()
            };
            assert!(matches!(
                config.validate(),
                Err(ConfigError::InvalidPocAdmissionBounds)
            ));
            config.poc_agents_enabled = false;
            config.validate().expect("PoC disabled");
        }
    }

    #[test]
    #[allow(clippy::result_large_err)]
    fn test_validate_rejects_policy_local_artifacts_dir_without_poc() {
        for dir in ["/tmp/policies", ""] {
            let mut config = Config {
                poc_agents_enabled: false,
                policy_local_artifacts_dir: Some(dir.to_string()),
                ..Config::default()
            };
            assert!(matches!(
                config.validate(),
                Err(ConfigError::PolicyLocalArtifactsRequiresPoc)
            ));

            config.poc_agents_enabled = true;
            config
                .validate()
                .expect("policy_local_artifacts_dir allowed when PoC enabled");
        }

        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_POLICY_LOCAL_ARTIFACTS_DIR", "/tmp/policies");
            let cfg = Config::load().expect("load");
            assert!(matches!(
                cfg.validate(),
                Err(ConfigError::PolicyLocalArtifactsRequiresPoc)
            ));
            Ok(())
        });
    }

    #[test]
    fn subscription_cache_ttl_is_bounded() {
        for (ttl, valid) in [(0, false), (4, false), (5, true), (300, true), (301, false)] {
            let config = Config {
                subscription_cache_ttl_secs: ttl,
                ..Config::default()
            };
            let refused = matches!(
                config.validate(),
                Err(ConfigError::InvalidSubscriptionCacheTtl(got)) if got == ttl
            );
            assert_eq!(refused, !valid, "{ttl}");
        }
    }

    #[test]
    #[allow(clippy::result_large_err)]
    fn test_validate_rejects_zero_poc_max_revoked_chains() {
        let mut config = Config {
            poc_agents_enabled: true,
            poc_max_revoked_chains: 0,
            ..Config::default()
        };
        assert!(matches!(
            config.validate(),
            Err(ConfigError::InvalidPocAdmissionBounds)
        ));

        config.poc_max_revoked_chains = 1;
        config
            .validate()
            .expect("positive poc_max_revoked_chains must validate");

        config.poc_max_revoked_chains = 0;
        config.poc_agents_enabled = false;
        config.validate().expect("PoC disabled");

        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_POC_AGENTS_ENABLED", "true");
            jail.set_env("STOA_POC_MAX_REVOKED_CHAINS", "0");
            let cfg = Config::load().expect("load");
            assert!(matches!(
                cfg.validate(),
                Err(ConfigError::InvalidPocAdmissionBounds)
            ));
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)]
    fn test_validate_rejects_poc_agents_in_prod() {
        let config = Config {
            environment: super::super::Environment::Prod,
            mcp_audience: Some("stoa-mcp".to_string()),
            poc_agents_enabled: true,
            ..Config::default()
        };
        assert!(matches!(
            config.validate(),
            Err(ConfigError::PocAgentsForbiddenInProd)
        ));

        let prod_disabled = Config {
            environment: super::super::Environment::Prod,
            mcp_audience: Some("stoa-mcp".to_string()),
            poc_agents_enabled: false,
            ..Config::default()
        };
        prod_disabled
            .validate()
            .expect("prod with PoC disabled must validate");

        for env in [
            super::super::Environment::Dev,
            super::super::Environment::Staging,
        ] {
            let non_prod = Config {
                environment: env,
                poc_agents_enabled: true,
                ..Config::default()
            };
            non_prod
                .validate()
                .expect("non-prod with PoC enabled must validate");
        }

        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_ENVIRONMENT", "prod");
            jail.set_env("STOA_MCP_AUDIENCE", "stoa-mcp");
            jail.set_env("STOA_POC_AGENTS_ENABLED", "true");
            let cfg = Config::load().expect("load");
            assert!(matches!(
                cfg.validate(),
                Err(ConfigError::PocAgentsForbiddenInProd)
            ));
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn regression_llm_proxy_skip_validation_refused_in_prod() {
        let prod_skip = Config {
            environment: super::super::Environment::Prod,
            mcp_audience: Some("stoa-mcp".to_string()),
            llm_proxy_skip_validation: true,
            ..Config::default()
        };
        assert!(matches!(
            prod_skip.validate(),
            Err(ConfigError::LlmProxySkipValidationForbiddenInProd)
        ));

        let prod_validated = Config {
            llm_proxy_skip_validation: false,
            ..prod_skip
        };
        prod_validated
            .validate()
            .expect("prod with LLM proxy validation must validate");

        for env in [
            super::super::Environment::Dev,
            super::super::Environment::Staging,
        ] {
            let non_prod = Config {
                environment: env,
                llm_proxy_skip_validation: true,
                ..Config::default()
            };
            non_prod
                .validate()
                .expect("non-prod with skip validation must validate");
        }

        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_ENVIRONMENT", "prod");
            jail.set_env("STOA_MCP_AUDIENCE", "stoa-mcp");
            jail.set_env("STOA_LLM_PROXY_SKIP_VALIDATION", "true");
            let cfg = Config::load().expect("load");
            assert!(matches!(
                cfg.validate(),
                Err(ConfigError::LlmProxySkipValidationForbiddenInProd)
            ));
            Ok(())
        });

        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_ENVIRONMENT", "staging");
            jail.set_env("STOA_LLM_PROXY_SKIP_VALIDATION", "true");
            let cfg = Config::load().expect("load");
            cfg.validate()
                .expect("staging with skip validation must start");
            Ok(())
        });
    }

    #[test]
    fn test_validate_rejects_mtls_without_trusted_proxies() {
        let mut config = Config::default();
        config.mtls.enabled = true;
        config.mtls.trusted_proxies.clear();
        match config.validate() {
            Err(ConfigError::MtlsEnabledWithoutTrustedProxies) => {}
            other => panic!("expected MtlsEnabledWithoutTrustedProxies, got {:?}", other),
        }
    }

    #[test]
    fn test_validate_accepts_mtls_with_trusted_proxies() {
        let mut config = Config::default();
        config.mtls.enabled = true;
        config.mtls.trusted_proxies = vec!["10.0.0.0/8".to_string()];
        config.validate().expect("must accept mtls + trusted proxy");
    }

    #[test]
    fn test_validate_rejects_federation_without_upstreams() {
        let config = Config {
            federation_enabled: true,
            federation_upstreams: Vec::new(),
            ..Config::default()
        };
        match config.validate() {
            Err(ConfigError::FederationEnabledWithoutUpstreams) => {}
            other => panic!(
                "expected FederationEnabledWithoutUpstreams, got {:?}",
                other
            ),
        }
    }

    #[tokio::test]
    async fn regression_unapplied_federation_upstreams_warn_without_credentials() {
        use crate::control_plane::tool_proxy::tests::capture_logs;

        let mut config = Config::default();
        let ((), logs) = capture_logs(async { config.warn_unapplied_settings() }).await;
        assert!(logs.is_empty(), "{logs}");

        config.federation_enabled = true;
        config.federation_upstreams = serde_json::from_value(serde_json::json!([{
            "url": "https://user:url-marker@upstream.test/mcp", "auth_token": "REPLACE_ME"
        }]))
        .unwrap();
        config.validate().expect("existing deployments still start");
        let ((), logs) = capture_logs(async { config.warn_unapplied_settings() }).await;
        assert_eq!(logs.lines().count(), 1);
        for expected in ["WARN", "not applied", "ToolSet", "upstream_count=1"] {
            assert!(logs.contains(expected), "missing {expected}: {logs}");
        }
        for hidden in ["url-marker", "REPLACE_ME", "upstream.test"] {
            assert!(!logs.contains(hidden), "unexpected {hidden}: {logs}");
        }
    }

    #[test]
    fn test_validate_rejects_sender_constraint_without_backing() {
        // both mtls + dpop off, sender_constraint enabled
        let mut config = Config::default();
        config.sender_constraint.enabled = true;
        config.mtls.enabled = false;
        config.dpop.enabled = false;
        match config.validate() {
            Err(ConfigError::SenderConstraintWithoutBacking) => {}
            other => panic!("expected SenderConstraintWithoutBacking, got {:?}", other),
        }
    }

    #[test]
    fn test_validate_accepts_sender_constraint_with_dpop_only() {
        let mut config = Config::default();
        config.sender_constraint.enabled = true;
        config.dpop.enabled = true;
        config
            .validate()
            .expect("dpop alone is enough backing for sender_constraint");
    }

    #[test]
    fn test_validate_rejects_tcp_rate_limit_infinity() {
        let config = Config {
            tcp_rate_limit_per_ip: Some(f64::INFINITY),
            ..Config::default()
        };
        match config.validate() {
            Err(ConfigError::TcpRateLimitNotFinite(r)) if r.is_infinite() => {}
            other => panic!("expected TcpRateLimitNotFinite, got {:?}", other),
        }
    }

    #[test]
    fn test_validate_rejects_tcp_rate_limit_nan() {
        let config = Config {
            tcp_rate_limit_per_ip: Some(f64::NAN),
            ..Config::default()
        };
        match config.validate() {
            Err(ConfigError::TcpRateLimitNotFinite(r)) if r.is_nan() => {}
            other => panic!("expected TcpRateLimitNotFinite(NaN), got {:?}", other),
        }
    }

    #[test]
    fn test_validate_accepts_none_tcp_rate_limit() {
        let config = Config {
            tcp_rate_limit_per_ip: None,
            ..Config::default()
        };
        config.validate().expect("None is the documented disable");
    }

    #[test]
    fn test_validate_accepts_positive_finite_tcp_rate_limit() {
        let config = Config {
            tcp_rate_limit_per_ip: Some(10.0),
            ..Config::default()
        };
        config.validate().expect("positive finite must validate");
    }

    #[test]
    fn regression_quota_sync_interval_rejects_zero_when_enabled() {
        let config = Config {
            quota_enforcement_enabled: true,
            quota_sync_interval_secs: 0,
            ..Config::default()
        };
        let error = config
            .validate()
            .expect_err("zero interval must be rejected");
        assert!(matches!(error, ConfigError::InvalidQuotaSyncInterval));
        assert!(error.to_string().contains("STOA_QUOTA_SYNC_INTERVAL_SECS"));
    }

    #[test]
    fn regression_quota_sync_interval_accepts_one_when_enabled() {
        let config = Config {
            quota_enforcement_enabled: true,
            quota_sync_interval_secs: 1,
            ..Config::default()
        };
        assert!(config.validate().is_ok());
    }

    #[test]
    fn regression_quota_sync_interval_accepts_zero_when_disabled() {
        let config = Config {
            quota_enforcement_enabled: false,
            quota_sync_interval_secs: 0,
            ..Config::default()
        };
        assert!(config.validate().is_ok());
    }

    #[test]
    fn regression_quota_sync_interval_accepts_default_config() {
        assert!(Config::default().validate().is_ok());
    }

    #[test]
    fn regression_validate_backpressure_watermarks() {
        Config::default()
            .validate()
            .expect("default watermarks (0.80 / 0.70) are valid");
        for (high, low) in [
            (0.7, 0.8),
            (0.8, 0.0),
            (1.2, 0.7),
            (f64::NAN, 0.7),
            (0.8, f64::INFINITY),
        ] {
            let config = Config {
                memory_backpressure_high_ratio: high,
                memory_backpressure_low_ratio: low,
                ..Config::default()
            };
            assert!(
                matches!(
                    config.validate(),
                    Err(ConfigError::InvalidBackpressureWatermarks { .. })
                ),
                "high={high} low={low} must be rejected"
            );
        }
        let equal = Config {
            memory_backpressure_high_ratio: 0.8,
            memory_backpressure_low_ratio: 0.8,
            ..Config::default()
        };
        equal.validate().expect("low == high disables hysteresis");
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn env_vars_set_connection_limits_and_watermarks() {
        use figment::providers::{Env, Serialized};
        use figment::{Figment, Jail};

        Jail::expect_with(|jail| {
            jail.set_env("STOA_HTTP_IDLE_TIMEOUT_SECS", "30");
            jail.set_env("STOA_HTTP_HEADER_READ_TIMEOUT_SECS", "5");
            jail.set_env("STOA_HTTP_MAX_CONNECTIONS", "2048");
            jail.set_env("STOA_MEMORY_BACKPRESSURE_HIGH_RATIO", "0.85");
            jail.set_env("STOA_MEMORY_BACKPRESSURE_LOW_RATIO", "0.6");
            let figment = Figment::new()
                .merge(Serialized::defaults(Config::default()))
                .merge(Env::prefixed("STOA_").split("__"));
            let cfg: Config = figment.extract()?;
            assert_eq!(cfg.http_idle_timeout_secs, 30);
            assert_eq!(cfg.http_header_read_timeout_secs, 5);
            assert_eq!(cfg.http_max_connections, 2048);
            assert_eq!(cfg.memory_backpressure_high_ratio, 0.85);
            assert_eq!(cfg.memory_backpressure_low_ratio, 0.6);
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)] // Figment's Jail callback requires figment::Error.
    fn memory_budget_tracks_explicit_config_and_loads_liveness_grace() {
        figment::Jail::expect_with(|jail| {
            jail.clear_env();
            let defaults = Config::load().expect("default config");
            assert!(!defaults.memory_limit_explicit);
            assert_eq!(defaults.memory_limit_mb, 512);
            assert_eq!(defaults.backpressure_liveness_fail_after_secs, 300);

            jail.create_file("config.yaml", "memory_limit_mb: 512\n")?;
            let yaml = Config::load().expect("YAML config");
            assert!(yaml.memory_limit_explicit);
            assert_eq!(yaml.memory_limit_mb, 512);

            jail.set_env("STOA_MEMORY_LIMIT_MB", "768");
            jail.set_env("STOA_BACKPRESSURE_LIVENESS_FAIL_AFTER_SECS", "0");
            let env = Config::load().expect("environment config");
            assert!(env.memory_limit_explicit);
            assert_eq!(env.memory_limit_mb, 768);
            assert_eq!(env.backpressure_liveness_fail_after_secs, 0);
            Ok(())
        });
    }

    // CAB-2165 Bundle 1: verify that env vars pick up the enum deserialization
    // path too, not just YAML. `figment::Jail` provides a hermetic env scope so
    // these tests don't race with others that `set_var`/`remove_var` globally.

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn env_var_sets_git_provider_to_github() {
        use figment::providers::{Env, Serialized};
        use figment::{Figment, Jail};

        Jail::expect_with(|jail| {
            jail.set_env("STOA_GIT_PROVIDER", "github");
            let figment = Figment::new()
                .merge(Serialized::defaults(Config::default()))
                .merge(Env::prefixed("STOA_").split("__"));
            let cfg: Config = figment.extract()?;
            assert_eq!(cfg.git_provider, super::super::GitProvider::Github);
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn env_var_sets_environment_to_prod() {
        use figment::providers::{Env, Serialized};
        use figment::{Figment, Jail};

        Jail::expect_with(|jail| {
            jail.set_env("STOA_ENVIRONMENT", "prod");
            let figment = Figment::new()
                .merge(Serialized::defaults(Config::default()))
                .merge(Env::prefixed("STOA_").split("__"));
            let cfg: Config = figment.extract()?;
            assert_eq!(cfg.environment, super::super::Environment::Prod);
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)] // figment::Jail closure returns Result<(), figment::Error>
    fn env_var_rejects_unknown_git_provider() {
        use figment::providers::{Env, Serialized};
        use figment::{Figment, Jail};

        Jail::expect_with(|jail| {
            jail.set_env("STOA_GIT_PROVIDER", "bitbucket");
            let figment = Figment::new()
                .merge(Serialized::defaults(Config::default()))
                .merge(Env::prefixed("STOA_").split("__"));
            let err = figment
                .extract::<Config>()
                .expect_err("unknown variant must not deserialize");
            let msg = format!("{err:?}");
            assert!(
                msg.contains("unknown variant") || msg.contains("bitbucket"),
                "error should surface the rejected value: {msg}"
            );
            Ok(())
        });
    }

    #[test]
    fn explicit_local_dev_access_requires_explicit_dev_and_no_idp_or_cp() {
        let default_cfg = Config::default();
        assert!(!default_cfg.environment_explicit);
        assert!(!default_cfg.allows_explicit_local_dev_access());

        let mut cfg = Config {
            environment: super::super::Environment::Dev,
            environment_explicit: true,
            ..Config::default()
        };
        assert!(cfg.allows_explicit_local_dev_access());

        // Blank / whitespace URLs count as unset.
        cfg.keycloak_url = Some("   ".to_string());
        cfg.keycloak_internal_url = Some("".to_string());
        cfg.control_plane_url = Some("\t ".to_string());
        assert!(cfg.allows_explicit_local_dev_access());

        // Setting any Keycloak or Control Plane URL re-locks access.
        cfg.keycloak_url = Some("https://auth.example.com".to_string());
        assert!(!cfg.allows_explicit_local_dev_access());
        cfg.keycloak_url = None;

        cfg.keycloak_internal_url = Some("http://keycloak.internal:8080".to_string());
        assert!(!cfg.allows_explicit_local_dev_access());
        cfg.keycloak_internal_url = None;

        cfg.control_plane_url = Some("http://127.0.0.1:8000".to_string());
        assert!(!cfg.allows_explicit_local_dev_access());
        cfg.control_plane_url = None;

        // Staging and Prod never allow explicit local dev access.
        for env in [
            super::super::Environment::Staging,
            super::super::Environment::Prod,
        ] {
            cfg.environment = env;
            assert!(!cfg.allows_explicit_local_dev_access(), "{env:?}");
        }
    }

    #[test]
    #[allow(clippy::result_large_err)]
    fn environment_load_tracks_explicit_env_and_file_and_rejects_unknown() {
        use figment::Jail;

        // Absent STOA_ENVIRONMENT stays implicit Dev (locked).
        Jail::expect_with(|jail| {
            jail.clear_env();
            let cfg = Config::load().expect("default load");
            assert_eq!(cfg.environment, super::super::Environment::Dev);
            assert!(!cfg.environment_explicit);
            assert!(!cfg.allows_explicit_local_dev_access());

            // A casual env var for the skipped field cannot flip it.
            jail.set_env("STOA_ENVIRONMENT_EXPLICIT", "true");
            let cfg = Config::load().expect("load with ignored explicit flag");
            assert!(!cfg.environment_explicit);
            assert!(!cfg.allows_explicit_local_dev_access());
            Ok(())
        });

        // Explicit STOA_ENVIRONMENT=dev unlocks local dev when no IdP/CP URL is set.
        Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_ENVIRONMENT", "dev");
            let cfg = Config::load().expect("explicit dev load");
            assert_eq!(cfg.environment, super::super::Environment::Dev);
            assert!(cfg.environment_explicit);
            assert!(cfg.allows_explicit_local_dev_access());

            // Whitespace URLs remain unset.
            jail.set_env("STOA_KEYCLOAK_URL", "   ");
            jail.set_env("STOA_CONTROL_PLANE_URL", "");
            let cfg = Config::load().expect("explicit dev with blank urls");
            assert!(cfg.allows_explicit_local_dev_access());

            // Real Keycloak URL re-locks access.
            jail.set_env("STOA_KEYCLOAK_URL", "https://auth.example.com");
            let cfg = Config::load().expect("explicit dev with keycloak");
            assert!(!cfg.allows_explicit_local_dev_access());

            // Real Control Plane URL alone also re-locks access.
            jail.set_env("STOA_KEYCLOAK_URL", "");
            jail.set_env("STOA_CONTROL_PLANE_URL", "http://127.0.0.1:8000");
            let cfg = Config::load().expect("explicit dev with cp");
            assert!(!cfg.allows_explicit_local_dev_access());
            Ok(())
        });

        // Config file setting environment: dev unlocks; omitting environment stays locked.
        Jail::expect_with(|jail| {
            jail.clear_env();
            jail.create_file("config.yaml", "port: 9091\nenvironment_explicit: true\n")?;
            let cfg = Config::load().expect("yaml without environment");
            assert!(!cfg.environment_explicit);
            assert!(!cfg.allows_explicit_local_dev_access());

            jail.create_file("config.yaml", "environment: dev\n")?;
            let cfg = Config::load().expect("yaml with explicit dev");
            assert_eq!(cfg.environment, super::super::Environment::Dev);
            assert!(cfg.environment_explicit);
            assert!(cfg.allows_explicit_local_dev_access());

            // STOA_ENVIRONMENT overrides YAML environment using the single snapshot.
            jail.set_env("STOA_ENVIRONMENT", "prod");
            let cfg = Config::load().expect("env prod overrides yaml dev");
            assert_eq!(cfg.environment, super::super::Environment::Prod);
            assert!(cfg.environment_explicit);
            assert!(!cfg.allows_explicit_local_dev_access());
            Ok(())
        });

        // Blank YAML environment refuses startup.
        Jail::expect_with(|jail| {
            jail.clear_env();
            jail.create_file("config.yaml", "environment: \"   \"\n")?;
            assert!(
                Config::load().is_err(),
                "blank YAML environment must fail Config::load()"
            );
            Ok(())
        });

        // Blank or unknown STOA_ENVIRONMENT refuses startup.
        for bad in ["", "   ", "mordor"] {
            Jail::expect_with(|jail| {
                jail.clear_env();
                jail.set_env("STOA_ENVIRONMENT", bad);
                assert!(
                    Config::load().is_err(),
                    "STOA_ENVIRONMENT={bad:?} must fail Config::load()"
                );
                Ok(())
            });
        }
    }

    #[test]
    #[allow(clippy::result_large_err)]
    fn environment_load_preserves_case_variant_and_quoted_env_overrides() {
        use figment::Jail;

        // Case-variant env override takes precedence over explicit YAML dev.
        Jail::expect_with(|jail| {
            jail.clear_env();
            jail.create_file("config.yaml", "environment: dev\n")?;
            jail.set_env("STOA_environment", "staging");
            let cfg = Config::load().expect("case-variant staging override");
            assert_eq!(cfg.environment, super::super::Environment::Staging);
            assert!(cfg.environment_explicit);
            assert!(!cfg.allows_explicit_local_dev_access());
            Ok(())
        });

        // Case-variant unknown environment value fails Config::load().
        Jail::expect_with(|jail| {
            jail.clear_env();
            jail.set_env("STOA_environment", "mordor");
            assert!(
                Config::load().is_err(),
                "case-variant unknown environment must fail Config::load()"
            );
            Ok(())
        });

        // Figment-parsed quoted env values continue to work as overrides.
        Jail::expect_with(|jail| {
            jail.clear_env();
            jail.create_file("config.yaml", "environment: dev\n")?;
            jail.set_env("STOA_ENVIRONMENT", "\"staging\"");
            let cfg = Config::load().expect("quoted staging override");
            assert_eq!(cfg.environment, super::super::Environment::Staging);
            assert!(cfg.environment_explicit);
            assert!(!cfg.allows_explicit_local_dev_access());
            Ok(())
        });
    }

    #[test]
    #[allow(clippy::result_large_err)]
    fn environment_load_rejects_numeric_indexes_in_env_and_yaml() {
        use figment::Jail;

        // Numeric env values fail alone (no enum index deserialization).
        for bad in ["0", "1", "2", "\"0\""] {
            Jail::expect_with(|jail| {
                jail.clear_env();
                jail.set_env("STOA_ENVIRONMENT", bad);
                assert!(
                    Config::load().is_err(),
                    "STOA_ENVIRONMENT={bad} must fail Config::load()"
                );
                Ok(())
            });
        }

        // Numeric env override over explicit YAML staging/prod fails closed.
        for yaml_env in ["staging", "prod"] {
            Jail::expect_with(|jail| {
                jail.clear_env();
                jail.create_file("config.yaml", &format!("environment: {yaml_env}\n"))?;
                jail.set_env("STOA_ENVIRONMENT", "0");
                assert!(
                    Config::load().is_err(),
                    "STOA_ENVIRONMENT=0 over YAML {yaml_env} must fail Config::load()"
                );
                Ok(())
            });
        }

        // Numeric YAML environment fails Config::load().
        for yaml_val in ["0", "1", "2"] {
            Jail::expect_with(|jail| {
                jail.clear_env();
                jail.create_file("config.yaml", &format!("environment: {yaml_val}\n"))?;
                assert!(
                    Config::load().is_err(),
                    "YAML environment: {yaml_val} must fail Config::load()"
                );
                Ok(())
            });
        }

        // Literal dev / staging / prod continue to load cleanly.
        for (label, expected, allows_local) in [
            ("dev", super::super::Environment::Dev, true),
            ("staging", super::super::Environment::Staging, false),
            ("prod", super::super::Environment::Prod, false),
        ] {
            Jail::expect_with(|jail| {
                jail.clear_env();
                jail.set_env("STOA_ENVIRONMENT", label);
                let cfg = Config::load().expect("literal environment load");
                assert_eq!(cfg.environment, expected);
                assert!(cfg.environment_explicit);
                assert_eq!(cfg.allows_explicit_local_dev_access(), allows_local);
                Ok(())
            });
        }
    }
}
