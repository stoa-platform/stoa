//! Auth Middleware
//!
//! CAB-912 P2: Axum middleware for JWT authentication.
//!
//! Features:
//! - Extract JWT from Authorization header
//! - Validate token and extract claims
//! - Inject authenticated user into request extensions
//! - Optional authentication (for public endpoints)
use axum::{
    body::Body,
    extract::{FromRequestParts, State},
    http::{header::AUTHORIZATION, Request, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
    Json,
};
use serde::Serialize;
use std::sync::Arc;
use tracing::{debug, instrument, warn};

use super::claims::{Acr, Claims};
use super::jwt::{JwtError, JwtValidator, ValidatedToken};
use super::sender_constraint::SenderRefused;
use super::subscription::{SubscriptionError, SubscriptionInfo, SubscriptionValidator};
use crate::mcp::{handlers::ToolsCallRequest, refusals};
use crate::state::AppState;

// =============================================================================
// Auth State
// =============================================================================

/// Authentication state shared across handlers.
#[derive(Clone)]
pub struct AuthState {
    /// JWT validator
    pub validator: Arc<JwtValidator>,

    /// Whether authentication is required (false = optional)
    pub required: bool,
}

impl AuthState {
    /// Create a new auth state with required authentication.
    pub fn new(validator: Arc<JwtValidator>) -> Self {
        Self {
            validator,
            required: true,
        }
    }

    /// Create with optional authentication.
    pub fn optional(validator: Arc<JwtValidator>) -> Self {
        Self {
            validator,
            required: false,
        }
    }
}

// =============================================================================
// Authenticated User (Request Extension)
// =============================================================================

/// Authenticated user extracted from JWT.
///
/// This is injected into request extensions by the auth middleware.
/// Debug output excludes personal claims and the raw token.
#[derive(Clone)]
pub struct AuthenticatedUser {
    /// User ID (from sub claim)
    pub user_id: String,

    /// Username (from preferred_username)
    pub username: Option<String>,

    /// Email address
    pub email: Option<String>,

    /// Tenant ID
    pub tenant_id: Option<String>,

    /// Full claims (for advanced use)
    pub claims: Claims,

    /// Raw token (for forwarding to downstream services)
    pub raw_token: String,
}

impl std::fmt::Debug for AuthenticatedUser {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("AuthenticatedUser")
            .field("user_id", &"[REDACTED]")
            .field("username", &"[REDACTED]")
            .field("email", &"[REDACTED]")
            .field("tenant_id", &self.tenant_id)
            .field("raw_token", &"[REDACTED]")
            .finish()
    }
}

impl AuthenticatedUser {
    /// Create from a validated token.
    pub fn from_token(token: ValidatedToken) -> Self {
        Self {
            user_id: token.claims.user_id().to_string(),
            username: token.claims.username().map(|s| s.to_string()),
            email: token.claims.email.clone(),
            tenant_id: token.claims.tenant_id().map(|s| s.to_string()),
            claims: token.claims,
            raw_token: token.raw_token,
        }
    }

    /// Check if the user has a specific realm role.
    pub fn has_role(&self, role: &str) -> bool {
        self.claims.has_realm_role(role)
    }

    /// Check if the user has a specific scope.
    pub fn has_scope(&self, scope: &str) -> bool {
        self.claims.has_scope(scope)
    }

    /// Check if the user can access a specific tenant.
    pub fn can_access_tenant(&self, tenant: &str) -> bool {
        // CPI admins can access all tenants
        if self.claims.stoa_role() == Some(super::claims::StoaRole::CpiAdmin) {
            return true;
        }

        // Otherwise, must match user's tenant
        self.tenant_id.as_deref() == Some(tenant)
    }
}

// =============================================================================
// Auth Error Response
// =============================================================================

/// Authentication error response.
#[derive(Debug, Serialize)]
pub struct AuthError {
    pub error: String,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<String>,
}

