//! Integration tests for UAC contract admin endpoints + REST/MCP binders.

use axum::http::StatusCode;
use axum::Router;
use serde_json::Value;
use tower::ServiceExt;

use crate::config::Config;
use crate::handlers::admin::test_helpers::{
    auth_json_req, auth_req, build_full_admin_router, create_test_state,
};
use crate::state::AppState;

fn existing(
    mut request: axum::http::Request<axum::body::Body>,
) -> axum::http::Request<axum::body::Body> {
    request
        .headers_mut()
        .insert("if-match", "*".parse().unwrap());
    request
}

fn sample_contract_json() -> serde_json::Value {
    serde_json::json!({
        "name": "payment-api",
        "version": "1.0.0",
        "tenant_id": "acme",
        "classification": "H",
        "endpoints": [{
            "path": "/payments/{id}",
            "methods": ["GET", "POST"],
            "backend_url": "https://backend.acme.com/v1/payments"
        }],
        "status": "draft"
    })
}

#[tokio::test]
async fn test_contract_upsert_create() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    let response = app
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::CREATED);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["key"], "acme:payment-api");
    assert_eq!(data["status"], "ok");
}

#[tokio::test]
async fn test_contract_upsert_update() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    // Create
    let _ = app
        .clone()
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();

    // Update (same name+tenant = update)
    let response = app
        .oneshot(existing(auth_json_req(
            "POST",
            "/contracts",
            sample_contract_json(),
        )))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
}

#[tokio::test]
async fn test_contract_list_empty() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    let response = app.oneshot(auth_req("GET", "/contracts")).await.unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: Vec<serde_json::Value> = serde_json::from_slice(&body).unwrap();
    assert!(data.is_empty());
}

#[tokio::test]
async fn test_contract_get_by_key() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    // Create
    let _ = app
        .clone()
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();

    // Get by key
    let response = app
        .oneshot(auth_req("GET", "/contracts/acme:payment-api"))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["name"], "payment-api");
    assert_eq!(data["tenant_id"], "acme");
    assert_eq!(data["classification"], "H");
}

#[tokio::test]
async fn test_contract_get_not_found() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    let response = app
        .oneshot(auth_req("GET", "/contracts/nope:nada"))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::NOT_FOUND);
}

#[tokio::test]
async fn test_contract_delete() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    // Create
    let _ = app
        .clone()
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();

    // Delete
    let response = app
        .clone()
        .oneshot(existing(auth_req("DELETE", "/contracts/acme:payment-api")))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["status"], "deleted");

    // Verify gone
    let response = app
        .oneshot(auth_req("GET", "/contracts/acme:payment-api"))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::NOT_FOUND);
}

#[tokio::test]
async fn test_contract_delete_not_found() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    let response = app
        .oneshot(auth_req("DELETE", "/contracts/unknown:key"))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::NOT_FOUND);
}

#[tokio::test]
async fn test_contract_validation_error() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    // Contract with empty name
    let invalid = serde_json::json!({
        "name": "",
        "version": "1.0.0",
        "tenant_id": "acme",
        "classification": "H",
        "endpoints": [],
        "status": "draft"
    });

    let response = app
        .oneshot(auth_json_req("POST", "/contracts", invalid))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["status"], "error");
    assert!(data["errors"].is_array());
}

#[tokio::test]
async fn test_contract_policies_auto_refreshed() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state);

    let vvh_contract = serde_json::json!({
        "name": "critical-api",
        "version": "1.0.0",
        "tenant_id": "acme",
        "classification": "VVH",
        "endpoints": [{
            "path": "/critical",
            "methods": ["POST"],
            "backend_url": "https://backend.acme.com/critical"
        }],
        "status": "draft"
    });

    let _ = app
        .clone()
        .oneshot(auth_json_req("POST", "/contracts", vvh_contract))
        .await
        .unwrap();

    let response = app
        .oneshot(auth_req("GET", "/contracts/acme:critical-api"))
        .await
        .unwrap();

    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    let policies = data["required_policies"].as_array().unwrap();
    assert!(policies.contains(&serde_json::json!("mtls")));
    assert!(policies.contains(&serde_json::json!("audit-logging")));
}

// =============================================================================
// Conditional writes (ETag, If-Match, If-None-Match)
// =============================================================================

const KEY: &str = "acme:payment-api";

/// The sample contract at another version, with a second endpoint.
fn contract_version(version: &str) -> Value {
    let mut contract = sample_contract_json();
    contract["version"] = version.into();
    let mut endpoint = contract["endpoints"][0].clone();
    endpoint["path"] = "/refunds".into();
    contract["endpoints"].as_array_mut().unwrap().push(endpoint);
    contract
}

/// Send one request. `POST` publishes `body`; other methods target `key`.
async fn send(
    app: &Router,
    (method, key): (&str, &str),
    body: Option<Value>,
    condition: Option<(&'static str, &str)>,
) -> (StatusCode, Option<String>) {
    let mut request = match body {
        Some(body) => auth_json_req(method, "/contracts", body),
        None => auth_req(method, &format!("/contracts/{key}")),
    };
    if let Some((name, value)) = condition {
        let headers = request.headers_mut();
        headers.insert(name, value.parse().unwrap());
    }
    let response = app.clone().oneshot(request).await.unwrap();
    let etag = response.headers().get("etag");
    let etag = etag.map(|tag| tag.to_str().unwrap().to_string());
    (response.status(), etag)
}

#[tokio::test]
async fn regression_stale_contract_writes_are_refused_without_side_effects() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());
    let (post, delete, get) = (("POST", KEY), ("DELETE", KEY), ("GET", KEY));
    let original = Some(sample_contract_json());

    let create = Some(("if-none-match", "*"));
    let (status, first) = send(&app, post, original.clone(), create).await;
    let first = first.expect("a created contract has an entity tag");
    assert_eq!(status, StatusCode::CREATED);
    assert!(first.starts_with('"') && first.ends_with('"'), "{first}");
    assert_eq!(send(&app, get, None, None).await.1, Some(first.clone()));

    // Every write changes the tag, even with the same content.
    let (status, current) = send(&app, post, original, Some(("if-match", &first))).await;
    let current = current.expect("an updated contract has an entity tag");
    assert_eq!(status, StatusCode::OK);
    assert_ne!(current, first);

    let weak = format!("W/{current}");
    for (request, condition) in [
        (post, ("if-none-match", "*")),
        (post, ("if-none-match", weak.as_str())),
        (post, ("if-match", first.as_str())),
        (post, ("if-match", weak.as_str())),
        (post, ("if-match", "")),
        (delete, ("if-match", first.as_str())),
    ] {
        let body = (request == post).then(|| contract_version("2.0.0"));
        let refused = send(&app, request, body, Some(condition)).await;
        let expected = if condition == ("if-none-match", weak.as_str()) {
            (StatusCode::PRECONDITION_REQUIRED, None)
        } else {
            (StatusCode::PRECONDITION_FAILED, None)
        };
        assert_eq!(refused, expected, "{request:?} {condition:?}");
        let served = state.contract_registry.get(KEY).unwrap();
        assert_eq!(served.version, "1.0.0");
        assert_eq!(state.route_registry.count(), 1);
        assert_eq!(state.tool_registry.count(), 1);
        assert_eq!(send(&app, get, None, None).await.1, Some(current.clone()));
    }

    // A list matches when it names the current tag.
    let list = format!("{first}, {current}");
    let (status, _) = send(&app, delete, None, Some(("if-match", &list))).await;
    assert_eq!(status, StatusCode::OK);

    // An update cannot bring back a deleted contract, and a new one gets a new tag.
    let update = Some(contract_version("2.0.0"));
    let (status, _) = send(&app, post, update.clone(), Some(("if-match", &current))).await;
    assert_eq!(status, StatusCode::PRECONDITION_FAILED);
    assert_eq!(state.contract_registry.count(), 0);
    let recreated = send(&app, post, update, create).await.1.unwrap();
    assert!(recreated != first && recreated != current);
}

