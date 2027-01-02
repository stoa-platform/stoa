//! OAuth Discovery Endpoints
//!
//! - GET /.well-known/oauth-protected-resource (RFC 9728)
//! - GET /.well-known/oauth-authorization-server (RFC 8414): always 404
//! - GET /.well-known/openid-configuration (OIDC Discovery): always 404
//!
//! The gateway is a protected resource, not an authorization server. Clients
//! read the authorization server metadata from the canonical issuer.

use axum::{extract::State, http::StatusCode, Json};
use serde_json::{json, Value};
use tracing::{debug, warn};

use crate::state::AppState;

/// GET /.well-known/oauth-protected-resource
///
/// RFC 9728: tells clients (e.g. Claude.ai) where to authenticate.
/// `authorization_servers` holds the issuer used to validate `iss`.
/// Returns 503 without a document when no issuer is configured.
pub async fn protected_resource_metadata(
    State(state): State<AppState>,
) -> Result<Json<Value>, StatusCode> {
    let config = &state.config;

    let Some(issuer) = config.keycloak_issuer_url() else {
        warn!("Keycloak URL not configured, cannot serve protected resource metadata");
        return Err(StatusCode::SERVICE_UNAVAILABLE);
    };
    let gateway_url = config
        .gateway_external_url
        .as_deref()
        .unwrap_or("http://localhost:8080");

    debug!(resource = %gateway_url, authorization_server = %issuer, "Serving protected resource metadata");

    Ok(Json(json!({
        "resource": gateway_url,
        "authorization_servers": [issuer],
        "scopes_supported": [
            "openid",
            "profile",
            "email",
            "stoa:read",
            "stoa:write",
            "stoa:admin"
        ],
        "bearer_methods_supported": ["header"]
    })))
}

/// GET /.well-known/oauth-authorization-server
///
/// RFC 8414 section 3.3: metadata served here would need the gateway root as
/// its `issuer`, which never matches the token issuer. The explicit route keeps
/// the request away from the dynamic proxy fallback.
pub async fn authorization_server_metadata() -> StatusCode {
    StatusCode::NOT_FOUND
}

/// GET /.well-known/openid-configuration
///
/// Returns 404 for the same reason as [`authorization_server_metadata`].
pub async fn openid_configuration() -> StatusCode {
    StatusCode::NOT_FOUND
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;

    fn test_state(keycloak_url: Option<&str>) -> AppState {
        AppState::new(Config {
            keycloak_url: keycloak_url.map(str::to_string),
            ..Config::default()
        })
    }

    #[tokio::test]
    async fn test_protected_resource_metadata_default_resource() {
        let state = test_state(Some("https://auth.example.com"));
        let Json(meta) = protected_resource_metadata(State(state)).await.unwrap();
        assert_eq!(meta["resource"], "http://localhost:8080");
        assert_eq!(
            meta["authorization_servers"],
            json!(["https://auth.example.com/realms/stoa"])
        );
        assert!(meta["scopes_supported"].is_array());
        assert_eq!(meta["bearer_methods_supported"][0], "header");
    }

    #[tokio::test]
    async fn test_protected_resource_metadata_without_issuer_returns_503() {
        let result = protected_resource_metadata(State(test_state(None))).await;
        assert_eq!(result.unwrap_err(), StatusCode::SERVICE_UNAVAILABLE);
    }

    #[tokio::test]
    async fn test_authorization_server_documents_return_404() {
        assert_eq!(authorization_server_metadata().await, StatusCode::NOT_FOUND);
        assert_eq!(openid_configuration().await, StatusCode::NOT_FOUND);
    }
}