impl AuthError {
    pub fn unauthorized(message: &str) -> Self {
        Self {
            error: "unauthorized".to_string(),
            message: message.to_string(),
            details: None,
        }
    }

    pub fn forbidden(message: &str) -> Self {
        Self {
            error: "forbidden".to_string(),
            message: message.to_string(),
            details: None,
        }
    }
}

impl IntoResponse for AuthError {
    fn into_response(self) -> Response {
        let status = match self.error.as_str() {
            "forbidden" => StatusCode::FORBIDDEN,
            "service_unavailable" => StatusCode::SERVICE_UNAVAILABLE,
            _ => StatusCode::UNAUTHORIZED,
        };

        let mut response = (status, Json(self)).into_response();
        if status == StatusCode::UNAUTHORIZED {
            response.headers_mut().insert(
                axum::http::header::WWW_AUTHENTICATE,
                axum::http::HeaderValue::from_static(
                    r#"Bearer resource_metadata="/.well-known/oauth-protected-resource""#,
                ),
            );
        }
        response
    }
}

// =============================================================================
// Auth Middleware
// =============================================================================

/// JWT authentication middleware.
///
/// Extracts and validates JWT from Authorization header.
/// If valid, injects `AuthenticatedUser` into request extensions.
#[instrument(name = "auth.jwt", skip_all, fields(otel.kind = "internal"))]
pub async fn auth_middleware(
    State(auth_state): State<AuthState>,
    mut request: Request<Body>,
    next: Next,
) -> Result<Response, AuthError> {
    // Extract Authorization header
    let auth_header = request
        .headers()
        .get(AUTHORIZATION)
        .and_then(|v| v.to_str().ok());

    match auth_header {
        Some(header) => {
            // Extract and validate token
            let extracted = JwtValidator::extract_token(header)
                .map_err(|e| AuthError::unauthorized(&e.to_string()))?;

            let claims = auth_state
                .validator
                .validate(extracted.token)
                .await
                .map_err(|e| {
                    if matches!(e, JwtError::TenantRequired) {
                        return super::tenant::tenant_required();
                    }
                    warn!("JWT validation failed");
                    match e {
                        JwtError::Expired => AuthError::unauthorized("Token expired"),
                        JwtError::InvalidIssuer { .. } => AuthError::unauthorized("Invalid issuer"),
                        JwtError::InvalidAudience { .. } => {
                            AuthError::unauthorized("Invalid audience")
                        }
                        JwtError::InvalidSignature => AuthError::unauthorized("Invalid signature"),
                        // Provider errors can carry internal addresses or issuers.
                        JwtError::OidcError(_) => AuthError::unauthorized("Invalid token"),
                        _ => AuthError::unauthorized(&e.to_string()),
                    }
                })?;

            auth_state
                .validator
                .sender
                .verify(&request, &claims, extracted)
                .map_err(|_| AuthError::unauthorized("Invalid sender proof"))?;
            let validated = ValidatedToken::new(extracted.token.to_string(), claims);
            let user = AuthenticatedUser::from_token(validated);

            debug!(outcome = "success", "User authenticated");

            // Inject user into request extensions
            request.extensions_mut().insert(user);
        }
        None => {
            if auth_state.required {
                return Err(AuthError::unauthorized("Missing Authorization header"));
            }
            // Optional auth: continue without user
            debug!("No auth header, continuing as anonymous");
        }
    }

    Ok(next.run(request).await)
}

/// Require authentication middleware (returns 401 if no token).
pub async fn require_auth(
    State(auth_state): State<AuthState>,
    request: Request<Body>,
    next: Next,
) -> Result<Response, AuthError> {
    let state = AuthState {
        validator: auth_state.validator,
        required: true,
    };
    auth_middleware(State(state), request, next).await
}

