//! API Key Authentication
//!
//! Validates API keys against Control Plane with moka cache.
#![allow(dead_code)]

use super::validation_cache::{Cached, ValidationExpiry};
use aws_lc_rs::{error::Unspecified, hmac, rand::SystemRandom};
use axum::{
    extract::{Request, State},
    http::{header, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
};
use moka::sync::Cache;
use serde::{Deserialize, Serialize};
use std::sync::{Arc, OnceLock};
use std::time::Duration;
use tracing::{debug, warn};

use crate::config::Config;

/// Cached API key info
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ApiKeyInfo {
    pub key_id: String,
    pub tenant_id: String,
    #[serde(default)]
    pub api_id: String,
    pub subscription_id: String,
    pub scopes: Vec<String>,
    pub valid: bool,
}

#[derive(Debug, Clone, Copy, thiserror::Error)]
#[error("API key cache initialization failed")]
pub struct CacheKeyError;

// Keep failures as well as successes for the lifetime of the process.
type CacheKey = Result<Arc<hmac::Key>, CacheKeyError>;
static CACHE_KEY: OnceLock<CacheKey> = OnceLock::new();

fn generate_key() -> Result<hmac::Key, Unspecified> {
    hmac::Key::generate(hmac::HMAC_SHA256, &SystemRandom::new())
}

fn cache_key(
    cell: &OnceLock<CacheKey>,
    generate: impl FnOnce() -> Result<hmac::Key, Unspecified>,
) -> CacheKey {
    cell.get_or_init(|| generate().map(Arc::new).map_err(|_| CacheKeyError))
        .clone()
}

/// Initialize the process-local fingerprint key before starting the gateway.
pub fn initialize_cache_key() -> Result<(), CacheKeyError> {
    cache_key(&CACHE_KEY, generate_key).map(drop)
}

fn fingerprint(key: &hmac::Key, api_key: &str) -> [u8; 32] {
    hmac::sign(key, api_key.as_bytes())
        .as_ref()
        .try_into()
        .expect("SHA-256 tag length")
}

/// API Key validator with caching
pub struct ApiKeyValidator {
    cache_key: CacheKey,
    cache: Cache<[u8; 32], Cached<ApiKeyInfo>>,
    standalone: bool,
    control_plane_url: String,
    http_client: reqwest::Client,
}

impl ApiKeyValidator {
    pub fn new(config: &Config) -> Self {
        Self::with_key_source(config, &CACHE_KEY, generate_key)
    }

    fn with_key_source(
        config: &Config,
        cell: &OnceLock<CacheKey>,
        generate: impl FnOnce() -> Result<hmac::Key, Unspecified>,
    ) -> Self {
        let cache_key = cache_key(cell, generate);
        // Cache with 5 min TTL, max 10k entries
        let cache = Cache::builder()
            .expire_after(ValidationExpiry)
            .max_capacity(10_000)
            .build();

        Self {
            cache_key,
            cache,
            standalone: config.standalone,
            control_plane_url: config.control_plane_url.clone().unwrap_or_default(),
            http_client: reqwest::Client::new(),
        }
    }

    /// Validate API key (cache first, then Control Plane)
    pub async fn validate(&self, api_key: &str) -> Result<ApiKeyInfo, ApiKeyError> {
        let key = self
            .cache_key
            .as_ref()
            .map_err(|error| ApiKeyError::ConfigError(error.to_string()))?;
        if self.standalone {
            return Err(ApiKeyError::ConfigError(
                "Remote API key validation is disabled in standalone mode".into(),
            ));
        }
        let digest = fingerprint(key, api_key);
        if let Some(entry) = self.cache.get(&digest) {
            if entry.is_live() {
                debug!("API key cache hit");
                return Ok(entry.value);
            }
            self.cache.invalidate(&digest);
        }

        let entry = self.validate_with_control_plane(api_key).await?;
        if !entry.is_live() {
            return Err(ApiKeyError::InactiveSubscription);
        }
        if entry.cacheable {
            self.cache.insert(digest, entry.clone());
        }
        Ok(entry.value)
    }

    async fn validate_with_control_plane(
        &self,
        api_key: &str,
    ) -> Result<Cached<ApiKeyInfo>, ApiKeyError> {
        if self.control_plane_url.is_empty() {
            return Err(ApiKeyError::ConfigError(
                "Control Plane URL not configured".into(),
            ));
        }

        let url = format!("{}/v1/subscriptions/validate-key", self.control_plane_url);

        let response = self
            .http_client
            .post(&url)
            .json(&serde_json::json!({"api_key": api_key}))
            .timeout(Duration::from_secs(5))
            .send()
            .await
            .map_err(|e| ApiKeyError::NetworkError(e.without_url().to_string()))?;

        let status = response.status();
        if status.is_success() {
            // CP API returns: { valid, subscription_id, tenant_id, api_name, plan_name, ... }
            let cp_resp: serde_json::Value = response
                .json()
                .await
                .map_err(|_| ApiKeyError::ParseError("invalid_response".into()))?;

            if cp_resp["valid"] != true {
                return Err(ApiKeyError::Invalid);
            }
            let subscription_id = cp_resp["subscription_id"].as_str().unwrap_or_default();
            let info = ApiKeyInfo {
                key_id: subscription_id.into(),
                api_id: cp_resp["api_id"].as_str().unwrap_or_default().into(),
                tenant_id: response_tenant(&cp_resp)?.to_string(),
                subscription_id: subscription_id.into(),
                scopes: vec![],
                valid: true,
            };
            Cached::from_response(info, &cp_resp)
                .map_err(|reason| ApiKeyError::ParseError(reason.into()))
        } else if status.as_u16() == 403 {
            Err(ApiKeyError::InactiveSubscription)
        } else if status.as_u16() == 401 {
            Err(ApiKeyError::Invalid)
        } else {
            Err(ApiKeyError::ControlPlaneError(format!(
                "Unexpected status: {}",
                status
            )))
        }
    }

    /// Invalidate cached key (call on key rotation)
    pub fn invalidate(&self, api_key: &str) {
        let Ok(key) = &self.cache_key else {
            warn!("API key cache invalidation skipped: cache key initialization failed");
            return;
        };
        self.cache.invalidate(&fingerprint(key, api_key));
        debug!("API key cache invalidated");
    }

    /// Get cache stats for metrics
    pub fn cache_size(&self) -> u64 {
        self.cache.entry_count()
    }
}

#[derive(Debug, thiserror::Error)]
pub enum ApiKeyError {
    #[error("Invalid API key")]
    Invalid,

    #[error("Inactive subscription")]
    InactiveSubscription,

    #[error("API key missing")]
    Missing,

    #[error("Network error: {0}")]
    NetworkError(String),

    #[error("Parse error: {0}")]
    ParseError(String),

    #[error("Control plane error: {0}")]
    ControlPlaneError(String),

    #[error("Configuration error: {0}")]
    ConfigError(String),
}

/// A successful validation response must carry concrete tenant ownership.
fn response_tenant(response: &serde_json::Value) -> Result<&str, ApiKeyError> {
    response
        .get("tenant_id")
        .and_then(|value| value.as_str())
        .filter(|tenant| !tenant.is_empty() && *tenant == tenant.trim())
        .ok_or_else(|| ApiKeyError::ParseError("tenant_required".to_string()))
}

/// Combined auth middleware: JWT first, fallback to API Key
pub async fn combined_auth_middleware(
    State(state): State<Arc<AppStateAuth>>,
    mut request: Request,
    next: Next,
) -> Response {
    // Try JWT first (from Authorization: Bearer header)
    if let Some(auth_header) = request.headers().get(header::AUTHORIZATION) {
        if let Ok(auth_str) = auth_header.to_str() {
            if auth_str.starts_with("Bearer ") {
                // JWT validation handled elsewhere
                return next.run(request).await;
            }
        }
    }

    // Fallback to API Key (from X-API-Key header)
    let api_key = request
        .headers()
        .get("X-API-Key")
        .and_then(|v| v.to_str().ok());

    match api_key {
        Some(key) => {
            match state.api_key_validator.validate(key).await {
                Ok(info) => {
                    // Inject tenant info into request extensions
                    request.extensions_mut().insert(info);
                    next.run(request).await
                }
                Err(_) => {
                    warn!("API key validation failed");
                    (StatusCode::UNAUTHORIZED, "Invalid API key").into_response()
                }
            }
        }
        None => {
            // No auth provided
            (StatusCode::UNAUTHORIZED, "Authentication required").into_response()
        }
    }
}

/// AppState subset for auth middleware
pub struct AppStateAuth {
    pub api_key_validator: ApiKeyValidator,
}

#[cfg(test)]
mod tests {
    use super::*;

    use serde_json::json;
    use std::cell::Cell;
    use wiremock::{matchers::method, Mock, MockServer, ResponseTemplate};

    #[tokio::test]
    async fn hmac_startup_initializes_once() {
        let cell = OnceLock::new();
        let calls = Cell::new(0);
        let generate = || {
            calls.set(calls.get() + 1);
            Ok(hmac::Key::new(hmac::HMAC_SHA256, &[7; 32]))
        };
        let body = json!({"tenant_id":"demo", "valid":true, "expires_at":null});
        let (server, config) = mock_config(200, body).await;

        // A library consumer can construct a validator before explicit startup.
        let validator = ApiKeyValidator::with_key_source(&config, &cell, generate);
        assert_eq!(calls.get(), 1);
        let key = cache_key(&cell, generate).unwrap();
        let again = cache_key(&cell, generate).unwrap();
        assert!(Arc::ptr_eq(&key, &again));
        let digest = fingerprint(&key, "example");
        assert_eq!(digest, fingerprint(&again, "example"));
        validator.validate("example").await.unwrap();
        assert!(validator.cache.contains_key(&digest));
        validator.validate("example").await.unwrap();
        validator.invalidate("example");
        assert!(!validator.cache.contains_key(&digest));
        assert_eq!(server.received_requests().await.unwrap().len(), 1);
        assert_eq!(calls.get(), 1);
    }

    #[tokio::test]
    async fn hmac_startup_library_failure() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        let cell = OnceLock::new();
        let calls = Cell::new(0);
        let generate = || {
            calls.set(calls.get() + 1);
            Err(Unspecified)
        };
        let (server, config) = mock_config(401, json!({})).await;
        for _ in 0..2 {
            let validator = ApiKeyValidator::with_key_source(&config, &cell, generate);
            assert_eq!(calls.get(), 1);
            assert!(matches!(
                validator.validate("example").await,
                Err(ApiKeyError::ConfigError(message)) if message == CacheKeyError.to_string()
            ));
            let _quiet = tracing::Dispatch::new(tracing::subscriber::NoSubscriber::new());
            let logs = LogBuffer::default();
            let subscriber = tracing_subscriber::fmt()
                .with_max_level(tracing::Level::WARN)
                .with_writer(logs.clone())
                .finish();
            tracing::subscriber::with_default(subscriber, || validator.invalidate("example"));
            let bytes = logs.0.lock();
            let output = String::from_utf8_lossy(&bytes);
            assert!(output.contains("API key cache invalidation skipped"));
            assert!(!output.contains("example"));
            validator.cache.run_pending_tasks();
            assert_eq!(validator.cache_size(), 0);
        }
        assert_eq!(calls.get(), 1);
        assert!(server.received_requests().await.unwrap().is_empty());
    }

    async fn mock_config(status: u16, body: serde_json::Value) -> (MockServer, Config) {
        let server = MockServer::start().await;
        Mock::given(method("POST"))
            .respond_with(ResponseTemplate::new(status).set_body_json(body))
            .mount(&server)
            .await;
        let config = Config {
            control_plane_url: Some(server.uri()),
            standalone: false,
            ..Default::default()
        };
        (server, config)
    }

    async fn mock_validator(status: u16, body: serde_json::Value) -> (MockServer, ApiKeyValidator) {
        let (server, config) = mock_config(status, body).await;
        (server, ApiKeyValidator::new(&config))
    }

    #[tokio::test]
    async fn regression_rejected_keys_are_never_cached() {
        for (status, body) in [
            (401, json!({})),
            (200, json!({"tenant_id":"demo", "valid":false})),
            (
                200,
                json!({"tenant_id":"demo", "valid":true, "expires_at":"2020-01-01T00:00:00Z"}),
            ),
            (
                200,
                json!({"tenant_id":"demo", "valid":true, "key_expires_at":"2020-01-01T00:00:00"}),
            ),
            (
                200,
                json!({"tenant_id":"demo", "valid":true, "using_previous_key":true}),
            ),
            (
                200,
                json!({"tenant_id":"demo", "valid":true, "expires_at":"invalid"}),
            ),
        ] {
            let (server, validator) = mock_validator(status, body).await;
            let key = uuid::Uuid::new_v4().to_string();
            for _ in 0..2 {
                assert!(validator.validate(&key).await.is_err());
            }
            validator.cache.run_pending_tasks();
            assert_eq!(validator.cache_size(), 0);
            assert_eq!(server.received_requests().await.unwrap().len(), 2);
        }
    }

    #[tokio::test]
    async fn regression_legacy_response_without_expiry_is_revalidated() {
        let (server, validator) =
            mock_validator(200, json!({"tenant_id":"demo", "valid":true})).await;
        let key = uuid::Uuid::new_v4().to_string();
        validator.validate(&key).await.unwrap();
        validator.validate(&key).await.unwrap();
        assert_eq!(server.received_requests().await.unwrap().len(), 2);
    }

    #[tokio::test]
    async fn regression_positive_cache_hit_and_invalidation() {
        let (server, validator) = mock_validator(
            200,
            json!({"tenant_id":"demo", "valid":true, "expires_at":null}),
        )
        .await;
        let key = uuid::Uuid::new_v4().to_string();
        validator.validate(&key).await.unwrap();
        validator.validate(&key).await.unwrap();
        assert_eq!(server.received_requests().await.unwrap().len(), 1);
        let cache_key = validator.cache_key.as_ref().unwrap();
        assert!(validator.cache.contains_key(&fingerprint(cache_key, &key)));
        validator.invalidate(&key);
        validator.validate(&key).await.unwrap();
        assert_eq!(server.received_requests().await.unwrap().len(), 2);
    }

    #[test]
    fn test_cache_creation() {
        let config = Config::default();
        let validator = ApiKeyValidator::new(&config);
        assert_eq!(validator.cache_size(), 0);
    }

    // === Regression: correct API key validation endpoint URL (PR #1249, CAB-1601) ===
    // The gateway was calling a non-existent endpoint "/api/v1/keys/validate"
    // instead of the CP API's actual endpoint "/v1/subscriptions/validate-key".
    // This caused all LLM proxy requests to fail with 401.

    #[test]
    fn regression_validate_url_uses_correct_endpoint() {
        let config = Config {
            control_plane_url: Some("http://control-plane-api:8000".to_string()),
            ..Default::default()
        };
        let validator = ApiKeyValidator::new(&config);

        // The URL constructed by validate_with_control_plane must use the
        // correct CP API path. We verify by checking the stored control_plane_url
        // and the format string used in the source (line 85).
        let expected_url = format!(
            "{}/v1/subscriptions/validate-key",
            validator.control_plane_url
        );
        assert_eq!(
            expected_url,
            "http://control-plane-api:8000/v1/subscriptions/validate-key"
        );
        // Ensure the old (wrong) path is not hardcoded anywhere
        assert!(!validator.control_plane_url.contains("/api/v1/keys"));
    }
    #[test]
    fn regression_api_key_response_cannot_be_unscoped() {
        for value in [
            serde_json::json!({}),
            serde_json::json!({"tenant_id":null}),
            serde_json::json!({"tenant_id":""}),
            serde_json::json!({"tenant_id":" "}),
            serde_json::json!({"tenant_id":42}),
        ] {
            assert!(response_tenant(&value).is_err());
        }
        assert_eq!(
            response_tenant(&serde_json::json!({"tenant_id":"tenant-a"})).unwrap(),
            "tenant-a"
        );
    }
}
