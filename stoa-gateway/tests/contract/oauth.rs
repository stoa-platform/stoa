//! Contract tests for OAuth discovery endpoints (RFC 9728, RFC 8414, OIDC).
//!
//! Snapshots lock the well-known metadata response shapes.

use axum::body::Body;
use axum::http::{HeaderMap, Request, StatusCode};
use insta::assert_json_snapshot;
use stoa_gateway::{config::Config, state::AppState};
use tower::ServiceExt;
use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};

use crate::common::TestApp;

#[tokio::test]
async fn test_oauth_protected_resource_shape() {
    let app = TestApp::new();
    let (status, body) = app.get("/.well-known/oauth-protected-resource").await;
    assert_eq!(status, axum::http::StatusCode::OK);
    let json: serde_json::Value = serde_json::from_str(&body).expect("valid JSON");
    assert_json_snapshot!("oauth-protected-resource", json);
}

#[tokio::test]
async fn test_oauth_authorization_server_shape() {
    let app = TestApp::new();
    let (status, body) = app.get("/.well-known/oauth-authorization-server").await;
    assert_eq!(status, axum::http::StatusCode::OK);
    let json: serde_json::Value = serde_json::from_str(&body).expect("valid JSON");
    assert_json_snapshot!("oauth-authorization-server", json);
}

#[tokio::test]
async fn test_openid_configuration_unavailable() {
    let app = TestApp::new();
    let (status, body) = app.get("/.well-known/openid-configuration").await;
    assert_eq!(status, axum::http::StatusCode::SERVICE_UNAVAILABLE);
    // OIDC returns plain text error when Keycloak URL is not configured
    insta::assert_snapshot!("openid-configuration-unavailable", body);
}

const BASIC: &str = "Basic Y2xpZW50OnNlY3JldA==";
// Verifier from RFC 7636 appendix B: 43 characters, the minimum allowed.
const PKCE_BODY: &str = "grant_type=authorization_code&client_id=public&code=abc\
    &code_verifier=dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";

fn relay_router(keycloak_url: Option<String>) -> axum::Router {
    stoa_gateway::build_router(AppState::new(Config {
        keycloak_url,
        ..Config::default()
    }))
}

/// POST a form through the full router. Every relay response must be uncacheable.
async fn post_form(
    router: &axum::Router,
    uri: &str,
    headers: &[(&str, &str)],
    body: impl Into<Body>,
) -> (StatusCode, HeaderMap, String) {
    let mut request =
        Request::post(uri).header("content-type", "application/x-www-form-urlencoded");
    for (name, value) in headers {
        request = request.header(*name, *value);
    }
    let request = request.body(body.into()).unwrap();
    let response = router.clone().oneshot(request).await.unwrap();
    let (parts, body) = response.into_parts();
    let context = format!("{uri} {headers:?} -> {}", parts.status);
    for (name, expected) in [("cache-control", "no-store"), ("pragma", "no-cache")] {
        let values: Vec<_> = parts.headers.get_all(name).iter().collect();
        assert_eq!(values, [expected], "{name} on {context}");
    }
    let body = axum::body::to_bytes(body, 1_048_576).await.unwrap();
    let body = String::from_utf8_lossy(&body).into_owned();
    (parts.status, parts.headers, body)
}