/// Require JWT authentication on MCP REST routes.
///
/// Runs on `State<AppState>` so it can read `Option<Arc<JwtValidator>>` directly.
/// Returns 401 with `WWW-Authenticate: Bearer …` when the caller is anonymous or
/// presents an invalid token. When `state.jwt_validator` is `None`, requests are
/// denied with 401 unless explicit local dev access is enabled and no
/// `Authorization` header was presented.
#[instrument(name = "auth.mcp_jwt_required", skip_all, fields(otel.kind = "internal"))]
pub async fn mcp_jwt_required(
    State(state): State<AppState>,
    mut request: Request<Body>,
    next: Next,
) -> Response {
    let validator = match &state.jwt_validator {
        Some(v) => v.clone(),
        None => {
            if state.config.allows_explicit_local_dev_access()
                && !request.headers().contains_key(AUTHORIZATION)
            {
                debug!("Explicit local dev mode — allowing unauthenticated /mcp/* request");
                return next.run(request).await;
            }
            warn!("JWT validator not configured — /mcp/* request denied");
            let response = mcp_jwt_unavailable_response();
            return refusals::http(
                &state,
                "authentication_unavailable",
                None,
                request,
                response,
            )
            .await;
        }
    };

    let authorization = request.headers().get(AUTHORIZATION).cloned();
    let header = match authorization.as_ref().and_then(|v| v.to_str().ok()) {
        Some(h) => h,
        None => {
            let response = mcp_auth_challenge(
                r#"Bearer resource_metadata="/.well-known/oauth-protected-resource""#,
                "Missing Authorization header",
            );
            return refusals::http(&state, "authentication_required", None, request, response)
                .await;
        }
    };

    let extracted = match JwtValidator::extract_token(header) {
        Ok(t) => t,
        Err(_) => {
            let response = mcp_auth_challenge(
                r#"Bearer error="invalid_token", resource_metadata="/.well-known/oauth-protected-resource""#,
                "Malformed Authorization header",
            );
            return refusals::http(&state, "invalid_token", None, request, response).await;
        }
    };

    let audience = state.config.mcp_audience.as_deref().unwrap_or_default();
    let mut validation = validator.validate_mcp(extracted.token, audience).await;
    // Inspect the body only on this refusal. The v1 route also receives approval replies.
    if matches!(validation, Err(JwtError::MalformedAcr))
        && request.method() == axum::http::Method::POST
        && refusals::is_tool_call(request.uri().path())
    {
        let body = std::mem::take(request.body_mut());
        let read = axum::body::to_bytes(body, 2 * 1024 * 1024);
        let bytes = tokio::time::timeout(std::time::Duration::from_secs(1), read)
            .await
            .ok()
            .and_then(Result::ok)
            .unwrap_or_default();
        let call = refusals::parse_rest_call(request.uri().path(), &bytes);
        *request.body_mut() = Body::from(bytes);
        if let Some(call) = call {
            validation = super::tenant::challenge_claims(&state, &validator, extracted.token).await;
            request.extensions_mut().insert(ChallengeTarget(call.name));
        }
    }
    let claims = match validation {
        Ok(c) => c,
        Err(e) => {
            if matches!(e, JwtError::TenantRequired) {
                let response = super::tenant::tenant_required().into_response();
                return refusals::http(&state, "tenant_required", None, request, response).await;
            }
            let msg = match e {
                JwtError::Expired => "Token expired",
                JwtError::InvalidIssuer { .. } => "Invalid issuer",
                JwtError::InvalidAudience { .. } => "Invalid audience",
                JwtError::InvalidSignature => "Invalid signature",
                JwtError::MissingClaim(ref claim) if claim == "sub" => {
                    "A subject claim is required"
                }
                _ => "Invalid token",
            };
            warn!(reason = msg, "JWT validation failed on /mcp/* route");
            let response = mcp_auth_challenge(
                r#"Bearer error="invalid_token", resource_metadata="/.well-known/oauth-protected-resource""#,
                msg,
            );
            let reason = refusals::auth_reason(msg);
            return refusals::http(&state, reason, None, request, response).await;
        }
    };

    // Reject a missing binding before the optional policy fast path. The sender
    // middleware verifies the actual proof once, after certificate extraction.
    let challenge_only = matches!(claims.acr, Some(Acr::Malformed));
    if let Err(error) = validator.sender.check_scheme(extracted, &claims) {
        let response = if challenge_only {
            invalid_tool_token()
        } else {
            error.into_response()
        };
        return refusals::http(&state, "invalid_token", None, request, response).await;
    }
    let validated = ValidatedToken::new(extracted.token.to_string(), claims);
    let user = AuthenticatedUser::from_token(validated);
    debug!(outcome = "success", "MCP request authenticated");
    request.extensions_mut().insert(user);

    let tool_call = refusals::is_tool_call(request.uri().path());
    let response = next.run(request).await;
    if tool_call && response.extensions().get::<SenderRefused>().is_some() {
        // The sender middleware refused after the body was handed over, so the tool is
        // unknown. The token is not proven to be the caller's: its identity is left out.
        let response = if challenge_only {
            invalid_tool_token()
        } else {
            response
        };
        let call = Some(ToolsCallRequest::default());
        return refusals::auth(&state, "Invalid sender proof", call, response).await;
    }
    response
}

