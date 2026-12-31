//! Sender-Constraint Middleware (CAB-1607)
//!
//! Unified pipeline for mTLS (RFC 8705) and DPoP (RFC 9449) sender-constrained tokens.
//!
//! Checks the JWT `cnf` claim against:
//! - `cnf.x5t#S256`: mTLS client certificate thumbprint
//! - `cnf.jkt`: DPoP proof JWK thumbprint
//!
//! Per-tenant configuration controls which binding methods are enforced.
//! Bypass paths skip optional policy only. Signed token bindings are mandatory.

use axum::{
    body::Body,
    http::{Request, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
    Extension, Json,
};
use base64::Engine;
use serde::Serialize;
use subtle::ConstantTimeEq;
use tracing::{debug, instrument, warn};

use super::dpop::DpopValidator;
use super::jwt::ExtractedToken;
use crate::auth::claims::{Claims, CnfClaim};
use crate::auth::middleware::AuthenticatedUser;
use crate::auth::mtls::{ClientCertInfo, TrustedClientCert};
use crate::config::SenderConstraintConfig;
use crate::metrics;

// =============================================================================
// Bypass Paths
// =============================================================================

/// Paths that bypass sender-constraint checks.
/// Consistent with mTLS bypass paths (see auth::mtls::is_mtls_bypass_path).
fn is_bypass_path(path: &str) -> bool {
    const BYPASS_PREFIXES: &[&str] = &[
        "/.well-known/",
        "/oauth/",
        "/mcp/sse",
        "/mcp/ws",
        "/mcp/tools/",
        "/mcp/v1/",
        "/admin/",
    ];
    const BYPASS_EXACT: &[&str] = &["/mcp", "/mcp/capabilities", "/mcp/health"];

    crate::is_infrastructure_path(path)
        || BYPASS_PREFIXES.iter().any(|p| path.starts_with(p))
        || BYPASS_EXACT.contains(&path)
}

// =============================================================================
// Error Response
// =============================================================================

#[derive(Debug, Serialize)]
pub struct SenderConstraintError {
    pub error: String,
    pub detail: String,
}

impl SenderConstraintError {
    fn dpop_required() -> Self {
        Self {
            error: "SENDER_CONSTRAINT_DPOP_REQUIRED".to_string(),
            detail: "DPoP proof required for this token".to_string(),
        }
    }

    fn dpop_missing_proof() -> Self {
        Self {
            error: "SENDER_CONSTRAINT_DPOP_MISSING".to_string(),
            detail: "token has cnf.jkt but no DPoP proof was provided".to_string(),
        }
    }

    fn mtls_required() -> Self {
        Self {
            error: "SENDER_CONSTRAINT_MTLS_REQUIRED".to_string(),
            detail: "mTLS client certificate required for this token".to_string(),
        }
    }

    fn mtls_missing_cert() -> Self {
        Self {
            error: "SENDER_CONSTRAINT_MTLS_MISSING".to_string(),
            detail: "token has cnf.x5t#S256 but no client certificate was presented".to_string(),
        }
    }

    fn mtls_binding_mismatch() -> Self {
        Self {
            error: "SENDER_CONSTRAINT_MTLS_MISMATCH".to_string(),
            detail: "client certificate thumbprint does not match token binding".to_string(),
        }
    }
}

/// Marks these refusals so the outer JWT middleware can record them.
#[derive(Clone)]
pub(crate) struct SenderRefused;

impl IntoResponse for SenderConstraintError {
    fn into_response(self) -> Response {
        let status = match self.error.as_str() {
            "SENDER_CONSTRAINT_DPOP_REQUIRED"
            | "SENDER_CONSTRAINT_MTLS_REQUIRED"
            | "SENDER_CONSTRAINT_DPOP_MISSING"
            | "SENDER_CONSTRAINT_DPOP_INVALID"
            | "SENDER_CONSTRAINT_MTLS_MISMATCH"
            | "SENDER_CONSTRAINT_MTLS_MISSING" => StatusCode::UNAUTHORIZED,
            _ => StatusCode::FORBIDDEN,
        };
        (status, Extension(SenderRefused), Json(self)).into_response()
    }
}

// =============================================================================
// Middleware
// =============================================================================

/// Evidence from a single sender check. Rechecking DPoP would consume the proof twice.
#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct VerifiedBindings {
    dpop: bool,
    trusted_mtls: bool,
}

impl VerifiedBindings {
    pub(crate) fn dpop(self) -> bool {
        self.dpop
    }

