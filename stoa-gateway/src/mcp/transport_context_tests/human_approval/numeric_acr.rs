use super::*;
use crate::auth::jwt::tests::mcp_test_mint_preserving_nulls;

const REST: &str = "/mcp/tools/call";
const INVOKE: &str = "/mcp/v1/tools/invoke";
const METADATA: &str = r#"Bearer resource_metadata="/.well-known/oauth-protected-resource""#;

/// Challenge leaving the router: an MCP path points to its own document, any other to the root.
fn metadata(uri: &str) -> String {
    let path = uri.split('?').next().unwrap();
    let path = if path.starts_with("/mcp") { path } else { "" };
    format!(
        r#"Bearer resource_metadata="https://localhost:8080/.well-known/oauth-protected-resource{path}""#
    )
}

pub(super) fn invalid_token(uri: &str) -> String {
    metadata(uri).replacen("Bearer ", r#"Bearer error="invalid_token", "#, 1)
}

/// A step-up challenge keeps its parameters and gains the metadata URL.
pub(super) fn step_up(challenge: &str, uri: &str) -> String {
    metadata(uri).replacen("Bearer ", &format!("{challenge}, "), 1)
}

fn fresh(acr: Value) -> Value {
    json!({"acr":acr,"auth_time":chrono::Utc::now().timestamp()})
}

fn request(uri: &str, token: &str) -> axum::http::request::Builder {
    Request::post(uri)
        .header("Authorization", format!("Bearer {token}"))
        .header("Content-Type", "application/json")
}

fn calls(name: &str) -> [(&'static str, Value); 3] {
    let rpc = rpc_call(name);
    [
        (REST, rpc["params"].clone()),
        (
            INVOKE,
            json!({"tool":name,"arguments":rpc["params"]["arguments"]}),
        ),
        ("/mcp", rpc),
    ]
}

fn all_calls(name: &str) -> [(&'static str, Value); 4] {
    let [rest, invoke, rpc] = calls(name);
    [rest, invoke, rpc, ("/mcp/sse", rpc_call(name))]
}

async fn invalid(f: &Fixture, token: &str, uri: &str, body: Value) {
    strict_refusal(f, token, uri, &body, "Invalid token").await;
}

async fn strict_refusal(
    f: &Fixture,
    token: &str,
    uri: &str,
    body: &Value,
    rest_message: &str,
) -> (u16, axum::http::HeaderMap, Value, Value) {
    let dir = f.state.config.decisions_dir.as_deref().unwrap();
    let mut seen = journal_records(dir).len();
    let req = match uri {
        "/mcp/events" | "/mcp/v1/tools" => Request::get(uri),
        "/mcp/sse" if body.get("jsonrpc").is_none() && !body.is_array() => Request::get(uri),
        "/mcp/sse?sessionId=missing" => Request::delete(uri),
        _ => Request::post(uri),
    }
    .header("Authorization", format!("Bearer {token}"))
    .header("Content-Type", "application/json")
    .header("Accept", "text/event-stream")
    .header("x-request-id", "strict-refusal");
    let rpc = uri == "/mcp" || (uri == "/mcp/sse" && req.method_ref().unwrap() == "POST");
    let (status, mut h, b) = send_raw(f, req, body).await;
    assert_eq!(status, 401, "{uri} {b}");
    assert_eq!(h["content-type"], "application/json");
    assert!(!h.contains_key("mcp-session-id"));
    if rpc {
        assert_eq!(h["www-authenticate"], metadata(uri));
        assert_eq!(
            b,
            json!({"jsonrpc":"2.0","id":body["id"],"error":{"code":-32001,"message":"Invalid token"}})
        );
    } else {
        assert_eq!(
            h["www-authenticate"],
            if uri.starts_with("/mcp/sse") {
                metadata(uri)
            } else {
                invalid_token(uri)
            }
        );
        assert_eq!(b, json!({"error":"unauthorized","message":rest_message}));
    }
    let mut reason = Value::Null;
    if matches!(uri, REST | INVOKE) || rpc {
        let record = new_record(dir, &mut seen, &h);
        assert_eq!(record["reason"], "invalid_token");
        reason = record["reason"].clone();
        let id = h.remove("x-stoa-decision-id").unwrap();
        uuid::Uuid::parse_str(id.to_str().unwrap()).unwrap();
        for key in ["user", "client", "tenant_id"] {
            assert_eq!(record[key], "");
        }
    } else {
        assert!(!h.contains_key("x-stoa-decision-id"));
    }
    assert_eq!(f.state.session_manager.count(), 0);
    // Only the generated IDs and measured durations vary between identical calls.
    let id = h.remove("x-stoa-request-id").unwrap();
    uuid::Uuid::parse_str(id.to_str().unwrap()).unwrap();
    let timing = h.remove("server-timing").unwrap();
    let stages = timing
        .to_str()
        .unwrap()
        .split(", ")
        .map(|stage| {
            let (name, duration) = stage.split_once(";dur=").unwrap();
            assert!(duration.parse::<f64>().unwrap() >= 0.);
            name
        })
        .collect::<Vec<_>>();
    h.insert("server-timing", stages.join(", ").parse().unwrap());
    (status, h, b, reason)
}

#[tokio::test]
async fn regression_numeric_acr_outside_step_up_still_rejected() {
    use crate::federation::{ComposedTool, CompositionStep};
    let f = protected(false, 0).await;
    let registry = &f.state.tool_registry;
    let step = CompositionStep {
        tool_name: "echo_tool".into(),
        input_mapping: HashMap::new(),
        description: None,
    };
    registry.register(Arc::new(ComposedTool::new(
        "composed",
        "Report",
        empty_schema(),
        vec![step],
        registry.clone(),
    )));
    let token = f.token(fresh(json!(2)));
    let foreign =
        f.token(json!({"acr":2,"tenant_id":"tenant-b","auth_time":chrono::Utc::now().timestamp()}));
    for (uri, body) in calls("echo_tool") {
        invalid(&f, &foreign, uri, body).await;
    }
    for name in ["primary", "composed", "unknown"] {
        for (uri, body) in calls(name) {
            invalid(&f, &token, uri, body).await;
        }
    }
    assert_eq!(cp_requests(&f).await, 0);
    for method in ["initialize", "ping", "tools/list", "resources/list"] {
        invalid(
            &f,
            &token,
            "/mcp",
            json!({"jsonrpc":"2.0","id":"abc","method":method}),
        )
        .await;
    }
    invalid(
        &f,
        &token,
        "/mcp",
        json!([rpc_call("echo_tool"),rpc_call("primary"),{"jsonrpc":"2.0","method":"ping","id":3}]),
    )
    .await;
    invalid(
        &f,
        &token,
        INVOKE,
        json!({"jsonrpc":"2.0","id":"pending","result":{"action":"accept"}}),
    )
    .await;
    for uri in [
        "/mcp/tools/list",
        "/mcp/v1/tools",
        "/mcp/resources/list",
        "/mcp/resources/read",
        "/mcp/resources/templates/list",
        "/mcp/prompts/list",
        "/mcp/prompts/get",
        "/mcp/completion/complete",
        "/mcp/events",
        "/mcp/sse",
        "/mcp/sse?sessionId=missing",
        "/a2a",
        "/proxy/test",
    ] {
        invalid(&f, &token, uri, json!({})).await;
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_numeric_acr_admin_strong_auth() {
    for enabled in [true, false] {
        let mut f = shared_tool_fixture().await;
        f.state.config.admin_require_strong_auth = Some(enabled);
        replace_tool(&f, AdministrativeEchoTool);
        let token =
            f.token(json!({"acr":2,"scope":"stoa:admin","realm_access":{"roles":["cpi-admin"]}}));
        for (uri, body) in calls("echo_tool") {
            invalid(&f, &token, uri, body).await;
        }
        let good =
            f.token(json!({"acr":"2","scope":"stoa:admin","realm_access":{"roles":["cpi-admin"]}}));
        let jwt = f.state.jwt_validator.as_ref().unwrap();
        let mut claims = jwt.validate_mcp(&good, "control-plane-api").await.unwrap();
        let privileged = crate::auth::strong_auth::validate_privileged_claims;
        assert!(privileged(&f.state.config, &claims).is_ok());
        claims.acr = Some(crate::auth::claims::Acr::Malformed);
        assert!(privileged(&f.state.config, &claims).is_err());
    }
}

pub(super) const FULL: &str =
    r#"Bearer error="insufficient_user_authentication", acr_values="2", max_age="300""#;
const AGE: &str = r#"Bearer error="insufficient_user_authentication", max_age="300""#;
const LEVEL: &str = r#"Bearer error="insufficient_user_authentication", acr_values="2""#;

async fn expect_challenge(f: &Fixture, claims: Value, expected: &str, session: Option<&str>) {
    let issuer = format!("{}/realms/stoa", f.server.uri());
    let malformed = !claims["acr"].is_null() && !claims["acr"].is_string();
    let token = mcp_test_mint_preserving_nulls(&issuer, claims);
    let count = f.state.session_manager.count();
    let dir = f.state.config.decisions_dir.as_deref().unwrap();
    let mut seen = journal_records(dir).len();
    for (uri, body) in calls("legacy_echo").into_iter().chain([(
        "/mcp/sse",
        json!({"jsonrpc":"2.0","id":"alpha","method":"tools/call","params":{"name":"echo_tool"}}),
    )]) {
        let mut req = request(uri, &token).header("Accept", "text/event-stream");
        if let Some(id) = session {
            req = req
                .header("Mcp-Session-Id", id)
                .header("Idempotency-Key", "fresh-key");
        }
        let (status, h, b) = send_raw(f, req, &body).await;
        assert_eq!(status, 401, "{uri} {b}");
        assert_eq!(h["www-authenticate"], step_up(expected, uri), "{uri}");
        assert_eq!(h["content-type"], "application/json");
        let record = new_record(dir, &mut seen, &h);
        assert_eq!(record["reason"], "step_up_required");
        if body.get("id").is_some() {
            assert_eq!(b["id"], body["id"]);
            assert_eq!(b["error"]["code"], -32001);
            assert_eq!(b["error"]["data"]["httpStatus"], 401);
            assert_eq!(b["error"]["data"]["decision_id"], record["decision_id"]);
        } else {
            assert_eq!(b["_meta"]["decision_id"], record["decision_id"]);
            assert_eq!(b["content"][0]["text"], "insufficient_user_authentication");
        }
        if malformed {
            assert_eq!(f.state.session_manager.count(), count);
            assert!(!h.contains_key("mcp-session-id"));
        }
        let output = format!("{record} {b} {h:?}");
        assert!(!output.contains(&token) && !output.contains("private-acr"));
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_step_up_numeric_acr_challenge() {
    let f = protected(true, 0).await;
    let valid = f.token(fresh(json!("2")));
    let (session, mut stream) = open_stream(&crate::build_router(f.state.clone()), &valid).await;
    // The first SSE keepalive touches the session immediately.
    let frame = tokio::time::timeout(Duration::from_secs(5), stream.next())
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    assert!(std::str::from_utf8(&frame).unwrap().contains("keepalive"));
    let manager = &f.state.session_manager;
    let mut original = manager.get(&session).await.unwrap();
    original.last_activity -= chrono::Duration::days(1);
    manager.create(original).await;
    expect_challenge(&f, fresh(json!(2)), FULL, Some(&session)).await;
    assert!(
        tokio::time::timeout(Duration::from_millis(60), next_prompt(&mut stream))
            .await
            .is_err()
    );
    manager.cleanup_expired();
    assert_eq!(manager.count(), 0, "denied call extended the session");
}

#[tokio::test]
async fn regression_step_up_malformed_acr_max_age_only() {
    let f = bound(false, 0, json!({"max_auth_age_secs":300})).await;
    expect_challenge(&f, fresh(json!(2)), AGE, None).await;
}

#[tokio::test]
async fn regression_step_up_numeric_acr_level_only() {
    let f = bound(false, 0, json!({"required_acr":"2"})).await;
    expect_challenge(&f, fresh(json!(2)), LEVEL, None).await;
}

#[tokio::test]
async fn regression_step_up_non_string_acr_challenge() {
    use crate::control_plane::tool_proxy::tests::capture_logs;
    let f = protected(false, 0).await;
    for acr in [
        json!(2.0),
        json!(true),
        json!({"key":"private-acr"}),
        json!(["2"]),
    ] {
        let claims = fresh(acr);
        let token = f.token(claims.clone());
        let ((), logs) = capture_logs(expect_challenge(&f, claims, FULL, None)).await;
        assert!(!logs.contains("private-acr") && !logs.contains(&token));
    }
}

#[tokio::test]
async fn regression_step_up_null_acr_compatibility() {
    for claims in [
        fresh(Value::Null),
        json!({"auth_time":chrono::Utc::now().timestamp()}),
    ] {
        let issuer_token = |f: &Fixture| {
            mcp_test_mint_preserving_nulls(
                &format!("{}/realms/stoa", f.server.uri()),
                claims.clone(),
            )
        };
        for policy in [json!({"max_auth_age_secs":300}), json!({})] {
            let f = bound(false, 3, policy).await;
            for (uri, body) in calls("echo_tool") {
                assert_eq!(f.post(uri, Some(&issuer_token(&f)), body).await.0, 200);
            }
            f.server.verify().await;
        }
        expect_challenge(&protected(false, 0).await, claims.clone(), FULL, None).await;
        expect_challenge(
            &bound(false, 0, json!({"required_acr":"2"})).await,
            claims,
            LEVEL,
            None,
        )
        .await;
    }
}

#[tokio::test]
async fn regression_step_up_string_acr_unchanged() {
    let f = protected(false, 0).await;
    for value in ["", "1", "2 3"] {
        expect_challenge(&f, fresh(json!(value)), FULL, None).await;
    }
}

#[tokio::test]
async fn regression_step_up_invalid_jwt_precedence() {
    for (key, value) in [
        ("exp", json!(0)),
        ("nbf", json!(chrono::Utc::now().timestamp() + 3600)),
        ("iss", json!("other")),
        ("aud", json!("other")),
        ("sub", json!("")),
        ("sub", json!(" ")),
        ("sub_account_id", json!("incomplete")),
        ("tenant_id", Value::Null),
        ("tenant", json!("tenant-b")),
        ("scope", json!("stoa:read")),
        ("scope", Value::Null),
    ] {
        let f = oracle_fixture().await;
        let mut claims = fresh(json!(2));
        claims[key] = value;
        assert_uniform(&f, &f.token(claims.clone()), "Invalid token").await;
        if key == "tenant_id" {
            let issuer = format!("{}/realms/stoa", f.server.uri());
            assert_uniform(
                &f,
                &mcp_test_mint_preserving_nulls(&issuer, claims.clone()),
                "Invalid token",
            )
            .await;
            claims["realm_access"] = json!({"roles":["cpi-admin"]});
            assert_uniform(&f, &f.token(claims), "Invalid token").await;
        }
    }
    let f = oracle_fixture().await;
    let mut bad = f.token(fresh(json!(2))).into_bytes();
    let i = bad.iter().rposition(|b| *b == b'.').unwrap() + 1;
    bad[i] = if bad[i] == b'A' { b'B' } else { b'A' };
    assert_uniform(&f, &String::from_utf8(bad).unwrap(), "Invalid signature").await;
}

#[tokio::test]
async fn regression_step_up_permissions_precedence() {
    let f = protected(false, 0).await;
    f.state
        .tool_registry
        .register_alias("not_allowed", "echo_tool");
    let token = f.token(fresh(json!(2)));
    for (uri, body) in calls("not_allowed") {
        let (code, h, b) = send_raw(&f, request(uri, &token), &body).await;
        assert!(!h.contains_key("www-authenticate"));
        if uri == "/mcp" {
            assert_eq!(b["error"]["data"]["httpStatus"], 403);
        } else {
            assert_eq!(code, 403);
        }
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_numeric_acr_no_replay() {
    let f = protected(false, 1).await;
    let good = f.token(fresh(json!("2")));
    let bad = f.token(fresh(json!(2)));
    // Even an invalid key must not reach idempotency admission.
    let req = request(REST, &bad).header("Idempotency-Key", "invalid key");
    let (status, headers, _) = send_raw(&f, req, &rpc_call("echo_tool")["params"]).await;
    assert_eq!(status, 401);
    assert_eq!(headers["www-authenticate"], step_up(FULL, REST));
    for token in [&bad, &good, &bad, &good] {
        for (uri, body) in calls("echo_tool") {
            let req = request(uri, token).header("Idempotency-Key", "same-key");
            let (code, h, b) = send_raw(&f, req, &body).await;
            if token == &bad {
                assert_eq!(code, 401);
                assert_eq!(h["www-authenticate"], step_up(FULL, uri));
            } else {
                assert_eq!(code, 200, "{b}");
                assert!(b.get("result").unwrap_or(&b)["content"].is_array());
            }
        }
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_numeric_acr_sender_constraints() {
    let f = protected(false, 0).await;
    let key = crate::auth::local_agent_token::tests::TestDpopKey::generate();
    let mut claims = fresh(json!(2));
    claims["cnf"] = json!({"jkt":key.jkt});
    let token = f.token(claims);
    for (uri, body) in calls("echo_tool") {
        let proof = key.sign_proof(
            "POST",
            &format!("https://gw.example{uri}"),
            uri,
            Some(&token),
        );
        let unbound = f.token(fresh(json!(2)));
        for authorization in [format!("Bearer {token}"), format!("DPoP {unbound}")] {
            let req = Request::post(uri)
                .header("Authorization", authorization)
                .header("Content-Type", "application/json")
                .header("Host", "gw.example");
            let (status, h, _) = send_raw(&f, req, &body).await;
            assert_eq!(status, 401);
            assert_eq!(
                h["www-authenticate"],
                if uri == "/mcp" {
                    metadata(uri)
                } else {
                    invalid_token(uri)
                }
            );
        }
        for (value, challenge) in [
            (None, false),
            (Some("invalid"), false),
            (Some(proof.as_str()), true),
            (Some(&proof), false),
        ] {
            let mut req = Request::post(uri)
                .header("Host", "gw.example")
                .header("Content-Type", "application/json")
                .header("Authorization", format!("DPoP {token}"));
            if let Some(v) = value {
                req = req.header("DPoP", v);
            }
            let (status, h, b) = send_raw(&f, req, &body).await;
            assert_eq!(status, 401);
            if challenge {
                assert_eq!(h["www-authenticate"], step_up(FULL, uri), "{uri} {b}");
            } else if uri == "/mcp" {
                assert_eq!(h["www-authenticate"], metadata(uri));
            } else {
                assert_eq!(h["www-authenticate"], invalid_token(uri));
                assert_eq!(b, json!({"error":"unauthorized","message":"Invalid token"}));
            }
        }
    }
    assert_eq!(f.state.session_manager.count(), 0);
    f.server.verify().await;
}

fn protected_tool(name: &str) -> DynamicTool {
    DynamicTool::new(
        name,
        "probe",
        "https://example.invalid",
        "POST",
        empty_schema(),
        "tenant-b",
    )
    .with_step_up(Some("2".into()), None)
}

async fn oracle_fixture() -> Fixture {
    let f = shared_tool_fixture().await;
    replace_tool(&f, protected_tool("echo_tool").into_public());
    replace_tool(&f, protected_tool("foreign"));
    f
}

async fn assert_uniform(f: &Fixture, token: &str, rest_message: &str) {
    for (i, (uri, body)) in all_calls("unknown").into_iter().enumerate() {
        let expected = strict_refusal(f, token, uri, &body, rest_message).await;
        for name in ["primary", "echo_tool", "foreign"] {
            let actual = strict_refusal(f, token, uri, &all_calls(name)[i].1, rest_message).await;
            assert_eq!(actual, expected, "{uri} {name}");
        }
    }
    assert_eq!(cp_requests(f).await, 0);
}

#[tokio::test]
async fn regression_numeric_acr_required_scopes() {
    use crate::auth::{
        jwt::{JwtValidator, JwtValidatorConfig},
        oidc::{OidcProvider, OidcProviderConfig},
    };
    let mut f = oracle_fixture().await;
    let provider = OidcProvider::new(OidcProviderConfig {
        issuer_url: format!("{}/realms/stoa", f.server.uri()),
        ..Default::default()
    });
    f.state.jwt_validator = Some(Arc::new(JwtValidator::with_config(
        Arc::new(provider),
        JwtValidatorConfig {
            required_scopes: vec!["stoa:execute".into()],
            ..Default::default()
        },
    )));
    // Looking up the policy before validating the scopes would remove this tool.
    replace_tool(
        &f,
        ChangingTool(Arc::downgrade(&f.state.tool_registry), None),
    );
    assert_uniform(&f, &f.token(fresh(json!(2))), "Invalid token").await;
    assert!(f.state.tool_registry.get("echo_tool").is_some());
}

#[tokio::test]
async fn regression_numeric_acr_admin_step_up() {
    for enabled in [true, false] {
        let mut f = Fixture::new(|c| {
            c.decisions_dir = Some(c.audit_spool_dir.with_file_name("decisions"));
            c.admin_require_strong_auth = Some(enabled);
            c.quota_enforcement_enabled = true;
            c.quota_default_daily_limit = 10;
            c.quota_default_rate_per_minute = 0;
        })
        .await;
        let tracker = Arc::new(TokenBudgetTracker::new(1000, 3600));
        f.state.token_budget = Some(tracker.clone());
        let budget = Arc::new(crate::quota::BudgetCache::new(
            crate::quota::BudgetCacheConfig {
                billing_api_url: f.server.uri(),
                cache_ttl_secs: 60,
                gateway_key: None,
            },
        ));
        f.state.budget_cache = Some(budget.clone());
        let token = f.token(json!({
            "acr":2,"scope":"stoa:admin","realm_access":{"roles":["cpi-admin"]},
            "auth_time":chrono::Utc::now().timestamp()
        }));
        for action in [
            Action::ManageUsers,
            Action::ManageContracts,
            Action::ManageTenants,
        ] {
            replace_tool(
                &f,
                protected_tool("echo_tool")
                    .with_action(action)
                    .into_public(),
            );
            for (uri, body) in all_calls("echo_tool") {
                invalid(&f, &token, uri, body).await;
            }
        }
        assert_eq!(cp_requests(&f).await, 0);
        assert!(f.state.quota_manager.get_stats("test-user").is_none());
        assert_eq!(tracker.usage_pct("tenant-a"), 0.0);
        assert_eq!(budget.department_count(), 0);

        // A non-administrative challenge on the same route must charge the attempt.
        replace_tool(&f, protected_tool("echo_tool").into_public());
        let (status, h, _) =
            post_raw(&f, REST, Some(&token), &rpc_call("echo_tool")["params"]).await;
        assert_eq!(status, 401);
        assert_eq!(h["www-authenticate"], step_up(LEVEL, REST));
        assert_eq!(
            f.state
                .quota_manager
                .get_stats("test-user")
                .unwrap()
                .daily_count,
            1
        );
        assert!(tracker.usage_pct("tenant-a") > 0.0);
        assert_eq!(budget.department_count(), 1);
    }
}

// Change the real registry immediately after the first policy lookup.
struct ChangingTool(
    std::sync::Weak<crate::mcp::tools::ToolRegistry>,
    Option<Action>,
);

#[async_trait]
impl Tool for ChangingTool {
    fn name(&self) -> &str {
        "echo_tool"
    }
    fn description(&self) -> &str {
        "Registry change"
    }
    fn input_schema(&self) -> ToolSchema {
        empty_schema()
    }
    fn required_action(&self) -> Action {
        Action::Read
    }
    fn step_up(&self) -> (Option<&str>, Option<u64>) {
        let registry = self.0.upgrade().unwrap();
        assert!(registry.unregister(self.name()));
        match self.1 {
            None => (),
            Some(Action::Read) => registry.register(Arc::new(EchoTool)),
            Some(action) => registry.register(Arc::new(
                protected_tool(self.name())
                    .with_action(action)
                    .into_public(),
            )),
        }
        (Some("2"), None)
    }
    async fn execute(&self, _: Value, _: &ToolContext) -> Result<ToolResult, ToolError> {
        panic!("removed tool executed")
    }
}

#[tokio::test]
async fn regression_numeric_acr_registry_change() {
    let f = shared_tool_fixture().await;
    let token = f.token(fresh(json!(2)));
    for replacement in [None, Some(Action::Read), Some(Action::ManageUsers)] {
        for (uri, body) in all_calls("echo_tool").into_iter().rev() {
            replace_tool(
                &f,
                ChangingTool(Arc::downgrade(&f.state.tool_registry), replacement),
            );
            invalid(&f, &token, uri, body).await;
        }
    }
    assert_eq!(cp_requests(&f).await, 0);
}

#[tokio::test]
async fn regression_numeric_acr_strict_transports() {
    let f = protected(false, 0).await;
    for acr in [json!(2), json!(2.0), json!(true), json!({}), json!([])] {
        let token = f.token(fresh(acr));
        for (uri, body) in calls("primary") {
            invalid(&f, &token, uri, body).await;
        }
        for uri in ["/mcp", "/mcp/sse"] {
            invalid(&f, &token, uri, json!([rpc_call("echo_tool")])).await;
            invalid(
                &f,
                &token,
                uri,
                json!({"jsonrpc":"2.0","id":"list","method":"tools/list"}),
            )
            .await;
        }
    }
    assert_eq!(cp_requests(&f).await, 0);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_numeric_acr_admin_http() {
    for enabled in [true, false] {
        let f = Fixture::new(|c| {
            c.admin_api_token = Some("fixture-admin".into());
            c.admin_require_strong_auth = Some(enabled);
        })
        .await;
        for valid in [false, true] {
            let token = if valid && !enabled {
                "fixture-admin".to_owned()
            } else {
                f.token(
                    json!({"aud":"stoa-mcp-gateway","acr":if valid {json!("2")} else {json!(2)},
                    "scope":"stoa:admin","realm_access":{"roles":["cpi-admin"]}}),
                )
            };
            let req = Request::get("/admin/health")
                .header("Authorization", format!("Bearer {token}"))
                .body(Body::empty())
                .unwrap();
            let response = crate::build_router(f.state.clone())
                .oneshot(req)
                .await
                .unwrap();
            if valid {
                assert_eq!(response.status(), 200);
                continue;
            }
            assert_eq!(response.status(), 401);
            let (parts, body) = response.into_parts();
            let bytes = to_bytes(body, 4096).await.unwrap();
            if enabled {
                assert_eq!(
                    parts.headers["www-authenticate"],
                    step_up(
                        r#"Bearer error="insufficient_user_authentication""#,
                        "/admin/health"
                    )
                );
                assert_eq!(
                    bytes,
                    "Administrative JWT with strong authentication required"
                );
            } else {
                assert!(!parts.headers.contains_key("www-authenticate"));
                assert!(bytes.is_empty());
            }
        }
    }
}

#[tokio::test]
async fn regression_numeric_acr_semantic_cache() {
    let f = bound(
        false,
        0,
        json!({"side_effects":"read","max_auth_age_secs":300}),
    )
    .await;
    let cache = &f.state.semantic_cache;
    let args = rpc_call("echo_tool")["params"]["arguments"].clone();
    cache
        .put(
            "echo_tool",
            "tenant-a",
            &args,
            json!({"content":[{"type":"text","text":"cached"}]}),
        )
        .await;
    let bad = f.token(fresh(json!(2)));
    for (uri, body) in calls("echo_tool") {
        let (status, h, _) = post_raw(&f, uri, Some(&bad), &body).await;
        assert_eq!(status, 401);
        assert_eq!(h["www-authenticate"], step_up(AGE, uri));
    }
    assert_eq!((cache.stats().hits, cache.stats().misses), (0, 0));
    let good = f.token(fresh(json!("2")));
    let (status, _, body) = post_raw(&f, REST, Some(&good), &rpc_call("echo_tool")["params"]).await;
    assert_eq!(status, 200, "{body}");
    assert_eq!(cache.stats().hits, 1);
    assert!(body.to_string().contains("cached"));
    f.server.verify().await;
}

#[tokio::test]
async fn regression_numeric_acr_duplicate_keys() {
    // Flatten two maps directly into the signed payload to preserve both keys.
    #[derive(serde::Serialize)]
    struct Duplicate {
        #[serde(flatten)]
        first: Value,
        #[serde(flatten)]
        second: Value,
    }
    let f = protected(false, 0).await;
    let now = chrono::Utc::now().timestamp();
    let mut header = jsonwebtoken::Header::new(jsonwebtoken::Algorithm::RS256);
    header.kid = Some("test-key".into());
    let key = jsonwebtoken::EncodingKey::from_rsa_pem(test_signing_pem().as_bytes()).unwrap();
    for (first, second) in [(json!(2), json!("2")), (json!("2"), json!(2))] {
        let claims = Duplicate {
            first: json!({"acr":first, "sub":"test-user","iss":format!("{}/realms/stoa",f.server.uri()),
                "aud":"control-plane-api","scope":"stoa:read stoa:write","tenant_id":"tenant-a",
                "iat":now,"exp":now+300,"auth_time":now}),
            second: json!({"acr":second}),
        };
        assert_eq!(
            serde_json::to_string(&claims)
                .unwrap()
                .matches("\"acr\"")
                .count(),
            2
        );
        let token = jsonwebtoken::encode(&header, &claims, &key).unwrap();
        for (uri, body) in calls("echo_tool") {
            invalid(&f, &token, uri, body).await;
        }
    }
    assert_eq!(cp_requests(&f).await, 0);
    f.server.verify().await;
}

fn with_cert(req: axum::http::request::Builder, hex: &str) -> axum::http::request::Builder {
    req.header("X-SSL-Client-Verify", "SUCCESS")
        .header("X-SSL-Client-Fingerprint", hex.repeat(32))
}

#[tokio::test]
async fn regression_numeric_acr_mtls() {
    use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
    let mut f = protected(false, 0).await;
    f.state.config.mtls.enabled = true;
    f.state.config.mtls.require_binding = true;
    let mut claims = fresh(json!(2));
    claims["cnf"] = json!({"x5t#S256":URL_SAFE_NO_PAD.encode([0xab;32])});
    let token = f.token(claims.clone());
    for (uri, body) in calls("echo_tool") {
        for cert in [None, Some("cd"), Some("ab")] {
            let mut req = request(uri, &token);
            if let Some(hex) = cert {
                req = with_cert(req, hex);
            }
            let (code, h, b) = send_raw(&f, req, &body).await;
            assert_eq!(code, 401, "{uri} {b}");
            if cert == Some("ab") {
                assert_eq!(h["www-authenticate"], step_up(FULL, uri));
            } else {
                assert_eq!(
                    h["www-authenticate"],
                    if uri == "/mcp" {
                        metadata(uri)
                    } else {
                        invalid_token(uri)
                    }
                );
            }
        }
    }
    // A non-MCP route goes through the separate mTLS binding middleware.
    claims["aud"] = json!("stoa-mcp-gateway");
    for (acr, status) in [(json!(2), 401), (json!("2"), 404)] {
        claims["acr"] = acr;
        let req = with_cert(request("/soap/probe", &f.token(claims.clone())), "ab");
        let (actual, headers, _) = send_raw(&f, req, &json!({})).await;
        assert_eq!(actual, status);
        assert!(!headers.contains_key("www-authenticate"));
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_numeric_acr_direct_identity() {
    let f = shared_tool_fixture().await;
    let poll = axum::Router::new()
        .route(
            "/events",
            axum::routing::get(crate::events::polling::poll_events),
        )
        .with_state(f.state.clone());
    for valid in [false, true] {
        let token = f.token(json!({
            "aud":["control-plane-api","stoa-mcp-gateway"],
            "acr":if valid {json!("2")} else {json!(2)}
        }));
        let req = Request::get("/events")
            .header("Authorization", format!("Bearer {token}"))
            .body(Body::empty())
            .unwrap();
        let identity = crate::telemetry::verified_request_identity(&f.state, req.headers()).await;
        assert_eq!(identity.is_some(), valid);
        let response = poll.clone().oneshot(req).await.unwrap();
        if valid {
            assert_eq!(response.status(), 200);
        } else {
            assert_eq!(response.status(), 401);
            assert_eq!(response.headers()["www-authenticate"], METADATA);
            let bytes = to_bytes(response.into_body(), 4096).await.unwrap();
            assert_eq!(
                serde_json::from_slice::<Value>(&bytes).unwrap(),
                json!({"error":"unauthorized","message":"Invalid token"})
            );
        }
    }
}