pub(crate) fn invalid_tool_token() -> Response {
    mcp_auth_challenge(
        r#"Bearer error="invalid_token", resource_metadata="/.well-known/oauth-protected-resource""#,
        "Invalid token",
    )
}

#[derive(Clone)]
struct ChallengeTarget(String);

/// Resolve the tool only after sender verification and before charging a REST call.
pub(crate) async fn check_challenge_tool(
    State(state): State<AppState>,
    mut request: Request<Body>,
    next: Next,
) -> Response {
    if let Some(ChallengeTarget(name)) = request.extensions_mut().remove::<ChallengeTarget>() {
        let allowed = request
            .extensions()
            .get::<AuthenticatedUser>()
            .is_some_and(|user| crate::mcp::handlers::can_challenge(&state, &user.claims, &name));
        if !allowed {
            return refusals::http(&state, "invalid_token", None, request, invalid_tool_token())
                .await;
        }
    }
    next.run(request).await
}

/// Require a validated JWT, including when no validator is configured.
/// Uses the same token validation and authenticated user context as MCP.
pub async fn jwt_required(
    State(state): State<AppState>,
    request: Request<Body>,
    next: Next,
) -> Response {
    if state.jwt_validator.is_none() {
        warn!("JWT validator not configured — protected route denied");
        return mcp_auth_challenge("Bearer", "JWT authentication unavailable");
    }
    mcp_jwt_required(State(state), request, next).await
}

/// Only an explicit require_auth=false permits anonymous API proxy requests.
pub async fn api_proxy_jwt_required(
    State(state): State<AppState>,
    request: Request<Body>,
    next: Next,
) -> Response {
    // With require_auth=false, a request carrying Authorization still gets its
    // identity validated here, upstream of the edge policies; only a request
    // without Authorization continues anonymously (public backends only).
    let has_authorization = request
        .headers()
        .contains_key(axum::http::header::AUTHORIZATION);
    if state.config.api_proxy.require_auth || has_authorization {
        jwt_required(State(state), request, next).await
    } else {
        next.run(request).await
    }
}

/// Build a 401 response for MCP REST routes when JWT validation is unavailable.
fn mcp_jwt_unavailable_response() -> Response {
    let mut response = (
        StatusCode::UNAUTHORIZED,
        Json(crate::mcp::handlers::ToolsCallResponse {
            content: vec![crate::mcp::handlers::ToolContent::Text {
                text: "JWT authentication is unavailable".to_string(),
            }],
            is_error: Some(true),
        }),
    )
        .into_response();
    response.headers_mut().insert(
        axum::http::header::WWW_AUTHENTICATE,
        axum::http::HeaderValue::from_static(
            r#"Bearer resource_metadata="/.well-known/oauth-protected-resource""#,
        ),
    );
    response
}