    pub(crate) fn trusted_mtls(self) -> bool {
        self.trusted_mtls
    }
}

/// Shared by all entry points using the same JWT validator, including Envoy.
/// Clones retain the same bounded replay table.
#[derive(Clone)]
pub struct SenderVerifier {
    pub(crate) dpop: DpopValidator,
    pub(crate) public_url: Option<String>,
}

impl Default for SenderVerifier {
    fn default() -> Self {
        Self {
            dpop: DpopValidator::new(Default::default()),
            public_url: None,
        }
    }
}

impl SenderVerifier {
    pub(crate) fn check_scheme(
        &self,
        extracted: ExtractedToken<'_>,
        claims: &Claims,
    ) -> Result<(), SenderConstraintError> {
        if extracted.missing_dpop_binding(claims) {
            return Err(SenderConstraintError::dpop_required());
        }
        Ok(())
    }

    pub(crate) fn verify(
        &self,
        request: &Request<Body>,
        claims: &Claims,
        extracted: ExtractedToken<'_>,
    ) -> Result<VerifiedBindings, SenderConstraintError> {
        self.check_scheme(extracted, claims)?;
        self.check(
            request,
            claims,
            extracted.token,
            &SenderConstraintConfig::default(),
        )
    }

    fn check(
        &self,
        request: &Request<Body>,
        claims: &Claims,
        token: &str,
        policy: &SenderConstraintConfig,
    ) -> Result<VerifiedBindings, SenderConstraintError> {
        let cnf = claims.cnf.as_ref();
        let tenant = if policy.enabled {
            super::tenant::require_tenant(claims).map_err(|_| SenderConstraintError {
                error: "TENANT_REQUIRED".into(),
                detail: "tenant_required".into(),
            })?
        } else {
            claims.tenant_id().unwrap_or("unknown")
        };
        if let Some(err) = check_mtls_binding(cnf, policy, request, tenant) {
            return Err(err);
        }
        let mut bindings = VerifiedBindings::default();
        if cnf.is_some_and(|c| c.x5t_s256.is_some()) {
            bindings.trusted_mtls = request
                .extensions()
                .get::<TrustedClientCert>()
                .zip(request.extensions().get::<ClientCertInfo>())
                .is_some_and(|(trusted, cert)| trusted.matches(cert));
        }
        if let Some(cnf) = cnf.filter(|c| c.jkt.is_some()) {
            let mut proofs = request.headers().get_all("dpop").iter();
            let proof = proofs
                .next()
                .and_then(|v| v.to_str().ok())
                .ok_or_else(SenderConstraintError::dpop_missing_proof)?;
            let invalid = || SenderConstraintError {
                error: "SENDER_CONSTRAINT_DPOP_INVALID".into(),
                detail: "Invalid DPoP proof".into(),
            };
            if proofs.next().is_some() {
                return Err(invalid());
            }
            // Origin-form requests behind TLS termination use the configured public
            // origin or HTTPS + Host. Never infer the target from the proof or X-Forwarded-*.
            let uri = request
                .extensions()
                .get::<axum::extract::OriginalUri>()
                .map_or(request.uri(), |original| &original.0);
            let target = if let Some(base) = &self.public_url {
                let base = base.parse::<axum::http::Uri>().map_err(|_| invalid())?;
                if base.query().is_some() || base.scheme().is_none() {
                    return Err(invalid());
                }
                format!("{}{}", base.to_string().trim_end_matches('/'), uri.path())
            } else if uri.scheme().is_some() {
                uri.to_string()
            } else {
                let host = request
                    .headers()
                    .get("host")
                    .and_then(|v| v.to_str().ok())
                    .and_then(|h| h.parse::<axum::http::uri::Authority>().ok())
                    .ok_or_else(invalid)?;
                format!("https://{host}{}", uri.path())
            };
            self.dpop
                .validate(
                    proof,
                    request.method().as_str(),
                    &target,
                    Some(token),
                    Some(cnf),
                )
                .map_err(|_| invalid())?;
            bindings.dpop = true;
            metrics::record_sender_constraint_check("pass", "dpop", tenant);
        } else if policy.dpop_required {
            metrics::record_sender_constraint_check("dpop_required_no_jkt", "dpop", tenant);
            return Err(SenderConstraintError::dpop_required());
        }
        if cnf.is_some() {
            metrics::record_sender_constraint_check("pass", "combined", tenant);
        }
        Ok(bindings)
    }
}

/// Only issued after checking the sender against this request's validated JWT.
/// Handlers can reuse the identity without consuming the DPoP proof twice.
#[derive(Clone)]
pub struct VerifiedSender(AuthenticatedUser);

