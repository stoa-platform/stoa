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
    let cp = MockServer::start().await;
    for name in ["a", "b", "other", "alias"] {
        let body = json!({"valid":true,"tenant_id":"demo","subscription_id":name,"api_id":"chat","expires_at":null});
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
        p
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