#[tokio::test]
async fn regression_oauth_token_proxy_credentials_and_cache() {
    let assertion_body = "client_id=app&client_assertion=a.b.c&client_assertion_type=\
        urn%3Aietf%3Aparams%3Aoauth%3Aclient-assertion-type%3Ajwt-bearer";

    for (uri, upstream_path) in [
        ("/oauth/token", "/realms/stoa/protocol/openid-connect/token"),
        (
            "/oauth/par",
            "/realms/stoa/protocol/openid-connect/ext/par/request",
        ),
    ] {
        let idp = MockServer::start().await;
        let router = relay_router(Some(idp.uri()));

        // 200: credentials reach the provider unchanged; upstream cache policy is overridden.
        let ok = ResponseTemplate::new(200)
            .insert_header("cache-control", "public, max-age=60")
            .set_body_string("{}");
        Mock::given(any()).respond_with(ok).mount(&idp).await;
        for (authorization, body) in [
            (Some(BASIC), "grant_type=client_credentials"),
            (Some("bAsIc Y2xpZW50OnNlY3JldA=="), "client_id=client"),
            (Some(BASIC), "client_id=client&client_secret="),
            (None, PKCE_BODY),
            (None, "client_id=client&client_secret=s3cret"),
            (None, assertion_body),
            // Parameters without a value count as omitted, on both endpoints.
            (
                None,
                "client_id=public&client_assertion=&client_assertion_type=",
            ),
        ] {
            let headers: Vec<_> = authorization
                .map(|v| ("authorization", v))
                .into_iter()
                .collect();
            let (status, _, _) = post_form(&router, uri, &headers, body).await;
            assert_eq!(status, StatusCode::OK, "{uri} {body}");
            let sent = idp.received_requests().await.unwrap().pop().unwrap();
            assert_eq!(sent.url.path(), upstream_path);
            assert_eq!(sent.body, body.as_bytes());
            let relayed: Vec<_> = sent.headers.get_all("authorization").iter().collect();
            assert_eq!(relayed, authorization.as_slice(), "{uri} {body}");
        }

        // 400: refused locally, never forwarded.
        idp.reset().await;
        let basic = ("authorization", BASIC);
        for (headers, body) in [
            (vec![basic, basic], PKCE_BODY),
            (vec![("authorization", "Basic YTpi, Basic YTpi")], PKCE_BODY),
            (vec![basic, ("authorization", "Bearer token")], PKCE_BODY),
            (vec![("authorization", "Bearer token")], PKCE_BODY),
            (vec![("authorization", "DPoP token")], PKCE_BODY),
            (vec![("authorization", "Basic")], PKCE_BODY),
            (vec![("authorization", "")], PKCE_BODY),
            (vec![("authorization", "Basic \u{e9}")], PKCE_BODY),
            (vec![basic], "client_secret=s3cret"),
            (vec![basic], "client%5Fsecret=s3cret"),
            (vec![basic], "client_secret=&client_secret=s3cret"),
            (vec![basic], "client_assertion=a.b.c"),
            (vec![basic], "client_assertion_type=any"),
            (vec![basic], assertion_body),
            (vec![("dpop", "proof")], PKCE_BODY),
            (vec![("dpop", "")], PKCE_BODY),
            (vec![basic, ("dpop", "proof")], "client_id=client"),
        ] {
            let (status, _, response) = post_form(&router, uri, &headers, body).await;
            assert_eq!(status, StatusCode::BAD_REQUEST, "{uri} {headers:?} {body}");
            let json: serde_json::Value = serde_json::from_str(&response).unwrap();
            assert_eq!(json["error"], "invalid_request", "{uri} {headers:?} {body}");
            assert!(json["error_description"].is_string());
        }
        let oversized = vec![b'a'; 3 * 1024 * 1024];
        let (status, _, _) = post_form(&router, uri, &[], oversized.clone()).await;
        assert_eq!(status, StatusCode::PAYLOAD_TOO_LARGE);
        // Forbidden headers win over the body size.
        for headers in [
            vec![("dpop", "proof")],
            vec![basic, basic],
            vec![("authorization", "Bearer token")],
        ] {
            let (status, _, response) = post_form(&router, uri, &headers, oversized.clone()).await;
            assert_eq!(status, StatusCode::BAD_REQUEST, "{uri} {headers:?}");
            assert!(response.contains("invalid_request"), "{uri} {headers:?}");
        }
        assert!(idp.received_requests().await.unwrap().is_empty());

        // 400, 401 and 503 from the provider are relayed, with every challenge.
        for code in [400, 401, 503] {
            idp.reset().await;
            let refusal = ResponseTemplate::new(code)
                .append_header("www-authenticate", "Basic realm=\"stoa\"")
                .append_header("www-authenticate", "Other realm=\"stoa\"")
                .set_body_string("upstream");
            Mock::given(any()).respond_with(refusal).mount(&idp).await;
            let (status, headers, body) =
                post_form(&router, uri, &[basic], "grant_type=client_credentials").await;
            assert_eq!(status.as_u16(), code);
            assert_eq!(body, "upstream");
            let challenges: Vec<_> = headers.get_all("www-authenticate").iter().collect();
            assert_eq!(challenges, ["Basic realm=\"stoa\"", "Other realm=\"stoa\""]);
        }

        // 503: local failure when no identity provider is configured.
        let (status, _, _) = post_form(&relay_router(None), uri, &[], PKCE_BODY).await;
        assert_eq!(status, StatusCode::SERVICE_UNAVAILABLE);
    }

    // The existing assertion format check stays in place, and is not cacheable either.
    let body = "client_assertion=a.b.c&client_assertion_type=wrong";
    let (status, _, body) = post_form(&relay_router(None), "/oauth/token", &[], body).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert!(body.contains("invalid_client"));
}

