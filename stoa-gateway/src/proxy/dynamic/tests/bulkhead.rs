use super::*;
use crate::config::Config;
use serde_json::json;
use wiremock::{
    matchers::{body_json, method, path},
    Mock, MockServer, ResponseTemplate,
};

struct Fixture {
    state: AppState,
    _cp: MockServer,
    slow: MockServer,
    fast: MockServer,
}
impl Fixture {
    async fn new(api: u32, consumer: u32) -> Self {
        let cp = MockServer::start().await;
        let slow = MockServer::start().await;
        let fast = ping_backend().await;
        Mock::given(method("GET"))
            .respond_with(ResponseTemplate::new(200).set_delay(Duration::from_secs(30)))
            .mount(&slow)
            .await;
        let state = AppState::new(Config {
            control_plane_url: Some(cp.uri()),
            poc_outbound_allowed_origins: vec![slow.uri(), fast.uri()],
            max_inflight_per_api: api,
            max_inflight_per_consumer: consumer,
            ..Default::default()
        });
        for id in ["one", "two"] {
            let mut route = require_auth_route(fast.uri());
            route.id = id.into();
            route.path_prefix = format!("/apis/{id}");
            state.route_registry.upsert(route);
            for sub in ["a", "b", "c"] {
                Mock::given(method("POST")).and(path("/v1/subscriptions/validate-key"))
                .and(body_json(json!({"api_key":format!("{id}-{sub}")})))
                .respond_with(ResponseTemplate::new(200).set_body_json(json!({
                   "valid":true,"api_id":id,"tenant_id":"demo","subscription_id":sub,"expires_at":null
                }))).mount(&cp).await;
            }
        }
        Self {
            state,
            _cp: cp,
            slow,
            fast,
        }
    }
    fn target(&self, url: String) {
        let mut route = (*self.state.route_registry.get("one").unwrap()).clone();
        route.backend_url = url;
        self.state.route_registry.upsert(route);
    }
    fn send(
        &self,
        id: &str,
        sub: &str,
    ) -> impl std::future::Future<Output = Response> + Send + 'static {
        let state = self.state.clone();
        let req = Request::builder()
            .uri(format!("/apis/{id}/items"))
            .header("x-api-key", format!("{id}-{sub}"))
            .header("x-consumer-id", uuid::Uuid::new_v4().to_string())
            .body(Body::empty())
            .unwrap();
        dynamic_proxy(State(state), req)
    }
    async fn held(&self) -> tokio::task::JoinHandle<Response> {
        self.target(self.slow.uri());
        let task = tokio::spawn(self.send("one", "a"));
        tokio::time::timeout(Duration::from_secs(5), async {
            while self.slow.received_requests().await.unwrap().is_empty() {
                assert!(!task.is_finished());
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        })
        .await
        .unwrap();
        self.target(self.fast.uri());
        task
    }
}
async fn refused(f: &Fixture, sub: &str) {
    let r = tokio::time::timeout(Duration::from_secs(2), f.send("one", sub))
        .await
        .unwrap();
    assert_eq!(r.status(), 429);
    assert_eq!(r.headers()["retry-after"], "1");
}

