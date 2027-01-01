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
// Independent vectors: hashlib.sha256(('{"amount":' + literal + '}').encode()).hexdigest()
const NUMBERS: &[(&str, &str)] = &[
    (
        "1e2",
        "c690f8676163df1116e5e197db2103b78f473c5b15b933c412d708ea0be0a77d",
    ),
    (
        "1E2",
        "463c2f27832170dabea2b2c0595099596a21b5788971760e7856c2ed29764c63",
    ),
    (
        "1e+2",
        "b4dbbf856d0454639feb0dd67d057831bd0ace1a5053ec17b1c3b3e2b4073891",
    ),
    (
        "1e02",
        "5f9306fd82be348bfa2f29c0029684c7b01bfd3c401242146e42c653b0ca18fd",
    ),
    (
        "100.00",
        "cb5c211d8c627435056670e8e945d95601ef698f62564ccae72906bd758e88f4",
    ),
    (
        "-0",
        "e777cd62f2e79273c696585cd243a2b9b145aa635b0f665011fe46928fae9e23",
    ),
    (
        "-0.0",
        "a530884211d50582f14994368b1a5c105993e0657301398836e51d4104b79518",
    ),
    (
        "0.10000000000000000000000000000001",
        "d8d2ecb63de85952b5bb4d1976e51ea96be14dbca9c1397aac706106fedb9eec",
    ),
    (
        "18446744073709551615",
        "2b71416b8dadcc55fe77b88c1b7b306e5c4b8fefbecebc333e99ee7c91b5be37",
    ),
    (
        "18446744073709551616",
        "0c167907ecb03227526042bf83549a6608493f9d786dc9dc31bc32640ff9ffcd",
    ),
    (
        "18446744073709551617",
        "7c370157fa61cabedcdc1fcb153f1a79a21a864a10ffb1a51764528f4da8c30a",
    ),
    (
        "-9223372036854775809",
        "0c87da09ba45c093c4c83824576f356913bc213e92b09cccbadd2ec3be1c7e53",
    ),
    (
        "1",
        "c2b11e657e12fd177359627ca89412018e2274d0873cfbfcf1fc50f685582e9e",
    ),
    (
        "1.0",
        "33de929d2ca0f46c2567b81722557a14506bdd2eab62fc49629b528fb980905f",
    ),
    (
        "100.0",
        "71c808f75582b17e6994b9f68ed2cc4217f8b13f1e9f495db3fe28e61f3168a1",
    ),
    (
        "0.1",
        "49ad50cd597e508a22be26466f1664fab1628b493f4496f7cc82250d33c1540b",
    ),
    (
        "1.8446744073709552e+19",
        "904c42ea36ee0ecd0ea3cd38b8f4ce8093d8ed2a39a238d19c7255e52f41978a",
    ),
    (
        "-9.223372036854776e+18",
        "1a2f3f611ca44015f8eaf7de4901d67b861e8a490d103632fa28ca694c55baf0",
    ),
    (
        "9007199254740992",
        "a2102c7fa09a83bf190218094fc70210b6ae22b18f2669457afe43fd8d00f107",
    ),
    (
        "9007199254740993",
        "966c9a58ed6d8395e0ffaeba3958485187f471700366321f994f83767dd33195",
    ),
];

fn signed(f: &Fixture, hash: &str) -> String {
    mint(
        f,
        &format!(
            r#""authorization_details":[{{"type":"mcp_tool_call","tool":"echo_tool","args_sha256":"{hash}"}}]"#
        ),
    )
}

async fn upstream(f: &Fixture) -> Vec<wiremock::Request> {
    f.server
        .received_requests()
        .await
        .unwrap()
        .into_iter()
        .filter(|r| r.url.path() == "/probe")
        .collect()
}

