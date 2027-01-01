//! Contract tests for OAuth discovery endpoints (RFC 9728, RFC 8414, OIDC).
//!
//! Snapshots lock the well-known metadata response shapes.

use insta::assert_json_snapshot;

use crate::common::TestApp;
use stoa_gateway::config::Config;

fn public_app() -> TestApp {
    TestApp::with_config(Config {
        gateway_external_url: Some("https://localhost:8080".into()),
        ..Config::default()
    })
}

#[tokio::test]
async fn test_oauth_protected_resource_shape() {
    let app = public_app();
    let (status, body) = app.get("/.well-known/oauth-protected-resource").await;
    assert_eq!(status, axum::http::StatusCode::OK);
    let json: serde_json::Value = serde_json::from_str(&body).expect("valid JSON");
    assert_json_snapshot!("oauth-protected-resource", json);
}

/// The per-resource document has the root shape and differs only by `resource`.
#[tokio::test]
async fn test_oauth_mcp_resource_shape() {
    let app = public_app();
    let (_, root) = app.get("/.well-known/oauth-protected-resource").await;
    let mut expected: serde_json::Value = serde_json::from_str(&root).expect("valid JSON");
    expected["resource"] = "https://localhost:8080/mcp".into();
    let (status, body) = app.get("/.well-known/oauth-protected-resource/mcp").await;
    assert_eq!(status, axum::http::StatusCode::OK);
    let json: serde_json::Value = serde_json::from_str(&body).expect("valid JSON");
    assert_eq!(json, expected);
}

#[tokio::test]
async fn test_oauth_authorization_server_shape() {
    let app = public_app();
    let (status, body) = app.get("/.well-known/oauth-authorization-server").await;
    assert_eq!(status, axum::http::StatusCode::OK);
    let json: serde_json::Value = serde_json::from_str(&body).expect("valid JSON");
    assert_json_snapshot!("oauth-authorization-server", json);
}

#[tokio::test]
async fn test_openid_configuration_unavailable() {
    let app = public_app();
    let (status, body) = app.get("/.well-known/openid-configuration").await;
    assert_eq!(status, axum::http::StatusCode::SERVICE_UNAVAILABLE);
    // OIDC returns plain text error when Keycloak URL is not configured
    insta::assert_snapshot!("openid-configuration-unavailable", body);
}
