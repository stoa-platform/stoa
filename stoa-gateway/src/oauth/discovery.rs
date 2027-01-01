//! OAuth Discovery Endpoints
//!
//! Well-known discovery endpoints for OAuth 2.1 / OIDC.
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

/// The configured public base URL, split for RFC 9728 section 3.1: the
/// well-known suffix goes between the host and the path of the resource.
#[derive(Debug, Clone, Copy, PartialEq)]
struct PublicBase<'a> {
    /// The setting, exactly as written.
    raw: &'a str,
    /// Scheme and authority, without a trailing slash.
    origin: &'a str,
    /// Path prefix without a trailing slash, empty for most deployments.
    prefix: &'a str,
}

impl<'a> PublicBase<'a> {
    /// `None` if the URL cannot serve as a public base. The text is compared with
    /// its parsed form: the parser repairs inputs such as `https:///host`, and the
    /// value published must be the value validated.
    fn parse(raw: &'a str) -> Option<Self> {
        // RFC 9728 section 1.2: a resource identifier uses the https scheme.
        let rest = raw.strip_prefix("https://")?;
        let url = url::Url::parse(raw).ok()?;
        let (authority, path) = rest.split_at(rest.find('/').unwrap_or(rest.len()));
        let host = url.host_str()?;
        let port = authority
            .get(..host.len())
            .filter(|written| written.eq_ignore_ascii_case(host))
            .map(|_| &authority[host.len()..])?;
        let valid_port = port.is_empty()
            || port
                .strip_prefix(':')
                .is_some_and(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()));
        // RFC 3986 section 2.1: the parser keeps a malformed escape as it is.
        let valid_escapes = path.split('%').skip(1).all(|after| {
            after
                .as_bytes()
                .get(..2)
                .is_some_and(|hex| hex.iter().all(u8::is_ascii_hexdigit))
        });
        // Also refuses credentials (not part of the host), dot segments and any
        // character needing encoding, quotes included.
        let valid = valid_port
            && valid_escapes
            && (path.is_empty() || path == url.path())
            && url.query().is_none()
            && url.fragment().is_none();
        valid.then(|| Self {
            raw,
            origin: &raw[..raw.len() - path.len()],
            prefix: path.trim_end_matches('/'),
        })
    }

    /// Request headers are never consulted: a caller controls them.
    fn from_config(config: &'a Config) -> Option<Self> {
        Self::parse(config.gateway_external_url.as_deref()?)
    }

    fn require(config: &'a Config) -> Result<Self, StatusCode> {
        Self::from_config(config).ok_or_else(|| {
            warn!("Public gateway URL missing or invalid, cannot serve OAuth discovery");
            StatusCode::SERVICE_UNAVAILABLE
        })
    }

    /// Absolute URL of a gateway path, which starts with a slash or is empty.
    fn url(&self, path: &str) -> String {
        format!("{}{}{path}", self.origin, self.prefix)
    }

    /// URL of the metadata document of the resource at `url(path)`.
    fn metadata_url(&self, path: &str) -> String {
        format!("{}{PROTECTED_RESOURCE}{}{path}", self.origin, self.prefix)
    }

    /// What follows the prefix in the metadata path of the root resource, whose
    /// identifier is the setting as written. RFC 9728 section 3.1 drops a slash
    /// right after the host, but keeps the one ending a path.
    fn root_suffix(&self) -> &'a str {
        if self.prefix.is_empty() {
            ""
        } else {
            &self.raw[self.origin.len() + self.prefix.len()..]
        }
    }
}

/// Add the absolute URL to a Bearer challenge without `resource_metadata`, keeping
/// its other parameters. `None` if there is nothing to add.
fn complete_bearer(challenge: &str, absolute: &str) -> Option<String> {
    let (scheme, params) = challenge.split_once(' ').unwrap_or((challenge, ""));
    if !scheme.eq_ignore_ascii_case("Bearer") || params.contains("resource_metadata=") {
        return None;
    }
    let separator = if params.trim().is_empty() { " " } else { ", " };
    Some(format!("{}{separator}{absolute}", challenge.trim_end()))
}

