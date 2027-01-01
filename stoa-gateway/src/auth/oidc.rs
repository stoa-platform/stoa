//! OIDC Discovery
//!
//! CAB-912 P2: OIDC discovery with JWKS caching for Keycloak.
//!
//! Features:
//! - Automatic OIDC configuration discovery
//! - JWKS fetching and caching (moka cache)
//! - Key rotation support
//! - TTL-based cache invalidation (5 minutes)
use moka::future::Cache;
use reqwest::Client;
use serde::{Deserialize, Serialize};
use std::sync::Arc;
use std::time::Duration;
use thiserror::Error;
use tokio::{sync::Mutex, time::Instant};
use tracing::{debug, error, info, instrument, warn};

const JWKS_REFRESH_INTERVAL: Duration = Duration::from_secs(30);

// =============================================================================
// Errors
// =============================================================================

#[derive(Debug, Error)]
pub enum OidcError {
    #[error("Failed to fetch OIDC configuration: {0}")]
    ConfigFetchError(String),

    #[error("Failed to fetch JWKS: {0}")]
    JwksFetchError(String),

    #[error("Key not found")]
    KeyNotFound,

    /// The message omits both values: callers may receive it. They are logged instead.
    #[error("OIDC discovery issuer mismatch")]
    InvalidIssuer { expected: String, actual: String },

    #[error("HTTP error: {0}")]
    HttpError(#[from] reqwest::Error),
}

// =============================================================================
// OIDC Configuration
// =============================================================================

/// OIDC Discovery configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OidcConfig {
    /// Issuer URL
    pub issuer: String,

    /// Authorization endpoint
    pub authorization_endpoint: String,

    /// Token endpoint
    pub token_endpoint: String,

    /// UserInfo endpoint
    #[serde(default)]
    pub userinfo_endpoint: Option<String>,

    /// JWKS URI for public keys
    pub jwks_uri: String,

    /// End session endpoint
    #[serde(default)]
    pub end_session_endpoint: Option<String>,

    /// Supported response types
    #[serde(default)]
    pub response_types_supported: Vec<String>,

    /// Supported grant types
    #[serde(default)]
    pub grant_types_supported: Vec<String>,

    /// Supported subject types
    #[serde(default)]
    pub subject_types_supported: Vec<String>,

    /// Supported signing algorithms
    #[serde(default)]
    pub id_token_signing_alg_values_supported: Vec<String>,

    /// Supported scopes
    #[serde(default)]
    pub scopes_supported: Vec<String>,

    /// Supported claims
    #[serde(default)]
    pub claims_supported: Vec<String>,
}

// =============================================================================
// JWKS (JSON Web Key Set)
// =============================================================================

/// JSON Web Key Set.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Jwks {
    /// List of keys
    pub keys: Vec<Jwk>,
}

/// JSON Web Key.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Jwk {
    /// Key type (e.g., "RSA")
    pub kty: String,

    /// Key ID
    #[serde(default)]
    pub kid: Option<String>,

    /// Algorithm (e.g., "RS256")
    #[serde(default)]
    pub alg: Option<String>,

    /// Key use (e.g., "sig" for signature)
    #[serde(rename = "use", default)]
    pub key_use: Option<String>,

    /// RSA modulus (for RSA keys)
    #[serde(default)]
    pub n: Option<String>,

    /// RSA exponent (for RSA keys)
    #[serde(default)]
    pub e: Option<String>,

    /// X.509 certificate chain
    #[serde(default)]
    pub x5c: Option<Vec<String>>,

    /// X.509 certificate thumbprint (SHA-1)
    #[serde(default)]
    pub x5t: Option<String>,

    /// X.509 certificate thumbprint (SHA-256)
    #[serde(rename = "x5t#S256", default)]
    pub x5t_s256: Option<String>,
}

impl Jwk {
    /// Get the key ID.
    pub fn key_id(&self) -> Option<&str> {
        self.kid.as_deref()
    }

    /// Check if this is an RSA key.
    pub fn is_rsa(&self) -> bool {
        self.kty == "RSA"
    }

    /// Check if this key is used for signatures.
    pub fn is_signature_key(&self) -> bool {
        self.key_use.as_deref() == Some("sig") || self.key_use.is_none()
    }

    /// Convert to jsonwebtoken DecodingKey.
    pub fn to_decoding_key(&self) -> Result<jsonwebtoken::DecodingKey, OidcError> {
        if !self.is_rsa() {
            return Err(OidcError::JwksFetchError(format!(
                "Unsupported key type: {}",
                self.kty
            )));
        }

        let n = self
            .n
            .as_ref()
            .ok_or_else(|| OidcError::JwksFetchError("Missing RSA modulus (n)".to_string()))?;
        let e = self
            .e
            .as_ref()
            .ok_or_else(|| OidcError::JwksFetchError("Missing RSA exponent (e)".to_string()))?;

        jsonwebtoken::DecodingKey::from_rsa_components(n, e)
            .map_err(|e| OidcError::JwksFetchError(format!("Invalid RSA key: {}", e)))
    }
}