#[tokio::test]
async fn regression_a2_exact_number_literal_accepted() {
    let f = rar(true, 2 * NUMBERS.len() as u64).await;
    let mut seen = 0;
    for &(n, hash) in NUMBERS {
        let token = signed(&f, hash);
        for (uri, body) in [(REST, amount(n)), ("/mcp", rpc(&amount(n)))] {
            let (s, h, b) = keyed(&f, uri, &token, &body, &format!("{seen}")).await;
            assert_eq!(s, 200, "{n} {b}");
            assert!(
                b.get("result").unwrap_or(&b)["content"].is_array(),
                "{n} {b}"
            );
            let record = new_record(
                f.state.config.decisions_dir.as_deref().unwrap(),
                &mut seen,
                &h,
            );
            assert_eq!(record["args_sha256"], hash);
            let hits = upstream(&f).await;
            assert_eq!(hits.len(), seen);
            assert_eq!(
                hits.last().unwrap().body,
                format!(r#"{{"amount":{n}}}"#).as_bytes()
            );
        }
    }
    f.server.verify().await;
}

async fn crossed(pairs: &[(usize, usize)]) {
    let f = bound(true, 0, json!({"require_authorization_details":true})).await;
    for &(a, b) in pairs {
        for (sent, authorized) in [(a, b), (b, a)] {
            let token = signed(&f, NUMBERS[authorized].1);
            let raw = amount(NUMBERS[sent].0);
            for (uri, body) in [(REST, raw.clone()), ("/mcp", rpc(&raw))] {
                let (s, _, reply) = keyed(&f, uri, &token, &body, "cross").await;
                if uri == REST {
                    assert_eq!(s, 403)
                } else {
                    assert_eq!(reply["error"]["data"]["httpStatus"], 403);
                }
                idle(&f);
            }
        }
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_large_integers_distinct() {
    crossed(&[(9, 10), (18, 19)]).await
}
#[tokio::test]
async fn regression_a2_integer_and_decimal_still_distinct() {
    crossed(&[(12, 13)]).await
}
#[tokio::test]
async fn regression_a2_rewritten_digest_refused() {
    crossed(&[
        (0, 14),
        (1, 14),
        (2, 14),
        (3, 14),
        (4, 14),
        (5, 6),
        (7, 15),
        (9, 16),
        (10, 16),
        (11, 17),
    ])
    .await
}

#[tokio::test]
async fn regression_a2_idempotency_exact_and_conflict() {
    let f = rar(true, 1).await;
    for (index, status) in [(4, 200), (4, 200), (14, 409)] {
        let (n, hash) = NUMBERS[index];
        let (s, _, b) = keyed(&f, REST, &signed(&f, hash), &amount(n), "same").await;
        assert_eq!(s, status, "{b}");
    }
    let (_, _, b) = keyed(
        &f,
        "/mcp",
        &signed(&f, NUMBERS[14].1),
        &rpc(&amount("100.0")),
        "same",
    )
    .await;
    assert_eq!(b["error"]["code"], -32009);
    assert_eq!(upstream(&f).await[0].body, br#"{"amount":100.00}"#);
    f.server.verify().await;
}

#[tokio::test]
#[ignore = "requires STOA_TEST_IDEMPOTENCY_DATABASE_URL"]
async fn regression_a2_old_postgres_digest_conflicts() {
    let db = crate::mcp::idempotency::Sandbox::new().await;
    let mut old = rar(true, 1).await;
    old.state.idempotency = db.replica();
    // Seed exactly the retained digest that the old gateway stored for 100.00.
    assert_eq!(
        keyed(
            &old,
            REST,
            &signed(&old, NUMBERS[14].1),
            &amount("100.0"),
            "prior"
        )
        .await
        .0,
        200
    );
    db.wait_until_only_completed().await;
    let mut new = rar(true, 0).await;
    new.state.idempotency = db.replica();
    assert_eq!(
        keyed(
            &new,
            REST,
            &signed(&new, NUMBERS[4].1),
            &amount("100.00"),
            "prior"
        )
        .await
        .0,
        409
    );
    new.server.verify().await;
    db.cleanup().await;
}

#[tokio::test]
async fn regression_a2_exact_ws_batch_invoke_and_a2a() {
    let f = rar(true, 4).await;
    let token = signed(&f, NUMBERS[1].1);
    let params = amount("1E2");
    let raw = rpc(&params);
    assert!(ws(&f, &token, &raw).await["result"].is_object());
    let a2a = r#"{"jsonrpc":"2.0","id":7,"method":"tasks/send","params":{"id":"a","message":{"role":"user","parts":[{"type":"text","text":"ok"},{"type":"data","data":{"tool":"echo_tool","arguments":{"amount":1E2}}}]}}}"#;
    for (uri, body) in [
        ("/mcp/sse", format!("[{raw}]")),
        (INVOKE, params.replace("name", "tool")),
        ("/a2a", a2a.into()),
    ] {
        let (s, b) = f.post_with_tenants(uri, Some(&token), body, &[]).await;
        assert_eq!(s, 200, "{b}");
        assert!(b.get("error").is_none(), "{b}");
    }
    for hit in upstream(&f).await {
        assert_eq!(hit.body, br#"{"amount":1E2}"#)
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_masking_approval_and_bytes() {
    let mut f = bound(true, 1, json!({"require_authorization_details":true})).await;
    f.state.config.guardrails_pii_enabled = true;
    f.state.config.guardrails_pii_redact = true;
    let hash = "f60f38ed23d36c7d55b64fa82ed870f3f03a30a7ad33386dfd28618bd0e2e358";
    let token = signed(&f, hash);
    let router = crate::build_router(f.state.clone());
    let (session, mut stream) = open_stream(&router, &token).await;
    let post = |uri: &str, body: String| {
        let req = Request::post(uri)
            .header("Authorization", format!("Bearer {token}"))
            .header("Content-Type", "application/json")
            .header("Mcp-Session-Id", &session)
            .body(Body::from(body))
            .unwrap();
        router.clone().oneshot(req)
    };
    let expected = r#"{"amount":1e2,"who":"[REDACTED]"}"#;
    let call = post(
        REST,
        r#"{"name":"echo_tool","arguments":{"who":"sample@example.test","amount":1e2}}"#.into(),
    );
    let client = async {
        let prompt = next_prompt(&mut stream).await;
        assert!(prompt["params"]["message"]
            .as_str()
            .unwrap()
            .contains(expected));
        assert!(!prompt.to_string().contains("example.test"));
        let id = &prompt["id"];
        for (extra, status) in [(r#""action":"decline","#, 400), ("", 202)] {
            let reply = format!(
                r#"{{"jsonrpc":"2.0","id":{id},"result":{{{extra}"action":"accept","content":{{"approved":true}}}}}}"#
            );
            assert_eq!(post(INVOKE, reply).await.unwrap().status(), status);
        }
    };
    let (response, ()) = tokio::join!(call, client);
    assert_eq!(response.unwrap().status(), 200);
    let records = journal_records(f.state.config.decisions_dir.as_deref().unwrap());
    assert_eq!(records.len(), 2);
    assert!(records.iter().any(|r| r["args_sha256"] == hash));
    assert_eq!(upstream(&f).await[0].body, expected.as_bytes());
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_query_path_and_cache() {
    let f = shared_tool_fixture().await;
    let url = f.server.uri();
    replace_tool(
        &f,
        DynamicTool::new("echo_tool", "read", url, "GET", empty_schema(), "tenant-a")
            .with_path_pattern("/items/{id}"),
    );
    Mock::given(method("GET"))
        .and(path("/items/1e%2B2"))
        .and(wiremock::matchers::query_param("n", "100.00"))
        .respond_with(ResponseTemplate::new(200))
        .expect(1)
        .mount(&f.server)
        .await;
    let raw = r#"{"name":"echo_tool","arguments":{"n":100.00,"id":1e+2}}"#;
    let token = signed(
        &f,
        "12454d4b4b9f0bd38a6c84ecc520bfebb5c9c4fbba9944a1f65a662474cae6c9",
    );
    let (status, b) = f.post_with_tenants(REST, Some(&token), raw, &[]).await;
    assert_eq!(status, 200, "{b}");
    f.server.verify().await;

    let f = shared_tool_fixture().await;
    replace_tool(
        &f,
        DynamicTool::new(
            "echo_tool",
            "read",
            format!("{}/probe", f.server.uri()),
            "GET",
            empty_schema(),
            "tenant-a",
        ),
    );
    Mock::given(method("GET"))
        .and(path("/probe"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({"ok":true})))
        .expect(2)
        .mount(&f.server)
        .await;
    for i in [9, 10, 9] {
        let (n, hash) = NUMBERS[i];
        let (status, b) = f
            .post_with_tenants(REST, Some(&signed(&f, hash)), amount(n), &[])
            .await;
        assert_eq!(status, 200, "{b}");
    }
    assert_eq!(f.state.semantic_cache.stats().hits, 1);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_omitted_arguments() {
    let f = rar(true, 2).await;
    let raw = r#"{"name":"echo_tool"}"#;
    let empty = "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a";
    for (uri, body, h) in [(REST, raw.to_owned(), NULL_HASH), ("/mcp", rpc(raw), empty)] {
        let (s, b) = f
            .post_with_tenants(uri, Some(&signed(&f, h)), body, &[])
            .await;
        assert_eq!(s, 200);
        assert!(b.get("result").unwrap_or(&b)["content"].is_array());
    }
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_nested_escaped_strings_and_numbers() {
    let f = rar(true, 1).await;
    let token = signed(
        &f,
        "d6210f50c3a1bcb30ae9e90c0b725fd8fcf2dd2d9a1b5c026b65f300fbbce753",
    );
    let raw = r#"{"name":"echo_tool","arguments":{"x":1e+2,"ids":[{"z":-0,"a":"\u00e9"}]}}"#;
    let (s, b) = f.post_with_tenants(REST, Some(&token), raw, &[]).await;
    assert_eq!(s, 200, "{b}");
    assert_eq!(
        upstream(&f).await[0].body,
        r#"{"ids":[{"a":"é","z":-0}],"x":1e+2}"#.as_bytes()
    );
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_value_only_refuses_before_reservation() {
    let f = shared_tool_fixture().await;
    replace_tool(&f, EchoTool);
    let token = signed(&f, NUMBERS[4].1);
    let (s, _, _) = keyed(&f, REST, &token, &amount("100.00"), "value").await;
    assert_eq!(s, 403);
    idle(&f);
}

const TYPE: &str = "argument_type_mismatch";

fn declare(f: &Fixture, properties: Value, approval: bool) {
    let schema = crate::mcp::tools::dynamic_tool::schema_from_value(
        &json!({"type":"object","properties":properties}),
    );
    replace_tool(
        f,
        DynamicTool::new(
            "echo_tool",
            "quote",
            format!("{}/probe", f.server.uri()),
            "POST",
            schema,
            "tenant-a",
        )
        .with_human_approval(approval),
    );
}

#[tokio::test]
async fn regression_a2_string_schema_rejects_number() {
    let f = rar(false, 0).await;
    declare(
        &f,
        json!({
            "amount":{"type":"string"},
            "maybe":{"type":["string","null"]},
            "nested":{"properties":{"amount":{"type":"string"}}},
            "array":{"type":"array","items":{"type":"string"}},
            "items":{"items":{"properties":{"value":{"type":"string"}}}}
        }),
        true,
    );
    let token = f.token(json!({}));
    let mut seen = 0;
    for args in [
        r#"{"amount":1}"#,
        r#"{"maybe":-0}"#,
        r#"{"nested":{"amount":1e2}}"#,
        r#"{"array":["ok",2]}"#,
        r#"{"items":[{},{"value":100.00}]}"#,
    ] {
        let raw = format!(r#"{{"name":"legacy_echo","arguments":{args}}}"#);
        for (uri, body) in [
            (REST, raw.clone()),
            (INVOKE, raw.replace("name", "tool")),
            ("/mcp", rpc(&raw)),
        ] {
            let (s, h, b) = keyed(&f, uri, &token, &body, "no-reservation").await;
            if uri == "/mcp" {
                assert_eq!(s, 200);
                rpc_error(&b, -32602, TYPE);
                assert_eq!(b["id"], 7);
            } else {
                assert_eq!(s, 400, "{b}");
                assert!(b.to_string().contains(TYPE));
            }
            let record = new_record(
                f.state.config.decisions_dir.as_deref().unwrap(),
                &mut seen,
                &h,
            );
            assert_eq!(record["reason"], TYPE);
            assert!(!b.to_string().contains("amount"));
            idle(&f);
        }
    }
    rpc_error(&ws(&f, &token, &rpc(&amount("1"))).await, -32602, TYPE);
    let a2a = r#"{"jsonrpc":"2.0","id":7,"method":"tasks/send","params":{"id":"a","message":{"role":"user","parts":[{"type":"data","data":{"tool":"echo_tool","arguments":{"amount":1}}}]}}}"#;
    let (_, b) = f.post_with_tenants("/a2a", Some(&token), a2a, &[]).await;
    assert_eq!(b["error"]["code"], -32602);
    assert_eq!(b["error"]["data"]["reason"], TYPE);
    idle(&f);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_string_schema_unions_and_replay() {
    let f = rar(false, 3).await;
    declare(
        &f,
        json!({"amount":{"type":"string"},"total":{"type":["string","number"]},"n":{"type":["integer","string"]},"price":{"type":"number"}}),
        false,
    );
    let token = f.token(json!({}));
    for raw in [
        r#"{"name":"echo_tool","arguments":{"amount":"100"}}"#,
        r#"{"name":"echo_tool","arguments":{"total":1.0,"n":1.2,"price":0.1}}"#,
    ] {
        assert_eq!(
            f.post_with_tenants(REST, Some(&token), raw, &[]).await.0,
            200
        );
    }
    let raw = amount("100.00");
    declare(&f, json!({}), false);
    assert_eq!(keyed(&f, REST, &token, &raw, "replay").await.0, 200);
    declare(&f, json!({"amount":{"type":"string"}}), false);
    assert_eq!(keyed(&f, REST, &token, &raw, "replay").await.0, 400);
    assert_eq!(f.state.idempotency.1.load(Ordering::Relaxed), 1);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_string_schema_after_permissions_and_step_up() {
    for step in [true, false] {
        let f = Fixture::new(|_| {}).await;
        Mock::given(method("POST"))
            .and(path("/probe"))
            .respond_with(ResponseTemplate::new(200))
            .expect(0)
            .mount(&f.server)
            .await;
        let schema = crate::mcp::tools::dynamic_tool::schema_from_value(
            &json!({"properties":{"amount":{"type":"string"}}}),
        );
        replace_tool(
            &f,
            DynamicTool::new(
                "echo_tool",
                "probe",
                format!("{}/probe", f.server.uri()),
                "POST",
                schema,
                "tenant-a",
            )
            .with_step_up(Some("2".into()), None),
        );
        if !step {
            override_permissions(&f, vec![permission("echo_tool", false)]).await;
        }
        let token = f.token(json!({}));
        let (s, _, b) = keyed(
            &f,
            REST,
            &token,
            &amount("1").replace("legacy_echo", "echo_tool"),
            "denied",
        )
        .await;
        assert_eq!(s, if step { 401 } else { 403 }, "{b}");
        assert!(!b.to_string().contains(TYPE));
        idle(&f);
        f.server.verify().await;
    }
}

#[tokio::test]
async fn regression_a2_fallback_schema_and_exact_authorization() {
    for mode in ["wrong", "string", "exact"] {
        let f = rar(true, u64::from(mode == "exact")).await;
        if mode == "string" {
            declare(&f, json!({"amount":{"type":"string"}}), false);
        }
        let hash = NUMBERS[4].1;
        let other = if mode == "wrong" { NUMBERS[14].1 } else { hash };
        let token = mint(
            &f,
            &format!(
                r#""authorization_details":[{{"type":"mcp_tool_call","tool":"primary","args_sha256":"{hash}"}},{{"type":"mcp_tool_call","tool":"echo_tool","args_sha256":"{other}"}}]"#
            ),
        );
        let body = amount("100.00").replace("legacy_echo", "primary");
        let (s, b) = f.post_with_tenants(REST, Some(&token), body, &[]).await;
        match mode {
            "exact" => {
                assert_eq!(s, 200, "{b}");
                assert_eq!(upstream(&f).await[0].body, br#"{"amount":100.00}"#);
            }
            "string" => {
                assert_eq!(s, 400, "{b}");
                assert!(b.to_string().contains(TYPE));
            }
            _ => assert_eq!(s, 500, "{b}"),
        }
        let records = journal_records(f.state.config.decisions_dir.as_deref().unwrap());
        let target: Vec<_> = records
            .iter()
            .filter(|r| r["tool"] == "echo_tool")
            .collect();
        if mode != "exact" {
            assert_eq!(target.len(), 1);
            assert_eq!(
                target[0]["reason"],
                if mode == "string" {
                    TYPE
                } else {
                    "authorization_details_mismatch"
                }
            );
            assert_eq!(target[0]["args_sha256"], hash);
        }
        idle(&f);
        f.server.verify().await;
    }
}

#[tokio::test]
async fn regression_a2_a2a_redacts_history_and_dispatch() {
    let mut f = rar(true, 1).await;
    f.state.config.guardrails_pii_enabled = true;
    f.state.config.guardrails_pii_redact = true;
    let token = signed(
        &f,
        "f60f38ed23d36c7d55b64fa82ed870f3f03a30a7ad33386dfd28618bd0e2e358",
    );
    let raw = r#"{"jsonrpc":"2.0","id":9,"method":"tasks/send","params":{"id":"a","message":{"role":"user","parts":[{"type":"data","data":{"tool":"echo_tool","arguments":{"amount":1e2,"who":"sample@example.test"}}}]}}}"#;
    let (s, b) = f.post_with_tenants("/a2a", Some(&token), raw, &[]).await;
    assert_eq!(s, 200);
    assert!(!b.to_string().contains("example.test"));
    assert_eq!(
        upstream(&f).await[0].body,
        br#"{"amount":1e2,"who":"[REDACTED]"}"#
    );
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_duplicate_after_matching_entry_and_unrelated_claim() {
    let f = rar(true, 1).await;
    let first = format!(
        r#"{{"type":"mcp_tool_call","tool":"echo_tool","args_sha256":"{}"}}"#,
        NUMBERS[4].1
    );
    let token = mint(
        &f,
        &format!(r#""authorization_details":[{first},{{"type":"other","a":{{"b":1,"b":1}}}}]"#),
    );
    assert_eq!(
        keyed(&f, REST, &token, &amount("100.00"), "bad").await.0,
        401
    );
    idle(&f);
    let token = mint(
        &f,
        &format!(r#""authorization_details":[{first}],"other":{{"x":1,"x":2}}"#),
    );
    assert_eq!(
        keyed(&f, REST, &token, &amount("100.00"), "good").await.0,
        200
    );
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_batch_reserved_and_limits() {
    let f = rar(false, 0).await;
    let token = f.token(json!({}));
    let batch = r#"[{"jsonrpc":"2.0","method":"ping","id":"a,]"},{"id":3,"params":{"$serde_json::private::RawValue":"{"}},{"id":{"x":1,"x":2},"method":"ping"}]"#;
    let (_, b) = f.post_with_tenants("/mcp", Some(&token), batch, &[]).await;
    assert_eq!(b[0]["id"], "a,]");
    assert_eq!(b[1]["id"], 3);
    assert_eq!(b[2]["id"], Value::Null);
    for i in [1, 2] {
        rpc_error(&b[i], -32600, DUP);
    }
    let large = amount(&format!(r#""{}""#, "a".repeat(2 * 1024 * 1024)));
    for (uri, body) in [(REST, large.clone()), ("/mcp", rpc(&large))] {
        assert_eq!(keyed(&f, uri, &token, &body, "large").await.0, 413);
    }
    idle(&f);
    f.server.verify().await;
}

#[tokio::test]
async fn regression_a2_a2a_rewritten_digest_journals_exact_denial() {
    let f = rar(true, 0).await;
    let token = signed(&f, NUMBERS[14].1);
    let raw = r#"{"jsonrpc":"2.0","id":9,"method":"tasks/send","params":{"id":"a","message":{"role":"user","parts":[{"type":"data","data":{"tool":"echo_tool","arguments":{"amount":100.00}}}]}}}"#;
    let (s, _) = f.post_with_tenants("/a2a", Some(&token), raw, &[]).await;
    assert_eq!(s, 403);
    let records = journal_records(f.state.config.decisions_dir.as_deref().unwrap());
    assert_eq!(records.len(), 1);
    assert_eq!(records[0]["reason"], "authorization_details_mismatch");
    assert_eq!(records[0]["args_sha256"], NUMBERS[4].1);
    idle(&f);
    f.server.verify().await;
}
