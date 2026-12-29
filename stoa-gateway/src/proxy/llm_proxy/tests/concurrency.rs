use super::*;
use crate::{
    config::{Config, LlmRouterConfig},
    llm::SubscriptionMapping,
};
use futures::StreamExt;
use tokio::time::{sleep, timeout};
use wiremock::matchers::body_json;

const CHAT: &str = "/v1/chat/completions";

async fn gateway(base: String, limit: u32) -> (AppState, MockServer) {
    with_share(base, limit, 0).await
}
async fn with_share(base: String, limit: u32, share: u32) -> (AppState, MockServer) {
    let cp = MockServer::start().await;
    for name in ["a", "b", "other", "alias", "same", "another"] {
        let tenant = if name == "another" { "demo2" } else { "demo" };
        let sub = if matches!(name, "same" | "another") {
            "a"
        } else {
            name
        };
        let body = json!({
            "valid": true, "tenant_id": tenant, "subscription_id": sub,
            "api_id": "chat", "expires_at": null
        });
        Mock::given(path("/v1/subscriptions/validate-key"))
            .and(body_json(json!({"api_key":name})))
            .respond_with(ResponseTemplate::new(200).set_body_json(body))
            .mount(&cp)
            .await;
    }
    let provider = |name: &str| {
        let mut p = make_openai_provider(name);
        p.max_concurrent = limit;
        p.base_url = base.clone();
        let mut value = serde_json::to_value(p).unwrap();
        value["max_concurrent_per_subscription"] = json!(share);
        serde_json::from_value(value).unwrap()
    };
    let config = Config {
        control_plane_url: Some(cp.uri()),
        llm_proxy_enabled: true,
        llm_proxy_api_key: Some("test-upstream".into()),
        llm_proxy_upstream_url: base.clone(),
        llm_router: LlmRouterConfig {
            enabled: true,
            providers: vec![provider("first"), provider("second")],
            subscription_mapping: SubscriptionMapping::from_pairs(vec![
                ("a".into(), "first".into()),
                ("alias".into(), "first".into()),
                ("b".into(), "second".into()),
            ]),
            ..Default::default()
        },
        ..Default::default()
    };
    (AppState::new(config), cp)
}

async fn call(state: &AppState, key: &str) -> Response {
    call_llm_proxy_with_key(state, CHAT, key).await
}
async fn refused(state: &AppState, key: &str) {
    let response = timeout(Duration::from_secs(2), call(state, key))
        .await
        .expect("admission queued");
    assert_eq!(response.status(), 429);
    assert_eq!(response.headers()["retry-after"], "1");
}
async fn started(server: &MockServer) {
    timeout(Duration::from_secs(5), async {
        while server.received_requests().await.unwrap().is_empty() {
            sleep(Duration::from_millis(5)).await;
        }
    })
    .await
    .unwrap();
}
async fn mock(server: &MockServer, response: ResponseTemplate) {
    server.reset().await;
    Mock::given(path(CHAT))
        .respond_with(response)
        .mount(server)
        .await;
}

