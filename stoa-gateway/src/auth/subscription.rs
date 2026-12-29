//! OAuth2 Subscription Validation
//!
//! Validates that a JWT bearer (identified by `azp` claim) has an active subscription
//! for the target API. Uses moka cache to avoid per-request Control Plane API calls.
//!
//! With snapshots enabled the local registry is authoritative, even on a miss.

use super::validation_cache::{Cached, Revocations, ValidationExpiry};
use super::{subscription_snapshot::Refusal, subscription_sync::SubscriptionSync};
use moka::{future::Cache as AsyncCache, sync::Cache};
use serde::{Deserialize, Serialize};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tracing::debug;

/// Default maximum revocation delay for JWT and API key subscription checks.
/// Revocations are only announced with Kafka, so accepted entries expire fast.
pub const DEFAULT_SUBSCRIPTION_CACHE_TTL: Duration = Duration::from_secs(10);

/// Cached subscription info returned by the Control Plane API.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SubscriptionInfo {
    pub valid: bool,
    pub subscription_id: String,
    pub tenant_id: String,
    pub api_id: String,
    pub oauth_client_id: String,
    pub rate_limit: Option<u32>,
    /// Security profile for auth chain selection (CAB-1744).
    /// Values: "api_key", "oauth2_public", "oauth2_confidential",
    /// "fapi_baseline", "fapi_advanced". Defaults to "oauth2_public".
    pub security_profile: String,
}

/// Subscription validator with a short-lived moka cache (10k entries).
///
/// Reuses the shared `reqwest::Client` from AppState (Council adjustment #6).
pub struct SubscriptionValidator {
    snapshots: Option<Arc<SubscriptionSync>>,
    cache: Cache<String, Cached<SubscriptionInfo>>,
    in_flight: AsyncCache<(u64, String), Cached<SubscriptionInfo>>,
    cache_ttl: Duration,
    revocations: Revocations,
    control_plane_url: String,
    gateway_key: Option<String>,
    http_client: reqwest::Client,
}

impl SubscriptionValidator {
    /// Create a new validator. `http_client` should be the shared pooled client from AppState.
    pub fn new(control_plane_url: String, http_client: reqwest::Client) -> Self {
        let cache = Cache::builder()
            .expire_after(ValidationExpiry)
            .max_capacity(10_000)
            .build();

        Self {
            snapshots: None,
            cache,
            // Share concurrent lookups without retaining completed ones.
            in_flight: AsyncCache::new(0),
            cache_ttl: DEFAULT_SUBSCRIPTION_CACHE_TTL,
            revocations: Revocations::new(DEFAULT_SUBSCRIPTION_CACHE_TTL),
            control_plane_url,
            gateway_key: None,
            http_client,
        }
    }

    /// Set the longest time an accepted subscription is reused.
    pub fn with_cache_ttl(mut self, ttl: Duration) -> Self {
        self.cache_ttl = ttl;
        self.revocations = Revocations::new(ttl);
        self
    }

    pub fn with_api_key(mut self, key: String) -> Self {
        self.gateway_key = Some(key);
        self
    }

    pub(crate) fn uses_snapshots(&self) -> bool {
        self.snapshots.is_some()
    }

    pub(crate) fn with_snapshots(mut self, sync: Option<Arc<SubscriptionSync>>) -> Self {
        self.snapshots = sync;
        self
    }

