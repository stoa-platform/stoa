//! Quota Enforcement Middleware (Phase 4: CAB-1121)
//!
//! Axum middleware that runs AFTER auth but BEFORE handlers.
//! Checks both rate limits and daily/monthly quotas per consumer.
//!
//! `POST /mcp`, `/mcp/sse` and `/mcp/ws` authenticate inside their handler, so no
//! consumer is known here. Their handler charges each `tools/call` through
//! [`admit_request`] once the caller is authenticated (see `mcp/refusals.rs`).
//!
//! Consumer identification:
//! - From `AuthenticatedUser` request extension (JWT auth) — uses `user_id`
//! - Fallback to API key consumer if no JWT
//! - Skipped entirely if quota enforcement is disabled

use axum::{
    body::Body,
    extract::State,
    http::{Request, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
    Json,
};
use chrono::{Datelike, Months, NaiveDate, NaiveTime, Utc};
use serde::Serialize;
use tracing::{debug, instrument, warn};

use super::rate_limiter::RateLimitInfo;
use crate::auth::middleware::AuthenticatedUser;
use crate::diagnostics::latency::{SharedTracker, Stage};
use crate::mcp::refusals;
use crate::metrics;
use crate::state::AppState;

use super::QuotaError;

/// Quota exceeded error response body.
#[derive(Debug, Serialize)]
struct QuotaExceededResponse {
    error: String,
    message: String,
    retry_after_secs: Option<u64>,
}

/// Quota enforcement middleware.
///
/// Runs after auth middleware. Extracts consumer_id from request extensions
/// and checks rate limits + daily/monthly quotas.
///
/// On success, adds rate limit headers to the response.
/// On failure, returns 429 Too Many Requests.
#[instrument(name = "policy.quota", skip_all, fields(otel.kind = "internal"))]
pub async fn quota_middleware(
    State(state): State<AppState>,
    request: Request<Body>,
    next: Next,
) -> Response {
    // Skip if quota enforcement is disabled
    if !state.config.quota_enforcement_enabled {
        return next.run(request).await;
    }

    // Begin latency tracking for quota stage (CAB-1790)
    let tracker = request.extensions().get::<SharedTracker>().cloned();
    if let Some(ref t) = tracker {
        if let Ok(mut guard) = t.lock() {
            guard.begin_stage(Stage::Quota);
        }
    }

    // Extract consumer_id from auth context
    let consumer_id = extract_consumer_id(&request);

    let consumer_id = match consumer_id {
        Some(id) => id,
        None => {
            // End quota stage before early return
            if let Some(ref t) = tracker {
                if let Ok(mut guard) = t.lock() {
                    guard.end_stage();
                }
            }
            // No consumer identified — skip quota enforcement
            // (anonymous requests are handled by the existing tenant rate limiter)
            debug!("No consumer_id found, skipping quota enforcement");
            return next.run(request).await;
        }
    };

    // Count the request before the handler runs
    let admitted = admit_request(&state, &consumer_id);

    // End quota stage — handler execution is tracked separately
    if let Some(ref t) = tracker {
        if let Ok(mut guard) = t.lock() {
            guard.end_stage();
        }
    }
    let rate_limit_info = match admitted {
        Ok(info) => info,
        Err(error) => return refusals::quota_http(&state, &consumer_id, &error, request).await,
    };

    let mut response = next.run(request).await;
    // A refusal by another limit already describes the limit to wait for.
    if rate_limit_info.limit > 0 && !response.headers().contains_key("retry-after") {
        add_rate_limit_headers(&mut response, &rate_limit_info);
    }

    response
}

/// Count one request against the consumer's rate limit and daily/monthly quotas.
///
/// The REST middleware and the JSON-RPC `tools/call` handler share this function,
/// and each request goes through exactly one of them.
pub(crate) fn admit_request(
    state: &AppState,
    consumer_id: &str,
) -> Result<RateLimitInfo, QuotaError> {
    let info = state
        .consumer_rate_limiter
        .check_rate_limit(consumer_id)
        .and_then(|info| {
            state
                .quota_manager
                .check_and_record(consumer_id)
                .map(|()| info)
        })
        .inspect_err(|error| {
            let limit = match error {
                QuotaError::RateLimit { .. } => "Rate limit",
                _ => "Quota",
            };
            warn!(consumer_id = %consumer_id, %error, "{limit} exceeded");
        })?;
    if let Some(stats) = state.quota_manager.get_stats(consumer_id) {
        metrics::update_quota_remaining(consumer_id, "daily", stats.daily_remaining as f64);
        metrics::update_quota_remaining(consumer_id, "monthly", stats.monthly_remaining as f64);
    }
    Ok(info)
}

pub(crate) fn add_rate_limit_headers(response: &mut Response, info: &RateLimitInfo) {
    let headers = response.headers_mut();
    for (name, value) in [
        ("x-ratelimit-limit", i64::from(info.limit)),
        ("x-ratelimit-remaining", i64::from(info.remaining)),
        ("x-ratelimit-reset", info.reset_epoch),
    ] {
        if let Ok(value) = value.to_string().parse() {
            headers.insert(name, value);
        }
    }
}

/// Extract consumer_id from request extensions.
///
/// Priority:
/// 1. SubAccountContext.sub_account_id (federation — isolated quota bucket)
/// 2. AuthenticatedUser.user_id (from JWT)
/// 3. None (anonymous — skip quota)
fn extract_consumer_id(request: &Request<Body>) -> Option<String> {
    // CAB-1362: Prefer federation sub-account (isolated quota bucket)
    if let Some(fed_ctx) = request
        .extensions()
        .get::<crate::federation::SubAccountContext>()
    {
        return Some(format!("fed:{}", fed_ctx.sub_account_id));
    }

    // Try JWT auth user
    if let Some(user) = request.extensions().get::<AuthenticatedUser>() {
        return Some(user.user_id.clone());
    }

    None
}

/// Build a 429 response from a QuotaError.
pub(crate) fn quota_error_response(error: &QuotaError) -> Response {
    let now = Utc::now();
    let today = now.date_naive();
    let secs_until = |day: Option<NaiveDate>| {
        let wait = day?.and_time(NaiveTime::MIN).and_utc() - now;
        Some((wait.num_milliseconds().max(1) as u64).div_ceil(1000))
    };
    let (retry_after, message) = match error {
        QuotaError::RateLimit {
            retry_after_secs,
            limit_type,
            limit,
        } => (
            Some(*retry_after_secs),
            format!(
                "Rate limit exceeded: {} limit of {} requests reached",
                limit_type, limit
            ),
        ),
        QuotaError::DailyQuota { used, limit } => (
            secs_until(today.succ_opt()),
            format!(
                "Daily quota exceeded: {}/{} requests used. Resets at midnight UTC.",
                used, limit
            ),
        ),
        QuotaError::MonthlyQuota { used, limit } => (
            secs_until(
                today
                    .with_day(1)
                    .and_then(|d| d.checked_add_months(Months::new(1))),
            ),
            format!(
                "Monthly quota exceeded: {}/{} requests used. Resets at month start.",
                used, limit
            ),
        ),
    };

    let body = QuotaExceededResponse {
        error: "quota_exceeded".to_string(),
        message,
        retry_after_secs: retry_after,
    };

    let mut response = (StatusCode::TOO_MANY_REQUESTS, Json(body)).into_response();

    // Add Retry-After header if applicable
    if let Some(secs) = retry_after {
        if let Ok(val) = secs.to_string().parse() {
            response.headers_mut().insert("Retry-After", val);
        }
    }

    response
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;
    use crate::quota::rate_limiter::PlanQuota;
    use axum::{
        body::Body,
        http::{Request, StatusCode},
        middleware,
        routing::get,
        Router,
    };
    use tower::ServiceExt;

    #[tokio::test]
    async fn contract_quota_response_uses_shared_body_and_rate_limit_headers() {
        let error = QuotaError::RateLimit {
            limit_type: "per_minute".into(),
            limit: 5,
            retry_after_secs: 1,
        };
        let mut response = quota_error_response(&error);
        add_rate_limit_headers(
            &mut response,
            &RateLimitInfo {
                limit: 5,
                remaining: 0,
                reset_epoch: 100,
            },
        );
        assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
        assert_eq!(response.headers()["retry-after"], "1");
        assert_eq!(response.headers()["x-ratelimit-limit"], "5");
        assert_eq!(response.headers()["x-ratelimit-remaining"], "0");
        assert_eq!(response.headers()["x-ratelimit-reset"], "100");
        let body = axum::body::to_bytes(response.into_body(), 4096)
            .await
            .unwrap();
        let json: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(json["error"], "quota_exceeded");
        assert_eq!(json["retry_after_secs"], 1);
        assert!(json["message"].is_string());
    }

    #[test]
    fn regression_daily_and_monthly_quota_refusals_carry_retry_after() {
        for (error, longest) in [
            (QuotaError::DailyQuota { used: 1, limit: 1 }, 86_400),
            (QuotaError::MonthlyQuota { used: 1, limit: 1 }, 31 * 86_400),
        ] {
            let response = quota_error_response(&error);
            let secs = response.headers()["retry-after"].to_str().unwrap();
            assert!((1..=longest).contains(&secs.parse::<u64>().unwrap()));
        }
    }

    async fn echo_handler() -> &'static str {
        "OK"
    }

    fn create_test_state(enabled: bool) -> AppState {
        let config = Config {
            quota_enforcement_enabled: enabled,
            quota_default_rate_per_minute: 5,
            quota_default_daily_limit: 100,
            ..Config::default()
        };
        AppState::new(config)
    }

    fn build_test_router(state: AppState) -> Router {
        Router::new()
            .route("/test", get(echo_handler))
            .layer(middleware::from_fn_with_state(
                state.clone(),
                quota_middleware,
            ))
            .with_state(state)
    }

    #[tokio::test]
    async fn test_quota_disabled_passes_through() {
        let state = create_test_state(false);
        let app = build_test_router(state);

        let response = app
            .oneshot(Request::builder().uri("/test").body(Body::empty()).unwrap())
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn test_no_consumer_passes_through() {
        let state = create_test_state(true);
        let app = build_test_router(state);

        // No auth headers = no consumer_id = skip quota
        let response = app
            .oneshot(Request::builder().uri("/test").body(Body::empty()).unwrap())
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn test_rate_limit_headers_present() {
        let state = create_test_state(true);

        // Set a quota for consumer
        state.consumer_rate_limiter.set_plan_quota(
            "user-123",
            PlanQuota {
                rate_limit_per_minute: 10,
                rate_limit_per_second: 0,
                ..Default::default()
            },
        );
        state.quota_manager.set_plan_quota(
            "user-123",
            PlanQuota {
                daily_request_limit: 1000,
                ..Default::default()
            },
        );

        let app = build_test_router(state);

        // Build request with AuthenticatedUser in extensions
        let mut request = Request::builder().uri("/test").body(Body::empty()).unwrap();
        request.extensions_mut().insert(AuthenticatedUser {
            user_id: "user-123".to_string(),
            username: Some("test".to_string()),
            email: None,
            tenant_id: Some("acme".to_string()),
            claims: test_claims(),
            raw_token: "token".to_string(),
        });

        let response = app.oneshot(request).await.unwrap();

        assert_eq!(response.status(), StatusCode::OK);
        assert!(response.headers().contains_key("X-RateLimit-Limit"));
        assert!(response.headers().contains_key("X-RateLimit-Remaining"));
        assert!(response.headers().contains_key("X-RateLimit-Reset"));
    }

    #[tokio::test]
    async fn test_rate_limit_exceeded_returns_429() {
        let state = create_test_state(true);

        // Set a very low quota
        state.consumer_rate_limiter.set_plan_quota(
            "user-123",
            PlanQuota {
                rate_limit_per_minute: 2,
                rate_limit_per_second: 0,
                daily_request_limit: 0,
                monthly_request_limit: 0,
                ..Default::default()
            },
        );
        state.quota_manager.set_plan_quota(
            "user-123",
            PlanQuota {
                daily_request_limit: 0,
                monthly_request_limit: 0,
                ..Default::default()
            },
        );

        let app = build_test_router(state);

        // First 2 requests should succeed
        for _ in 0..2 {
            let mut request = Request::builder().uri("/test").body(Body::empty()).unwrap();
            request.extensions_mut().insert(test_auth_user());
            let response = app.clone().oneshot(request).await.unwrap();
            assert_eq!(response.status(), StatusCode::OK);
        }

        // 3rd request should be rate limited
        let mut request = Request::builder().uri("/test").body(Body::empty()).unwrap();
        request.extensions_mut().insert(test_auth_user());
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
        assert!(response.headers().contains_key("Retry-After"));
    }

    fn test_claims() -> crate::auth::claims::Claims {
        use crate::auth::claims::{Audience, Claims, RealmAccess};
        Claims {
            acr: None,
            auth_time: None,
            authorization_details: None,
            amr: None,
            sub: "user-123".to_string(),
            exp: chrono::Utc::now().timestamp() + 3600,
            iat: chrono::Utc::now().timestamp(),
            iss: "https://auth.gostoa.dev/realms/stoa".to_string(),
            aud: Audience::Single("stoa-mcp".to_string()),
            azp: Some("stoa-mcp".to_string()),
            preferred_username: Some("test".to_string()),
            email: None,
            email_verified: None,
            name: None,
            given_name: None,
            family_name: None,
            legacy_tenant: None,
            tenant: Some("acme".to_string()),
            realm_access: Some(RealmAccess {
                roles: vec!["tenant-admin".to_string()],
            }),
            resource_access: None,
            sid: None,
            typ: None,
            scope: Some("openid stoa:read".to_string()),
            scp: None,
            cnf: None,
            sub_account_id: None,
            master_account_id: None,
            worker_name: None,
            worker_roles: None,
            supervision_tier: None,
        }
    }

    fn test_auth_user() -> AuthenticatedUser {
        AuthenticatedUser {
            user_id: "user-123".to_string(),
            username: Some("test".to_string()),
            email: None,
            tenant_id: Some("acme".to_string()),
            claims: test_claims(),
            raw_token: "token".to_string(),
        }
    }

    #[test]
    fn test_extract_consumer_id_federation_preferred() {
        use std::collections::HashSet;

        let mut request = Request::builder().uri("/test").body(Body::empty()).unwrap();
        // Insert both AuthenticatedUser and SubAccountContext
        request.extensions_mut().insert(test_auth_user());
        request
            .extensions_mut()
            .insert(crate::federation::SubAccountContext {
                sub_account_id: "sub-acct-42".to_string(),
                master_account_id: "master-1".to_string(),
                tenant_id: "acme".to_string(),
                allowed_tools: Some(HashSet::new()),
            });

        let consumer_id = extract_consumer_id(&request);
        // Federation sub-account takes priority over AuthenticatedUser
        assert_eq!(consumer_id, Some("fed:sub-acct-42".to_string()));
    }

    #[test]
    fn test_extract_consumer_id_fallback_to_user() {
        let mut request = Request::builder().uri("/test").body(Body::empty()).unwrap();
        request.extensions_mut().insert(test_auth_user());
        // No SubAccountContext

        let consumer_id = extract_consumer_id(&request);
        assert_eq!(consumer_id, Some("user-123".to_string()));
    }

    #[test]
    fn test_extract_consumer_id_no_auth() {
        let request = Request::builder().uri("/test").body(Body::empty()).unwrap();
        // No extensions at all

        let consumer_id = extract_consumer_id(&request);
        assert_eq!(consumer_id, None);
    }
}