/// Responses produced before the handlers run must not be cacheable either.
#[tokio::test]
async fn regression_oauth_relay_early_rejections_are_not_cacheable() {
    let state = AppState::new(Config::default());
    let monitor = state.memory_monitor.clone();
    let overloaded = stoa_gateway::build_router(state);
    monitor.observe(monitor.threshold_bytes());

    let peer = std::net::SocketAddr::from(([192, 0, 2, 1], 4000));
    let blocked = stoa_gateway::build_router(AppState::new(Config {
        ip_blocklist: peer.ip().to_string(),
        ..Config::default()
    }))
    .layer(axum::Extension(axum::extract::ConnectInfo(peer)));

    for uri in ["/oauth/token", "/oauth/par"] {
        let (status, _, _) = post_form(&overloaded, uri, &[], PKCE_BODY).await;
        assert_eq!(status, StatusCode::SERVICE_UNAVAILABLE);
        let (status, _, _) = post_form(&blocked, uri, &[], PKCE_BODY).await;
        assert_eq!(status, StatusCode::FORBIDDEN);
    }

    // The policy is limited to the relay endpoints.
    let request = Request::get("/mcp").body(Body::empty()).unwrap();
    let response = blocked.oneshot(request).await.unwrap();
    assert_eq!(response.status(), StatusCode::FORBIDDEN);
    assert!(!response.headers().contains_key("cache-control"));
}

/// Error snapshots must not retain the credentials sent to the relay endpoints.
#[tokio::test]
async fn regression_oauth_relay_snapshots_hold_no_credentials() {
    let state = AppState::new(Config {
        snapshot_enabled: true,
        ..Config::default()
    });
    let snapshots = state.snapshot_store.clone();
    let router = stoa_gateway::build_router(state);

    for uri in ["/oauth/token", "/oauth/par"] {
        for (id, body) in [
            ("secret", "client_id=app&client_secret=s3cret"),
            (
                "assertion",
                "client_id=app&client_assertion=s3cret-value&client_assertion_type=\
                    urn%3Aietf%3Aparams%3Aoauth%3Aclient-assertion-type%3Ajwt-bearer",
            ),
        ] {
            let id = format!("{uri}-{id}");
            let (status, _, _) = post_form(&router, uri, &[("x-request-id", &id)], body).await;
            assert_eq!(status, StatusCode::SERVICE_UNAVAILABLE);
            let snapshot = snapshots.get(&id).expect("5xx snapshot recorded");
            assert_eq!(snapshot.path, uri);
            assert_eq!(snapshot.request_body_excerpt, None);
            assert_eq!(snapshot.response_body_excerpt, None);
        }
    }
}