#[tokio::test]
async fn regression_one_of_two_concurrent_contract_writes_wins() {
    // Saving the snapshot suspends a write between its comparison and its commit.
    let dir = tempfile::tempdir().unwrap();
    let config = Config {
        admin_api_token: Some("secret".into()),
        contract_state_path: Some(dir.path().join("contracts.json")),
        ..Default::default()
    };
    let state = AppState::new(config.clone());
    let app = build_full_admin_router(state.clone());
    let (post, delete) = (("POST", KEY), ("DELETE", KEY));

    let race = |condition: (&'static str, String)| {
        let app = &app;
        async move {
            let condition = Some((condition.0, condition.1.as_str()));
            let (a, b) = tokio::join!(
                send(app, post, Some(contract_version("2.0.0")), condition),
                send(app, post, Some(contract_version("3.0.0")), condition),
            );
            let lost = StatusCode::PRECONDITION_FAILED;
            assert!((a.0 == lost) != (b.0 == lost), "{} and {}", a.0, b.0);
            let (version, winner) = if b.0 == lost {
                ("2.0.0", a)
            } else {
                ("3.0.0", b)
            };
            assert!(winner.0.is_success());
            (version, winner.1.unwrap())
        }
    };
    let (_, first) = race(("if-none-match", "*".into())).await;
    let (version, _) = race(("if-match", first.clone())).await;
    assert_eq!(state.contract_registry.get(KEY).unwrap().version, version);

    // The restored contract is the first write of a new process. Its tag still differs.
    let restored = AppState::new(config);
    super::restore_contracts(&restored).await.unwrap();
    let app = build_full_admin_router(restored);
    let (status, _) = send(&app, delete, None, Some(("if-match", &first))).await;
    assert_eq!(status, StatusCode::PRECONDITION_FAILED);
}

// =============================================================================
// REST Binder integration tests (CAB-1299 PR3)
// =============================================================================

#[tokio::test]
async fn test_contract_upsert_generates_routes() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());

    let response = app
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::CREATED);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["routes_generated"], 1); // 1 endpoint in sample_contract_json
    assert_eq!(data["tools_generated"], 1);

    // Verify route is in the route registry
    assert_eq!(state.route_registry.count(), 1);
    let route = state.route_registry.get("uac:acme:payment-api:0");
    assert!(route.is_some());
    let route = route.unwrap();
    assert_eq!(route.path_prefix, "/apis/acme/payment-api/payments/{id}");
    assert_eq!(route.contract_key.as_deref(), Some("acme:payment-api"));

    // Verify MCP tool is in the tool registry (no operation_id → fallback name)
    assert_eq!(state.tool_registry.count(), 1);
    assert!(state
        .tool_registry
        .exists("uac:acme:payment-api:payment-api-0"));
}

#[tokio::test]
async fn test_contract_delete_cascades_routes() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());

    // Create contract → generates route
    let _ = app
        .clone()
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();
    assert_eq!(state.route_registry.count(), 1);

    // Delete contract → cascades route removal
    let response = app
        .oneshot(existing(auth_req("DELETE", "/contracts/acme:payment-api")))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["routes_removed"], 1);
    assert_eq!(data["tools_removed"], 1);
    assert_eq!(state.route_registry.count(), 0);
    assert_eq!(state.tool_registry.count(), 0);
}

#[tokio::test]
async fn test_contract_re_upsert_replaces_routes() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());

    // Create with 1 endpoint
    let _ = app
        .clone()
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();
    assert_eq!(state.route_registry.count(), 1);

    // Re-upsert with 2 endpoints
    let two_endpoints = serde_json::json!({
        "name": "payment-api",
        "version": "2.0.0",
        "tenant_id": "acme",
        "classification": "H",
        "endpoints": [
            {
                "path": "/payments",
                "methods": ["GET", "POST"],
                "backend_url": "https://backend.acme.com/v2/payments"
            },
            {
                "path": "/payments/{id}",
                "methods": ["GET", "DELETE"],
                "backend_url": "https://backend.acme.com/v2/payments"
            }
        ],
        "status": "published"
    });

    let response = app
        .oneshot(existing(auth_json_req("POST", "/contracts", two_endpoints)))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["routes_generated"], 2);

    // Old route should be gone, 2 new routes present
    assert_eq!(state.route_registry.count(), 2);
}

#[tokio::test]
async fn test_contract_routes_have_classification() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());

    let vh_contract = serde_json::json!({
        "name": "sensitive-api",
        "version": "1.0.0",
        "tenant_id": "acme",
        "classification": "VH",
        "endpoints": [{
            "path": "/data",
            "methods": ["GET"],
            "backend_url": "https://backend.acme.com/data"
        }],
        "status": "draft"
    });

    let _ = app
        .oneshot(auth_json_req("POST", "/contracts", vh_contract))
        .await
        .unwrap();

    let route = state
        .route_registry
        .get("uac:acme:sensitive-api:0")
        .unwrap();
    assert_eq!(route.classification, Some(crate::uac::Classification::VH));
}