// =============================================================================
// OIDC Provider
// =============================================================================

/// OIDC Provider configuration.
#[derive(Debug, Clone)]
pub struct OidcProviderConfig {
    /// Issuer URL (e.g., https://auth.gostoa.dev/realms/stoa).
    /// Used for JWT `iss` claim validation — must match what Keycloak puts in tokens.
    pub issuer_url: String,

    /// Expected audience (client ID)
    pub audience: String,

    /// JWKS cache TTL
    pub jwks_cache_ttl: Duration,

    /// HTTP timeout for discovery
    pub http_timeout: Duration,

    /// Internal base URL for OIDC discovery and JWKS fetches (optional).
    /// When set, backend HTTP calls use this base URL instead of the issuer_url host.
    /// This bypasses hairpin NAT on OVH MKS where pods cannot reach the cluster LB.
    /// Example: "http://keycloak.stoa-system.svc.cluster.local"
    /// The discovery document and JWTs must still declare issuer_url exactly.
    pub internal_base_url: Option<String>,
}

impl Default for OidcProviderConfig {
    fn default() -> Self {
        Self {
            issuer_url: "https://auth.gostoa.dev/realms/stoa".to_string(),
            audience: "stoa-mcp".to_string(),
            jwks_cache_ttl: Duration::from_secs(300), // 5 minutes
            http_timeout: Duration::from_secs(10),
            internal_base_url: None,
        }
    }
}

/// Rewrite the scheme+host of `url` to use `base`, preserving the path.
///
/// Example:
///   rewrite_base("https://auth.gostoa.dev/realms/stoa/...", "http://keycloak.stoa-system.svc.cluster.local")
///   → "http://keycloak.stoa-system.svc.cluster.local/realms/stoa/..."
fn rewrite_base(url: &str, base: &str) -> String {
    let without_scheme = url
        .trim_start_matches("https://")
        .trim_start_matches("http://");
    let path = without_scheme
        .find('/')
        .map_or("", |i| &without_scheme[i..]);
    format!("{}{}", base.trim_end_matches('/'), path)
}

/// OIDC Provider with caching.
pub struct OidcProvider {
    config: OidcProviderConfig,
    client: Client,
    oidc_config_cache: Cache<String, Arc<OidcConfig>>,
    jwks_cache: Cache<String, Arc<Jwks>>,
    // Serializes all JWKS reads from this issuer and tracks only forced refreshes.
    last_forced_refresh: Mutex<Option<Instant>>,
}

impl OidcProvider {
    /// Create a new OIDC provider.
    pub fn new(config: OidcProviderConfig) -> Self {
        Self::with_client(config, Client::new())
    }

    pub(crate) fn with_client(config: OidcProviderConfig, client: Client) -> Self {
        let oidc_config_cache = Cache::builder()
            .time_to_live(config.jwks_cache_ttl)
            .max_capacity(10)
            .build();

        let jwks_cache = Cache::builder()
            .time_to_live(config.jwks_cache_ttl)
            .max_capacity(10)
            .build();

        Self {
            config,
            client,
            oidc_config_cache,
            jwks_cache,
            last_forced_refresh: Mutex::new(None),
        }
    }

    /// Get the issuer URL.
    pub fn issuer_url(&self) -> &str {
        &self.config.issuer_url
    }

    /// Get the expected audience.
    pub fn audience(&self) -> &str {
        &self.config.audience
    }

    #[cfg(test)]
    pub(super) async fn cache_test_jwks(&self, jwks: Jwks) {
        self.jwks_cache
            .insert(self.config.issuer_url.clone(), Arc::new(jwks))
            .await;
    }