impl VerifiedSender {
    pub(crate) fn into_user(self) -> AuthenticatedUser {
        self.0
    }
}

/// Runs after JWT authentication and trusted certificate extraction.
#[instrument(name = "auth.sender_constraint", skip_all, fields(otel.kind = "internal"))]
pub async fn sender_constraint_middleware(
    config: SenderConstraintConfig,
    verifier: SenderVerifier,
    mut request: Request<Body>,
    next: Next,
) -> Result<Response, SenderConstraintError> {
    let Some(user) = request.extensions().get::<AuthenticatedUser>() else {
        return Ok(next.run(request).await);
    };
    let enforce = config.enabled && !is_bypass_path(request.uri().path());
    if !enforce
        && !user
            .claims
            .cnf
            .as_ref()
            .is_some_and(|c| c.jkt.is_some() || c.x5t_s256.is_some())
    {
        return Ok(next.run(request).await);
    }
    let tracker = request
        .extensions()
        .get::<crate::diagnostics::latency::SharedTracker>();
    if let Some(mut guard) = tracker.and_then(|t| t.lock().ok()) {
        guard.begin_stage(crate::diagnostics::latency::Stage::Identity);
    }
    let result = if enforce {
        verifier.check(&request, &user.claims, &user.raw_token, &config)
    } else {
        verifier.check(
            &request,
            &user.claims,
            &user.raw_token,
            &SenderConstraintConfig::default(),
        )
    };
    if let Some(mut guard) = tracker.and_then(|t| t.lock().ok()) {
        guard.end_stage();
    }
    let bindings = result?;
    let sender = VerifiedSender(user.clone());
    request.extensions_mut().insert(bindings);
    request.extensions_mut().insert(sender);
    Ok(next.run(request).await)
}

/// Check mTLS binding: cnf.x5t#S256 present → client cert must match.
fn check_mtls_binding(
    cnf: Option<&CnfClaim>,
    config: &SenderConstraintConfig,
    request: &Request<Body>,
    tenant: &str,
) -> Option<SenderConstraintError> {
    let expected_thumbprint = cnf.and_then(|c| c.x5t_s256.as_ref());

    if config.mtls_required && expected_thumbprint.is_none() {
        warn!(
            tenant = tenant,
            "sender_constraint: mTLS required but token has no cnf.x5t#S256"
        );
        metrics::record_sender_constraint_check("mtls_required_no_cnf", "mtls", tenant);
        return Some(SenderConstraintError::mtls_required());
    }

    if let Some(expected) = expected_thumbprint {
        // Token claims mTLS binding — verify certificate is present and matches
        let cert_info = request.extensions().get::<ClientCertInfo>();
        let Some(cert) = cert_info else {
            warn!(
                tenant = tenant,
                "sender_constraint: token has cnf.x5t#S256 but no client certificate"
            );
            metrics::record_sender_constraint_check("mtls_missing_cert", "mtls", tenant);
            return Some(SenderConstraintError::mtls_missing_cert());
        };

        // Convert hex fingerprint to base64url for comparison with cnf.x5t#S256
        if cert.fingerprint.len() != 64 || !cert.fingerprint.bytes().all(|b| b.is_ascii_hexdigit())
        {
            return Some(SenderConstraintError::mtls_binding_mismatch());
        }
        let cert_thumbprint_b64 = hex_to_base64url(&cert.fingerprint);
        let matches = constant_time_eq(expected.as_bytes(), cert_thumbprint_b64.as_bytes());
        if !matches {
            warn!(
                tenant = tenant,
                "sender_constraint: mTLS certificate thumbprint does not match cnf.x5t#S256"
            );
            metrics::record_sender_constraint_check("mtls_mismatch", "mtls", tenant);
            return Some(SenderConstraintError::mtls_binding_mismatch());
        }

        debug!(tenant = tenant, "sender_constraint: mTLS binding verified");
        metrics::record_sender_constraint_check("pass", "mtls", tenant);
    }

    None
}

/// Convert a hex-encoded SHA-256 fingerprint to base64url (no padding).
/// cnf.x5t#S256 uses base64url encoding per RFC 8705.
fn hex_to_base64url(hex: &str) -> String {
    let bytes: Vec<u8> = (0..hex.len())
        .step_by(2)
        .filter_map(|i| u8::from_str_radix(&hex[i..i + 2], 16).ok())
        .collect();
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(&bytes)
}

/// Timing-safe comparison using subtle::ConstantTimeEq.
fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.ct_eq(b).into()
}

