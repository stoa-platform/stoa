//! Security Profile Enforcement Middleware (CAB-1744)
//!
//! Enforces per-subscription security requirements based on the `security_profile`
//! field from `SubscriptionInfo`. Published routes call [`enforce_profile`] from the
//! dynamic proxy, right after the subscription lookup. The middleware covers routes
//! that already carry `SubscriptionInfo` in their request extensions.
//!
//! Profile requirements:
//! - `api_key`: API key validated upstream (pass-through here)
//! - `oauth2_public`: JWT only (default, no extra requirements)
//! - `oauth2_confidential`: JWT only (server-side client, no extra requirements)
//! - `fapi_baseline`: JWT with verified DPoP binding
//! - `fapi_advanced`: JWT with verified DPoP and trusted mTLS bindings

use axum::{
    body::Body,
    http::{Request, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
    Json,
};
use serde::Serialize;
use tracing::{debug, instrument, warn};

use crate::auth::sender_constraint::VerifiedBindings;
use crate::auth::subscription::SubscriptionInfo;
use crate::metrics;

// =============================================================================
// Error Response
// =============================================================================

#[derive(Debug, Serialize)]
pub struct ProfileEnforcementError {
    pub error: String,
    pub detail: String,
    pub security_profile: String,
}

impl ProfileEnforcementError {
    fn dpop_required(profile: &str) -> Self {
        Self {
            error: "PROFILE_DPOP_REQUIRED".to_string(),
            detail: format!(
                "Security profile '{}' requires a token-bound DPoP proof (RFC 9449).",
                profile
            ),
            security_profile: profile.to_string(),
        }
    }

    fn mtls_required(profile: &str) -> Self {
        Self {
            error: "PROFILE_MTLS_REQUIRED".to_string(),
            detail: format!(
                "Security profile '{}' requires a verified, token-bound mTLS client certificate (RFC 8705).",
                profile
            ),
            security_profile: profile.to_string(),
        }
    }
}

impl IntoResponse for ProfileEnforcementError {
    fn into_response(self) -> Response {
        (StatusCode::FORBIDDEN, Json(self)).into_response()
    }
}

// =============================================================================
// Middleware
// =============================================================================

/// Security profile enforcement middleware.
///
/// Reads `SubscriptionInfo` from request extensions and applies [`enforce_profile`].
/// Requests without it are not subscription-checked and pass through.
#[instrument(name = "auth.profile", skip_all, fields(otel.kind = "internal"))]
pub async fn profile_enforcement_middleware(
    request: Request<Body>,
    next: Next,
) -> Result<Response, ProfileEnforcementError> {
    if let Some(info) = request.extensions().get::<SubscriptionInfo>() {
        let bindings = request
            .extensions()
            .get::<VerifiedBindings>()
            .copied()
            .unwrap_or_default();
        enforce_profile(bindings, info)?;
    }
    Ok(next.run(request).await)
}

/// Require the bindings actually verified for this request and access token.
pub(crate) fn enforce_profile(
    bindings: VerifiedBindings,
    info: &SubscriptionInfo,
) -> Result<(), ProfileEnforcementError> {
    let profile = info.security_profile.as_str();
    match profile {
        "api_key" | "oauth2_public" | "oauth2_confidential" => {}
        "fapi_baseline" => enforce_dpop(bindings, profile)?,
        "fapi_advanced" => {
            enforce_dpop(bindings, profile)?;
            enforce_mtls(bindings, profile)?;
        }
        _ => {
            warn!(api_id = %info.api_id, "profile_enforcement: invalid security profile");
            metrics::record_profile_enforcement("unknown_profile", "unknown");
            return Err(ProfileEnforcementError {
                error: "PROFILE_INVALID".into(),
                detail: "Invalid subscription security profile".into(),
                security_profile: "unknown".into(),
            });
        }
    }
    debug!(
        security_profile = profile,
        api_id = %info.api_id,
        "profile_enforcement: {profile} requirements met"
    );
    metrics::record_profile_enforcement("pass", profile);
    Ok(())
}

fn enforce_dpop(bindings: VerifiedBindings, profile: &str) -> Result<(), ProfileEnforcementError> {
    if !bindings.dpop() {
        warn!(
            security_profile = profile,
            "profile_enforcement: verified DPoP binding required"
        );
        metrics::record_profile_enforcement("dpop_missing", profile);
        return Err(ProfileEnforcementError::dpop_required(profile));
    }
    Ok(())
}

fn enforce_mtls(bindings: VerifiedBindings, profile: &str) -> Result<(), ProfileEnforcementError> {
    if !bindings.trusted_mtls() {
        warn!(
            security_profile = profile,
            "profile_enforcement: verified mTLS binding required"
        );
        metrics::record_profile_enforcement("mtls_missing", profile);
        return Err(ProfileEnforcementError::mtls_required(profile));
    }
    Ok(())
}

// =============================================================================
// Tests
// =============================================================================

#[cfg(test)]
mod tests {
    use super::*;
    use crate::auth::claims::{Audience, Claims, RealmAccess};
    use crate::auth::jwt::ValidatedToken;
    use crate::auth::middleware::AuthenticatedUser;
    use crate::auth::mtls::ClientCertInfo;
    use crate::auth::subscription::SubscriptionInfo;
    use axum::body::Body;
    use axum::http::Request;
    use axum::routing::get;
    use axum::Router;
    use chrono::Utc;
    use tower::ServiceExt;

    fn sample_claims() -> Claims {
        Claims {
            acr: None,
            auth_time: None,
            authorization_details: None,
            amr: None,
            sub: "user-123".to_string(),
            exp: Utc::now().timestamp() + 3600,
            iat: Utc::now().timestamp(),
            iss: "https://auth.gostoa.dev/realms/stoa".to_string(),
            aud: Audience::Single("stoa-mcp".to_string()),
            azp: Some("stoa-mcp".to_string()),
            preferred_username: Some("john.doe".to_string()),
            email: Some("john.doe@acme.com".to_string()),
            email_verified: Some(true),
            name: Some("John Doe".to_string()),
            given_name: Some("John".to_string()),
            family_name: Some("Doe".to_string()),
            legacy_tenant: None,
            tenant: Some("acme".to_string()),
            realm_access: Some(RealmAccess {
                roles: vec!["tenant-admin".to_string()],
            }),
            resource_access: None,
            sid: None,
            typ: None,
            scope: Some("openid stoa:write".to_string()),
            scp: None,
            cnf: None,
            sub_account_id: None,
            master_account_id: None,
            worker_name: None,
            worker_roles: None,
            supervision_tier: None,
        }
    }

    fn make_user() -> AuthenticatedUser {
        let claims = sample_claims();
        let token = ValidatedToken::new("token123".to_string(), claims);
        AuthenticatedUser::from_token(token)
    }

    fn make_sub_info(profile: &str) -> SubscriptionInfo {
        SubscriptionInfo {
            valid: true,
            subscription_id: "sub-1".into(),
            tenant_id: "acme".into(),
            api_id: "api-banking".into(),
            oauth_client_id: "kc-client-123".into(),
            rate_limit: None,
            security_profile: profile.into(),
        }
    }

    fn make_cert_info() -> ClientCertInfo {
        ClientCertInfo {
            fingerprint: "abcdef0123456789".to_string(),
            subject_dn: "CN=test".to_string(),
            issuer_dn: "CN=ca".to_string(),
            serial: "01".to_string(),
            not_before: None,
            not_after: None,
        }
    }

    fn build_app() -> Router {
        Router::new()
            .route("/api/v1/data", get(|| async { "ok" }))
            .layer(axum::middleware::from_fn(profile_enforcement_middleware))
    }

    #[tokio::test]
    async fn logging_gw3_profile_decisions_omit_user_and_credentials() {
        use crate::control_plane::tool_proxy::tests::capture_logs;

        let mut claims = sample_claims();
        claims.sub = "fake-private-subject".into();
        claims.preferred_username = Some("fake-private-name".into());
        claims.email = Some("fake-private@example.invalid".into());
        let validated = ValidatedToken::new("fake-private test value".into(), claims);
        assert!(!format!("{validated:?}").contains("fake-private"));
        let user = AuthenticatedUser::from_token(validated);
        assert!(!format!("{user:?}").contains("fake-private"));

        use crate::auth::local_agent_token::tests::TestDpopKey;
        use crate::auth::sender_constraint::sender_constraint_middleware;
        let key = TestDpopKey::generate();
        for (bound, status, message) in [
            (true, 200, "fapi_baseline requirements met"),
            (false, 403, "verified DPoP binding required"),
        ] {
            let mut caller = user.clone();
            if bound {
                caller.claims.cnf = Some(crate::auth::claims::CnfClaim {
                    jkt: Some(key.jkt.clone()),
                    x5t_s256: None,
                });
            }
            let proof = key.sign_proof(
                "GET",
                "https://gw.example/api/v1/data",
                "id",
                Some(&caller.raw_token),
            );
            let req = Request::get("/api/v1/data")
                .extension(caller)
                .extension(make_sub_info("fapi_baseline"))
                .header("host", "gw.example")
                .header("DPoP", proof);
            let app = build_app().layer(axum::middleware::from_fn(|request, next| {
                sender_constraint_middleware(Default::default(), Default::default(), request, next)
            }));
            let work = app.oneshot(req.body(Body::empty()).unwrap());
            let (result, logs) = capture_logs(work).await;
            assert_eq!(result.unwrap().status(), status);
            assert!(logs.contains(message));
            assert!(!logs.contains("fake-private"));
        }
    }

    // ─── No subscription info → pass through ─────────────────────────────

    #[tokio::test]
    async fn test_no_subscription_info_passes() {
        let app = build_app();
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }

    // ─── oauth2_public → no extra requirements ───────────────────────────

    #[tokio::test]
    async fn test_oauth2_public_passes() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("oauth2_public"));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }

    // ─── oauth2_confidential → no extra requirements ─────────────────────

    #[tokio::test]
    async fn test_oauth2_confidential_passes() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("oauth2_confidential"));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }

    // ─── api_key → no extra requirements ─────────────────────────────────

    #[tokio::test]
    async fn test_api_key_passes() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request.extensions_mut().insert(make_sub_info("api_key"));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }

    // ─── fapi_baseline: DPoP required ────────────────────────────────────

    #[tokio::test]
    async fn test_fapi_baseline_rejects_without_dpop() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("fapi_baseline"));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
    }

    #[tokio::test]
    async fn test_fapi_baseline_rejects_with_unverified_dpop() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .header("DPoP", "eyJ...")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("fapi_baseline"));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
    }

    // ─── fapi_advanced: DPoP + mTLS required ─────────────────────────────

    #[tokio::test]
    async fn test_fapi_advanced_rejects_without_dpop() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("fapi_advanced"));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
    }

    #[tokio::test]
    async fn test_fapi_advanced_rejects_dpop_only_no_mtls() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .header("DPoP", "eyJ...")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("fapi_advanced"));
        request.extensions_mut().insert(make_user());
        // DPoP present but no ClientCertInfo

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
    }

    #[tokio::test]
    async fn test_fapi_advanced_rejects_with_unverified_dpop_and_mtls() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .header("DPoP", "eyJ...")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("fapi_advanced"));
        request.extensions_mut().insert(make_user());
        request.extensions_mut().insert(make_cert_info());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
    }

    // ─── Unknown profile → deny ─────────────────────────────────────

    #[tokio::test]
    async fn test_unknown_profile_rejects() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request
            .extensions_mut()
            .insert(make_sub_info("future_profile_v3"));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
    }

    // ─── Empty profile → deny ────────────────────────

    #[tokio::test]
    async fn test_empty_profile_rejects() {
        let app = build_app();
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request.extensions_mut().insert(make_sub_info(""));
        request.extensions_mut().insert(make_user());

        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
    }

    // ─── Error response format ───────────────────────────────────────────

    #[test]
    fn test_dpop_required_error_fields() {
        let err = ProfileEnforcementError::dpop_required("fapi_baseline");
        assert_eq!(err.error, "PROFILE_DPOP_REQUIRED");
        assert_eq!(err.security_profile, "fapi_baseline");
        assert!(err.detail.contains("DPoP"));
    }

    #[test]
    fn test_mtls_required_error_fields() {
        let err = ProfileEnforcementError::mtls_required("fapi_advanced");
        assert_eq!(err.error, "PROFILE_MTLS_REQUIRED");
        assert_eq!(err.security_profile, "fapi_advanced");
        assert!(err.detail.contains("mTLS"));
    }
}