    /// Fetch OIDC configuration (with caching).
    #[instrument(name = "auth.oidc.discovery", skip_all, fields(otel.kind = "client", cache_hit))]
    pub async fn get_config(&self) -> Result<Arc<OidcConfig>, OidcError> {
        let cache_key = self.config.issuer_url.clone();

        // Try cache first
        if let Some(config) = self.oidc_config_cache.get(&cache_key).await {
            tracing::Span::current().record("cache_hit", true);
            debug!("OIDC config cache hit");
            return Ok(config);
        }
        tracing::Span::current().record("cache_hit", false);

        // Fetch from discovery endpoint.
        // Use internal URL when configured (hairpin NAT bypass on OVH MKS).
        let fetch_base = match &self.config.internal_base_url {
            Some(internal) => rewrite_base(&self.config.issuer_url, internal),
            None => self.config.issuer_url.clone(),
        };
        let discovery_url = format!(
            "{}/.well-known/openid-configuration",
            fetch_base.trim_end_matches('/')
        );

        info!(url = %discovery_url, "Fetching OIDC configuration");

        let response = self
            .client
            .get(&discovery_url)
            .timeout(self.config.http_timeout)
            .send()
            .await
            .map_err(|e| OidcError::ConfigFetchError(e.to_string()))?;

        let status = response.status();
        if !status.is_success() {
            error!(status = %status, "Failed to fetch OIDC config");
            return Err(OidcError::ConfigFetchError(format!("HTTP {status}")));
        }

        let config: OidcConfig = response
            .json()
            .await
            .map_err(|e| OidcError::ConfigFetchError(e.to_string()))?;

        // OIDC Discovery 1.0 §4.3: the issuer must match exactly, even over an internal
        // transport URL. Refuse before caching, so that the next call discovers again.
        if config.issuer != self.config.issuer_url {
            warn!(
                expected = %self.config.issuer_url,
                actual = ?config.issuer,
                "Issuer mismatch in OIDC config; document rejected"
            );
            return Err(OidcError::InvalidIssuer {
                expected: self.config.issuer_url.clone(),
                actual: config.issuer,
            });
        }

        let config = Arc::new(config);
        self.oidc_config_cache
            .insert(cache_key, config.clone())
            .await;

        info!("OIDC configuration cached");
        Ok(config)
    }

    /// Fetch JWKS (with caching).
    pub async fn get_jwks(&self) -> Result<Arc<Jwks>, OidcError> {
        self.jwks_for(None).await
    }

    #[instrument(name = "auth.oidc.jwks_fetch", skip_all, fields(otel.kind = "client", cache_hit))]
    async fn jwks_for(&self, kid: Option<&str>) -> Result<Arc<Jwks>, OidcError> {
        // Consult issuer-scoped keys before discovery: metadata may expire first.
        // Moka enforces the original TTL; an outage never extends key validity.
        let cached = self.jwks_cache.get(&self.config.issuer_url).await;
        if let Some(jwks) = &cached {
            if kid.is_none() || jwks.keys.iter().any(|key| key.key_id() == kid) {
                tracing::Span::current().record("cache_hit", true);
                debug!("JWKS cache hit");
                return Ok(jwks.clone());
            }
        }
        tracing::Span::current().record("cache_hit", false);

        let mut last_forced = self.last_forced_refresh.lock().await;
        let Some(current) = self.jwks_cache.get(&self.config.issuer_url).await else {
            // Cold and expired entries always require a fresh read.
            return self.fetch_jwks().await;
        };
        // A concurrent read may already have replaced the set we searched.
        if cached
            .as_ref()
            .is_none_or(|old| !Arc::ptr_eq(old, &current))
            || last_forced.is_some_and(|at| at.elapsed() < JWKS_REFRESH_INTERVAL)
        {
            return Ok(current);
        }

        // Reserve the interval before awaiting I/O, including on cancellation.
        *last_forced = Some(Instant::now());
        let result = self.fetch_jwks().await;
        *last_forced = Some(Instant::now());
        result
    }

    async fn fetch_jwks(&self) -> Result<Arc<Jwks>, OidcError> {
        let oidc_config = self.get_config().await?;
        // Rewrite JWKS URI host to internal URL when configured.
        // The discovery doc from internal Keycloak returns the external host in jwks_uri;
        // we must rewrite it or the fetch will hit the unreachable external LB.
        let jwks_uri = match &self.config.internal_base_url {
            Some(internal) => rewrite_base(&oidc_config.jwks_uri, internal),
            None => oidc_config.jwks_uri.clone(),
        };

        info!(url = %jwks_uri, "Fetching JWKS");

        let response = self
            .client
            .get(&jwks_uri)
            .timeout(self.config.http_timeout)
            .send()
            .await
            .map_err(|e| OidcError::JwksFetchError(e.to_string()))?;

        let status = response.status();
        if !status.is_success() {
            error!(status = %status, "Failed to fetch JWKS");
            return Err(OidcError::JwksFetchError(format!("HTTP {status}")));
        }

        let jwks: Jwks = response
            .json()
            .await
            .map_err(|e| OidcError::JwksFetchError(e.to_string()))?;

        info!(key_count = jwks.keys.len(), "JWKS fetched and cached");

        let jwks = Arc::new(jwks);
        self.jwks_cache
            .insert(self.config.issuer_url.clone(), jwks.clone())
            .await;

        Ok(jwks)
    }

    /// Get a specific key by ID.
    pub async fn get_key(&self, kid: &str) -> Result<Jwk, OidcError> {
        let jwks = self.jwks_for(Some(kid)).await?;

        jwks.keys
            .iter()
            .find(|k| k.kid.as_deref() == Some(kid) && k.is_signature_key())
            .cloned()
            .ok_or(OidcError::KeyNotFound)
    }