/// Build a JWT 401 response with a uniform body shape.
fn mcp_auth_challenge(www_authenticate: &'static str, message: &str) -> Response {
    let body = AuthError::unauthorized(message);
    let mut response = (StatusCode::UNAUTHORIZED, Json(body)).into_response();
    if let Ok(value) = axum::http::HeaderValue::from_str(www_authenticate) {
        response
            .headers_mut()
            .insert(axum::http::header::WWW_AUTHENTICATE, value);
    }
    response
}

/// Optional authentication middleware (continues if no token).
pub async fn optional_auth(
    State(auth_state): State<AuthState>,
    request: Request<Body>,
    next: Next,
) -> Result<Response, AuthError> {
    let state = AuthState {
        validator: auth_state.validator,
        required: false,
    };
    auth_middleware(State(state), request, next).await
}

// =============================================================================
// Subscription Middleware
// =============================================================================

/// State for subscription validation middleware.
#[derive(Clone)]
pub struct SubscriptionState {
    /// Subscription validator (cache + CP API client)
    pub validator: Arc<SubscriptionValidator>,
}

fn require_subscription_owner(
    user: &AuthenticatedUser,
    info: &SubscriptionInfo,
) -> Result<(), AuthError> {
    let tenant = super::tenant::require_tenant(&user.claims)?;
    if !info.valid || info.tenant_id != tenant {
        return Err(AuthError::forbidden("Subscription tenant mismatch"));
    }
    Ok(())
}

/// Subscription validation middleware.
///
/// Runs AFTER JWT auth middleware. Extracts `azp` claim from the authenticated
/// user's JWT and validates that an active subscription exists for the target API.
///
/// The `target_api_id` is read from request extensions (set by route matching).
/// If not present, the middleware is skipped (non-proxy routes).
///
/// Returns 401 if `azp` claim is missing, 403 if no active subscription.
#[instrument(name = "auth.subscription", skip_all, fields(otel.kind = "internal"))]
pub async fn subscription_middleware(
    State(sub_state): State<SubscriptionState>,
    mut request: Request<Body>,
    next: Next,
) -> Result<Response, AuthError> {
    // Only check subscription if there's an authenticated user
    let user = match request.extensions().get::<AuthenticatedUser>() {
        Some(user) => user.clone(),
        None => {
            // No authenticated user — skip subscription check (JWT middleware handles auth)
            return Ok(next.run(request).await);
        }
    };

    // Only check subscription if route has a target_api_id
    let api_id = match request.extensions().get::<TargetApiId>() {
        Some(target) => target.0.clone(),
        None => {
            // No target API — not a proxied route, skip subscription check
            return Ok(next.run(request).await);
        }
    };

    // Extract azp (authorized party) = Keycloak client_id
    let azp = match &user.claims.azp {
        Some(azp) => azp.clone(),
        None => {
            warn!(
                outcome = "failure",
                "Subscription validation failed because the JWT lacks an azp claim"
            );
            return Err(AuthError::unauthorized("Missing azp claim in JWT"));
        }
    };

    // Validate subscription
    // Keep the legacy owner check after the lookup, including for tenantless claims.
    let tenant = if sub_state.validator.uses_snapshots() {
        super::tenant::require_tenant(&user.claims)?
    } else {
        user.claims.tenant_id().unwrap_or_default()
    };
    match sub_state.validator.validate(tenant, &azp, &api_id).await {
        Ok(info) => {
            require_subscription_owner(&user, &info)?;
            debug!(
                api_id = %api_id,
                "Subscription validated"
            );
            request.extensions_mut().insert(info);
        }
        Err(SubscriptionError::Unavailable(_)) => {
            return Err(AuthError {
                error: "service_unavailable".into(),
                message: "Subscription service unavailable".into(),
                details: None,
            })
        }
        Err(e) => {
            warn!(
                api_id = %api_id,
                "Subscription validation failed"
            );
            return Err(AuthError::forbidden(&e.to_string()));
        }
    }

    Ok(next.run(request).await)
}

