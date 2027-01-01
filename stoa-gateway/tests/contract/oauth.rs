//! Contract tests for OAuth discovery endpoints (RFC 9728, RFC 8414, OIDC).
//!
//! The protected resource metadata names the canonical issuer. The gateway is
//! not an authorization server, so it serves no authorization server metadata.

use axum::http::StatusCode;
use insta::assert_json_snapshot;
use stoa_gateway::config::Config;

use crate::common::TestApp;

const PROTECTED_RESOURCE: &str = "/.well-known/oauth-protected-resource";
const AUTHORIZATION_SERVER_DOCUMENTS: [&str; 2] = [
    "/.well-known/oauth-authorization-server",
    "/.well-known/openid-configuration",
];

fn app(keycloak_url: Option<&str>, internal_url: Option<&str>) -> TestApp {
    TestApp::with_config(Config {
        keycloak_url: keycloak_url.map(str::to_string),
        keycloak_internal_url: internal_url.map(str::to_string),
        keycloak_realm: Some("test-realm".to_string()),
        gateway_external_url: Some("https://mcp.example.com".to_string()),
        ..Config::default()
    })
}

#[tokio::test]
async fn test_oauth_protected_resource_shape() {
    let (status, body) = app(Some("https://auth.example.com"), None)
        .get(PROTECTED_RESOURCE)
        .await;
    assert_eq!(status, StatusCode::OK);
    let json: serde_json::Value = serde_json::from_str(&body).expect("valid JSON");
    assert_json_snapshot!("oauth-protected-resource", json);
}

/// The advertised authorization server must be the issuer clients will find in
/// its metadata (RFC 8414 section 3.3, RFC 9728 section 2).
#[tokio::test]
async fn regression_oauth_discovery_issuer_consistency() {
    let internal = Some("http://keycloak.internal:8080");
    let plain = Some("https://auth.example.com/realms/test-realm");
    let with_path = Some("https://example.com/auth/realms/test-realm");
    let cases = [
        ("plain", Some("https://auth.example.com"), None, plain),
        ("path", Some("https://example.com/auth"), None, with_path),
        ("slash", Some("https://example.com/auth/"), None, with_path),
        (
            "internal",
            Some("https://auth.example.com"),
            internal,
            plain,
        ),
        ("unset", None, None, None),
        ("blank", Some("  "), None, None),
        ("internal only", None, internal, None),
    ];

    for (name, keycloak_url, internal_url, issuer) in cases {
        let app = app(keycloak_url, internal_url);
        let (status, body) = app.get(PROTECTED_RESOURCE).await;
        if let Some(issuer) = issuer {
            assert_eq!(status, StatusCode::OK, "{name}");
            let json: serde_json::Value = serde_json::from_str(&body).expect("valid JSON");
            assert_eq!(json["resource"], "https://mcp.example.com", "{name}");
            assert_eq!(
                json["authorization_servers"],
                serde_json::json!([issuer]),
                "{name}"
            );
        } else {
            assert_eq!(status, StatusCode::SERVICE_UNAVAILABLE, "{name}");
            assert!(body.is_empty(), "{name}: partial document {body}");
        }
        assert!(!body.contains("keycloak.internal"), "{name}: {body}");

        for path in AUTHORIZATION_SERVER_DOCUMENTS {
            let (status, body) = app.get(path).await;
            assert_eq!(status, StatusCode::NOT_FOUND, "{name}: {path}");
            assert!(body.is_empty(), "{name}: {path} returned {body}");
        }
    }
}