    /// Get any valid signing key (when kid is not specified).
    pub async fn get_default_key(&self) -> Result<Jwk, OidcError> {
        let jwks = self.get_jwks().await?;

        jwks.keys
            .iter()
            .find(|k| k.is_rsa() && k.is_signature_key())
            .cloned()
            .ok_or_else(|| OidcError::JwksFetchError("No valid signing key found".to_string()))
    }

    /// Invalidate all caches (for testing or key rotation).
    pub async fn invalidate_cache(&self) {
        self.oidc_config_cache.invalidate_all();
        self.jwks_cache.invalidate_all();
        info!("OIDC caches invalidated");
    }
}

// =============================================================================
// Tests
// =============================================================================

#[cfg(test)]
mod tests {
    use super::*;

    include!("../../tests/fixtures/signing.rs");

    async fn degraded_mode_fixture(
        ttl: Duration,
    ) -> (Arc<OidcProvider>, wiremock::MockServer, String) {
        let server = wiremock::MockServer::start().await;
        let provider = Arc::new(OidcProvider::new(OidcProviderConfig {
            issuer_url: server.uri(),
            jwks_cache_ttl: ttl,
            http_timeout: Duration::from_secs(1),
            ..OidcProviderConfig::default()
        }));
        serve_identity(&server).await;
        let mut header = jsonwebtoken::Header::new(jsonwebtoken::Algorithm::RS256);
        header.kid = Some("test-key".into());
        let token = jsonwebtoken::encode(
            &header,
            &serde_json::json!({
                "sub": "user", "tenant_id": "tenant-a", "iss": server.uri(),
                "aud": "stoa-mcp", "iat": chrono::Utc::now().timestamp(),
                "exp": chrono::Utc::now().timestamp() + 300
            }),
            &jsonwebtoken::EncodingKey::from_rsa_pem(TEST_PEM.as_bytes()).unwrap(),
        )
        .unwrap();
        (provider, server, token)
    }