/// Marker type injected into request extensions by route matching
/// to identify the target API for subscription validation.
#[derive(Debug, Clone)]
pub struct TargetApiId(pub String);

// =============================================================================
// Extractor
// =============================================================================

/// Extractor for authenticated user.
///
/// Use this in handler parameters to get the authenticated user:
/// ```ignore
/// async fn handler(user: AuthUser) -> impl IntoResponse {
///     format!("Hello, {}", user.0.user_id)
/// }
/// ```
#[derive(Debug, Clone)]
pub struct AuthUser(pub AuthenticatedUser);

#[axum::async_trait]
impl<S> FromRequestParts<S> for AuthUser
where
    S: Send + Sync,
{
    type Rejection = AuthError;

    async fn from_request_parts(
        parts: &mut axum::http::request::Parts,
        _state: &S,
    ) -> Result<Self, Self::Rejection> {
        parts
            .extensions
            .get::<AuthenticatedUser>()
            .cloned()
            .map(AuthUser)
            .ok_or_else(|| AuthError::unauthorized("No authenticated user"))
    }
}

/// Optional extractor for authenticated user.
///
/// Returns None if not authenticated.
#[derive(Debug, Clone)]
pub struct OptionalAuthUser(pub Option<AuthenticatedUser>);

#[axum::async_trait]
impl<S> FromRequestParts<S> for OptionalAuthUser
where
    S: Send + Sync,
{
    type Rejection = std::convert::Infallible;

    async fn from_request_parts(
        parts: &mut axum::http::request::Parts,
        _state: &S,
    ) -> Result<Self, Self::Rejection> {
        Ok(OptionalAuthUser(
            parts.extensions.get::<AuthenticatedUser>().cloned(),
        ))
    }
}

// =============================================================================
// Tests
// =============================================================================

#[cfg(test)]
mod tests {
    use super::*;
    use crate::auth::claims::{Audience, RealmAccess};