#[tokio::test]
async fn regression_cab3110_llm_saturated_before_headers_and_cancelled() {
    let upstream = MockServer::start().await;
    let (state, _cp) = gateway(upstream.uri(), 1).await;
    mock(
        &upstream,
        ResponseTemplate::new(200).set_delay(Duration::from_secs(12)),
    )
    .await;
    let copy = state.clone();
    let task = tokio::spawn(async move { call(&copy, "a").await });
    started(&upstream).await;
    refused(&state, "alias").await;
    assert_eq!(upstream.received_requests().await.unwrap().len(), 1);
    task.abort();
    assert!(task.await.unwrap_err().is_cancelled());
    mock(&upstream, ResponseTemplate::new(200)).await;
    assert_eq!(call(&state, "a").await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_llm_sse_capacity_per_backend() {
    let upstream = MockServer::start().await;
    let (state, _cp) = gateway(upstream.uri(), 2).await;
    mock(
        &upstream,
        ResponseTemplate::new(200).set_body_raw("data: first\n\n", "text/event-stream"),
    )
    .await;
    let first = call(&state, "a").await;
    let second = call(&state, "alias").await;
    assert_eq!(
        (first.status(), second.status()),
        (StatusCode::OK, StatusCode::OK)
    );
    sleep(Duration::from_millis(40)).await;
    refused(&state, "a").await;
    refused(&state, "other").await;
    assert_eq!(call(&state, "b").await.status(), 200);
    assert_eq!(upstream.received_requests().await.unwrap().len(), 3);
    assert_eq!(
        axum::body::to_bytes(first.into_body(), 1024).await.unwrap(),
        "data: first\n\n"
    );
    let next = call(&state, "alias").await;
    assert_eq!(next.status(), 200);
    refused(&state, "a").await;
    drop(second);
    assert_eq!(call(&state, "a").await.status(), 200);
    drop(next);
}

#[tokio::test]
async fn regression_cab3110_llm_timeout_error_and_json_release() {
    let upstream = MockServer::start().await;
    let (mut state, _cp) = gateway(upstream.uri(), 1).await;
    state.llm_proxy_client = Client::builder()
        .timeout(Duration::from_millis(500))
        .build()
        .unwrap();
    mock(
        &upstream,
        ResponseTemplate::new(200).set_delay(Duration::from_secs(4)),
    )
    .await;
    assert_eq!(call(&state, "a").await.status(), 502);
    for status in [503, 200, 200] {
        mock(
            &upstream,
            ResponseTemplate::new(status).set_body_json(json!({})),
        )
        .await;
        let response = call(&state, "a").await;
        assert_eq!(response.status(), status);
        assert_eq!(response_json(response).await, json!({}));
    }
}

#[tokio::test]
async fn regression_cab3110_llm_zero_capacity_is_unlimited() {
    let upstream = MockServer::start().await;
    let (state, _cp) = gateway(upstream.uri(), 0).await;
    mock(
        &upstream,
        ResponseTemplate::new(200).set_body_raw("data: first\n\n", "text/event-stream"),
    )
    .await;
    // Keep more streams open than the default would allow, including a static route.
    let mut responses = Vec::new();
    for _ in 0..50 {
        let response = call(&state, "a").await;
        assert_eq!(response.status(), 200);
        responses.push(response);
    }
    assert_eq!(call(&state, "alias").await.status(), 200);
    assert_eq!(call(&state, "other").await.status(), 200);
    assert_eq!(upstream.received_requests().await.unwrap().len(), 52);
}

#[tokio::test]
async fn regression_cab3110_llm_interrupted_sse_releases_slot() {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let (state, _cp) = gateway(format!("http://{}", listener.local_addr().unwrap()), 1).await;
    let (close, signal) = tokio::sync::oneshot::channel();
    tokio::spawn(async move {
        let (mut socket, _) = listener.accept().await.unwrap();
        let mut buf = [0; 4096];
        let _ = socket.read(&mut buf).await.unwrap();
        socket.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: 80\r\n\r\ndata: a\n\n").await.unwrap();
        let _ = signal.await;
        drop(socket);
        let (mut next, _) = listener.accept().await.unwrap();
        let _ = next.read(&mut buf).await.unwrap();
        next.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
            .await
            .unwrap();
    });
    let mut stream = call(&state, "a").await.into_body().into_data_stream();
    assert_eq!(stream.next().await.unwrap().unwrap(), "data: a\n\n");
    refused(&state, "a").await;
    close.send(()).unwrap();
    assert!(stream.next().await.unwrap().is_err());
    assert_eq!(call(&state, "a").await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_llm_disconnected_sse_cancels_upstream() {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let (state, _cp) = gateway(format!("http://{}", listener.local_addr().unwrap()), 1).await;
    let (closed, signal) = tokio::sync::oneshot::channel();
    tokio::spawn(async move {
        let (mut socket, _) = listener.accept().await.unwrap();
        let mut buf = [0; 4096];
        let _ = socket.read(&mut buf).await.unwrap();
        socket.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: 80\r\n\r\ndata: a\n\n").await.unwrap();
        let _ = socket.read_to_end(&mut Vec::new()).await;
        closed.send(()).unwrap();
        let (mut next, _) = listener.accept().await.unwrap();
        let _ = next.read(&mut buf).await.unwrap();
        next.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
            .await
            .unwrap();
    });
    let mut stream = call(&state, "a").await.into_body().into_data_stream();
    assert_eq!(stream.next().await.unwrap().unwrap(), "data: a\n\n");
    drop(stream);
    timeout(Duration::from_secs(3), signal)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(call(&state, "a").await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_llm_static_anthropic_matches_configured_endpoint_only() {
    let upstream = MockServer::start().await;
    let mut p = make_openai_provider("anthropic");
    p.provider = LlmProvider::Anthropic;
    p.base_url = format!("{}/v1/", upstream.uri());
    p.max_concurrent = 1;
    let config = Config {
        llm_proxy_enabled: true,
        llm_proxy_skip_validation: true,
        llm_proxy_upstream_url: upstream.uri(),
        llm_proxy_api_key: Some("test-upstream".into()),
        llm_router: LlmRouterConfig {
            enabled: true,
            providers: vec![p],
            ..Default::default()
        },
        ..Default::default()
    };
    let state = AppState::new(config.clone());
    Mock::given(path("/v1/messages"))
        .respond_with(
            ResponseTemplate::new(200).set_body_raw("data: first\n\n", "text/event-stream"),
        )
        .mount(&upstream)
        .await;
    let active = call_llm_proxy(&state, "/v1/messages").await;
    assert_eq!(active.status(), 200);
    for path in ["/v1/messages", "/v1/messages/count_tokens"] {
        assert_eq!(call_llm_proxy(&state, path).await.status(), 429);
    }
    assert_eq!(upstream.received_requests().await.unwrap().len(), 1);
    assert_eq!(
        axum::body::to_bytes(active.into_body(), 1024)
            .await
            .unwrap(),
        "data: first\n\n"
    );
    assert_eq!(call_llm_proxy(&state, "/v1/messages").await.status(), 200);

    let mut other = config;
    other.llm_router.providers[0].base_url = "https://elsewhere.example".into();
    let other = AppState::new(other);
    let active = call_llm_proxy(&other, "/v1/messages").await;
    assert_eq!(active.status(), 200);
    assert_eq!(call_llm_proxy(&other, "/v1/messages").await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_llm_tcp_stalled_reader() {
    use tokio::{
        io::{AsyncReadExt, AsyncWriteExt},
        net::{TcpListener, TcpSocket},
    };
    let upstream = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let (mut state, _cp) = gateway(format!("http://{}", upstream.local_addr().unwrap()), 1).await;
    state.llm_proxy_client = Client::builder()
        .timeout(Duration::from_secs(300))
        .build()
        .unwrap();
    let tracker = Arc::new(crate::guardrails::TokenBudgetTracker::new(100, 3600));
    state.token_budget = Some(tracker.clone());
    let (full, blocked) = tokio::sync::oneshot::channel();
    let provider = tokio::spawn(async move {
        let (mut socket, _) = upstream.accept().await.unwrap();
        let mut buf = [0; 4096];
        socket.read_exact(&mut buf[..1]).await.unwrap();
        socket.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\ndata: {\"usage\":{\"prompt_tokens\":11,\"completion_tokens\":14}}\n\n").await.unwrap();
        let block = b": ignored padding\n\n".repeat(4096);
        for _ in 0..2048 {
            if timeout(Duration::from_millis(450), socket.write_all(&block))
                .await
                .is_err()
            {
                full.send(()).unwrap();
                let _ = socket.read_to_end(&mut Vec::new()).await;
                return;
            }
        }
        panic!("TCP buffers did not fill")
    });
    let server = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = server.local_addr().unwrap();
    let app = axum::Router::new()
        .route(CHAT, axum::routing::post(llm_proxy_handler))
        .with_state(state.clone());
    let task = tokio::spawn(async move { axum::serve(server, app).await.unwrap() });
    let socket = TcpSocket::new_v4().unwrap();
    socket.set_recv_buffer_size(4096).unwrap();
    let mut client = socket.connect(addr).await.unwrap();
    client.write_all(format!("POST {CHAT} HTTP/1.1\r\nHost: localhost\r\nx-api-key: a\r\nContent-Length: {}\r\n\r\n{REQUEST}",REQUEST.len()).as_bytes()).await.unwrap();
    let mut status = [0; 12];
    timeout(Duration::from_secs(5), client.read_exact(&mut status))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(&status, b"HTTP/1.1 200");
    timeout(Duration::from_secs(10), blocked)
        .await
        .unwrap()
        .unwrap();
    refused(&state, "alias").await;
    tokio::time::pause();
    tokio::time::advance(Duration::from_secs(31)).await;
    tokio::time::resume();
    timeout(Duration::from_secs(3), provider)
        .await
        .expect("provider connection still open")
        .unwrap();
    let key = llm_budget_key("demo", "a").unwrap();
    timeout(Duration::from_secs(2), async {
        while tracker.usage_pct(&key) != 25.0 {
            sleep(Duration::from_millis(5)).await;
        }
    })
    .await
    .unwrap();
    let slots = state
        .llm_router
        .as_ref()
        .unwrap()
        .registry()
        .capacity_for(|_| true)
        .unwrap();
    assert!(slots.acquire(&key).is_ok());
    drop(client);
    task.abort();
}

fn rejections(reason: &str) -> f64 {
    for family in prometheus::gather() {
        if family.get_name() != "stoa_llm_concurrency_rejections_total" {
            continue;
        }
        for metric in family.get_metric() {
            let labels = metric.get_label();
            assert_eq!(labels.len(), 2);
            let has = |key: &str, value: &str| {
                labels
                    .iter()
                    .any(|l| l.get_name() == key && l.get_value() == value)
            };
            if has("provider", "openai") && has("reason", reason) {
                return metric.get_counter().get_value();
            }
        }
    }
    0.0
}

#[tokio::test]
async fn regression_cab3110_llm_validated_share_and_labels() {
    let upstream = MockServer::start().await;
    mock(
        &upstream,
        ResponseTemplate::new(200).set_body_raw("data: live\n\n", "text/event-stream"),
    )
    .await;
    for limit in [2, 0] {
        let (state, _cp) = with_share(upstream.uri(), limit, 1).await;
        let active = call(&state, "a").await;
        assert_eq!(active.status(), 200);
        let before = rejections("subscription");
        let req = Request::post(CHAT)
            .header("x-api-key", "same")
            .header("x-tenant-id", "spoof")
            .header("x-subscription-id", "spoof")
            .body(Body::from(REQUEST))
            .unwrap();
        assert_eq!(
            llm_proxy_handler(State(state.clone()), req).await.status(),
            429
        );
        assert!(rejections("subscription") > before);
        let other = call(&state, "another").await;
        assert_eq!(other.status(), 200);
        if limit > 0 {
            let before = rejections("subscription");
            refused(&state, "a").await;
            assert!(rejections("subscription") > before);
            let before = rejections("provider");
            refused(&state, "alias").await;
            assert!(rejections("provider") > before);
        }
        drop(other);
        drop(active);
        tokio::task::yield_now().await;
        assert_eq!(call(&state, "same").await.status(), 200);
    }
}

#[tokio::test]
async fn regression_cab3110_llm_progress_and_silent_provider() {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let (state, _cp) = gateway(format!("http://{}", listener.local_addr().unwrap()), 1).await;
    let (tx, mut rx) = tokio::sync::mpsc::channel::<()>(1);
    tokio::spawn(async move {
        let (mut socket, _) = listener.accept().await.unwrap();
        socket.read_exact(&mut [0]).await.unwrap();
        socket
            .write_all(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n",
            )
            .await
            .unwrap();
        while rx.recv().await.is_some() {
            socket.write_all(b"data: yes\n\n").await.unwrap();
        }
    });
    let mut stream = call(&state, "a").await.into_body().into_data_stream();
    tokio::time::pause();
    tokio::time::advance(Duration::from_secs(40)).await;
    tokio::time::resume();
    for _ in 0..4 {
        tx.send(()).await.unwrap();
        sleep(Duration::from_millis(40)).await;
        tokio::time::pause();
        tokio::time::advance(Duration::from_secs(20)).await;
        tokio::time::resume();
        assert_eq!(stream.next().await.unwrap().unwrap(), "data: yes\n\n");
    }
}

#[tokio::test]
async fn regression_cab3110_llm_stale_chunk_is_not_delivered() {
    let upstream = MockServer::start().await;
    mock(
        &upstream,
        ResponseTemplate::new(200).set_body_raw("data: partial\n\n", "text/event-stream"),
    )
    .await;
    let (mut state, _cp) = with_share(upstream.uri(), 1, 1).await;
    let tracker = Arc::new(crate::guardrails::TokenBudgetTracker::new(100, 3600));
    state.token_budget = Some(tracker.clone());
    let mut body = call(&state, "a").await.into_body().into_data_stream();
    sleep(Duration::from_millis(80)).await;
    tokio::time::pause();
    tokio::time::advance(Duration::from_secs(31)).await;
    tokio::time::resume();
    sleep(Duration::from_millis(20)).await;
    assert!(body.next().await.unwrap().is_err());
    assert_eq!(
        tracker
            .usage_pct(&llm_budget_key("demo", "a").unwrap())
            .round() as u64,
        RESERVE
    );
    assert_eq!(call(&state, "a").await.status(), 429);
    assert_eq!(call(&state, "alias").await.status(), 200);
}