    async fn serve_identity(server: &wiremock::MockServer) {
        use wiremock::{matchers::path, Mock, ResponseTemplate};
        Mock::given(path("/.well-known/openid-configuration"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "issuer": server.uri(), "authorization_endpoint": server.uri(),
                "token_endpoint": server.uri(), "jwks_uri": format!("{}/jwks", server.uri())
            })))
            .mount(server)
            .await;
        Mock::given(path("/jwks"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "keys": [{"kty":"RSA", "kid":"test-key", "use":"sig", "alg":"RS256",
                          "n":TEST_N, "e":"AQAB"}]
            })))
            .mount(server)
            .await;
    }

    const FAILURE_BODY: &str = "synthetic-upstream-response";

    async fn identity_down(server: &wiremock::MockServer) {
        server.reset().await;
        wiremock::Mock::given(wiremock::matchers::method("GET"))
            .respond_with(wiremock::ResponseTemplate::new(503).set_body_string(FAILURE_BODY))
            .mount(server)
            .await;
    }

    async fn assert_failure_omits_body<T: std::fmt::Debug>(
        fetch: impl std::future::Future<Output = Result<T, OidcError>>,
        operation: &str,
    ) -> OidcError {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        // Keep callsite registration independent of parallel tests without a subscriber.
        let _quiet = tracing::Dispatch::new(tracing::subscriber::NoSubscriber::new());
        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_max_level(tracing::Level::TRACE)
            .with_ansi(false)
            .with_writer(logs.clone())
            .finish();
        let _guard = tracing::subscriber::set_default(subscriber);
        let err = fetch.await.unwrap_err();

        let bytes = logs.0.lock();
        let traces = String::from_utf8_lossy(&bytes);
        assert!(traces.contains(operation));
        assert!(traces.contains("status=503"));
        assert!(!traces.contains(FAILURE_BODY));
        let message = err.to_string();
        assert!(message.contains(operation));
        assert!(message.contains("HTTP 503"));
        assert!(!message.contains(FAILURE_BODY));
        err
    }

    #[tokio::test]
    async fn regression_oidc_discovery_failure_omits_response_body() {
        let (provider, server, _) = degraded_mode_fixture(Duration::from_secs(300)).await;
        identity_down(&server).await;
        let err =
            assert_failure_omits_body(provider.get_config(), "Failed to fetch OIDC config").await;
        assert!(matches!(err, OidcError::ConfigFetchError(_)));
    }

    #[tokio::test]
    async fn regression_jwks_failure_omits_response_body() {
        let (provider, server, _) = degraded_mode_fixture(Duration::from_secs(300)).await;
        provider.get_config().await.expect("cache discovery");
        identity_down(&server).await;
        let err = assert_failure_omits_body(provider.get_jwks(), "Failed to fetch JWKS").await;
        assert!(matches!(err, OidcError::JwksFetchError(_)));
    }

    #[tokio::test]
    async fn regression_degraded_mode_valid_keys_survive_discovery_outage() {
        let (provider, server, token) = degraded_mode_fixture(Duration::from_secs(300)).await;
        let validator = super::super::jwt::JwtValidator::new(provider.clone());
        validator
            .validate(&token)
            .await
            .expect("valid signed token");
        identity_down(&server).await;
        // Discovery can expire before JWKS because it was fetched first.
        provider.oidc_config_cache.invalidate_all();
        validator
            .validate(&token)
            .await
            .expect("valid signed token");
        assert!(server.received_requests().await.unwrap().is_empty());

        let (signed, signature) = token.rsplit_once('.').unwrap();
        let replacement = if signature.starts_with('A') { "B" } else { "A" };
        let invalid = format!("{signed}.{replacement}{}", &signature[1..]);
        assert!(matches!(
            validator.validate(&invalid).await,
            Err(super::super::jwt::JwtError::InvalidSignature)
        ));
        assert!(matches!(
            provider.get_key("unknown").await,
            Err(OidcError::ConfigFetchError(_))
        ));
        assert_eq!(request_counts(&server).await, (1, 0));
        validator
            .validate(&token)
            .await
            .expect("cached signing key");
    }

    #[tokio::test]
    async fn regression_degraded_mode_expired_keys_deny_during_outage() {
        let (provider, server, token) = degraded_mode_fixture(Duration::from_secs(1)).await;
        let validator = super::super::jwt::JwtValidator::new(provider);
        validator
            .validate(&token)
            .await
            .expect("valid signed token");
        identity_down(&server).await;
        tokio::time::sleep(Duration::from_millis(1100)).await;
        for _ in 0..2 {
            assert!(matches!(
                validator.validate(&token).await,
                Err(super::super::jwt::JwtError::OidcError(_))
            ));
        }
        assert!(!server.received_requests().await.unwrap().is_empty());
    }

    #[tokio::test]
    async fn regression_degraded_mode_recovers_after_provider_returns() {
        let (provider, server, token) = degraded_mode_fixture(Duration::from_secs(1)).await;
        let validator = super::super::jwt::JwtValidator::new(provider);
        validator
            .validate(&token)
            .await
            .expect("valid signed token");
        identity_down(&server).await;
        tokio::time::sleep(Duration::from_millis(1100)).await;
        assert!(validator.validate(&token).await.is_err());
        server.reset().await;
        serve_identity(&server).await;
        validator
            .validate(&token)
            .await
            .expect("valid signed token");
        assert_eq!(server.received_requests().await.unwrap().len(), 2);
    }

    const CANONICAL_ISSUER: &str = "https://issuer.example/realms/stoa";

    /// A provider using `server` for transport while expecting the canonical issuer.
    fn internal_transport_provider(server: &wiremock::MockServer) -> Arc<OidcProvider> {
        Arc::new(OidcProvider::new(OidcProviderConfig {
            issuer_url: CANONICAL_ISSUER.into(),
            internal_base_url: Some(server.uri()),
            ..OidcProviderConfig::default()
        }))
    }

    /// Serve a discovery document declaring `issuer`, and its keys.
    async fn serve_issuer(server: &wiremock::MockServer, issuer: &str) {
        use wiremock::{matchers::path, Mock, ResponseTemplate};
        server.reset().await;
        Mock::given(path("/realms/stoa/.well-known/openid-configuration"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "issuer": issuer, "authorization_endpoint": "https://issuer.example/auth",
                "token_endpoint": "https://issuer.example/token",
                "jwks_uri": "https://issuer.example/jwks"
            })))
            .mount(server)
            .await;
        Mock::given(path("/jwks"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "keys": [{"kty":"RSA", "kid":"test-key", "use":"sig", "alg":"RS256",
                          "n":TEST_N, "e":"AQAB"}]
            })))
            .mount(server)
            .await;
    }

    /// Count (discovery, key) requests since the last reset.
    async fn request_counts(server: &wiremock::MockServer) -> (usize, usize) {
        let requests = server.received_requests().await.unwrap();
        let keys = requests.iter().filter(|r| r.url.path() == "/jwks").count();
        (requests.len() - keys, keys)
    }

    mod rotation {
        use super::*;
        use crate::auth::jwt::{tests::mcp_test_jwks, JwtValidator};
        use crate::control_plane::tool_proxy::tests::capture_logs;
        use axum::{body::Body, http::Request, Router};
        use jsonwebtoken::{Algorithm, EncodingKey, Header};
        use serde_json::json;
        use tower::ServiceExt;
        use wiremock::{matchers::path, Mock, MockServer, ResponseTemplate};

        async fn request(app: &Router, token: &str) -> u16 {
            let request = Request::post("/mcp/prompts/list")
                .header("Content-Type", "application/json")
                .header("Authorization", format!("Bearer {token}"))
                .body(Body::from("{}"))
                .unwrap();
            app.clone()
                .oneshot(request)
                .await
                .unwrap()
                .status()
                .as_u16()
        }

        async fn warm(ttl: Duration) -> (Router, MockServer, String, tempfile::TempDir) {
            let (provider, server, token) = degraded_mode_fixture(ttl).await;
            let spool = tempfile::tempdir().unwrap();
            let mut state = crate::state::AppState::new(crate::config::Config {
                audit_spool_dir: spool.path().to_owned(),
                mcp_audience: Some(provider.audience().into()),
                ..Default::default()
            });
            state.jwt_validator = Some(Arc::new(JwtValidator::new(provider)));
            let app = crate::build_router(state);
            assert_eq!(request(&app, &token).await, 200);
            assert_eq!(request_counts(&server).await, (1, 1));
            (app, server, token, spool)
        }

        fn signed(server: &MockServer, kid: Option<&str>, key: &EncodingKey, aud: &str) -> String {
            let now = chrono::Utc::now().timestamp();
            let mut header = Header::new(Algorithm::RS256);
            header.kid = kid.map(str::to_owned);
            jsonwebtoken::encode(
                &header,
                &json!({
                    "iss": server.uri(), "sub": "user", "tenant_id": "tenant-a",
                    "aud": aud, "iat": now, "exp": now + 300
                }),
                key,
            )
            .unwrap()
        }

        fn original(server: &MockServer, kid: Option<&str>) -> String {
            signed(
                server,
                kid,
                &EncodingKey::from_rsa_pem(TEST_PEM.as_bytes()).unwrap(),
                "stoa-mcp",
            )
        }

        async fn publish(server: &MockServer, response: ResponseTemplate) {
            Mock::given(path("/jwks"))
                .respond_with(response.set_delay(Duration::from_millis(40)))
                .with_priority(1)
                .mount(server)
                .await;
        }

        #[tokio::test]
        async fn regression_jwks_rotation_replaces_removed_key_and_default() {
            use aws_lc_rs::encoding::{AsDer, Pkcs8V1Der};
            use aws_lc_rs::rsa::{KeyPair, KeySize, PublicKeyComponents};
            use aws_lc_rs::signature::KeyPair as _;
            use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};

            let (app, server, old, _spool) = warm(Duration::from_secs(300)).await;
            let pair = KeyPair::generate(KeySize::Rsa2048).unwrap();
            let der: Pkcs8V1Der<'_> = pair.as_der().unwrap();
            let pem = pem::encode(&pem::Pem::new("PRIVATE KEY", der.as_ref()));
            let key = EncodingKey::from_rsa_pem(pem.as_bytes()).unwrap();
            let public = PublicKeyComponents::<Vec<u8>>::from(pair.public_key());
            publish(
                &server,
                ResponseTemplate::new(200).set_body_json(json!({
                    "keys": [{"kty":"RSA", "kid":"next", "use":"sig", "alg":"RS256",
                        "n":URL_SAFE_NO_PAD.encode(public.n), "e":URL_SAFE_NO_PAD.encode(public.e)}]
                })),
            )
            .await;

            let default = original(&server, None);
            assert_eq!(request(&app, &default).await, 200);
            assert_eq!(request_counts(&server).await, (1, 1));
            let next = signed(&server, Some("next"), &key, "stoa-mcp");
            let results = futures::future::join_all((0..6).map(|_| request(&app, &next))).await;
            assert_eq!(results, [200; 6]);
            assert_eq!(request(&app, &old).await, 401);
            assert_eq!(request(&app, &default).await, 401);
            assert_eq!(
                request(&app, &signed(&server, None, &key, "stoa-mcp")).await,
                200
            );
            assert_eq!(request(&app, &original(&server, Some("next"))).await, 401);
            assert_eq!(
                request(&app, &signed(&server, Some("next"), &key, "other")).await,
                401
            );
            assert_eq!(request_counts(&server).await, (1, 2));
        }

        #[tokio::test]
        async fn regression_jwks_concurrent_misses_share_one_refresh() {
            let (app, server, old, _spool) = warm(Duration::from_secs(300)).await;
            publish(
                &server,
                ResponseTemplate::new(200).set_body_json(mcp_test_jwks()),
            )
            .await;
            let tokens: Vec<_> = (0..16)
                .map(|i| original(&server, Some(&format!("lookup-marker-{i}"))))
                .collect();
            let (results, logs) = capture_logs(futures::future::join_all(
                tokens.iter().map(|token| request(&app, token)),
            ))
            .await;
            assert_eq!(results, [401; 16]);
            assert!(!logs.contains("lookup-marker"));
            assert_eq!(
                request(&app, &original(&server, Some("different"))).await,
                401
            );
            assert_eq!(request(&app, &old).await, 200);
            assert_eq!(request_counts(&server).await, (1, 2));
            for r in server.received_requests().await.unwrap() {
                assert!(r.url.query().is_none() && !r.url.as_str().contains("lookup-marker"));
            }

            tokio::time::pause();
            tokio::time::advance(Duration::from_secs(31)).await;
            tokio::time::resume();
            assert_eq!(request(&app, &tokens[0]).await, 401);
            assert_eq!(request_counts(&server).await, (1, 3));
        }

        #[tokio::test]
        async fn regression_jwks_failed_refresh_preserves_original_expiry() {
            let (app, server, old, _spool) = warm(Duration::from_secs(2)).await;
            publish(
                &server,
                ResponseTemplate::new(503).set_body_string(FAILURE_BODY),
            )
            .await;
            tokio::time::sleep(Duration::from_millis(1100)).await;
            for kid in ["first", "second"] {
                assert_eq!(request(&app, &original(&server, Some(kid))).await, 401);
            }
            assert_eq!(request(&app, &old).await, 200);
            assert_eq!(request_counts(&server).await, (1, 2));
            tokio::time::sleep(Duration::from_millis(1100)).await;
            assert_eq!(request(&app, &old).await, 401);
            // After expiry, access logging, metrics and authentication each
            // attempt a normal load. Only discovery succeeds and is cached.
            assert_eq!(request_counts(&server).await, (2, 5));
            server.reset().await;
            serve_identity(&server).await;
            assert_eq!(request(&app, &old).await, 200);
            assert_eq!(request_counts(&server).await, (0, 1));
        }

        #[tokio::test]
        async fn regression_jwks_expired_cache_shares_one_read() {
            let (app, server, old, _spool) = warm(Duration::from_secs(1)).await;
            publish(
                &server,
                ResponseTemplate::new(200).set_body_json(mcp_test_jwks()),
            )
            .await;
            tokio::time::sleep(Duration::from_millis(1100)).await;
            let results = futures::future::join_all((0..6).map(|_| request(&app, &old))).await;
            assert_eq!(results, [200; 6]);
            assert_eq!(request_counts(&server).await, (2, 2));
        }
    }

    #[tokio::test]
    async fn regression_oidc_discovery_rejects_issuer_mismatch() {
        use crate::control_plane::tool_proxy::tests::capture_logs;

        for (difference, issuer) in [
            ("scheme", "http://issuer.example/realms/stoa"),
            ("path", "https://issuer.example/realms/other"),
            ("case", "https://issuer.example/realms/Stoa"),
            ("trailing slash", "https://issuer.example/realms/stoa/"),
        ] {
            let server = wiremock::MockServer::start().await;
            let provider = internal_transport_provider(&server);
            serve_issuer(&server, issuer).await;

            // The second attempt proves that neither document nor failure is cached.
            for attempt in 1..=2 {
                let (result, logs) = capture_logs(provider.get_jwks()).await;
                let err = result.expect_err(difference);
                assert!(
                    matches!(&err, OidcError::InvalidIssuer { expected, actual }
                        if expected == CANONICAL_ISSUER && actual == issuer),
                    "{difference}: {err:?}"
                );
                assert!(!err.to_string().contains("issuer.example"), "{err}");
                assert!(logs.contains("Issuer mismatch"), "{difference}: {logs}");
                assert!(logs.contains(CANONICAL_ISSUER) && logs.contains(issuer));
                assert_eq!(request_counts(&server).await, (attempt, 0), "{difference}");
            }

            // Once corrected, the next request discovers again and fetches the keys.
            serve_issuer(&server, CANONICAL_ISSUER).await;
            provider.get_key("test-key").await.expect(difference);
            assert_eq!(request_counts(&server).await, (1, 1), "{difference}");
        }
    }

    #[tokio::test]
    async fn regression_oidc_issuer_mismatch_rejects_token_signed_by_its_key() {
        use crate::auth::jwt::{tests::mcp_test_mint, JwtError, JwtValidator};

        let server = wiremock::MockServer::start().await;
        let provider = internal_transport_provider(&server);
        let audience = provider.audience().to_string();
        let validator = JwtValidator::new(provider);
        // Canonical claims, signed by the key that the mismatched document publishes.
        let token = mcp_test_mint(CANONICAL_ISSUER, serde_json::json!({"aud": audience}));

        serve_issuer(&server, "http://issuer.example/realms/stoa").await;
        let result = validator.validate(&token).await;
        assert!(
            matches!(
                result,
                Err(JwtError::OidcError(OidcError::InvalidIssuer { .. }))
            ),
            "{result:?}"
        );
        assert_eq!(request_counts(&server).await, (1, 0));

        // Same token, same key: only the declared issuer caused the rejection.
        serve_issuer(&server, CANONICAL_ISSUER).await;
        let claims = validator.validate(&token).await.expect("valid token");
        assert_eq!(claims.iss, CANONICAL_ISSUER);
        assert_eq!(request_counts(&server).await, (1, 1));
    }

    #[tokio::test]
    async fn regression_oidc_issuer_mismatch_keeps_validated_keys() {
        let server = wiremock::MockServer::start().await;
        let provider = internal_transport_provider(&server);
        serve_issuer(&server, CANONICAL_ISSUER).await;
        provider.get_key("test-key").await.expect("cache keys");

        serve_issuer(&server, "https://other.example/realms/stoa").await;
        provider.oidc_config_cache.invalidate_all();
        assert!(matches!(
            provider.get_config().await,
            Err(OidcError::InvalidIssuer { .. })
        ));
        provider.get_key("test-key").await.expect("cached keys");
        assert_eq!(request_counts(&server).await, (1, 0));
    }

    #[test]
    fn test_jwk_is_rsa() {
        let jwk = Jwk {
            kty: "RSA".to_string(),
            kid: Some("key-1".to_string()),
            alg: Some("RS256".to_string()),
            key_use: Some("sig".to_string()),
            n: Some("modulus".to_string()),
            e: Some("AQAB".to_string()),
            x5c: None,
            x5t: None,
            x5t_s256: None,
        };
        assert!(jwk.is_rsa());
        assert!(jwk.is_signature_key());
    }

    #[test]
    fn test_jwk_non_signature() {
        let jwk = Jwk {
            kty: "RSA".to_string(),
            kid: Some("enc-key".to_string()),
            alg: Some("RSA-OAEP".to_string()),
            key_use: Some("enc".to_string()),
            n: Some("modulus".to_string()),
            e: Some("AQAB".to_string()),
            x5c: None,
            x5t: None,
            x5t_s256: None,
        };
        assert!(!jwk.is_signature_key());
    }

    #[test]
    fn test_oidc_config_parse() {
        let json = r#"{
            "issuer": "https://auth.gostoa.dev/realms/stoa",
            "authorization_endpoint": "https://auth.gostoa.dev/realms/stoa/protocol/openid-connect/auth",
            "token_endpoint": "https://auth.gostoa.dev/realms/stoa/protocol/openid-connect/token",
            "jwks_uri": "https://auth.gostoa.dev/realms/stoa/protocol/openid-connect/certs",
            "response_types_supported": ["code", "token"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"]
        }"#;

        let config: OidcConfig = serde_json::from_str(json).unwrap();
        assert_eq!(config.issuer, "https://auth.gostoa.dev/realms/stoa");
        assert!(config
            .id_token_signing_alg_values_supported
            .contains(&"RS256".to_string()));
    }

    #[test]
    fn test_jwks_parse() {
        let json = r#"{
            "keys": [
                {
                    "kty": "RSA",
                    "kid": "key-1",
                    "use": "sig",
                    "alg": "RS256",
                    "n": "sXchDaQebSXKcvLx",
                    "e": "AQAB"
                }
            ]
        }"#;

        let jwks: Jwks = serde_json::from_str(json).unwrap();
        assert_eq!(jwks.keys.len(), 1);
        assert_eq!(jwks.keys[0].kid, Some("key-1".to_string()));
    }

    #[test]
    fn test_provider_config_default() {
        let config = OidcProviderConfig::default();
        assert_eq!(config.audience, "stoa-mcp");
        assert_eq!(config.jwks_cache_ttl, Duration::from_secs(300));
    }

    // === Regression: hairpin NAT bypass (PR #819) ===
    // Pods on OVH MKS cannot reach the external LB IP from inside the
    // cluster. rewrite_base() rewrites the scheme+host to an internal URL
    // while preserving the path. Without this, /ready returns 503.

    #[test]
    fn regression_rewrite_base_preserves_path() {
        let result = rewrite_base(
            "https://auth.gostoa.dev/realms/stoa/.well-known/openid-configuration",
            "http://keycloak.stoa-system.svc.cluster.local",
        );
        assert_eq!(
            result,
            "http://keycloak.stoa-system.svc.cluster.local/realms/stoa/.well-known/openid-configuration"
        );
    }

    #[test]
    fn regression_rewrite_base_strips_trailing_slash_from_base() {
        let result = rewrite_base(
            "https://auth.gostoa.dev/realms/stoa/protocol/openid-connect/certs",
            "http://keycloak.stoa-system.svc.cluster.local/",
        );
        assert_eq!(
            result,
            "http://keycloak.stoa-system.svc.cluster.local/realms/stoa/protocol/openid-connect/certs"
        );
    }

    #[test]
    fn regression_rewrite_base_root_path_only() {
        let result = rewrite_base("https://auth.gostoa.dev", "http://internal:8080");
        assert_eq!(result, "http://internal:8080");
    }
}
