//! OAuth Discovery Endpoints
//!
//! CAB-1094: Well-known discovery endpoints for OAuth 2.1 / OIDC.
//!
//! - GET /.well-known/oauth-protected-resource (RFC 9728)
//! - GET /.well-known/oauth-protected-resource/<mcp path> (RFC 9728, one per MCP resource)
//! - GET /.well-known/oauth-authorization-server (RFC 8414)
//! - GET /.well-known/openid-configuration (OIDC Discovery proxy)

use std::sync::Arc;

use axum::{
    extract::{Request, State},
    http::{header::WWW_AUTHENTICATE, HeaderValue, StatusCode, Uri},
    middleware::Next,
    response::Response,
    Json,
};
use serde_json::{json, Value};
use tracing::{debug, warn};

use crate::{config::Config, state::AppState};

const PROTECTED_RESOURCE: &str = "/.well-known/oauth-protected-resource";

/// Paths published as MCP resources, each with its own metadata document.
/// Keep in step with the transports and JWT-gated MCP routes in `build_router`.
pub const MCP_RESOURCE_PATHS: [&str; 13] = [
    "/mcp",
    "/mcp/sse",
    "/mcp/tools/list",
    "/mcp/tools/call",
    "/mcp/resources/list",
    "/mcp/resources/read",
    "/mcp/resources/templates/list",
    "/mcp/prompts/list",
    "/mcp/prompts/get",
    "/mcp/completion/complete",
    "/mcp/v1/tools",
    "/mcp/v1/tools/invoke",
    "/mcp/events",
];

/// The configured public base URL, exactly as written, or `None` if it cannot
/// serve as one. Request headers are never consulted: a caller controls them.
fn public_base(config: &Config) -> Option<&str> {
    let raw = config.gateway_external_url.as_deref()?;
    let url = url::Url::parse(raw).ok()?;
    let valid = (raw.starts_with("https://") || raw.starts_with("http://"))
        // The value is placed in a quoted header parameter without re-encoding.
        && raw.bytes().all(|b| b.is_ascii_graphic() && b != b'"' && b != b'\\')
        && url.has_host()
        && url.username().is_empty()
        && url.password().is_none()
        && url.query().is_none()
        && url.fragment().is_none();
    valid.then_some(raw)
}

fn require_public_base(config: &Config) -> Result<&str, StatusCode> {
    public_base(config).ok_or_else(|| {
        warn!("Public gateway URL missing or invalid, cannot serve OAuth discovery");
        StatusCode::SERVICE_UNAVAILABLE
    })
}

