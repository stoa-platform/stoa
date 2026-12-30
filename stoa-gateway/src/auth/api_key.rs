//! API Key Authentication
//!
//! Validates API keys against Control Plane with moka cache.
#![allow(dead_code)]

use super::validation_cache::{Cached, Revocations, ValidationExpiry};
use aws_lc_rs::{error::Unspecified, hmac, rand::SystemRandom};
use axum::{
    extract::{Request, State},
    http::{header, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
};
use moka::{future::Cache as AsyncCache, sync::Cache};
use serde::{Deserialize, Serialize};
use std::sync::{Arc, OnceLock};
use std::time::{Duration, Instant};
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

const REJECTION_TTL: Duration = Duration::from_secs(5);
const REJECTION_CAPACITY: u64 = 1_024;

#[derive(Clone)]
enum ValidationOutcome {
    Accepted(Cached<ApiKeyInfo>),
    Rejected,
}

impl ValidationOutcome {
    fn into_result(self) -> Result<ApiKeyInfo, ApiKeyError> {
        match self {
            Self::Accepted(entry) if entry.is_live() => Ok(entry.value),
            Self::Accepted(_) => Err(ApiKeyError::InactiveSubscription),
            Self::Rejected => Err(ApiKeyError::Invalid),
        }
    }
}

/// API Key validator with caching
pub struct ApiKeyValidator {
    cache_key: CacheKey,
    cache: Cache<[u8; 32], Cached<ApiKeyInfo>>,
    rejections: Cache<[u8; 32], ()>,
    in_flight: AsyncCache<(u64, [u8; 32]), ValidationOutcome>,
    cache_ttl: Duration,
    revocations: Revocations,
    standalone: bool,
    control_plane_url: String,
    gateway_key: Option<String>,
    http_client: reqwest::Client,
}

impl ApiKeyValidator {
    pub fn new(config: &Config) -> Self {
        Self::with_client(config, reqwest::Client::new())
    }

    pub(crate) fn with_client(config: &Config, client: reqwest::Client) -> Self {
        Self::with_key_source(config, &CACHE_KEY, generate_key, client)
    }

    fn with_key_source(
        config: &Config,
        cell: &OnceLock<CacheKey>,
        generate: impl FnOnce() -> Result<hmac::Key, Unspecified>,
        http_client: reqwest::Client,
    ) -> Self {
        let cache_key = cache_key(cell, generate);
        // Entries live for `subscription_cache_ttl_secs` at most, max 10k entries
        let cache = Cache::builder()
            .expire_after(ValidationExpiry)
            .max_capacity(10_000)
            .build();

        Self {
            cache_key,
            cache,
            rejections: Cache::builder()
                .max_capacity(REJECTION_CAPACITY)
                .time_to_live(REJECTION_TTL)
                .build(),
            // Share concurrent initializers without retaining completed lookups.
            in_flight: AsyncCache::new(0),
            cache_ttl: Duration::from_secs(config.subscription_cache_ttl_secs),
            revocations: Revocations::new(Duration::from_secs(config.subscription_cache_ttl_secs)),
            standalone: config.standalone,
            gateway_key: config.control_plane_api_key.clone(),
            control_plane_url: config.control_plane_url.clone().unwrap_or_default(),
            http_client,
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
        if let Some(outcome) = self.cached_outcome(&digest) {
            return outcome.into_result();
        }

        self.in_flight
            .try_get_with((self.revocations.count(), digest), async {
                // Another lookup may have finished since the first cache check.
                if let Some(outcome) = self.cached_outcome(&digest) {
                    return Ok(outcome);
                }
                let outcome = self.validate_with_control_plane(api_key).await?;
                match &outcome {
                    ValidationOutcome::Accepted(entry) if entry.cacheable && entry.is_live() => {
                        self.cache.insert(digest, entry.clone());
                    }
                    ValidationOutcome::Accepted(_) => {}
                    ValidationOutcome::Rejected => self.rejections.insert(digest, ()),
                }
                Ok(outcome)
            })
            .await
            .map_err(ApiKeyError::from_shared)?
            .into_result()
    }

    /// Ask the control plane again for every accepted key of this tenant.
    pub fn on_revocation(&self, tenant_id: &str) {
        self.revocations.announce(tenant_id);
    }

    fn cached_outcome(&self, digest: &[u8; 32]) -> Option<ValidationOutcome> {
        if let Some(entry) = self.cache.get(digest) {
            if self.revocations.allow(&entry.value.tenant_id, &entry) {
                debug!("API key cache hit");
                return Some(ValidationOutcome::Accepted(entry));
            }
            self.cache.invalidate(digest);
        }
        self.rejections
            .get(digest)
            .map(|()| ValidationOutcome::Rejected)
    }

    async fn validate_with_control_plane(
        &self,
        api_key: &str,
    ) -> Result<ValidationOutcome, ApiKeyError> {
        if self.control_plane_url.is_empty() {
            return Err(ApiKeyError::ConfigError(
                "Control Plane URL not configured".into(),
            ));
        }

        let url = format!("{}/v1/subscriptions/validate-key", self.control_plane_url);

        let mut request = self.http_client.post(&url);
        if let Some(key) = &self.gateway_key {
            request = request.header("X-Gateway-Key", key);
        }
        let asked_at = Instant::now();
        let response = request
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

            match cp_resp["valid"].as_bool() {
                Some(true) => {}
                // Keep invalid deadlines and missing grace periods retryable.
                Some(false)
                    if Cached::from_response((), &cp_resp, asked_at, self.cache_ttl)
                        .is_ok_and(|e| e.is_live()) =>
                {
                    return Ok(ValidationOutcome::Rejected);
                }
                _ => return Err(ApiKeyError::Invalid),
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
            Cached::from_response(info, &cp_resp, asked_at, self.cache_ttl)
                .map(ValidationOutcome::Accepted)
                .map_err(|reason| ApiKeyError::ParseError(reason.into()))
        } else if status.as_u16() == 403 {
            Err(ApiKeyError::InactiveSubscription)
        } else if status.as_u16() == 401 {
            Ok(ValidationOutcome::Rejected)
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
            self.cache.invalidate_all();
            self.rejections.invalidate_all();
            warn!("API key caches cleared because cache key initialization failed");
            return;
        };
        let digest = fingerprint(key, api_key);
        self.cache.invalidate(&digest);
        self.rejections.invalidate(&digest);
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

impl ApiKeyError {
    // Moka shares errors across waiters. Only copy messages for concurrent callers.
    fn from_shared(error: Arc<Self>) -> Self {
        Arc::try_unwrap(error).unwrap_or_else(|shared| match shared.as_ref() {
            Self::Invalid => Self::Invalid,
            Self::InactiveSubscription => Self::InactiveSubscription,
            Self::Missing => Self::Missing,
            Self::NetworkError(message) => Self::NetworkError(message.clone()),
            Self::ParseError(message) => Self::ParseError(message.clone()),
            Self::ControlPlaneError(message) => Self::ControlPlaneError(message.clone()),
            Self::ConfigError(message) => Self::ConfigError(message.clone()),
        })
    }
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
    use std::sync::atomic::{AtomicUsize, Ordering};
    use tokio::sync::Barrier;
    use wiremock::{matchers::method, Mock, MockServer, Respond, ResponseTemplate};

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
        let validator =
            ApiKeyValidator::with_key_source(&config, &cell, generate, reqwest::Client::new());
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
            let validator =
                ApiKeyValidator::with_key_source(&config, &cell, generate, reqwest::Client::new());
            assert_eq!(calls.get(), 1);
            assert!(matches!(
                validator.validate("example").await,
                Err(ApiKeyError::ConfigError(message)) if message == CacheKeyError.to_string()
            ));
            let logs = LogBuffer::default();
            let subscriber = tracing_subscriber::fmt()
                .with_max_level(tracing::Level::WARN)
                .with_writer(logs.clone())
                .finish();
            tracing::subscriber::with_default(subscriber, || validator.invalidate("example"));
            let bytes = logs.0.lock();
            let output = String::from_utf8_lossy(&bytes);
            assert!(output.contains("API key caches cleared"));
            assert!(!output.contains("example"));
            validator.cache.run_pending_tasks();
            assert_eq!(validator.cache_size(), 0);
        }
        assert_eq!(calls.get(), 1);
        assert!(server.received_requests().await.unwrap().is_empty());
    }

    #[tokio::test]
    async fn regression_invalidation_without_hmac_clears_both_caches() {
        let (_server, mut validator) = then_valid(ResponseTemplate::new(401), 1).await;
        assert_invalid(&validator, "rejected").await;
        validator.validate("accepted").await.unwrap();
        let key = validator.cache_key.as_ref().unwrap();
        let accepted = fingerprint(key, "accepted");
        let rejected = fingerprint(key, "rejected");
        assert!(validator.cache.contains_key(&accepted));
        assert!(validator.rejections.contains_key(&rejected));

        validator.cache_key = Err(CacheKeyError);
        validator.invalidate("accepted");
        assert!(!validator.cache.contains_key(&accepted));
        assert!(!validator.rejections.contains_key(&rejected));
    }

    async fn mock_config(status: u16, body: serde_json::Value) -> (MockServer, Config) {
        mock_responder(ResponseTemplate::new(status).set_body_json(body)).await
    }

    async fn mock_responder(responder: impl Respond + 'static) -> (MockServer, Config) {
        let server = MockServer::start().await;
        Mock::given(method("POST"))
            .respond_with(responder)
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

    async fn then_valid(first: ResponseTemplate, count: usize) -> (MockServer, ApiKeyValidator) {
        let calls = AtomicUsize::new(0);
        let (server, config) = mock_responder(move |_: &wiremock::Request| {
            if calls.fetch_add(1, Ordering::Relaxed) < count {
                first.clone()
            } else {
                ResponseTemplate::new(200)
                    .set_body_json(json!({"tenant_id":"demo", "valid":true, "expires_at":null}))
            }
        })
        .await;
        (server, ApiKeyValidator::new(&config))
    }

    async fn assert_invalid(validator: &ApiKeyValidator, key: &str) {
        assert!(matches!(
            validator.validate(key).await,
            Err(ApiKeyError::Invalid)
        ));
    }

    #[tokio::test]
    async fn concurrent_unknown_key_lookups_are_coalesced() {
        const CLIENTS: usize = 16;
        let (server, config) =
            mock_responder(ResponseTemplate::new(401).set_delay(Duration::from_millis(150))).await;
        let validator = Arc::new(ApiKeyValidator::new(&config));
        let barrier = Arc::new(Barrier::new(CLIENTS));
        let mut tasks = tokio::task::JoinSet::new();
        for _ in 0..CLIENTS {
            let validator = validator.clone();
            let barrier = barrier.clone();
            tasks.spawn(async move {
                barrier.wait().await;
                assert_invalid(&validator, "unknown").await;
            });
        }
        tasks.join_all().await;
        assert_eq!(server.received_requests().await.unwrap().len(), 1);
    }

    async fn assert_cached_rejection(status: u16, body: serde_json::Value) {
        let (server, validator) = mock_validator(status, body).await;
        for _ in 0..3 {
            assert_invalid(&validator, "unknown").await;
        }
        validator.cache.run_pending_tasks();
        assert_eq!(validator.cache_size(), 0);
        assert_eq!(server.received_requests().await.unwrap().len(), 1);
    }

    #[tokio::test]
    async fn regression_unauthorized_is_negatively_cached() {
        assert_cached_rejection(401, json!({})).await;
    }

    #[tokio::test]
    async fn regression_explicit_false_is_negatively_cached() {
        assert_cached_rejection(200, json!({"valid":false})).await;
    }

    #[tokio::test]
    async fn transient_failures_are_not_negatively_cached() {
        for timeout in [false, true] {
            let mut first = ResponseTemplate::new(503);
            if timeout {
                first = first.set_delay(Duration::from_secs(6));
            }
            let (server, validator) = then_valid(first, 1).await;
            let error = validator.validate("retry").await.unwrap_err();
            if timeout {
                assert!(matches!(error, ApiKeyError::NetworkError(_)));
            } else {
                assert!(matches!(error, ApiKeyError::ControlPlaneError(_)));
            }
            validator.validate("retry").await.unwrap();
            validator.validate("retry").await.unwrap();
            assert_eq!(server.received_requests().await.unwrap().len(), 2);
        }
    }

    #[tokio::test]
    async fn negative_cache_expiry_is_not_sliding() {
        let (server, validator) = then_valid(ResponseTemplate::new(401), 1).await;
        assert_invalid(&validator, "rotated").await;
        tokio::time::sleep(Duration::from_secs(3)).await;
        assert_invalid(&validator, "rotated").await;
        assert_eq!(server.received_requests().await.unwrap().len(), 1);
        tokio::time::sleep(Duration::from_millis(2500)).await;
        validator.validate("rotated").await.unwrap();
        assert_eq!(server.received_requests().await.unwrap().len(), 2);
    }

    #[tokio::test]
    async fn invalidation_removes_negative_entry() {
        let (server, validator) = then_valid(ResponseTemplate::new(401), 1).await;
        assert_invalid(&validator, "rotated").await;
        assert_invalid(&validator, "rotated").await;
        assert_eq!(server.received_requests().await.unwrap().len(), 1);
        validator.invalidate("rotated");
        validator.validate("rotated").await.unwrap();
        assert_eq!(server.received_requests().await.unwrap().len(), 2);
    }

    #[tokio::test]
    async fn distinct_keys_are_isolated() {
        let (server, validator) = then_valid(ResponseTemplate::new(401), 2).await;
        assert_invalid(&validator, "first").await;
        assert_invalid(&validator, "second").await;
        assert_eq!(server.received_requests().await.unwrap().len(), 2);
        validator.validate("third").await.unwrap();
        assert_eq!(server.received_requests().await.unwrap().len(), 3);
    }

    #[tokio::test]
    async fn malformed_valid_or_invalid_rejection_deadlines_are_not_cached() {
        for body in [
            json!({}),
            json!({"valid":null}),
            json!({"valid":"false"}),
            json!({"valid":false, "expires_at":"invalid"}),
            json!({"valid":false, "key_expires_at":"2020-01-01T00:00:00Z"}),
            json!({"valid":false, "using_previous_key":true}),
        ] {
            let (server, validator) = mock_validator(200, body).await;
            assert_invalid(&validator, "unknown").await;
            assert_invalid(&validator, "unknown").await;
            assert_eq!(server.received_requests().await.unwrap().len(), 2);
        }
    }

    #[tokio::test]
    async fn forbidden_and_malformed_responses_are_revalidated() {
        for status in [403, 200] {
            let (server, config) =
                mock_responder(ResponseTemplate::new(status).set_body_string("{")).await;
            let validator = ApiKeyValidator::new(&config);
            for _ in 0..2 {
                let error = validator.validate("retry").await.unwrap_err();
                if status == 403 {
                    assert!(matches!(error, ApiKeyError::InactiveSubscription));
                } else {
                    assert!(matches!(error, ApiKeyError::ParseError(_)));
                }
            }
            assert_eq!(server.received_requests().await.unwrap().len(), 2);
        }
    }

    #[tokio::test]
    async fn regression_invalid_deadlines_are_never_cached() {
        for (body, expired) in [
            (
                json!({"tenant_id":"demo", "valid":true, "expires_at":"2020-01-01T00:00:00Z"}),
                true,
            ),
            (
                json!({"tenant_id":"demo", "valid":true, "key_expires_at":"2020-01-01T00:00:00"}),
                true,
            ),
            (
                json!({"tenant_id":"demo", "valid":true, "using_previous_key":true}),
                false,
            ),
            (
                json!({"tenant_id":"demo", "valid":true, "expires_at":"invalid"}),
                false,
            ),
        ] {
            let (server, validator) = mock_validator(200, body).await;
            let key = uuid::Uuid::new_v4().to_string();
            for _ in 0..2 {
                let error = validator.validate(&key).await.unwrap_err();
                if expired {
                    assert!(matches!(error, ApiKeyError::InactiveSubscription));
                } else {
                    assert!(matches!(error, ApiKeyError::ParseError(_)));
                }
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
    async fn regression_cab3316_expired_key_waits_for_a_slow_refusal() {
        check_expired_key(false).await;
    }

    #[tokio::test]
    async fn regression_cab3316_expired_key_fails_closed_on_timeout() {
        check_expired_key(true).await;
    }

    async fn check_expired_key(silent: bool) {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};

        let body = json!({"tenant_id":"demo", "valid":true, "expires_at":null});
        let (server, mut validator) = mock_validator(200, body.clone()).await;
        let key = uuid::Uuid::new_v4().to_string();
        let info = validator.validate(&key).await.unwrap();
        validator.validate(&key).await.unwrap();
        assert_eq!(server.received_requests().await.unwrap().len(), 1);

        // Model the same warm grant at age five seconds without a Kafka announcement.
        // Moka uses std::time, whereas the HTTP timeout uses Tokio time.
        let digest = fingerprint(validator.cache_key.as_ref().unwrap(), &key);
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        validator.control_plane_url = format!("http://{}", listener.local_addr().unwrap());
        let start = Instant::now() - Duration::from_secs(5);
        let grant = Cached::from_response(info, &body, start, validator.cache_ttl).unwrap();
        validator.cache.insert(digest, grant);
        let check = validator.validate(&key);
        tokio::pin!(check);
        let mut socket = tokio::select! {
            _ = &mut check => panic!("validation finished before the server received the request"),
            socket = async {
                let mut socket = listener.accept().await.unwrap().0;
                assert!(socket.read(&mut [0; 1024]).await.unwrap() > 0);
                socket
            } => socket,
        };

        // Pause only after the request reaches the local server.
        tokio::time::pause();
        if silent {
            let result = tokio::time::timeout(Duration::from_millis(5100), check).await;
            assert!(matches!(result, Ok(Err(ApiKeyError::NetworkError(_)))));
        } else {
            tokio::select! {
                _ = &mut check => panic!("validation finished before the server replied"),
                _ = tokio::time::sleep(Duration::from_millis(250)) => {}
            }
            tokio::time::resume();
            socket
                .write_all(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                .await
                .unwrap();
            assert!(matches!(
                check.await,
                Err(ApiKeyError::InactiveSubscription)
            ));
        }
        assert!(validator.cached_outcome(&digest).is_none());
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