// =============================================================================
// Tests
// =============================================================================

#[cfg(test)]
mod tests {
    use super::*;
    use crate::auth::claims::{Audience, Claims, CnfClaim, RealmAccess};
    use crate::auth::jwt::ValidatedToken;
    use crate::auth::middleware::AuthenticatedUser;
    use crate::auth::mtls::ClientCertInfo;
    use axum::body::Body;
    use axum::http::Request;
    use chrono::Utc;

    fn sample_claims(cnf: Option<CnfClaim>) -> Claims {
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
            cnf,
            sub_account_id: None,
            master_account_id: None,
            worker_name: None,
            worker_roles: None,
            supervision_tier: None,
        }
    }

    fn make_user(cnf: Option<CnfClaim>) -> AuthenticatedUser {
        let claims = sample_claims(cnf);
        let token = ValidatedToken::new("token123".to_string(), claims);
        AuthenticatedUser::from_token(token)
    }

    fn enabled_config(dpop_required: bool, mtls_required: bool) -> SenderConstraintConfig {
        SenderConstraintConfig {
            enabled: true,
            dpop_required,
            mtls_required,
        }
    }

    fn make_cert_info(fingerprint: &str) -> ClientCertInfo {
        ClientCertInfo {
            fingerprint: fingerprint.to_string(),
            subject_dn: "CN=test".to_string(),
            issuer_dn: "CN=ca".to_string(),
            serial: "01".to_string(),
            not_before: None,
            not_after: None,
        }
    }

    #[test]
    fn test_bypass_paths() {
        assert!(is_bypass_path("/.well-known/oauth-protected-resource"));
        assert!(is_bypass_path("/oauth/token"));
        assert!(is_bypass_path("/health"));
        assert!(is_bypass_path("/ready"));
        assert!(is_bypass_path("/metrics"));
        assert!(is_bypass_path("/mcp/sse"));
        assert!(is_bypass_path("/mcp/tools/list"));
        assert!(is_bypass_path("/admin/apis"));
        assert!(is_bypass_path("/mcp"));
        assert!(is_bypass_path("/mcp/capabilities"));

        assert!(!is_bypass_path("/api/v1/payments"));
        assert!(!is_bypass_path("/proxy/backend"));
        assert!(!is_bypass_path("/"));
    }

    #[test]
    fn test_hex_to_base64url() {
        // SHA-256 of "test" = 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08
        let hex = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
        let b64 = hex_to_base64url(hex);
        assert_eq!(b64, "n4bQgYhMfWWaL-qgxVrQFaO_TxsrC4Is0V1sFbDwCgg");
    }

    #[test]
    fn test_constant_time_eq_same() {
        assert!(constant_time_eq(b"hello", b"hello"));
    }

    #[test]
    fn test_constant_time_eq_different() {
        assert!(!constant_time_eq(b"hello", b"world"));
    }

    #[test]
    fn test_constant_time_eq_different_length() {
        assert!(!constant_time_eq(b"hi", b"hello"));
    }

    #[test]
    fn test_check_dpop_no_cnf_not_required() {
        let config = enabled_config(false, false);
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let result = SenderVerifier::default()
            .check(&request, &sample_claims(None), "token", &config)
            .err();
        assert!(result.is_none());
    }

    #[test]
    fn test_check_dpop_required_no_jkt() {
        let config = enabled_config(true, false);
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let result = SenderVerifier::default()
            .check(&request, &sample_claims(None), "token", &config)
            .err();
        assert!(result.is_some());
        assert_eq!(result.unwrap().error, "SENDER_CONSTRAINT_DPOP_REQUIRED");
    }

    #[test]
    fn test_check_dpop_jkt_present_no_header() {
        let config = enabled_config(false, false);
        let cnf = CnfClaim {
            x5t_s256: None,
            jkt: Some("thumbprint123".to_string()),
        };
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let result = SenderVerifier::default()
            .check(&request, &sample_claims(Some(cnf)), "token", &config)
            .err();
        assert!(result.is_some());
        assert_eq!(result.unwrap().error, "SENDER_CONSTRAINT_DPOP_MISSING");
    }

    #[test]
    fn test_check_dpop_jkt_rejects_malformed_header() {
        let config = enabled_config(false, false);
        let cnf = CnfClaim {
            x5t_s256: None,
            jkt: Some("thumbprint123".to_string()),
        };
        let request = Request::builder()
            .uri("/api/v1/data")
            .header("DPoP", "eyJ...")
            .body(Body::empty())
            .unwrap();
        let result = SenderVerifier::default()
            .check(&request, &sample_claims(Some(cnf)), "token", &config)
            .err();
        assert_eq!(result.unwrap().error, "SENDER_CONSTRAINT_DPOP_INVALID");
    }

    #[test]
    fn test_check_mtls_no_cnf_not_required() {
        let config = enabled_config(false, false);
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let result = check_mtls_binding(None, &config, &request, "acme");
        assert!(result.is_none());
    }

    #[test]
    fn test_check_mtls_required_no_x5t() {
        let config = enabled_config(false, true);
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let result = check_mtls_binding(None, &config, &request, "acme");
        assert!(result.is_some());
        assert_eq!(result.unwrap().error, "SENDER_CONSTRAINT_MTLS_REQUIRED");
    }

    #[test]
    fn test_check_mtls_x5t_present_no_cert() {
        let config = enabled_config(false, false);
        let cnf = CnfClaim {
            x5t_s256: Some("n4bQgYhMfWWaL-qgxVrQFaO_TxsrC4Is0V1sFbDwCgg".to_string()),
            jkt: None,
        };
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let result = check_mtls_binding(Some(&cnf), &config, &request, "acme");
        assert!(result.is_some());
        assert_eq!(result.unwrap().error, "SENDER_CONSTRAINT_MTLS_MISSING");
    }

    #[test]
    fn test_check_mtls_x5t_matching_cert() {
        let config = enabled_config(false, false);
        // Hex fingerprint that maps to the base64url value
        let hex_fp = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
        let b64_fp = hex_to_base64url(hex_fp);

        let cnf = CnfClaim {
            x5t_s256: Some(b64_fp),
            jkt: None,
        };

        let cert = make_cert_info(hex_fp);
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request.extensions_mut().insert(cert);

        let result = check_mtls_binding(Some(&cnf), &config, &request, "acme");
        assert!(result.is_none());
    }

    #[test]
    fn test_check_mtls_x5t_mismatching_cert() {
        let config = enabled_config(false, false);
        let cnf = CnfClaim {
            x5t_s256: Some("n4bQgYhMfWWaL-qgxVrQFaO_TxsrC4Is0V1sFbDwCgg".to_string()),
            jkt: None,
        };

        let cert =
            make_cert_info("0000000000000000000000000000000000000000000000000000000000000000");
        let mut request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        request.extensions_mut().insert(cert);

        let result = check_mtls_binding(Some(&cnf), &config, &request, "acme");
        assert!(result.is_some());
        assert_eq!(result.unwrap().error, "SENDER_CONSTRAINT_MTLS_MISMATCH");
    }

    // -------------------------------------------------------------------------
    // Middleware integration tests using Router + tower::ServiceExt
    // -------------------------------------------------------------------------

    use axum::routing::get;
    use axum::Router;
    use tower::ServiceExt;

    #[tokio::test]
    async fn regression_bound_jwt_requires_proof_by_default() {
        use crate::auth::jwt::tests::{cached_validator, mcp_test_mint};
        use crate::auth::local_agent_token::tests::TestDpopKey;
        use serde_json::json;

        let issuer = "https://issuer.example";
        let mut state = crate::state::AppState::new(Default::default());
        state.config.mcp_audience = Some("control-plane-api".into());
        state.jwt_validator = Some(cached_validator(issuer).await);
        let app = crate::build_router(state);
        let uri = "https://gw.example/mcp/resources/list";
        let send = |token: &str, proof: Option<&str>, cert: Option<&str>| {
            let mut req = Request::post("/mcp/resources/list?limit=1")
                .header("Host", "gw.example")
                .header("Content-Type", "application/json")
                .header("Authorization", format!("Bearer {token}"));
            if let Some(value) = proof {
                req = req.header("DPoP", value);
            }
            if let Some(fp) = cert {
                req = req.extension(make_cert_info(fp));
            }
            app.clone().oneshot(req.body(Body::from("{}")).unwrap())
        };
        let mint = |cnf| mcp_test_mint(issuer, json!({"cnf":cnf}));
        for cnf in [json!(null), json!({})] {
            assert_eq!(send(&mint(cnf), None, None).await.unwrap().status(), 200);
        }
        let cert = "11".repeat(32);
        let mtls = mint(json!({"x5t#S256":hex_to_base64url(&cert)}));
        assert_eq!(send(&mtls, None, None).await.unwrap().status(), 401);
        assert_eq!(
            send(&mtls, None, Some(&"22".repeat(32)))
                .await
                .unwrap()
                .status(),
            401
        );
        assert_eq!(send(&mtls, None, Some(&cert)).await.unwrap().status(), 200);

        let key = TestDpopKey::generate();
        let token = mint(json!({"jkt":key.jkt}));
        let valid = key.sign_proof("POST", uri, "id", Some(&token));
        let bad_sig = format!("{}.AAAA", valid.rsplit_once('.').unwrap().0);
        for proof in [
            None,
            Some("invalid".into()),
            Some(bad_sig),
            Some(key.sign_proof("GET", uri, "id", Some(&token))),
            Some(key.sign_proof("POST", "https://gw.example/other", "id", Some(&token))),
            Some(key.sign_proof("POST", uri, "id", None)),
            Some(key.sign_proof("POST", uri, "id", Some("other"))),
            Some(TestDpopKey::generate().sign_proof("POST", uri, "id", Some(&token))),
        ] {
            assert_eq!(
                send(&token, proof.as_deref(), None).await.unwrap().status(),
                401
            );
        }
        assert_eq!(
            send(&token, Some(&valid), None).await.unwrap().status(),
            200
        );
        assert_eq!(
            send(&token, Some(&valid), None).await.unwrap().status(),
            401
        );
    }

    #[tokio::test]
    async fn regression_bound_jwt_requires_trusted_certificate_source() {
        use crate::auth::jwt::tests::{cached_validator, mcp_test_mint};
        use axum::extract::ConnectInfo;
        use serde_json::json;

        let issuer = "https://issuer.example";
        let mut config = crate::config::Config::default();
        config.mtls.enabled = true;
        config.mtls.trusted_proxies = vec!["127.0.0.1/32".into()];
        config.mcp_audience = Some("control-plane-api".into());
        let mut state = crate::state::AppState::new(config);
        state.jwt_validator = Some(cached_validator(issuer).await);
        let app = crate::build_router(state);
        let token = mcp_test_mint(
            issuer,
            json!({"cnf":{"x5t#S256":hex_to_base64url(&"11".repeat(32))}}),
        );
        for (peer, byte, status) in [
            ("127.0.0.1:443", "11", 200),
            ("127.0.0.1:443", "22", 401),
            ("192.0.2.1:443", "11", 403),
        ] {
            let req = Request::post("/mcp/resources/list")
                .extension(ConnectInfo(peer.parse::<std::net::SocketAddr>().unwrap()))
                .header("Content-Type", "application/json")
                .header("Authorization", format!("Bearer {token}"))
                .header("X-Forwarded-For", "127.0.0.1")
                .header("X-SSL-Client-Verify", "SUCCESS")
                .header("X-SSL-Client-Fingerprint", byte.repeat(32))
                .body(Body::from("{}"))
                .unwrap();
            assert_eq!(app.clone().oneshot(req).await.unwrap().status(), status);
        }
    }

    #[tokio::test]
    async fn regression_mcp_tools_optional_mtls_checks_bound_tokens() {
        use crate::auth::jwt::tests::{cached_validator, mcp_test_mint};
        use axum::extract::ConnectInfo;
        use serde_json::json;

        let issuer = "https://issuer.example";
        let mut config = crate::config::Config::default();
        config.mtls.enabled = true;
        config.mtls.required_routes = vec!["/*".into()];
        config.mtls.trusted_proxies = vec!["127.0.0.1/32".into()];
        config.mcp_audience = Some("control-plane-api".into());
        let mut state = crate::state::AppState::new(config);
        state.jwt_validator = Some(cached_validator(issuer).await);
        let app = crate::build_router(state);
        let plain = mcp_test_mint(issuer, json!({}));
        let bound = mcp_test_mint(
            issuer,
            json!({"cnf":{"x5t#S256":hex_to_base64url(&"ab".repeat(32))}}),
        );
        let send = |token: &str, verify: Option<&str>, byte: &str, peer: &str| {
            let mut req = Request::get("/mcp/v1/tools")
                .extension(ConnectInfo(peer.parse::<std::net::SocketAddr>().unwrap()))
                .header("Authorization", format!("Bearer {token}"))
                .header("X-Forwarded-For", "127.0.0.1");
            if let Some(value) = verify {
                req = req
                    .header("X-SSL-Client-Verify", value)
                    .header("X-SSL-Client-Fingerprint", byte.repeat(32));
            }
            app.clone().oneshot(req.body(Body::empty()).unwrap())
        };
        let trusted = "127.0.0.1:443";
        for verify in [None, Some("NONE")] {
            assert_eq!(
                send(&plain, verify, "AB", trusted).await.unwrap().status(),
                200
            );
        }
        for verify in [None, Some("NONE"), Some("FAILED:expired")] {
            let response = send(&bound, verify, "AB", trusted).await.unwrap();
            assert_sender_error(response, 401, "SENDER_CONSTRAINT_MTLS_MISSING").await;
        }
        let mismatch = send(&bound, Some("SUCCESS"), "cd", trusted).await.unwrap();
        assert_sender_error(mismatch, 401, "SENDER_CONSTRAINT_MTLS_MISMATCH").await;
        let spoof = send(&bound, Some("SUCCESS"), "AB", "192.0.2.1:443")
            .await
            .unwrap();
        assert_sender_error(spoof, 403, "MTLS_UNTRUSTED_PROXY").await;
        assert_eq!(
            send(&bound, Some("SUCCESS"), "AB", trusted)
                .await
                .unwrap()
                .status(),
            200
        );
    }

    async fn assert_sender_error(response: Response, status: u16, error: &str) {
        assert_eq!(response.status(), status);
        let body = axum::body::to_bytes(response.into_body(), 4096)
            .await
            .unwrap();
        let body: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(body["error"], error);
    }

    #[tokio::test]
    async fn regression_mcp_tools_dpop_authorization() {
        use crate::auth::jwt::tests::{cached_validator, mcp_test_mint};
        use crate::auth::local_agent_token::tests::TestDpopKey;

        let issuer = "https://issuer.example";
        let mut state = crate::state::AppState::new(Default::default());
        state.config.mcp_audience = Some("control-plane-api".into());
        state.jwt_validator = Some(cached_validator(issuer).await);
        let app = crate::build_router(state);
        let key = TestDpopKey::generate();
        let token = mcp_test_mint(issuer, serde_json::json!({"cnf":{"jkt":key.jkt}}));
        let proof = key.sign_proof(
            "POST",
            "https://gw.example/mcp/tools/list",
            "tools",
            Some(&token),
        );
        let send = |token: &str, proof: Option<&str>| {
            let mut req = Request::post("/mcp/tools/list")
                .header("Host", "gw.example")
                .header("Content-Type", "application/json")
                .header("Authorization", format!("DPoP {token}"));
            if let Some(value) = proof {
                req = req.header("DPoP", value);
            }
            app.clone().oneshot(req.body(Body::from("{}")).unwrap())
        };
        let unbound = mcp_test_mint(issuer, serde_json::json!({}));
        let unrelated = key.sign_proof(
            "POST",
            "https://gw.example/mcp/tools/list",
            "unbound",
            Some(&unbound),
        );
        for proof in [None, Some(unrelated.as_str())] {
            assert_sender_error(
                send(&unbound, proof).await.unwrap(),
                401,
                "SENDER_CONSTRAINT_DPOP_REQUIRED",
            )
            .await;
        }
        assert_sender_error(
            send(&token, None).await.unwrap(),
            401,
            "SENDER_CONSTRAINT_DPOP_MISSING",
        )
        .await;
        assert_sender_error(
            send(&token, Some("invalid")).await.unwrap(),
            401,
            "SENDER_CONSTRAINT_DPOP_INVALID",
        )
        .await;
        assert_eq!(send(&token, Some(&proof)).await.unwrap().status(), 200);
        assert_sender_error(
            send(&token, Some(&proof)).await.unwrap(),
            401,
            "SENDER_CONSTRAINT_DPOP_INVALID",
        )
        .await;
    }

    #[tokio::test]
    async fn regression_streamable_http_checks_dpop_once_per_request() {
        use crate::auth::jwt::tests::{cached_validator, mcp_test_mint};
        use crate::auth::local_agent_token::tests::TestDpopKey;
        use serde_json::json;

        let issuer = "https://issuer.example";
        let mut state = crate::state::AppState::new(Default::default());
        state.config.mcp_audience = Some("control-plane-api".into());
        state.config.sender_constraint.enabled = true;
        state.jwt_validator = Some(cached_validator(issuer).await);
        let app = crate::build_router(state);
        let key = TestDpopKey::generate();
        let unbound = mcp_test_mint(issuer, json!({}));
        let bound = mcp_test_mint(issuer, json!({"cnf":{"jkt":key.jkt}}));
        let events = Request::get("/mcp/events")
            .header("Host", "gw.example")
            .header("Authorization", format!("DPoP {bound}"))
            .header(
                "DPoP",
                key.sign_proof(
                    "GET",
                    "https://gw.example/mcp/events",
                    "events",
                    Some(&bound),
                ),
            )
            .body(Body::empty())
            .unwrap();
        assert_eq!(app.clone().oneshot(events).await.unwrap().status(), 200);
        for path in ["/mcp", "/mcp/sse"] {
            let uri = format!("https://gw.example{path}");
            let send = |token: &str, proof: &str| {
                let req = Request::post(path)
                    .header("Host", "gw.example")
                    .header("Authorization", format!("dPoP {token}"))
                    .header("DPoP", proof)
                    .body(Body::from(r#"[{"jsonrpc":"2.0","method":"ping","id":1}]"#))
                    .unwrap();
                app.clone().oneshot(req)
            };
            let proof = key.sign_proof("POST", &uri, "unbound", Some(&unbound));
            assert_eq!(send(&unbound, &proof).await.unwrap().status(), 401);
            let proof = key.sign_proof("POST", &uri, path, Some(&bound));
            assert_eq!(send(&bound, &proof).await.unwrap().status(), 200);
            assert_eq!(send(&bound, &proof).await.unwrap().status(), 401);
        }
    }

    fn build_app(config: SenderConstraintConfig) -> Router {
        Router::new()
            .route("/api/v1/data", get(|| async { "ok" }))
            .route("/health", get(|| async { "ok" }))
            .layer(axum::middleware::from_fn(move |req, next| {
                let c = config.clone();
                sender_constraint_middleware(c, Default::default(), req, next)
            }))
    }

    #[tokio::test]
    async fn test_middleware_disabled_passes_through() {
        let app = build_app(SenderConstraintConfig::default());
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn test_middleware_bypass_path() {
        let app = build_app(enabled_config(true, true));
        let request = Request::builder()
            .uri("/health")
            .body(Body::empty())
            .unwrap();
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn regression_only_exact_infrastructure_paths_skip_sender_constraint() {
        let app =
            Router::new()
                .fallback(|| async { StatusCode::OK })
                .layer(axum::middleware::from_fn(|req, next| {
                    sender_constraint_middleware(
                        enabled_config(true, false),
                        Default::default(),
                        req,
                        next,
                    )
                }));
        let get = |uri: &'static str| {
            let request = Request::get(uri)
                .extension(make_user(None))
                .body(Body::empty())
                .unwrap();
            app.clone().oneshot(request)
        };

        for uri in [
            "/health",
            "/health/live",
            "/health/ready",
            "/ready",
            "/metrics",
        ] {
            assert_eq!(get(uri).await.unwrap().status(), StatusCode::OK, "{uri}");
        }
        for uri in [
            "/healthz",
            "/health-x/api",
            "/readyz",
            "/metrics2",
            "/Healthz",
            "/HEALTH-x/api",
            "/ReadyZ",
            "/Metrics2",
            "/health%7A",
            "/health%2Dx/api",
            "/ready%7a",
            "/metrics%32",
            "/health/Live",
            "/health%2Flive",
            "/health/%72eady",
            "/%72eady",
            "/%6Detrics",
        ] {
            assert_eq!(
                get(uri).await.unwrap().status(),
                StatusCode::UNAUTHORIZED,
                "{uri}"
            );
        }
    }

    #[tokio::test]
    async fn test_middleware_no_user_passes() {
        let app = build_app(enabled_config(true, true));
        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        // No AuthenticatedUser in extensions → middleware passes through
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn test_middleware_dpop_required_rejects() {
        let config = enabled_config(true, false);
        let user = make_user(None); // no cnf

        let app = Router::new()
            .route("/api/v1/data", get(|| async { "ok" }))
            .layer(axum::middleware::from_fn(
                move |mut req: Request<Body>, next: axum::middleware::Next| {
                    req.extensions_mut().insert(user.clone());
                    let c = config.clone();
                    sender_constraint_middleware(c, Default::default(), req, next)
                },
            ));

        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    }

    #[tokio::test]
    async fn test_middleware_clean_token_passes() {
        let config = enabled_config(false, false);
        let user = make_user(None); // no cnf, not required

        let app = Router::new()
            .route("/api/v1/data", get(|| async { "ok" }))
            .layer(axum::middleware::from_fn(
                move |mut req: Request<Body>, next: axum::middleware::Next| {
                    req.extensions_mut().insert(user.clone());
                    let c = config.clone();
                    sender_constraint_middleware(c, Default::default(), req, next)
                },
            ));

        let request = Request::builder()
            .uri("/api/v1/data")
            .body(Body::empty())
            .unwrap();
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }
}