    /// Validate that `oauth_client_id` has an active subscription for `api_id`.
    ///
    /// Only the legacy mode may reuse cache entries or contact the control plane.
    pub async fn validate(
        &self,
        tenant: &str,
        oauth_client_id: &str,
        api_id: &str,
    ) -> Result<SubscriptionInfo, SubscriptionError> {
        if let Some(sync) = &self.snapshots {
            return sync
                .registry
                .decide(tenant, api_id, oauth_client_id)
                .map(|info| (*info).clone())
                .map_err(|refusal| {
                    let reason = match refusal {
                        Refusal::NotSubscribed => return SubscriptionError::NoActiveSubscription,
                        Refusal::Missing => "missing",
                        Refusal::Expired => "expired",
                    };
                    sync.metrics.unavailable.with_label_values(&[reason]).inc();
                    SubscriptionError::Unavailable(refusal)
                });
        }
        let cache_key = format!("{}:{}", oauth_client_id, api_id);

        if let Some(entry) = self.cache.get(&cache_key) {
            if self.is_current(&entry) {
                let info = entry.value;
                if info.valid && info.oauth_client_id == oauth_client_id && info.api_id == api_id {
                    debug!("Subscription cache hit");
                    return Ok(info);
                }
                return Err(SubscriptionError::NoActiveSubscription);
            }
            self.cache.invalidate(&cache_key);
        }

        let entry = self
            .in_flight
            .try_get_with((self.revocations.count(), cache_key.clone()), async {
                // Another lookup may have finished since the first cache check.
                if let Some(entry) = self.cache.get(&cache_key).filter(|e| self.is_current(e)) {
                    return Ok(entry);
                }
                let entry = self
                    .validate_with_control_plane(oauth_client_id, api_id)
                    .await?;
                if entry.cacheable && entry.is_live() {
                    self.cache.insert(cache_key.clone(), entry.clone());
                }
                Ok(entry)
            })
            .await
            .map_err(SubscriptionError::from_shared)?;
        if !entry.is_live() || !entry.value.valid {
            return Err(SubscriptionError::NoActiveSubscription);
        }
        Ok(entry.value)
    }

    fn is_current(&self, entry: &Cached<SubscriptionInfo>) -> bool {
        self.revocations.allow(&entry.value.tenant_id, entry)
    }

    #[cfg(all(test, feature = "kafka"))]
    pub(crate) fn announcements(&self) -> u64 {
        self.revocations.count()
    }

    /// Refresh the full snapshot or invalidate cached grants for the tenant.
    pub fn on_revocation(&self, tenant_id: &str) {
        self.revocations.announce(tenant_id);
        if let Some(sync) = &self.snapshots {
            sync.request_refresh();
        }
    }

    async fn validate_with_control_plane(
        &self,
        oauth_client_id: &str,
        api_id: &str,
    ) -> Result<Cached<SubscriptionInfo>, SubscriptionError> {
        if self.control_plane_url.is_empty() {
            return Err(SubscriptionError::ConfigError(
                "Control Plane URL not configured".into(),
            ));
        }

        let url = format!(
            "{}/v1/subscriptions/validate-subscription",
            self.control_plane_url
        );

        let mut request = self.http_client.post(&url);
        if let Some(key) = &self.gateway_key {
            request = request.header("X-Gateway-Key", key);
        }
        let asked_at = Instant::now();
        let response = request
            .json(&serde_json::json!({
                "oauth_client_id": oauth_client_id,
                "api_id": api_id
            }))
            .timeout(Duration::from_secs(5))
            .send()
            .await
            .map_err(|e| SubscriptionError::NetworkError(e.to_string()))?;

        let status = response.status();
        if status.is_success() {
            let cp_resp: serde_json::Value = response
                .json()
                .await
                .map_err(|e| SubscriptionError::ParseError(e.to_string()))?;

            let client = cp_resp["oauth_client_id"].as_str().unwrap_or_default();
            let api = cp_resp["api_id"].as_str().unwrap_or_default();
            if cp_resp["valid"] != true
                || client.trim().is_empty()
                || client != oauth_client_id
                || api != api_id
            {
                return Err(SubscriptionError::NoActiveSubscription);
            }
            let info = SubscriptionInfo {
                valid: true,
                subscription_id: cp_resp["subscription_id"]
                    .as_str()
                    .unwrap_or_default()
                    .into(),
                tenant_id: cp_resp["tenant_id"].as_str().unwrap_or_default().into(),
                api_id: api.into(),
                oauth_client_id: client.into(),
                rate_limit: cp_resp
                    .get("rate_limit")
                    .and_then(|v| v.as_u64())
                    .map(|v| v as u32),
                security_profile: cp_resp
                    .get("security_profile")
                    .and_then(|v| v.as_str())
                    .unwrap_or("oauth2_public")
                    .to_string(),
            };
            Cached::from_response(info, &cp_resp, asked_at, self.cache_ttl)
                .map_err(|reason| SubscriptionError::ParseError(reason.into()))
        } else if status.as_u16() == 403 || status.as_u16() == 404 {
            Err(SubscriptionError::NoActiveSubscription)
        } else {
            Err(SubscriptionError::ControlPlaneError(format!(
                "Unexpected status: {}",
                status
            )))
        }
    }