#[tokio::test]
async fn test_regression_cab_2777_bound_tool_refuses_invalid_backend() {
    use super::{ContractBinders, RealBinders};
    use crate::mcp::tools::{dynamic_tool::tests::ctx_for_tenant, ToolError};

    let state = create_test_state(None);
    let mut contract: crate::uac::UacContractSpec =
        serde_json::from_value(sample_contract_json()).unwrap();
    contract.endpoints[0].backend_url = "file:///blocked".into();
    RealBinders::from_state(&state)
        .bind_mcp(&contract)
        .await
        .unwrap();
    let name = &state.tool_registry.list(Some(&contract.tenant_id))[0].name;
    let tool = state
        .tool_registry
        .get_for_tenant(name, &contract.tenant_id)
        .unwrap();
    let ctx = ctx_for_tenant(&contract.tenant_id);
    let result = tool.execute(serde_json::json!({}), &ctx).await;
    assert!(
        matches!(result, Err(ToolError::ExecutionFailed(msg)) if msg == "Upstream destination blocked")
    );
}

#[tokio::test]
async fn test_contract_upsert_generates_mcp_tools() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());

    let contract = serde_json::json!({
        "name": "orders",
        "version": "1.0.0",
        "tenant_id": "acme",
        "classification": "H",
        "endpoints": [
            {
                "path": "/orders",
                "methods": ["GET"],
                "backend_url": "https://backend.acme.com/orders",
                "operation_id": "list_orders"
            },
            {
                "path": "/orders",
                "methods": ["POST"],
                "backend_url": "https://backend.acme.com/orders",
                "operation_id": "create_order"
            }
        ],
        "status": "published"
    });

    let response = app
        .oneshot(auth_json_req("POST", "/contracts", contract))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::CREATED);
    let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
        .await
        .unwrap();
    let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(data["tools_generated"], 2);

    // Both tools registered
    assert_eq!(state.tool_registry.count(), 2);
    assert!(state.tool_registry.exists("uac:acme:orders:list_orders"));
    assert!(state.tool_registry.exists("uac:acme:orders:create_order"));
}

#[tokio::test]
async fn test_contract_delete_cascades_tools() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());

    // Create contract → generates tools
    let _ = app
        .clone()
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();
    assert_eq!(state.tool_registry.count(), 1);

    // Delete contract → cascades tool removal
    let response = app
        .oneshot(existing(auth_req("DELETE", "/contracts/acme:payment-api")))
        .await
        .unwrap();

    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(state.tool_registry.count(), 0);
}

#[tokio::test]
async fn test_mcp_tools_visible_via_list() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());

    let _ = app
        .oneshot(auth_json_req("POST", "/contracts", sample_contract_json()))
        .await
        .unwrap();

    // Tool should be visible in tool registry
    let tools = state.tool_registry.list(Some("acme"));
    assert_eq!(tools.len(), 1);
    assert_eq!(tools[0].name, "uac:acme:payment-api:payment-api-0");
    assert_eq!(tools[0].tenant_id.as_deref(), Some("acme"));
}

// =============================================================================
// GW-1 P1-1 / P1-2 / P2-2: transactional invariants
// =============================================================================
//
// These tests exercise `perform_upsert` / `perform_delete` with mock
// binders so we can inject failures — the concrete `RestBinder` /
// `McpBinder` cannot currently fail, but the trait signature allows it
// and the transactional path must be correct *by construction*.

mod transactional {
    use std::sync::Arc;

    use async_trait::async_trait;
    use axum::http::{header::IF_MATCH, HeaderMap, StatusCode};
    use axum::response::{IntoResponse, Response};
    use serde_json::{json, Value};

    use crate::handlers::admin::contracts::{self, ContractBinders};
    use crate::uac::registry::ContractRegistry;
    use crate::uac::schema::{ContractPolicy, ContractStatus, UacContractSpec, UacEndpoint};

    /// Publish without preconditions.
    async fn perform_upsert(
        registry: Arc<ContractRegistry>,
        binders: &dyn ContractBinders,
        llm_enabled: bool,
        contract: UacContractSpec,
    ) -> Response {
        let none = HeaderMap::new();
        contracts::perform_upsert(registry, binders, llm_enabled, false, &none, contract).await
    }

    /// Delete without preconditions.
    async fn perform_delete(
        registry: Arc<ContractRegistry>,
        binders: &dyn ContractBinders,
        key: String,
    ) -> Response {
        contracts::perform_delete(registry, binders, false, &HeaderMap::new(), key).await
    }

    /// Mock binder with per-method outcomes; remembers calls for assertions.
    struct MockBinders {
        rest_bind: Result<usize, String>,
        mcp_bind: Result<usize, String>,
        rest_unbind: Result<usize, String>,
        mcp_unbind: Result<usize, String>,
        calls: Arc<Mutex<Vec<&'static str>>>,
    }

    use std::sync::Mutex;