    fn sample_claims() -> Claims {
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
            scope: Some("openid profile email stoa:write".to_string()),
            scp: None,
            cnf: None,
            sub_account_id: None,
            master_account_id: None,
            worker_name: None,
            worker_roles: None,
            supervision_tier: None,
        }
    }

    #[test]
    fn test_authenticated_user_from_token() {
        let claims = sample_claims();
        let token = ValidatedToken::new("token123".to_string(), claims);
        let user = AuthenticatedUser::from_token(token);

        assert_eq!(user.user_id, "user-123");
        assert_eq!(user.username, Some("john.doe".to_string()));
        assert_eq!(user.tenant_id, Some("acme".to_string()));
    }

    #[test]
    fn test_can_access_tenant_own() {
        let claims = sample_claims();
        let token = ValidatedToken::new("token".to_string(), claims);
        let user = AuthenticatedUser::from_token(token);

        assert!(user.can_access_tenant("acme"));
        assert!(!user.can_access_tenant("other"));
    }

    #[test]
    fn test_can_access_tenant_admin() {
        let mut claims = sample_claims();
        claims.realm_access = Some(RealmAccess {
            roles: vec!["cpi-admin".to_string()],
        });

        let token = ValidatedToken::new("token".to_string(), claims);
        let user = AuthenticatedUser::from_token(token);

        // Admin can access any tenant
        assert!(user.can_access_tenant("acme"));
        assert!(user.can_access_tenant("other"));
        assert!(user.can_access_tenant("any-tenant"));
    }

    #[test]
    fn test_auth_error_unauthorized() {
        let error = AuthError::unauthorized("Invalid token");
        assert_eq!(error.error, "unauthorized");
    }

    #[test]
    fn test_auth_error_forbidden() {
        let error = AuthError::forbidden("Access denied");
        assert_eq!(error.error, "forbidden");
    }

    #[test]
    fn test_target_api_id_clone() {
        let target = TargetApiId("api-weather".to_string());
        let cloned = target.clone();
        assert_eq!(cloned.0, "api-weather");
    }

    #[test]
    fn test_subscription_state_clone() {
        let validator = Arc::new(SubscriptionValidator::new(
            "http://localhost:8000".into(),
            reqwest::Client::new(),
        ));
        let state = SubscriptionState {
            validator: validator.clone(),
        };
        let cloned = state.clone();
        assert_eq!(cloned.validator.cache_size(), 0);
    }

    #[tokio::test]
    async fn regression_oidc_provider_failure_details_stay_out_of_response() {
        use crate::auth::oidc::{OidcProvider, OidcProviderConfig};
        use crate::control_plane::tool_proxy::tests::closed_url;
        use axum::{routing::get, Router};
        use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
        use tower::ServiceExt;
        use wiremock::{matchers::path, Mock, MockServer, ResponseTemplate};

        let server = MockServer::start().await;
        Mock::given(path("/realms/stoa/.well-known/openid-configuration"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "issuer": "http://internal.example/realms/stoa",
                "authorization_endpoint": "http://internal.example/auth",
                "token_endpoint": "http://internal.example/token",
                "jwks_uri": "http://internal.example/jwks"
            })))
            .mount(&server)
            .await;
        // Key lookup precedes signature verification, so a dummy signature suffices.
        let token = [r#"{"alg":"RS256","kid":"test-key"}"#, "{}", "signature"]
            .map(|part| URL_SAFE_NO_PAD.encode(part))
            .join(".");

        // An issuer mismatch, then a transport error carrying the internal address.
        for internal in [server.uri(), closed_url()] {
            let provider = OidcProvider::new(OidcProviderConfig {
                issuer_url: "https://canonical.example/realms/stoa".into(),
                internal_base_url: Some(internal),
                ..OidcProviderConfig::default()
            });
            let auth = AuthState::new(Arc::new(JwtValidator::new(Arc::new(provider))));
            let app = Router::new()
                .route("/", get(|| async { StatusCode::OK }))
                .route_layer(axum::middleware::from_fn_with_state(auth, auth_middleware));
            let request = Request::builder()
                .uri("/")
                .header(AUTHORIZATION, format!("Bearer {token}"))
                .body(Body::empty())
                .unwrap();
            let response = app.oneshot(request).await.unwrap();
            assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
            let body = axum::body::to_bytes(response.into_body(), 4096)
                .await
                .unwrap();
            let body: serde_json::Value = serde_json::from_slice(&body).unwrap();
            assert_eq!(
                body,
                serde_json::json!({"error": "unauthorized", "message": "Invalid token"})
            );
        }
        assert_eq!(server.received_requests().await.unwrap().len(), 1);
    }

    #[test]
    fn regression_cached_subscription_must_match_the_signed_tenant() {
        let mut user =
            AuthenticatedUser::from_token(ValidatedToken::new("synthetic".into(), sample_claims()));
        let mut info = SubscriptionInfo {
            valid: true,
            subscription_id: "sub".into(),
            tenant_id: "acme".into(),
            api_id: "api".into(),
            oauth_client_id: "shared-client".into(),
            rate_limit: None,
            security_profile: "oauth2_public".into(),
        };
        assert!(require_subscription_owner(&user, &info).is_ok());
        for owner in ["other", "", " acme"] {
            info.tenant_id = owner.into();
            assert!(require_subscription_owner(&user, &info).is_err());
        }
        info.tenant_id = "acme".into();
        user.claims.tenant = None;
        assert!(require_subscription_owner(&user, &info).is_err());
    }
}
