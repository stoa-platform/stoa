// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use super::*;
use std::sync::atomic::Ordering;

const REST: &str = "/mcp/tools/call";
const INVOKE: &str = "/mcp/v1/tools/invoke";
const DUP: &str = "duplicate_json_key";
const NULL_HASH: &str = "74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b";

fn mint(f: &Fixture, fields: &str) -> String {
    use jsonwebtoken::{Algorithm, EncodingKey};
    let now = chrono::Utc::now().timestamp();
    let raw = format!(
        r#"{{"sub":"test-user","exp":{},"iat":{now},"iss":"{}/realms/stoa","aud":"control-plane-api","azp":"test-client","tenant_id":"tenant-a","scope":"stoa:read stoa:write",{fields}}}"#,
        now + 300,
        f.server.uri()
    );
    let mut header = jsonwebtoken::Header::new(Algorithm::RS256);
    header.kid = Some("test-key".into());
    let key =
        EncodingKey::from_rsa_pem(crate::auth::jwt::tests::test_signing_pem().as_bytes()).unwrap();
    use base64::{engine::general_purpose::URL_SAFE_NO_PAD as B64, Engine};
    let message = format!(
        "{}.{}",
        B64.encode(serde_json::to_vec(&header).unwrap()),
        B64.encode(raw)
    );
    let signature = jsonwebtoken::crypto::sign(message.as_bytes(), &key, Algorithm::RS256).unwrap();
    format!("{message}.{signature}")
}