/// Make relative `resource_metadata` challenge values absolute (RFC 9728 section 5.1).
///
/// Runs once, at the router exit, so every challenge builder is covered. MCP
/// resources point to their own document, all other paths to the root one.
/// Without a valid public base no absolute URL exists and discovery answers 503,
/// so the challenge is left as built.
pub async fn absolute_resource_metadata(
    State(config): State<Arc<Config>>,
    request: Request,
    next: Next,
) -> Response {
    let path = request.uri().path();
    let resource = MCP_RESOURCE_PATHS.into_iter().find(|known| *known == path);
    let mut response = next.run(request).await;
    if !matches!(
        response.status(),
        StatusCode::UNAUTHORIZED | StatusCode::FORBIDDEN
    ) {
        return response;
    }
    let Some(base) = public_base(&config) else {
        return response;
    };
    let relative = format!(r#"resource_metadata="{PROTECTED_RESOURCE}""#);
    let absolute = format!(
        r#"resource_metadata="{}{PROTECTED_RESOURCE}{}""#,
        base.trim_end_matches('/'),
        resource.unwrap_or_default()
    );
    if let axum::http::header::Entry::Occupied(mut entry) =
        response.headers_mut().entry(WWW_AUTHENTICATE)
    {
        for value in entry.iter_mut() {
            let rewritten = value
                .to_str()
                .ok()
                .filter(|challenge| challenge.contains(&relative))
                .and_then(|c| HeaderValue::from_str(&c.replace(&relative, &absolute)).ok());
            if let Some(rewritten) = rewritten {
                *value = rewritten;
            }
        }
    }
    response
}

/// GET /.well-known/oauth-protected-resource
///
/// RFC 9728 — tells clients (e.g. Claude.ai) where to authenticate.
pub async fn protected_resource_metadata(
    State(state): State<AppState>,
) -> Result<Json<Value>, StatusCode> {
    let base = require_public_base(&state.config)?;
    Ok(resource_document(base, base))
}

/// GET /.well-known/oauth-protected-resource/<mcp path>
///
/// RFC 9728 section 3.1. The raw path is compared, so encoded variants are unknown.
pub async fn mcp_resource_metadata(
    State(state): State<AppState>,
    uri: Uri,
) -> Result<Json<Value>, StatusCode> {
    let path = uri
        .path()
        .strip_prefix(PROTECTED_RESOURCE)
        .filter(|path| MCP_RESOURCE_PATHS.contains(path))
        .ok_or(StatusCode::NOT_FOUND)?;
    let base = require_public_base(&state.config)?;
    let resource = format!("{}{path}", base.trim_end_matches('/'));
    Ok(resource_document(base, &resource))
}

fn resource_document(gateway_url: &str, resource: &str) -> Json<Value> {
    // RFC 9728: authorization_servers MUST point to where the client can discover
    // OAuth metadata via /.well-known/oauth-authorization-server.
    // We point to the gateway itself (not Keycloak) because:
    // 1. Gateway serves curated metadata with token_endpoint_auth_methods: ["none"] (public clients)
    // 2. Gateway proxies token/register endpoints (adding PKCE, Trusted Hosts bypass, etc.)
    // 3. Keycloak's metadata doesn't advertise "none" auth method, breaking public MCP clients
    let gateway_url_trimmed = gateway_url.trim_end_matches('/');

    debug!(resource = %resource, authorization_server = %gateway_url_trimmed, "Serving protected resource metadata");

    Json(json!({
        "resource": resource,
        "authorization_servers": [gateway_url_trimmed],
        "scopes_supported": [
            "openid",
            "profile",
            "email",
            "stoa:read",
            "stoa:write",
            "stoa:admin"
        ],
        "bearer_methods_supported": ["header"]
    }))
}

/// GET /.well-known/oauth-authorization-server
///
/// RFC 8414 — authorization server metadata.
/// token_endpoint and registration_endpoint point to the gateway (proxy),
/// authorization_endpoint points to Keycloak (browser-facing).
pub async fn authorization_server_metadata(
    State(state): State<AppState>,
) -> Result<Json<Value>, StatusCode> {
    let config = &state.config;

    let gateway_url = require_public_base(config)?.trim_end_matches('/');

    let keycloak_url = config.keycloak_url.as_deref().unwrap_or("");
    let realm = config.keycloak_realm.as_deref().unwrap_or("stoa");
    let kc_base = format!("{}/realms/{}", keycloak_url.trim_end_matches('/'), realm);

    debug!(
        issuer = %kc_base,
        token_endpoint = %format!("{}/oauth/token", gateway_url),
        "Serving authorization server metadata"
    );

    Ok(Json(json!({
        "issuer": kc_base,
        "authorization_endpoint": format!("{}/protocol/openid-connect/auth", kc_base),
        "token_endpoint": format!("{}/oauth/token", gateway_url),
        "pushed_authorization_request_endpoint": format!("{}/oauth/par", gateway_url),
        "registration_endpoint": format!("{}/oauth/register", gateway_url),
        "jwks_uri": format!("{}/protocol/openid-connect/certs", kc_base),
        "scopes_supported": [
            "openid",
            "profile",
            "email",
            "stoa:read",
            "stoa:write",
            "stoa:admin"
        ],
        "response_types_supported": ["code"],
        "grant_types_supported": [
            "authorization_code",
            "client_credentials",
            "refresh_token"
        ],
        "token_endpoint_auth_methods_supported": [
            "none",
            "client_secret_basic",
            "client_secret_post",
            "private_key_jwt"
        ],
        "code_challenge_methods_supported": ["S256"],
        "subject_types_supported": ["public"],
        "require_pushed_authorization_requests": false
    })))
}

/// GET /.well-known/openid-configuration
///
/// OIDC Discovery — proxy Keycloak's config with overridden token/registration endpoints.
pub async fn openid_configuration(
    State(state): State<AppState>,
) -> Result<Json<Value>, StatusCode> {
    let config = &state.config;

    let gateway_url = require_public_base(config)?.trim_end_matches('/');

    let keycloak_backend = match config.keycloak_backend_url() {
        Some(url) => url.trim_end_matches('/'),
        None => {
            warn!("Keycloak URL not configured — cannot serve OIDC discovery");
            return Err(StatusCode::SERVICE_UNAVAILABLE);
        }
    };
    let realm = config.keycloak_realm.as_deref().unwrap_or("stoa");
    let discovery_url = format!(
        "{}/realms/{}/.well-known/openid-configuration",
        keycloak_backend, realm
    );

    debug!(url = %discovery_url, "Proxying OIDC discovery from Keycloak");

    // Fetch from Keycloak
    let resp = state
        .http_client
        .get(&discovery_url)
        .timeout(std::time::Duration::from_secs(10))
        .send()
        .await
        .map_err(|e| {
            warn!(error = %e, "Failed to fetch Keycloak OIDC config");
            StatusCode::BAD_GATEWAY
        })?;

    if !resp.status().is_success() {
        warn!(status = %resp.status(), "Keycloak OIDC config returned error");
        return Err(StatusCode::BAD_GATEWAY);
    }

    let mut oidc_config: Value = resp.json().await.map_err(|e| {
        warn!(error = %e, "Failed to parse Keycloak OIDC config");
        StatusCode::BAD_GATEWAY
    })?;

    // Override token, registration, and PAR endpoints to point to gateway proxy
    if let Some(obj) = oidc_config.as_object_mut() {
        obj.insert(
            "token_endpoint".to_string(),
            json!(format!("{}/oauth/token", gateway_url)),
        );
        obj.insert(
            "pushed_authorization_request_endpoint".to_string(),
            json!(format!("{}/oauth/par", gateway_url)),
        );
        obj.insert(
            "registration_endpoint".to_string(),
            json!(format!("{}/oauth/register", gateway_url)),
        );
    }

    Ok(Json(oidc_config))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;

    fn test_state(keycloak_url: Option<&str>, gateway_url: Option<&str>) -> AppState {
        let config = Config {
            keycloak_url: keycloak_url.map(|s| s.to_string()),
            keycloak_realm: Some("test-realm".to_string()),
            gateway_external_url: gateway_url.map(|s| s.to_string()),
            ..Config::default()
        };
        AppState::new(config)
    }

    #[tokio::test]
    async fn test_protected_resource_metadata_defaults() {
        let state = test_state(None, Some("http://localhost:8080"));
        let Json(meta) = protected_resource_metadata(State(state)).await.unwrap();
        assert_eq!(meta["resource"], "http://localhost:8080");
        assert!(meta["authorization_servers"].is_array());
        // authorization_servers points to the gateway itself
        assert_eq!(meta["authorization_servers"][0], "http://localhost:8080");
        assert!(meta["scopes_supported"].is_array());
        assert_eq!(meta["bearer_methods_supported"][0], "header");
    }

    #[test]
    fn regression_public_base_rejects_unusable_urls() {
        let base = |url: &str| {
            let config = Config {
                gateway_external_url: Some(url.into()),
                ..Config::default()
            };
            public_base(&config).map(str::to_owned)
        };
        for url in [
            "https://gw.test",
            "http://gw.test:8080/",
            "https://gw.test/api",
        ] {
            assert_eq!(base(url).as_deref(), Some(url));
        }
        for url in [
            "",
            "gw.test",
            "/mcp",
            "https:gw.test",
            "ftp://gw.test",
            "https://",
            " https://gw.test",
            "https://user:pw@gw.test",
            "https://gw.test?a=b",
            "https://gw.test#a",
            "https://gw.test/\"x",
        ] {
            assert_eq!(base(url), None, "{url}");
        }
    }

    #[tokio::test]
    async fn test_protected_resource_metadata_custom_urls() {
        let state = test_state(
            Some("https://auth.gostoa.dev"),
            Some("https://mcp.gostoa.dev"),
        );
        let Json(meta) = protected_resource_metadata(State(state)).await.unwrap();
        assert_eq!(meta["resource"], "https://mcp.gostoa.dev");
        // RFC 9728: authorization_servers points to the gateway (not Keycloak)
        // so clients discover our curated metadata with public client support
        assert_eq!(meta["authorization_servers"][0], "https://mcp.gostoa.dev");
    }

    #[tokio::test]
    async fn test_authorization_server_metadata_defaults() {
        let state = test_state(None, Some("http://localhost:8080"));
        let Json(meta) = authorization_server_metadata(State(state)).await.unwrap();
        assert_eq!(meta["token_endpoint"], "http://localhost:8080/oauth/token");
        assert_eq!(
            meta["registration_endpoint"],
            "http://localhost:8080/oauth/register"
        );
        assert!(meta["scopes_supported"].is_array());
        assert!(meta["grant_types_supported"].is_array());
    }

    #[tokio::test]
    async fn test_authorization_server_metadata_custom_urls() {
        let state = test_state(
            Some("https://auth.gostoa.dev"),
            Some("https://mcp.gostoa.dev"),
        );
        let Json(meta) = authorization_server_metadata(State(state)).await.unwrap();
        assert_eq!(meta["issuer"], "https://auth.gostoa.dev/realms/test-realm");
        assert_eq!(meta["token_endpoint"], "https://mcp.gostoa.dev/oauth/token");
        assert_eq!(
            meta["authorization_endpoint"],
            "https://auth.gostoa.dev/realms/test-realm/protocol/openid-connect/auth"
        );
        assert_eq!(
            meta["jwks_uri"],
            "https://auth.gostoa.dev/realms/test-realm/protocol/openid-connect/certs"
        );
    }

    #[tokio::test]
    async fn test_authorization_server_metadata_has_required_fields() {
        let state = test_state(Some("https://kc.test"), Some("https://gw.test"));
        let Json(meta) = authorization_server_metadata(State(state)).await.unwrap();
        // RFC 8414 required fields
        assert!(meta.get("issuer").is_some());
        assert!(meta.get("authorization_endpoint").is_some());
        assert!(meta.get("token_endpoint").is_some());
        assert!(meta.get("response_types_supported").is_some());
        assert_eq!(meta["response_types_supported"][0], "code");
        assert_eq!(meta["code_challenge_methods_supported"][0], "S256");
        assert_eq!(meta["subject_types_supported"][0], "public");
    }

    #[tokio::test]
    async fn test_authorization_server_metadata_par_endpoint() {
        let state = test_state(Some("https://kc.test"), Some("https://gw.test"));
        let Json(meta) = authorization_server_metadata(State(state)).await.unwrap();
        // RFC 9126: PAR endpoint advertised in metadata (FAPI 2.0)
        assert_eq!(
            meta["pushed_authorization_request_endpoint"],
            "https://gw.test/oauth/par"
        );
        // FAPI 2.0: private_key_jwt supported
        let auth_methods = meta["token_endpoint_auth_methods_supported"]
            .as_array()
            .unwrap();
        assert!(auth_methods.iter().any(|v| v == "private_key_jwt"));
        // PAR not required by default (dual-mode transition)
        assert_eq!(meta["require_pushed_authorization_requests"], false);
    }

    #[tokio::test]
    async fn test_openid_configuration_no_keycloak_returns_503() {
        let state = test_state(None, None);
        let result = openid_configuration(State(state)).await;
        assert!(result.is_err());
        assert_eq!(result.unwrap_err(), StatusCode::SERVICE_UNAVAILABLE);
    }
}