#[tokio::test]
async fn regression_cab3110_slow_consumer_isolated_and_cancelled() {
    let f = Fixture::new(2, 1).await;
    let task = f.held().await;
    for _ in 0..5 {
        refused(&f, "a").await;
    }
    assert_eq!(f.send("two", "a").await.status(), 200);
    let b = f.send("one", "b").await;
    assert_eq!(b.status(), 200);
    refused(&f, "c").await;
    assert_eq!(f.fast.received_requests().await.unwrap().len(), 2);
    drop(b);
    assert_eq!(f.send("one", "c").await.status(), 200);
    task.abort();
    assert!(task.await.unwrap_err().is_cancelled());
    assert_eq!(f.send("one", "a").await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_stream_end_and_early_drop() {
    let f = Fixture::new(1, 0).await;
    let response = f.send("one", "a").await;
    assert_eq!(response.status(), 200);
    refused(&f, "b").await;
    assert_eq!(
        axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap(),
        "pong"
    );
    let second = f.send("one", "a").await;
    assert_eq!(second.status(), 200);
    refused(&f, "b").await;
    drop(second);
    assert_eq!(f.send("one", "b").await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_consumer_only_and_disabled() {
    let f = Fixture::new(0, 1).await;
    let first = f.send("one", "a").await;
    refused(&f, "a").await;
    assert_eq!(f.send("one", "b").await.status(), 200);
    drop(first);
    let f = Fixture::new(0, 0).await;
    let first = f.send("one", "a").await;
    assert_eq!(first.status(), 200);
    assert_eq!(f.send("one", "a").await.status(), 200);
    drop(first);
}

fn reqwest_only(_state: &mut AppState) {
    #[cfg(feature = "pingora")]
    {
        _state.pingora_pool = None;
    }
}

#[tokio::test]
async fn regression_cab3110_timeout_releases_request() {
    let mut f = Fixture::new(1, 1).await;
    let client = || {
        reqwest::Client::builder()
            .timeout(Duration::from_secs(2))
            .build()
    };
    f.state.proxy_clients = Arc::new(ProxyClients {
        auto_client: client(),
        h1: client(),
        h2: client(),
    });
    reqwest_only(&mut f.state);
    let task = f.held().await;
    refused(&f, "a").await;
    let r = tokio::time::timeout(Duration::from_secs(6), task)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(r.status(), 504);
    drop(r);
    assert_eq!(f.send("one", "a").await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_contract_endpoints_share_anonymous_limit() {
    let f = Fixture::new(0, 1).await;
    for id in ["one", "two"] {
        let mut r = (*f.state.route_registry.get(id).unwrap()).clone();
        r.path_prefix = format!("/apis/demo/shared/{id}/items");
        r.contract_key = Some("demo:shared".into());
        r.require_auth = false;
        r.public = true;
        f.state.route_registry.upsert(r);
    }
    let a = f.send("demo/shared/one", "a").await;
    assert_eq!(a.status(), 200);
    assert_eq!(f.send("demo/shared/two", "b").await.status(), 429);
    drop(a);
    assert_eq!(f.send("demo/shared/two", "b").await.status(), 200);
}
#[tokio::test]
async fn regression_cab3110_jwt_identity_uses_issuer_and_client() {
    use crate::auth::jwt::tests::{mint_tenant_payload, validator_against_test_key};
    let (validator, issuer, cp) = validator_against_test_key().await;
    let backend = ping_backend().await;
    let mut state = AppState::new(Config {
        control_plane_url: Some(cp.uri()),
        poc_outbound_allowed_origins: vec![backend.uri()],
        max_inflight_per_consumer: 1,
        ..Default::default()
    });
    state.jwt_validator = Some(Arc::new(validator));
    let route = require_auth_route(backend.uri());
    for azp in ["alpha", "beta"] {
        Mock::given(method("POST")).and(path("/v1/subscriptions/validate-subscription"))
        .and(body_json(json!({"oauth_client_id":azp,"api_id":route.id})))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({"valid":true,"api_id":route.id,"tenant_id":"demo","subscription_id":"sub","oauth_client_id":azp,"security_profile":"oauth2_public","expires_at":null}))).mount(&cp).await;
    }
    state.route_registry.upsert(route);
    let jwt = |azp: &str, sub: &str| {
        mint_tenant_payload(&issuer, json!({"tenant_id":"demo","azp":azp,"sub":sub}))
    };
    let a = call(state.clone(), Some(&jwt("alpha", "one"))).await;
    assert_eq!(a.status(), 200);
    assert_eq!(
        call(state.clone(), Some(&jwt("alpha", "two")))
            .await
            .status(),
        429
    );
    assert_eq!(
        call(state.clone(), Some(&jwt("beta", "one")))
            .await
            .status(),
        200
    );
    assert_eq!(call(state.clone(), None).await.status(), 401);
    drop(a);
    assert_eq!(call(state, Some(&jwt("alpha", "one"))).await.status(), 200);
}

// Keep the socket open after one byte. Redirect later calls to a healthy backend
// so a second admission proves the slot was actually returned.
async fn partial_response(
    configure: impl FnOnce(&mut AppState),
) -> (
    AppState,
    MockServer,
    tokio::net::TcpStream,
    tokio::task::JoinHandle<Response>,
) {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}", listener.local_addr().unwrap());
    let backend = ping_backend().await;
    let mut state = AppState::new(Config {
        poc_outbound_allowed_origins: vec![url.clone(), backend.uri()],
        max_inflight_per_api: 1,
        ..Default::default()
    });
    configure(&mut state);
    let mut route = admin_ping_route(url);
    route.public = true;
    state.route_registry.upsert(route.clone());
    let request = tokio::spawn(call(state.clone(), None));
    let (mut socket, _) = tokio::time::timeout(Duration::from_secs(5), listener.accept())
        .await
        .unwrap()
        .unwrap();
    assert!(socket.read(&mut [0; 4096]).await.unwrap() > 0);
    socket
        .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\nx")
        .await
        .unwrap();
    route.backend_url = backend.uri();
    state.route_registry.upsert(route);
    (state, backend, socket, request)
}

#[tokio::test]
async fn regression_cab3110_truncated_body_releases_on_error() {
    use futures::StreamExt;
    let (state, _backend, socket, request) = partial_response(reqwest_only).await;
    let mut stream = request.await.unwrap().into_body().into_data_stream();
    assert_eq!(stream.next().await.unwrap().unwrap(), "x");
    assert_eq!(call(state.clone(), None).await.status(), 429);
    drop(socket);
    assert!(stream.next().await.unwrap().is_err());
    assert_eq!(call(state, None).await.status(), 200);
}

#[cfg(feature = "pingora")]
#[tokio::test]
async fn regression_cab3110_pingora_timeout_releases_partial_response() {
    let (state, _backend, _socket, request) =
        partial_response(|state| assert!(state.pingora_pool.is_some())).await;
    assert_eq!(call(state.clone(), None).await.status(), 429);
    // Pingora buffers the entire body. Skip time only after the upstream has
    // accepted the request, while the rest of the response is outstanding.
    tokio::time::pause();
    let start = tokio::time::Instant::now();
    let response = tokio::time::timeout(Duration::from_secs(40), request)
        .await
        .unwrap()
        .unwrap();
    let elapsed = start.elapsed().as_secs();
    tokio::time::resume();
    assert_eq!(response.status(), 504);
    assert!((25..=30).contains(&elapsed), "waited {elapsed}s");
    drop(response);
    assert_eq!(call(state, None).await.status(), 200);
}

#[tokio::test]
async fn regression_cab3110_metrics_have_only_scope_labels() {
    let f = Fixture::new(1, 1).await;
    let active = f.send("one", "a").await;
    refused(&f, "b").await;
    let scrape = crate::prometheus_metrics(State(f.state.clone())).await;
    assert!(scrape
        .lines()
        .any(|l| l.starts_with("stoa_bulkhead_in_flight ")));
    let help = scrape
        .lines()
        .find(|line| line.starts_with("# HELP stoa_bulkhead_in_flight "))
        .unwrap();
    assert!(help.contains("only when at least one concurrency limit is enabled"));
    assert!(help.contains("zero regardless of traffic"));
    let labels: Vec<_> = scrape
        .lines()
        .filter(|l| l.starts_with("stoa_bulkhead_rejections_total{"))
        .collect();
    assert_eq!(labels.len(), 2);
    for line in labels {
        assert!(
            line.starts_with("stoa_bulkhead_rejections_total{scope=\"api\"} ")
                || line.starts_with("stoa_bulkhead_rejections_total{scope=\"consumer\"} ")
        );
    }
    drop(active);
}