/// Give gateway challenges an absolute `resource_metadata` (RFC 9728 section 5.1).
///
/// Runs once, at the router exit. MCP resources point to their own document, all
/// other paths to the root one. The relative value is made absolute on any path.
/// A Bearer challenge without the parameter is completed on the MCP and admin
/// paths, which the gateway answers itself. Elsewhere it was relayed from a
/// backend, whose authorization server is not ours, and stays untouched.
/// Without a valid public base no absolute URL exists and discovery answers 503,
/// so the challenge is left as built.
pub async fn absolute_resource_metadata(
    State(config): State<Arc<Config>>,
    request: Request,
    next: Next,
) -> Response {
    let path = request.uri().path();
    let resource = MCP_RESOURCE_PATHS.into_iter().find(|known| *known == path);
    let gateway_owned =
        resource.is_some() || (path.starts_with("/admin/") && !config.admin_routes_disabled);
    let mut response = next.run(request).await;
    if !matches!(
        response.status(),
        StatusCode::UNAUTHORIZED | StatusCode::FORBIDDEN
    ) {
        return response;
    }
    let Some(base) = PublicBase::from_config(&config) else {
        return response;
    };
    let relative = format!(r#"resource_metadata="{PROTECTED_RESOURCE}""#);
    let absolute = format!(
        r#"resource_metadata="{}""#,
        base.metadata_url(resource.unwrap_or(base.root_suffix()))
    );
    if let axum::http::header::Entry::Occupied(mut entry) =
        response.headers_mut().entry(WWW_AUTHENTICATE)
    {
        for value in entry.iter_mut() {
            let rewritten = value
                .to_str()
                .ok()
                .and_then(|challenge| {
                    if challenge.contains(&relative) {
                        Some(challenge.replace(&relative, &absolute))
                    } else if gateway_owned {
                        complete_bearer(challenge, &absolute)
                    } else {
                        None
                    }
                })
                .and_then(|challenge| HeaderValue::from_str(&challenge).ok());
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
    let base = PublicBase::require(&state.config)?;
    Ok(resource_document(&base, base.raw))
}

/// GET /.well-known/oauth-protected-resource/<mcp path>
///
/// RFC 9728 section 3.1. With a path prefix in the public base URL, the prefix
/// comes first. Alone, with the final slash of the setting if any, it names the
/// root document. The raw path is compared, so encoded variants are unknown.
pub async fn mcp_resource_metadata(
    State(state): State<AppState>,
    uri: Uri,
) -> Result<Json<Value>, StatusCode> {
    let base = PublicBase::require(&state.config)?;
    let path = uri
        .path()
        .strip_prefix(PROTECTED_RESOURCE)
        .and_then(|path| path.strip_prefix(base.prefix))
        .ok_or(StatusCode::NOT_FOUND)?;
    if path == base.root_suffix() {
        return Ok(resource_document(&base, base.raw));
    }
    if !MCP_RESOURCE_PATHS.contains(&path) {
        return Err(StatusCode::NOT_FOUND);
    }
    Ok(resource_document(&base, &base.url(path)))
}

fn resource_document(base: &PublicBase, resource: &str) -> Json<Value> {
    // RFC 9728: authorization_servers MUST point to where the client can discover
    // OAuth metadata via /.well-known/oauth-authorization-server.
    // We point to the gateway itself (not Keycloak) because:
    // 1. Gateway serves curated metadata with token_endpoint_auth_methods: ["none"] (public clients)
    // 2. Gateway proxies token/register endpoints (adding PKCE, Trusted Hosts bypass, etc.)
    // 3. Keycloak's metadata doesn't advertise "none" auth method, breaking public MCP clients
    let gateway_url = base.url("");

    debug!(resource = %resource, authorization_server = %gateway_url, "Serving protected resource metadata");

    Json(json!({
        "resource": resource,
        "authorization_servers": [gateway_url],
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

    let gateway_url = PublicBase::require(config)?.url("");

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

    let gateway_url = PublicBase::require(config)?.url("");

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
        let state = test_state(None, Some("https://localhost:8080"));
        let Json(meta) = protected_resource_metadata(State(state)).await.unwrap();
        assert_eq!(meta["resource"], "https://localhost:8080");
        assert!(meta["authorization_servers"].is_array());
        // authorization_servers points to the gateway itself
        assert_eq!(meta["authorization_servers"][0], "https://localhost:8080");
        assert!(meta["scopes_supported"].is_array());
        assert_eq!(meta["bearer_methods_supported"][0], "header");
    }

    #[test]
    fn regression_public_base_is_strictly_validated() {
        for (url, origin, prefix) in [
            ("https://gw.test", "https://gw.test", ""),
            ("https://gw.test:8080/", "https://gw.test:8080", ""),
            ("https://GW.test:443", "https://GW.test:443", ""),
            ("https://[::1]:8080", "https://[::1]:8080", ""),
            ("https://gw.test/api", "https://gw.test", "/api"),
            ("https://gw.test/a/b/", "https://gw.test", "/a/b"),
            ("https://gw.test/a%2Fb", "https://gw.test", "/a%2Fb"),
            ("https://gw.test/a%2fb/", "https://gw.test", "/a%2fb"),
        ] {
            let raw = url;
            let expected = PublicBase {
                raw,
                origin,
                prefix,
            };
            assert_eq!(PublicBase::parse(url), Some(expected), "{url}");
        }
        for url in [
            "",
            "gw.test",
            "/mcp",
            "https:gw.test",
            "https:/gw.test",
            "ftp://gw.test",
            "http://gw.test",
            "http://localhost:8080",
            "https://",
            "https:///",
            "https:///gw.test",
            "https:////gw.test",
            "https://:443",
            "https://gw.test:",
            "https://gw.test:port",
            "https://gw.test:99999",
            " https://gw.test",
            "https://gw.test ",
            "https://gw.te\nst",
            "https://gw%2etest",
            "https://gw.test\\api",
            "https://user:pw@gw.test",
            "https://@gw.test",
            "https://gw.test?a=b",
            "https://gw.test/?",
            "https://gw.test/api?a=b",
            "https://gw.test#a",
            "https://gw.test/#",
            "https://gw.test/\"x",
            "https://gw.test/a b",
            "https://gw.test/a/../b",
            "https://gw.test/%",
            "https://gw.test/%1",
            "https://gw.test/%ZZ",
            "https://gw.test/%1/a",
            "https://gw.test/%2F%ZZ/",
        ] {
            assert_eq!(PublicBase::parse(url), None, "{url}");
        }
    }

    #[test]
    fn regression_bearer_challenges_are_completed() {
        const URL: &str = r#"resource_metadata="https://gw.test/x""#;
        for (challenge, expected) in [
            ("Bearer", Some(format!("Bearer {URL}"))),
            (
                r#"bearer error="e", acr_values="2", max_age="300""#,
                Some(format!(
                    r#"bearer error="e", acr_values="2", max_age="300", {URL}"#
                )),
            ),
            (r#"Bearer resource_metadata="https://other.test""#, None),
            (r#"Basic realm="x""#, None),
            (r#"DPoP error="e""#, None),
        ] {
            assert_eq!(complete_bearer(challenge, URL), expected, "{challenge}");
        }
    }

    /// Outside the paths the gateway answers itself, only 401 and 403 challenges
    /// carrying its own relative value change.
    #[tokio::test]
    async fn regression_only_gateway_challenges_are_rewritten() {
        use tower::ServiceExt;
        const BUILT: &str = r#"Bearer error="insufficient_scope", resource_metadata="/.well-known/oauth-protected-resource", max_age="60""#;
        const BACKEND: &str = r#"Bearer realm="backend""#;
        let absolute = BUILT.replace("=\"/.well", "=\"https://gw.test/.well");
        for (status, built, expected) in [
            (StatusCode::UNAUTHORIZED, BUILT, absolute.as_str()),
            (StatusCode::FORBIDDEN, BUILT, absolute.as_str()),
            (StatusCode::OK, BUILT, BUILT),
            (StatusCode::UNAUTHORIZED, BACKEND, BACKEND),
        ] {
            let config = Arc::new(Config {
                gateway_external_url: Some("https://gw.test".into()),
                ..Config::default()
            });
            let response = axum::Router::new()
                .fallback(move || async move { (status, [(WWW_AUTHENTICATE, built)]) })
                .layer(axum::middleware::from_fn_with_state(
                    config,
                    absolute_resource_metadata,
                ))
                .oneshot(Request::new(axum::body::Body::empty()))
                .await
                .unwrap();
            assert_eq!(response.status(), status);
            assert_eq!(response.headers()[WWW_AUTHENTICATE], expected);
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
        let state = test_state(None, Some("https://localhost:8080"));
        let Json(meta) = authorization_server_metadata(State(state)).await.unwrap();
        assert_eq!(meta["token_endpoint"], "https://localhost:8080/oauth/token");
        assert_eq!(
            meta["registration_endpoint"],
            "https://localhost:8080/oauth/register"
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