    impl MockBinders {
        fn happy(rest_n: usize, mcp_n: usize) -> Self {
            Self {
                rest_bind: Ok(rest_n),
                mcp_bind: Ok(mcp_n),
                rest_unbind: Ok(rest_n),
                mcp_unbind: Ok(mcp_n),
                calls: Arc::new(Mutex::new(vec![])),
            }
        }
        fn record(&self, what: &'static str) {
            self.calls.lock().unwrap().push(what);
        }
        fn call_log(&self) -> Vec<&'static str> {
            self.calls.lock().unwrap().clone()
        }
    }

    #[async_trait]
    impl ContractBinders for MockBinders {
        async fn bind_rest(&self, _: &UacContractSpec) -> Result<usize, String> {
            self.record("bind_rest");
            self.rest_bind.clone()
        }
        async fn bind_mcp(&self, _: &UacContractSpec) -> Result<usize, String> {
            self.record("bind_mcp");
            self.mcp_bind.clone()
        }
        async fn unbind_rest(&self, _: &str) -> Result<usize, String> {
            self.record("unbind_rest");
            self.rest_unbind.clone()
        }
        async fn unbind_mcp(&self, _: &str) -> Result<usize, String> {
            self.record("unbind_mcp");
            self.mcp_unbind.clone()
        }
    }

    fn valid_contract(name: &str, tenant: &str) -> UacContractSpec {
        let mut spec = UacContractSpec::new(name, tenant);
        spec.status = ContractStatus::Published;
        spec.endpoints = vec![UacEndpoint {
            path: "/tx".to_string(),
            methods: vec!["GET".to_string()],
            backend_url: "https://backend.test".to_string(),
            method: None,
            description: None,
            operation_id: Some("tx".to_string()),
            input_schema: None,
            output_schema: None,
            llm: None,
        }];
        spec
    }

    async fn read_body_json(resp: axum::response::Response) -> serde_json::Value {
        let body = axum::body::to_bytes(resp.into_body(), 64 * 1024)
            .await
            .unwrap();
        serde_json::from_slice(&body).unwrap()
    }

    fn contract_with_quota(consumers: Value) -> UacContractSpec {
        let mut spec = valid_contract("catalog", "demo");
        spec.inbound_auth = Some("jwt".into());
        spec.policies.push(ContractPolicy {
            policy_type: "consumer_quota".into(),
            config: json!({"consumers": consumers}),
        });
        spec
    }

    fn quota_contract(limit: u32) -> UacContractSpec {
        contract_with_quota(json!([{"consumer_id": "reader", "rate_limit_per_minute": limit}]))
    }

    #[tokio::test]
    async fn contract_quota_is_optional_and_invalid_updates_leave_bindings_untouched() {
        let registry = Arc::new(ContractRegistry::new());
        let binders = MockBinders::happy(1, 1);
        let original = valid_contract("catalog", "demo");
        assert_eq!(
            perform_upsert(registry.clone(), &binders, false, original)
                .await
                .status(),
            StatusCode::CREATED
        );

        let mut missing_jwt = quota_contract(5);
        missing_jwt.inbound_auth = None;
        let mut duplicate_policy = quota_contract(5);
        duplicate_policy
            .policies
            .push(duplicate_policy.policies[0].clone());
        for invalid in [
            quota_contract(0),
            contract_with_quota(json!([{"consumer_id": " ", "rate_limit_per_minute": 5}])),
            contract_with_quota(json!([{"consumer_id": "reader", "rate_limit_per_minute": 5.5}])),
            contract_with_quota(
                json!([{"consumer_id": "reader", "rate_limit_per_minute": 5}, {"consumer_id": "reader", "rate_limit_per_minute": 6}]),
            ),
            contract_with_quota(Value::Null),
            missing_jwt,
            duplicate_policy,
        ] {
            assert_eq!(
                perform_upsert(registry.clone(), &binders, false, invalid)
                    .await
                    .status(),
                StatusCode::BAD_REQUEST
            );
        }
        assert_eq!(binders.call_log(), vec!["bind_rest", "bind_mcp"]);
        assert_eq!(registry.count(), 1);
        assert!(registry.consumer_quotas("demo:catalog").is_none());
    }

    #[tokio::test]
    async fn contract_snapshot_keeps_canonical_scope_and_rolls_back_on_write_failure() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("contracts.json");
        let registry = Arc::new(ContractRegistry::with_state_path(Some(path.clone())));
        let key = "demo:catalog";
        let mut spec = quota_contract(5);
        spec.key = Some("catalog-alias".into());

        std::fs::create_dir(&path).unwrap();
        let binders = MockBinders::happy(1, 1);
        let response = perform_upsert(registry.clone(), &binders, false, spec.clone()).await;
        assert_eq!(response.status(), StatusCode::INTERNAL_SERVER_ERROR);
        assert_eq!(registry.count(), 0);
        assert_eq!(
            binders.call_log(),
            vec!["bind_rest", "bind_mcp", "unbind_rest", "unbind_mcp"]
        );
        std::fs::remove_dir(&path).unwrap();

        let response = perform_upsert(registry.clone(), &binders, false, spec.clone()).await;
        assert_eq!(response.status(), StatusCode::CREATED);
        assert_eq!(read_body_json(response).await["key"], "catalog-alias");
        assert_eq!(
            perform_upsert(registry.clone(), &binders, false, spec)
                .await
                .status(),
            StatusCode::OK
        );
        assert!(registry.get("catalog-alias").is_none());
        assert_eq!(registry.consumer_quotas(key).unwrap()["reader"], 5);
        let snapshot = registry.read_snapshot().await.unwrap();
        assert_eq!(snapshot.len(), 1);
        assert_eq!(snapshot[0].key.as_deref(), Some("catalog-alias"));

        let saved = dir.path().join("saved.json");
        std::fs::rename(&path, &saved).unwrap();
        std::fs::create_dir(&path).unwrap();
        let binders = MockBinders::happy(1, 1);
        assert_eq!(
            perform_upsert(registry.clone(), &binders, false, quota_contract(8))
                .await
                .status(),
            StatusCode::INTERNAL_SERVER_ERROR
        );
        assert_eq!(
            binders.call_log(),
            vec!["bind_rest", "bind_mcp", "bind_rest", "bind_mcp"]
        );
        assert_eq!(registry.consumer_quotas(key).unwrap()["reader"], 5);

        let binders = MockBinders::happy(1, 1);
        assert_eq!(
            perform_delete(registry.clone(), &binders, key.into())
                .await
                .status(),
            StatusCode::INTERNAL_SERVER_ERROR
        );
        assert_eq!(
            binders.call_log(),
            vec!["unbind_rest", "unbind_mcp", "bind_rest", "bind_mcp"]
        );
        assert_eq!(registry.consumer_quotas(key).unwrap()["reader"], 5);

        std::fs::remove_dir(&path).unwrap();
        std::fs::rename(saved, &path).unwrap();
        assert_eq!(
            registry.read_snapshot().await.unwrap()[0]
                .consumer_quotas()
                .unwrap()
                .unwrap()["reader"],
            5
        );
        assert_eq!(
            perform_delete(registry.clone(), &binders, key.into())
                .await
                .status(),
            StatusCode::OK
        );
        assert!(registry.read_snapshot().await.unwrap().is_empty());
        assert_eq!(registry.count(), 0);
    }

    #[tokio::test]
    async fn snapshot_restores_generated_bindings_from_declarative_endpoints() {
        let dir = tempfile::tempdir().unwrap();
        let config = crate::config::Config {
            contract_state_path: Some(dir.path().join("contracts.json")),
            llm_enabled: true,
            ..Default::default()
        };
        let state = crate::state::AppState::new(config.clone());
        let mut spec = quota_contract(5);
        spec.llm_config = Some(serde_json::from_value(json!({
            "capabilities": [{"capability": "embed", "providers": [{
                "name": "embedding", "model": "example-model", "backend_url": "https://example.com"
            }]}]
        })).unwrap());
        let binders = super::super::RealBinders::from_state(&state);
        let response = perform_upsert(state.contract_registry.clone(), &binders, true, spec).await;
        assert_eq!(response.status(), StatusCode::CREATED);
        assert_eq!(read_body_json(response).await["llm_capabilities"], 1);
        let snapshot = state.contract_registry.read_snapshot().await.unwrap();
        assert_eq!(snapshot[0].endpoints.len(), 1);

        let restored = crate::state::AppState::new(config);
        super::super::restore_contracts(&restored).await.unwrap();
        assert_eq!(
            restored
                .contract_registry
                .get("demo:catalog")
                .unwrap()
                .endpoints
                .len(),
            2
        );
        assert_eq!(restored.route_registry.count(), 2);
        assert_eq!(restored.tool_registry.count(), state.tool_registry.count());
        assert_eq!(
            restored
                .contract_registry
                .consumer_quotas("demo:catalog")
                .unwrap()["reader"],
            5
        );
    }

    mod restore_rejects {
        use std::io;

        use super::valid_contract;
        use crate::handlers::admin::contracts::restore_contracts;

        #[tokio::test]
        async fn regression_duplicate_snapshot_contracts_without_binding() {
            let dir = tempfile::tempdir().unwrap();
            let path = dir.path().join("contracts.json");
            let first = valid_contract("catalog", "demo");
            let mut duplicate = valid_contract("catalog", "demo");
            duplicate.endpoints[0].path = "/duplicate".into();
            std::fs::write(&path, serde_json::to_string(&[first, duplicate]).unwrap()).unwrap();

            let state = crate::state::AppState::new(crate::config::Config {
                contract_state_path: Some(path),
                ..Default::default()
            });
            let initial_tool_count = state.tool_registry.count();
            let err = restore_contracts(&state).await.unwrap_err();

            assert_eq!(err.kind(), io::ErrorKind::InvalidData);
            assert_eq!(err.to_string(), "duplicate contract in snapshot");
            assert_eq!(state.route_registry.count(), 0);
            assert_eq!(state.contract_registry.count(), 0);
            assert_eq!(state.tool_registry.count(), initial_tool_count);
        }

        #[tokio::test]
        async fn regression_invalid_later_entry_without_blocking_earlier_valid_contract() {
            let dir = tempfile::tempdir().unwrap();
            let path = dir.path().join("contracts.json");
            let first = valid_contract("catalog", "demo");
            let mut invalid = valid_contract("inventory", "demo");
            invalid.endpoints.clear();
            std::fs::write(&path, serde_json::to_string(&[first, invalid]).unwrap()).unwrap();

            let state = crate::state::AppState::new(crate::config::Config {
                contract_state_path: Some(path),
                ..Default::default()
            });
            restore_contracts(&state).await.unwrap();

            assert!(state
                .route_registry
                .find_by_path("/apis/demo/catalog/tx")
                .is_some());
            assert_eq!(state.route_registry.count(), 1);
            assert_eq!(state.contract_registry.count(), 1);
        }
    }

    fn named_tool_contract(tenant: &str, tool: &str) -> UacContractSpec {
        let mut spec = valid_contract("catalog", tenant);
        let llm = json!({
            "summary": "Look up", "intent": "Look up an item.", "tool_name": tool,
            "side_effects": "read", "safe_for_agents": true,
            "requires_human_approval": false, "examples": [{"input": {}}]
        });
        spec.endpoints[0].llm = Some(serde_json::from_value(llm).unwrap());
        spec
    }

    fn state_with_snapshot(dir: &tempfile::TempDir, stored: &[Value]) -> crate::state::AppState {
        let path = dir.path().join("contracts.json");
        std::fs::write(&path, serde_json::to_string(stored).unwrap()).unwrap();
        crate::state::AppState::new(crate::config::Config {
            contract_state_path: Some(path),
            ..Default::default()
        })
    }

    #[tokio::test]
    async fn regression_restore_quarantines_only_invalid_contracts() {
        let mut bad_tool = valid_contract("orders", "demo");
        bad_tool.endpoints[0].operation_id = Some("bad name".into());
        let stored = [
            json!({"tenant_id": "demo", "name": "odd", "status": "from-a-newer-version"}),
            json!(named_tool_contract("demo", "stoa_custom")),
            json!(bad_tool),
            json!(valid_contract("catalog", "other")),
        ];
        let dir = tempfile::tempdir().unwrap();
        let state = state_with_snapshot(&dir, &stored);
        let tools = state.tool_registry.count();
        let metric = crate::metrics::CONTRACT_QUARANTINE_TOTAL.with_label_values(&["invalid"]);
        let before = metric.get();
        super::super::restore_contracts(&state).await.unwrap();
        assert!(metric.get() >= before + 3.0);
        let registry = &state.contract_registry;
        assert_eq!((registry.count(), state.route_registry.count()), (1, 1));
        assert_eq!(state.tool_registry.count(), tools + 1);
        assert!(state.tool_registry.exists("uac:other:catalog:tx"));
        // Later writes keep a quarantined contract as stored until it is replaced.
        let binders = super::super::RealBinders::from_state(&state);
        for (name, kept) in [("new", 3), ("orders", 2)] {
            let spec = valid_contract(name, "demo");
            perform_upsert(registry.clone(), &binders, false, spec).await;
            let saved = registry.read_entries().await.unwrap();
            let found = stored[..3].iter().filter(|spec| saved.contains(spec));
            assert_eq!(found.count(), kept);
        }
    }

    #[tokio::test]
    async fn regression_restore_quarantines_both_sides_of_a_tenant_collision() {
        let stored = ["tenant-a", "tenant-b"].map(|t| json!(named_tool_contract(t, "lookup")));
        let healthy = json!(named_tool_contract("tenant-c", "search"));
        let dir = tempfile::tempdir().unwrap();
        let state = state_with_snapshot(&dir, &[&stored[..], &[healthy]].concat());
        let metric = crate::metrics::CONTRACT_QUARANTINE_TOTAL.with_label_values(&["collision"]);
        let before = metric.get();
        let log_path = dir.path().join("gateway.log");
        let log_file = Arc::new(std::fs::File::create(&log_path).unwrap());
        let subscriber = tracing_subscriber::fmt().with_writer(log_file);
        let guard = tracing::subscriber::set_default(subscriber.with_ansi(false).finish());
        super::super::restore_contracts(&state).await.unwrap();
        drop(guard);
        let logs = std::fs::read_to_string(log_path).unwrap();
        let audit = logs.lines().find(|l| l.contains("CRITICAL")).unwrap();
        assert!(audit.contains("tenant-a") && audit.contains("tenant-b"));
        assert!(metric.get() >= before + 2.0);
        assert!(!state.tool_registry.exists("lookup"));
        assert!(state.tool_registry.exists("search"));
        let registry = &state.contract_registry;
        assert_eq!((registry.count(), state.route_registry.count()), (1, 1));
        let saved = registry.read_entries().await.unwrap();
        assert!(stored.iter().all(|spec| saved.contains(spec)));
        // A quarantined contract is not served, so it has no entity tag for If-Match.
        let binders = super::super::RealBinders::from_state(&state);
        let any = HeaderMap::from_iter([(IF_MATCH, "*".parse().unwrap())]);
        let key = "tenant-a:catalog".to_string();
        let refused = contracts::perform_delete(registry.clone(), &binders, true, &any, key).await;
        assert_eq!(refused.status(), StatusCode::PRECONDITION_FAILED);
        // An operator can still delete a quarantined contract.
        let response = perform_delete(registry.clone(), &binders, "tenant-a:catalog".into()).await;
        assert_eq!(response.status(), StatusCode::OK);
        let saved = registry.read_entries().await.unwrap();
        assert!(!saved.contains(&stored[0]) && saved.contains(&stored[1]));
    }

    #[tokio::test]
    async fn upsert_reports_refused_tool_names_as_client_errors() {
        let dir = tempfile::tempdir().unwrap();
        let state = state_with_snapshot(&dir, &[]);
        let binders = super::super::RealBinders::from_state(&state);
        for (tenant, tool, expected) in [
            ("tenant-a", "lookup", StatusCode::CREATED),
            ("tenant-b", "lookup", StatusCode::CONFLICT),
            ("tenant-b", "stoa_custom", StatusCode::BAD_REQUEST),
            ("tenant-b", "uac:tenant-a:x:y", StatusCode::BAD_REQUEST),
        ] {
            let spec = named_tool_contract(tenant, tool);
            let registry = state.contract_registry.clone();
            let response = perform_upsert(registry, &binders, false, spec).await;
            assert_eq!(response.status(), expected, "{tool}");
            let body = read_body_json(response).await.to_string();
            assert!(expected != StatusCode::CONFLICT || !body.contains("tenant-a"));
        }
        assert_eq!(state.route_registry.count(), 1);
        assert_eq!(state.contract_registry.count(), 1);
    }

    #[tokio::test]
    async fn regression_restore_uses_latest_contract_route() {
        let dir = tempfile::tempdir().unwrap();
        let config = crate::config::Config {
            contract_state_path: Some(dir.path().join("contracts.json")),
            ..Default::default()
        };
        let state = crate::state::AppState::new(config.clone());
        let binders = super::super::RealBinders::from_state(&state);
        let mut spec = valid_contract("catalog", "demo");
        spec.endpoints[0].path = "/original".into();

        let created = perform_upsert(
            state.contract_registry.clone(),
            &binders,
            false,
            spec.clone(),
        )
        .await;
        assert_eq!(created.status(), StatusCode::CREATED);

        spec.endpoints[0].path = "/replacement".into();
        let updated = perform_upsert(state.contract_registry.clone(), &binders, false, spec).await;
        assert_eq!(updated.status(), StatusCode::OK);

        let restored = crate::state::AppState::new(config);
        super::super::restore_contracts(&restored).await.unwrap();

        let replacement_path = "/apis/demo/catalog/replacement";
        let route = restored
            .route_registry
            .find_by_path(replacement_path)
            .expect("replacement route should be restored");
        assert_eq!(route.path_prefix, replacement_path);
        assert_eq!(route.contract_key.as_deref(), Some("demo:catalog"));
        assert!(
            restored
                .route_registry
                .find_by_path("/apis/demo/catalog/original")
                .is_none(),
            "original route should not be restored"
        );
    }

    /// Regression for CAB-2855: replacing one contract must not drop an
    /// untouched second contract from the snapshot used by restore.
    #[tokio::test]
    async fn regression_restore_keeps_untouched_contract_after_replacing_another() {
        let dir = tempfile::tempdir().unwrap();
        let config = crate::config::Config {
            contract_state_path: Some(dir.path().join("contracts.json")),
            ..Default::default()
        };
        let state = crate::state::AppState::new(config.clone());
        let binders = super::super::RealBinders::from_state(&state);

        let mut first = valid_contract("catalog", "demo");
        first.endpoints[0].path = "/original".into();
        let mut second = valid_contract("inventory", "demo");
        second.endpoints[0].path = "/stable".into();

        let created = perform_upsert(
            state.contract_registry.clone(),
            &binders,
            false,
            first.clone(),
        )
        .await;
        assert_eq!(created.status(), StatusCode::CREATED);
        let created =
            perform_upsert(state.contract_registry.clone(), &binders, false, second).await;
        assert_eq!(created.status(), StatusCode::CREATED);

        first.endpoints[0].path = "/replacement".into();
        let updated = perform_upsert(state.contract_registry.clone(), &binders, false, first).await;
        assert_eq!(updated.status(), StatusCode::OK);

        let restored = crate::state::AppState::new(config);
        super::super::restore_contracts(&restored).await.unwrap();

        let stable_path = "/apis/demo/inventory/stable";
        let untouched = restored
            .route_registry
            .find_by_path(stable_path)
            .expect("untouched contract route should be restored");
        assert_eq!(untouched.path_prefix, stable_path);
        assert_eq!(untouched.contract_key.as_deref(), Some("demo:inventory"));

        let replacement_path = "/apis/demo/catalog/replacement";
        let replaced = restored
            .route_registry
            .find_by_path(replacement_path)
            .expect("replacement route should be restored");
        assert_eq!(replaced.path_prefix, replacement_path);
        assert_eq!(replaced.contract_key.as_deref(), Some("demo:catalog"));
        assert!(
            restored
                .route_registry
                .find_by_path("/apis/demo/catalog/original")
                .is_none(),
            "original route of the replaced contract should not be restored"
        );
    }

    #[tokio::test]
    async fn regression_restore_keeps_remaining_route_after_contract_delete() {
        let dir = tempfile::tempdir().unwrap();
        let config = crate::config::Config {
            contract_state_path: Some(dir.path().join("contracts.json")),
            ..Default::default()
        };
        let state = crate::state::AppState::new(config.clone());
        let binders = super::super::RealBinders::from_state(&state);

        let mut catalog = valid_contract("catalog", "demo");
        catalog.endpoints[0].path = "/items".into();
        let mut inventory = valid_contract("inventory", "demo");
        inventory.endpoints[0].path = "/stock".into();

        let created =
            perform_upsert(state.contract_registry.clone(), &binders, false, catalog).await;
        assert_eq!(created.status(), StatusCode::CREATED);
        let created =
            perform_upsert(state.contract_registry.clone(), &binders, false, inventory).await;
        assert_eq!(created.status(), StatusCode::CREATED);

        let deleted_path = "/apis/demo/catalog/items";
        assert!(
            state.route_registry.find_by_path(deleted_path).is_some(),
            "catalog route should resolve before deletion"
        );
        let deleted = perform_delete(
            state.contract_registry.clone(),
            &binders,
            "demo:catalog".into(),
        )
        .await;
        assert_eq!(deleted.status(), StatusCode::OK);

        let restored = crate::state::AppState::new(config);
        super::super::restore_contracts(&restored).await.unwrap();

        let remaining_path = "/apis/demo/inventory/stock";
        let route = restored
            .route_registry
            .find_by_path(remaining_path)
            .expect("inventory route should be restored");
        assert_eq!(route.path_prefix, remaining_path);
        assert_eq!(route.contract_key.as_deref(), Some("demo:inventory"));
        assert!(
            restored.route_registry.find_by_path(deleted_path).is_none(),
            "deleted catalog route should be absent after restore"
        );
    }

    // ── P1-1: upsert_contract_rest_bind_failure_does_not_persist_contract ─
    #[tokio::test]
    async fn regression_upsert_rest_bind_failure_does_not_persist() {
        let registry = Arc::new(ContractRegistry::new());
        let binders = MockBinders {
            rest_bind: Err("forced rest failure".into()),
            mcp_bind: Ok(99), // unreachable — bind-first aborts earlier
            rest_unbind: Ok(0),
            mcp_unbind: Ok(0),
            calls: Arc::new(Mutex::new(vec![])),
        };

        let resp = perform_upsert(
            registry.clone(),
            &binders,
            /* llm_enabled */ false,
            valid_contract("orders", "acme"),
        )
        .await
        .into_response();

        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let json = read_body_json(resp).await;
        assert_eq!(json["status"], "error");
        assert!(json["message"].as_str().unwrap().contains("REST"));

        // Invariant: contract NOT persisted.
        assert_eq!(registry.count(), 0);
        assert!(registry.get("acme:orders").is_none());

        // mcp_bind must not have been called: bind-first aborts on REST failure.
        let calls = binders.call_log();
        assert!(!calls.contains(&"bind_mcp"), "calls = {:?}", calls);
    }

    // ── P1-1: upsert_contract_mcp_bind_failure_does_not_persist_contract ──
    #[tokio::test]
    async fn test_upsert_mcp_bind_failure_does_not_persist_and_rolls_back_rest() {
        let registry = Arc::new(ContractRegistry::new());
        let binders = MockBinders {
            rest_bind: Ok(1),
            mcp_bind: Err("forced mcp failure".into()),
            rest_unbind: Ok(1),
            mcp_unbind: Ok(0),
            calls: Arc::new(Mutex::new(vec![])),
        };

        let resp = perform_upsert(
            registry.clone(),
            &binders,
            false,
            valid_contract("orders", "acme"),
        )
        .await
        .into_response();

        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let json = read_body_json(resp).await;
        assert!(json["message"].as_str().unwrap().contains("MCP"));

        // Invariant: contract NOT persisted.
        assert_eq!(registry.count(), 0);

        // REST rollback must have been attempted.
        let calls = binders.call_log();
        assert_eq!(calls, vec!["bind_rest", "bind_mcp", "unbind_rest"]);
    }

    // ── P2-2: response counts come from BindingOutput lengths ───────────
    #[tokio::test]
    async fn test_upsert_uses_binding_output_lengths_not_endpoint_count() {
        let registry = Arc::new(ContractRegistry::new());
        // Contract has 1 endpoint, but mocks claim 7 REST routes and 3 tools —
        // the response must echo the binder counts, not the endpoint count.
        let binders = MockBinders::happy(7, 3);

        let resp = perform_upsert(
            registry.clone(),
            &binders,
            false,
            valid_contract("orders", "acme"),
        )
        .await
        .into_response();

        assert_eq!(resp.status(), StatusCode::CREATED);
        let json = read_body_json(resp).await;
        assert_eq!(json["routes_generated"], 7);
        assert_eq!(json["tools_generated"], 3);

        // Happy path: contract IS persisted, and only after both binds.
        assert_eq!(registry.count(), 1);
        assert_eq!(binders.call_log(), vec!["bind_rest", "bind_mcp"]);
    }

    // ── P1-2: delete_contract_rest_unbind_failure_does_not_delete ───────
    #[tokio::test]
    async fn test_delete_rest_unbind_failure_does_not_remove_contract() {
        let registry = Arc::new(ContractRegistry::new());
        registry.upsert(valid_contract("orders", "acme"));

        let binders = MockBinders {
            rest_bind: Ok(0),
            mcp_bind: Ok(0),
            rest_unbind: Err("forced rest unbind failure".into()),
            mcp_unbind: Ok(0),
            calls: Arc::new(Mutex::new(vec![])),
        };

        let resp = perform_delete(registry.clone(), &binders, "acme:orders".into())
            .await
            .into_response();

        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let json = read_body_json(resp).await;
        assert!(json["message"].as_str().unwrap().contains("REST"));

        // Invariant: contract NOT removed.
        assert_eq!(registry.count(), 1);
        assert!(registry.get("acme:orders").is_some());

        // mcp_unbind must not have been called: unbind-first aborts on REST.
        let calls = binders.call_log();
        assert!(!calls.contains(&"unbind_mcp"));
    }

    // ── P1-2: delete_contract_mcp_unbind_failure_does_not_delete ────────
    //
    // Asserts the core invariant (registry still holds the contract) and
    // that the handler doesn't silently declare success. The specific
    // rollback sequence is covered in more detail by
    // `test_delete_contract_mcp_unbind_failure_restores_rest_bindings_or_reports_partial_state`.
    #[tokio::test]
    async fn test_delete_mcp_unbind_failure_does_not_remove_contract() {
        let registry = Arc::new(ContractRegistry::new());
        registry.upsert(valid_contract("orders", "acme"));

        let binders = MockBinders {
            rest_bind: Ok(0),
            mcp_bind: Ok(0),
            rest_unbind: Ok(1),
            mcp_unbind: Err("forced mcp unbind failure".into()),
            calls: Arc::new(Mutex::new(vec![])),
        };

        let resp = perform_delete(registry.clone(), &binders, "acme:orders".into())
            .await
            .into_response();

        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let json = read_body_json(resp).await;
        assert!(json["message"].as_str().unwrap().contains("MCP"));

        // Invariant: contract NOT removed (even though REST routes already gone).
        assert_eq!(registry.count(), 1);
        assert!(registry.get("acme:orders").is_some());

        // Both unbinds attempted in the right order; rollback path is
        // asserted in detail by the dedicated restore-rollback test.
        let calls = binders.call_log();
        assert_eq!(&calls[..2], &["unbind_rest", "unbind_mcp"]);
    }

    // ── Happy delete through the transactional path ─────────────────────
    #[tokio::test]
    async fn test_delete_happy_path_reports_binding_counts() {
        let registry = Arc::new(ContractRegistry::new());
        registry.upsert(valid_contract("orders", "acme"));

        let binders = MockBinders::happy(5, 2);
        let resp = perform_delete(registry.clone(), &binders, "acme:orders".into())
            .await
            .into_response();

        assert_eq!(resp.status(), StatusCode::OK);
        let json = read_body_json(resp).await;
        assert_eq!(json["status"], "deleted");
        assert_eq!(json["routes_removed"], 5);
        assert_eq!(json["tools_removed"], 2);
        assert_eq!(registry.count(), 0);

        // Order must be unbind-first: both unbinds happened before remove.
        assert_eq!(binders.call_log(), vec!["unbind_rest", "unbind_mcp"]);
    }

    // ── Unknown contract deletes still short-circuit to 404 ─────────────
    #[tokio::test]
    async fn test_delete_unknown_contract_returns_404_without_calling_binders() {
        let registry = Arc::new(ContractRegistry::new());
        let binders = MockBinders::happy(0, 0);

        let resp = perform_delete(registry.clone(), &binders, "ghost:none".into())
            .await
            .into_response();

        assert_eq!(resp.status(), StatusCode::NOT_FOUND);
        assert!(binders.call_log().is_empty());
    }

    // =========================================================================
    // GW-1 P1-1 / P1-2 update-case rollback (post-review patch on #2502)
    //
    // The CREATE-case tests above establish that new contracts aren't persisted
    // if the binders fail. These UPDATE-case tests establish the stronger
    // invariant that a binder failure on an *existing* contract restores the
    // previous bindings, so registry + REST + MCP stay consistent.
    // =========================================================================

    // ── upsert_existing_contract_rest_failure_restores_previous_bindings ──
    //
    // Setup: pre-seeded registry with an "old" contract.
    // Flow: bind_rest(new) fails → handler calls bind_rest(old) + bind_mcp(old)
    //       as rollback. The mock returns Err for bind_rest on *every* call,
    //       so the rollback's bind_rest call also logs a warn — but the
    //       test's job is to verify the *attempt*, not the binder's health.
    #[tokio::test]
    async fn regression_upsert_existing_contract_rest_bind_failure_restores_previous_bindings() {
        let registry = Arc::new(ContractRegistry::new());
        // Seed with the "old" version of the contract.
        let mut old = valid_contract("orders", "acme");
        old.version = "1.0.0".into();
        registry.upsert(old);

        let binders = MockBinders {
            rest_bind: Err("forced rest failure".into()),
            mcp_bind: Ok(5),
            rest_unbind: Ok(0),
            mcp_unbind: Ok(0),
            calls: Arc::new(Mutex::new(vec![])),
        };

        // Attempt to upsert a "new" version.
        let mut new = valid_contract("orders", "acme");
        new.version = "2.0.0".into();
        let resp = perform_upsert(registry.clone(), &binders, false, new)
            .await
            .into_response();

        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);

        // Invariant: the OLD contract is still the one in the registry —
        // the new upsert did not commit, and the rollback was attempted.
        assert_eq!(registry.count(), 1);
        let persisted = registry.get("acme:orders").expect("old contract kept");
        assert_eq!(persisted.version, "1.0.0");

        // Call log: bind_rest (new, fails) → bind_rest (old, rollback) →
        //           bind_mcp (old, rollback). No bind_mcp on new.
        assert_eq!(
            binders.call_log(),
            vec!["bind_rest", "bind_rest", "bind_mcp"]
        );
    }

    // ── upsert_existing_contract_mcp_failure_restores_previous_bindings ──
    //
    // Flow: bind_rest(new) OK → bind_mcp(new) fails → handler tries
    //       bind_rest(old) + bind_mcp(old) as rollback rather than just
    //       unbind_rest (which would leave the contract_registry's "old"
    //       row with no REST/MCP artefacts).
    #[tokio::test]
    async fn test_upsert_existing_contract_mcp_bind_failure_restores_previous_bindings() {
        let registry = Arc::new(ContractRegistry::new());
        let mut old = valid_contract("orders", "acme");
        old.version = "1.0.0".into();
        registry.upsert(old);

        let binders = MockBinders {
            rest_bind: Ok(7),
            mcp_bind: Err("forced mcp failure".into()),
            rest_unbind: Ok(0),
            mcp_unbind: Ok(0),
            calls: Arc::new(Mutex::new(vec![])),
        };

        let mut new = valid_contract("orders", "acme");
        new.version = "2.0.0".into();
        let resp = perform_upsert(registry.clone(), &binders, false, new)
            .await
            .into_response();

        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);

        // Old contract still in registry, unchanged.
        let persisted = registry.get("acme:orders").expect("old contract kept");
        assert_eq!(persisted.version, "1.0.0");

        // Call log: new path attempted (bind_rest OK, bind_mcp fails),
        // then rollback restores (bind_rest old, bind_mcp old).
        // Crucially: NO unbind_rest — on an update we restore rather than
        // wipe, because wiping would leave the old contract with no artefacts.
        let calls = binders.call_log();
        assert_eq!(
            calls,
            vec!["bind_rest", "bind_mcp", "bind_rest", "bind_mcp"],
            "expected restore sequence, got {:?}",
            calls
        );
        assert!(!calls.contains(&"unbind_rest"));
    }

    // ── delete_contract_mcp_unbind_failure_restores_rest_bindings_or_reports_partial_state ──
    //
    // Flow: unbind_rest(key) OK (REST routes gone) → unbind_mcp(key) fails.
    // Handler attempts bind_rest(old_contract) to restore REST routes, then
    // returns 500 and leaves the contract in the registry. MCP state is
    // indeterminate by construction, so we document it explicitly rather
    // than reporting false success.
    #[tokio::test]
    async fn regression_delete_contract_mcp_unbind_failure_restores_rest_bindings_or_reports_partial_state(
    ) {
        let registry = Arc::new(ContractRegistry::new());
        registry.upsert(valid_contract("orders", "acme"));

        let binders = MockBinders {
            rest_bind: Ok(1),
            mcp_bind: Ok(0),
            rest_unbind: Ok(1),
            mcp_unbind: Err("forced mcp unbind failure".into()),
            calls: Arc::new(Mutex::new(vec![])),
        };

        let resp = perform_delete(registry.clone(), &binders, "acme:orders".into())
            .await
            .into_response();

        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let json = read_body_json(resp).await;
        assert!(json["message"].as_str().unwrap().contains("MCP"));

        // Invariant: contract stays in registry (we could not fully delete).
        assert_eq!(registry.count(), 1);
        assert!(registry.get("acme:orders").is_some());

        // Call log: unbind_rest (OK) → unbind_mcp (fails) → bind_rest(old)
        // as best-effort REST restore.
        let calls = binders.call_log();
        assert_eq!(
            calls,
            vec!["unbind_rest", "unbind_mcp", "bind_rest"],
            "expected REST restore after MCP unbind failure, got {:?}",
            calls
        );
    }
}

mod strict;