fn rpc(params: &str) -> String {
    format!(r#"{{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{params}}}"#)
}

async fn ws(f: &Fixture, token: &str, text: &str) -> Value {
    use crate::mcp::session::{Session, SessionOwner};
    let mut headers = axum::http::HeaderMap::new();
    headers.insert("authorization", format!("Bearer {token}").parse().unwrap());
    let auth = crate::mcp::handlers::extract_auth_context(&f.state, &headers)
        .await
        .unwrap();
    f.state
        .session_manager
        .create(Session::owned(
            "strict".into(),
            SessionOwner::from_auth(&auth),
        ))
        .await;
    let reply = crate::mcp::ws::handle_ws_text_message(text, &f.state, &headers, "strict")
        .await
        .unwrap()
        .unwrap();
    serde_json::from_str(&reply).unwrap()
}

fn idle(f: &Fixture) {
    assert_eq!(f.state.idempotency.1.load(Ordering::Relaxed), 0);
    assert_eq!(
        f.state
            .pending_requests
            .registrations
            .load(Ordering::Relaxed),
        0
    );
}

async fn keyed(
    f: &Fixture,
    uri: &str,
    token: &str,
    body: &str,
    key: &str,
) -> (u16, axum::http::HeaderMap, Value) {
    let req = Request::post(uri)
        .header("Authorization", format!("Bearer {token}"))
        .header("Content-Type", "application/json")
        .header("Idempotency-Key", key);
    send_raw(f, req, &body).await
}

fn rpc_error(body: &Value, code: i64, reason: &str) {
    assert_eq!(body["error"]["code"], code, "{body}");
    let data = &body["error"]["data"];
    assert_eq!(data["reason"], reason);
    assert_eq!(data["httpStatus"], 400);
    assert!(data["decision_id"].is_string());
}

async fn duplicates(cases: &[&str]) {
    let f = bound(true, 0, json!({})).await;
    let token = f.token(json!({}));
    let dir = f.state.config.decisions_dir.as_deref().unwrap();
    let mut seen = 0;
    for raw in cases {
        for (uri, body) in [(REST, raw.to_string()), ("/mcp", rpc(raw))] {
            let (s, h, b) = keyed(&f, uri, &token, &body, "dup").await;
            if uri == REST {
                assert_eq!(s, 400, "{b}");
                assert!(b.to_string().contains(DUP));
            } else {
                assert_eq!(s, 200);
                rpc_error(&b, -32600, DUP);
                assert_eq!(b["id"], 7);
            }
            let r = new_record(dir, &mut seen, &h);
            assert_eq!(r["reason"], DUP);
            assert_eq!(r["args_sha256"], NULL_HASH);
            assert!(!format!("{b}{r}").contains("sensitive"));
            idle(&f);
        }
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_duplicate_argument_key_rejected() {
    duplicates(&[
        r#"{"name":"echo_tool","arguments":{"sensitive":1,"sensitive":2}}"#,
        r#"{"name":"echo_tool","arguments":{"x":2,"x":1}}"#,
        r#"{"name":"echo_tool","arguments":{"x":[{"y":1,"y":1}]}}"#,
        r#"{"name":"echo_tool","unknown":{"a":1,"a":2,"a":3}}"#,
        r#"{"name":"echo_tool","arguments":{"$serde_json::private::RawValue":"{}"}}"#,
        r#"{"name":"echo_tool","arguments":{"\u0024serde_json::private::Number":"2"}}"#,
    ])
    .await;
}

#[tokio::test]
async fn regression_a2_duplicate_escaped_key_rejected() {
    duplicates(&[r#"{"name":"echo_tool","arguments":{"a":1,"\u0061":1}}"#]).await;
}

#[tokio::test]
async fn regression_a2_duplicate_tool_name_rejected() {
    duplicates(&[r#"{"name":"sensitive","name":"echo_tool"}"#]).await;
}

#[tokio::test]
async fn regression_a2_duplicate_arguments_member_rejected() {
    duplicates(&[r#"{"name":"echo_tool","arguments":{},"arguments":{}}"#]).await;
}

#[tokio::test]
async fn regression_a2_duplicate_invoke_envelope_and_auth() {
    let f = bound(true, 0, json!({})).await;
    let token = f.token(json!({}));
    for raw in [
        r#"{"tool":"sensitive","tool":"echo_tool"}"#,
        r#"{"jsonrpc":"2.0","id":"reply","result":{"action":"decline","action":"accept"}}"#,
    ] {
        let (s, _, b) = keyed(&f, INVOKE, &token, raw, "dup").await;
        assert_eq!(s, 400);
        assert!(b.to_string().contains(DUP));
    }
    for field in [
        r#""method":"ping""#,
        r#""params":{}"#,
        r#""jsonrpc":"2.0""#,
        r#""\u0069d":7"#,
    ] {
        let raw = rpc("{}").replacen('{', &format!("{{{field},"), 1);
        for uri in ["/mcp", "/mcp/sse"] {
            let (s, _, b) = keyed(&f, uri, &token, &raw, "dup").await;
            assert_eq!(s, 200);
            rpc_error(&b, -32600, DUP);
            assert_eq!(
                b["id"],
                if field.contains("0069") {
                    Value::Null
                } else {
                    json!(7)
                }
            );
        }
    }
    let raw = r#"{"name":"echo_tool","arguments":{"x":0,"x":1}}"#;
    for (uri, body) in [(REST, raw.to_owned()), ("/mcp", rpc(raw))] {
        let (s, _, b) = keyed(&f, uri, "invalid", &body, "dup").await;
        assert_eq!(s, 401);
        assert!(!b.to_string().contains(DUP));
    }
    idle(&f);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_duplicate_batch_ws_and_a2a() {
    let f = rar(false, 1).await;
    let token = f.token(json!({}));
    let bad = rpc(r#"{"name":"echo_tool","arguments":{"x":1,"x":1}}"#);
    let valid = rpc(r#"{"name":"echo_tool","arguments":[{"x":1},{"x":2}]}"#)
        .replace("\"id\":7", "\"id\":8");
    let (_, b) = f
        .post_with_tenants("/mcp", Some(&token), format!("[{bad},{valid}]"), &[])
        .await;
    rpc_error(&b[0], -32600, DUP);
    assert_eq!(b[0]["id"], 7);
    assert_eq!(b[1]["id"], 8);
    assert!(b[1]["result"].is_object());
    rpc_error(&ws(&f, &token, &bad).await, -32600, DUP);
    rpc_error(&ws(&f, &token, &format!("[{bad}]")).await[0], -32600, DUP);
    let raw = r#"{"jsonrpc":"2.0","id":7,"method":"tasks/send","params":{"id":"a","message":{"role":"user","parts":[{"type":"data","data":{"tool":"echo_tool","arguments":{"x":1,"x":1}}}]}}}"#;
    let (_, b) = f.post_with_tenants("/a2a", Some(&token), raw, &[]).await;
    rpc_error(&b, -32600, DUP);
    idle(&f);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_duplicate_authorization_details_rejected() {
    let f = protected(true, 0).await;
    for fields in [
        r#""authorization_details":[],"authorization_details":[]"#,
        r#""authorization_details":[{"tool":"x","tool":"y"}]"#,
        r#""authorization_details":[{"type":"x","type":"x"}]"#,
        r#""authorization_details":[{"args_sha256":"x","args_sha256":"y"}]"#,
        r#""authorization_details":[{"type":"other"},{"items":[{"x":1,"\u0078":1}]}]"#,
        r#""authorization_details":[{"$serde_json::private::RawValue":"{}"}]"#,
        r#""authorization_details":[{"\u0024serde_json::private::Number":"1"}]"#,
    ] {
        for acr in ["2", r#""2""#] {
            let token = mint(&f, &format!(r#""acr":{acr},{fields}"#));
            let raw = r#"{"name":"echo_tool"}"#;
            for (uri, body) in [(REST, raw.to_owned()), ("/mcp", rpc(raw))] {
                let (s, h, b) = keyed(&f, uri, &token, &body, "dup").await;
                assert_eq!(s, 401);
                assert_eq!(
                    b.get("message").unwrap_or(&b["error"]["message"]),
                    "Invalid token"
                );
                let records = journal_records(f.state.config.decisions_dir.as_deref().unwrap());
                let r = records
                    .iter()
                    .find(|r| r["decision_id"] == h["x-stoa-decision-id"].to_str().unwrap())
                    .unwrap();
                assert_eq!(r["reason"], "invalid_token");
                assert_eq!(r["user"], "");
            }
        }
    }
    idle(&f);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_syntax_depth_and_range() {
    let f = rar(false, 0).await;
    let token = f.token(json!({}));
    let deep = format!("{}0{}", "[".repeat(10000), "]".repeat(10000));
    for n in [
        "1e400",
        "1e999999999999999999999",
        "01",
        "[1,",
        deep.as_str(),
    ] {
        let body = amount(n);
        assert_eq!(keyed(&f, REST, &token, &body, "invalid").await.0, 400);
        let (s, _, b) = keyed(&f, "/mcp", &token, &rpc(&body), "invalid").await;
        assert_eq!(s, 200);
        assert_eq!(b["error"]["code"], -32700);
    }
    idle(&f);
    f.server.verify().await;
}
fn amount(n: &str) -> String {
    format!(r#"{{"name":"legacy_echo","arguments":{{"amount":{n}}}}}"#)
}