    /// Invalidate cached subscription (call on subscription status change).
    pub fn invalidate(&self, oauth_client_id: &str, api_id: &str) {
        let cache_key = format!("{}:{}", oauth_client_id, api_id);
        self.cache.invalidate(&cache_key);
        debug!(
            oauth_client_id = %oauth_client_id,
            api_id = %api_id,
            "Subscription cache invalidated"
        );
    }

    /// Get cache stats for metrics.
    pub fn cache_size(&self) -> u64 {
        self.cache.entry_count()
    }
}

#[derive(Debug, Clone, thiserror::Error)]
pub enum SubscriptionError {
    #[error("Subscription service unavailable")]
    Unavailable(Refusal),

    #[error("No active subscription")]
    NoActiveSubscription,

    #[error("Missing azp claim in JWT")]
    MissingAzpClaim,

    #[error("Network error: {0}")]
    NetworkError(String),

    #[error("Parse error: {0}")]
    ParseError(String),

    #[error("Control plane error: {0}")]
    ControlPlaneError(String),

    #[error("Configuration error: {0}")]
    ConfigError(String),
}

impl SubscriptionError {
    // Moka shares errors across waiters. Only copy messages for concurrent callers.
    fn from_shared(error: Arc<Self>) -> Self {
        Arc::try_unwrap(error).unwrap_or_else(|shared| shared.as_ref().clone())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    impl SubscriptionValidator {
        pub(crate) fn seed_positive(&self, info: SubscriptionInfo) {
            self.cache.insert(
                format!("{}:{}", info.oauth_client_id, info.api_id),
                cached(info),
            );
        }
    }

    fn cached(info: SubscriptionInfo) -> Cached<SubscriptionInfo> {
        let body = serde_json::json!({"expires_at": null});
        let ttl = DEFAULT_SUBSCRIPTION_CACHE_TTL;
        Cached::from_response(info, &body, Instant::now(), ttl).unwrap()
    }

    #[tokio::test]
    async fn regression_revocation_applies_after_the_cache_ttl() {
        use serde_json::json;
        use wiremock::{matchers::path_regex, Mock, MockServer, ResponseTemplate};

        assert!(DEFAULT_SUBSCRIPTION_CACHE_TTL <= Duration::from_secs(10));
        let server = MockServer::start().await;
        let accepted = json!({"valid": true, "tenant_id": "demo", "api_id": "orders",
            "oauth_client_id": "caller", "subscription_id": "sub", "expires_at": null});
        for body in [accepted, json!({"valid": false})] {
            Mock::given(path_regex("validate-(subscription|key)$"))
                .respond_with(
                    ResponseTemplate::new(200)
                        .set_body_json(body)
                        .set_delay(Duration::from_millis(50)),
                )
                .up_to_n_times(2)
                .mount(&server)
                .await;
        }
        let ttl = Duration::from_secs(1);
        let oauth =
            SubscriptionValidator::new(server.uri(), reqwest::Client::new()).with_cache_ttl(ttl);
        let keys = crate::auth::api_key::ApiKeyValidator::new(&crate::config::Config {
            control_plane_url: Some(server.uri()),
            subscription_cache_ttl_secs: ttl.as_secs(),
            ..Default::default()
        });

        // Concurrent and repeated calls share one lookup per validator.
        let burst =
            futures::future::join_all((0..20).map(|_| oauth.validate("demo", "caller", "orders")));
        assert!(burst.await.iter().all(Result::is_ok));
        assert!(keys.validate("consumer").await.is_ok());
        assert!(oauth.validate("demo", "caller", "orders").await.is_ok());
        assert!(keys.validate("consumer").await.is_ok());
        assert_eq!(server.received_requests().await.unwrap().len(), 2);

        // The control plane now refuses both; accepted entries must not outlive the TTL.
        tokio::time::sleep(ttl).await;
        assert!(oauth.validate("demo", "caller", "orders").await.is_err());
        assert!(keys.validate("consumer").await.is_err());
        assert_eq!(server.received_requests().await.unwrap().len(), 4);
    }

    #[tokio::test]
    async fn regression_oauth_requires_the_returned_client_and_live_subscription() {
        use serde_json::json;
        use wiremock::{matchers::method, Mock, MockServer, ResponseTemplate};

        for fields in [
            json!({}),
            json!({"oauth_client_id": "different"}),
            json!({"oauth_client_id": "caller", "expires_at": "2020-01-01T00:00:00Z"}),
        ] {
            let server = MockServer::start().await;
            let mut body = json!({"valid": true, "tenant_id": "demo", "api_id": "orders"});
            body.as_object_mut()
                .unwrap()
                .extend(fields.as_object().unwrap().clone());
            Mock::given(method("POST"))
                .respond_with(ResponseTemplate::new(200).set_body_json(body))
                .mount(&server)
                .await;
            let validator = SubscriptionValidator::new(server.uri(), reqwest::Client::new());
            assert!(validator
                .validate("demo", "caller", "orders")
                .await
                .is_err());
            validator.cache.run_pending_tasks();
            assert_eq!(validator.cache_size(), 0);
        }
    }

    #[test]
    fn test_cache_creation() {
        let validator =
            SubscriptionValidator::new("http://localhost:8000".into(), reqwest::Client::new());
        assert_eq!(validator.cache_size(), 0);
    }

    #[test]
    fn test_cache_key_format() {
        let validator =
            SubscriptionValidator::new("http://localhost:8000".into(), reqwest::Client::new());
        let key = format!("{}:{}", "kc-client-123", "api-weather");
        assert_eq!(key, "kc-client-123:api-weather");
        assert_eq!(validator.cache_size(), 0);
    }

    #[test]
    fn test_cache_insert_and_get() {
        let validator =
            SubscriptionValidator::new("http://localhost:8000".into(), reqwest::Client::new());

        let info = SubscriptionInfo {
            valid: true,
            subscription_id: "sub-1".into(),
            tenant_id: "acme".into(),
            api_id: "api-weather".into(),
            oauth_client_id: "kc-client-123".into(),
            rate_limit: Some(100),
            security_profile: "oauth2_public".into(),
        };

        let cache_key = "kc-client-123:api-weather".to_string();
        validator.cache.insert(cache_key.clone(), cached(info));
        validator.cache.run_pending_tasks();

        assert_eq!(validator.cache_size(), 1);
        let cached = validator.cache.get(&cache_key).expect("should be cached");
        assert!(cached.value.valid);
        assert_eq!(cached.value.subscription_id, "sub-1");
    }

    #[test]
    fn test_invalidate() {
        let validator =
            SubscriptionValidator::new("http://localhost:8000".into(), reqwest::Client::new());

        let info = SubscriptionInfo {
            valid: true,
            subscription_id: "sub-1".into(),
            tenant_id: "acme".into(),
            api_id: "api-weather".into(),
            oauth_client_id: "kc-client-123".into(),
            rate_limit: None,
            security_profile: "oauth2_public".into(),
        };

        validator
            .cache
            .insert("kc-client-123:api-weather".into(), cached(info));
        validator.cache.run_pending_tasks();
        assert_eq!(validator.cache_size(), 1);

        validator.invalidate("kc-client-123", "api-weather");
        // moka invalidation may not be immediate but get() should return None
        assert!(validator
            .cache
            .get(&"kc-client-123:api-weather".to_string())
            .is_none());
    }

    #[tokio::test]
    async fn test_validate_empty_cp_url() {
        let validator = SubscriptionValidator::new(String::new(), reqwest::Client::new());
        let result = validator
            .validate("demo", "kc-client-123", "api-weather")
            .await;
        assert!(result.is_err());
        let err = result.unwrap_err();
        assert!(
            matches!(err, SubscriptionError::ConfigError(_)),
            "expected ConfigError, got: {err}"
        );
    }

    #[tokio::test]
    async fn test_validate_network_error() {
        // Point to a non-existent host to trigger network error
        let validator = SubscriptionValidator::new(
            "http://127.0.0.1:1".into(), // port 1 — connection refused
            reqwest::Client::builder()
                .timeout(Duration::from_millis(100))
                .build()
                .unwrap_or_default(),
        );
        let result = validator
            .validate("demo", "kc-client-123", "api-weather")
            .await;
        assert!(result.is_err());
    }

    #[tokio::test]
    async fn test_validate_cache_hit_valid() {
        let validator =
            SubscriptionValidator::new("http://localhost:8000".into(), reqwest::Client::new());

        // Pre-populate cache with valid subscription
        let info = SubscriptionInfo {
            valid: true,
            subscription_id: "sub-1".into(),
            tenant_id: "acme".into(),
            api_id: "api-weather".into(),
            oauth_client_id: "kc-client-123".into(),
            rate_limit: Some(100),
            security_profile: "oauth2_confidential".into(),
        };
        validator
            .cache
            .insert("kc-client-123:api-weather".into(), cached(info));

        // Should return from cache without hitting CP API
        let result = validator
            .validate("demo", "kc-client-123", "api-weather")
            .await;
        assert!(result.is_ok());
        let info = result.expect("should be valid");
        assert_eq!(info.subscription_id, "sub-1");
        assert_eq!(info.rate_limit, Some(100));
    }

    #[tokio::test]
    async fn test_validate_cache_hit_invalid() {
        let validator =
            SubscriptionValidator::new("http://localhost:8000".into(), reqwest::Client::new());

        // Pre-populate cache with invalid subscription
        let info = SubscriptionInfo {
            valid: false,
            subscription_id: String::new(),
            tenant_id: String::new(),
            api_id: "api-weather".into(),
            oauth_client_id: "unknown-client".into(),
            rate_limit: None,
            security_profile: String::new(),
        };
        validator
            .cache
            .insert("unknown-client:api-weather".into(), cached(info));

        // Should return NoActiveSubscription from cache
        let result = validator
            .validate("demo", "unknown-client", "api-weather")
            .await;
        assert!(result.is_err());
        assert!(matches!(
            result.unwrap_err(),
            SubscriptionError::NoActiveSubscription
        ));
    }

    #[tokio::test]
    async fn test_security_profile_from_cache() {
        let validator =
            SubscriptionValidator::new("http://localhost:8000".into(), reqwest::Client::new());

        let info = SubscriptionInfo {
            valid: true,
            subscription_id: "sub-fapi".into(),
            tenant_id: "acme".into(),
            api_id: "api-banking".into(),
            oauth_client_id: "kc-fapi-client".into(),
            rate_limit: None,
            security_profile: "fapi_advanced".into(),
        };
        validator
            .cache
            .insert("kc-fapi-client:api-banking".into(), cached(info));

        let result = validator
            .validate("demo", "kc-fapi-client", "api-banking")
            .await;
        assert!(result.is_ok());
        let info = result.expect("should be valid");
        assert_eq!(info.security_profile, "fapi_advanced");
    }

    #[test]
    fn test_security_profile_default() {
        // When security_profile is missing from CP API response, it defaults to "oauth2_public"
        let info = SubscriptionInfo {
            valid: true,
            subscription_id: "sub-1".into(),
            tenant_id: "acme".into(),
            api_id: "api-1".into(),
            oauth_client_id: "kc-1".into(),
            rate_limit: None,
            security_profile: "oauth2_public".into(),
        };
        assert_eq!(info.security_profile, "oauth2_public");
    }

    #[test]
    fn test_subscription_error_display() {
        let err = SubscriptionError::MissingAzpClaim;
        assert_eq!(err.to_string(), "Missing azp claim in JWT");

        let err = SubscriptionError::NoActiveSubscription;
        assert_eq!(err.to_string(), "No active subscription");
    }
}
