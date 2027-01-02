use super::*;
use crate::auth::subscription_snapshot::tests::{sealed, vector};
use crate::auth::subscription_snapshot::Refusal;
use chrono::Utc;
use serde_json::json;
use std::time::Instant;
use uuid::Uuid;
use wiremock::matchers::{header, method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

const URL: &str =
    "/v1/internal/gateways/00000000-0000-0000-0000-0000000000f1/subscription-snapshot";
const KEY: &str = "gateway-key";

/// A snapshot produced now, with or without its only client.
/// `pull` reads the real clock, so the frozen expiry of the vector cannot be used here.
fn snapshot(generation: u64, with_client: bool) -> Vec<u8> {
    let now = Utc::now();
    let mut value = vector();
    value["generation"] = generation.into();
    value["generated_at"] = json!(now);
    value["subscriptions"][0]["expires_at"] = json!(now + chrono::Duration::days(365));
    if !with_client {
        value["subscriptions"] = json!([]);
    }
    sealed(value)
}

fn sync(server: &MockServer) -> SubscriptionSync {
    let gateway = Uuid::from_u128(0xf1);
    let registry = SubscriptionSnapshotRegistry::new(gateway, Duration::from_secs(900));
    let client = reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .unwrap();
    let url = format!("{}/", server.uri());
    SubscriptionSync::new(
        Arc::new(registry),
        client,
        &url,
        KEY.parse().unwrap(),
        std::num::NonZeroU64::MIN,
    )
}

async fn answer(server: &MockServer, response: ResponseTemplate) {
    server.reset().await;
    Mock::given(method("GET"))
        .and(path(URL))
        .and(header("X-Gateway-Key", KEY))
        .respond_with(response)
        .mount(server)
        .await;
}

fn body(content: Vec<u8>) -> ResponseTemplate {
    ResponseTemplate::new(200).set_body_bytes(content)
}

fn decision(registry: &SubscriptionSnapshotRegistry) -> Option<Refusal> {
    let entry = &vector()["subscriptions"][0];
    let field = |name: &str| entry[name].as_str().unwrap().to_owned();
    let (tenant, api) = (field("tenant_id"), field("api_id"));
    registry
        .decide(&tenant, &api, &field("oauth_client_id"))
        .err()
}

#[tokio::test]
async fn regression_cab3221_pull_applies_each_newer_snapshot() {
    let server = MockServer::start().await;
    let sync = sync(&server);
    assert_eq!(decision(&sync.registry), Some(Refusal::Missing));
    answer(&server, body(snapshot(1, true))).await;
    assert_eq!(sync.pull().await, Ok(()));
    assert_eq!(decision(&sync.registry), None);
    // The same number twice means that the control plane went back.
    assert_eq!(sync.pull().await, Err(SyncError::NotNewer));
    assert_eq!(sync.metrics.failures.get(), 1);
    answer(&server, body(snapshot(2, false))).await;
    assert_eq!(sync.pull().await, Ok(()));
    assert_eq!(decision(&sync.registry), Some(Refusal::NotSubscribed));
}

#[tokio::test]
async fn regression_cab3221_failed_pull_keeps_the_current_snapshot() {
    let (server, elsewhere) = (MockServer::start().await, MockServer::start().await);
    let mut sync = sync(&server);
    sync.timeout = Duration::from_millis(500);
    answer(&server, body(snapshot(1, true))).await;
    sync.pull().await.unwrap();

    let newer = snapshot(2, false);
    let truncated = newer[..newer.len() / 2].to_vec();
    let redirect = ResponseTemplate::new(302).insert_header("location", elsewhere.uri());
    let slow = body(newer.clone()).set_delay(Duration::from_secs(3));
    for (response, error) in [
        (ResponseTemplate::new(500), SyncError::Status(500)),
        (ResponseTemplate::new(403), SyncError::Status(403)),
        (ResponseTemplate::new(204), SyncError::Status(204)),
        (redirect, SyncError::Status(302)),
        (body(truncated), SnapshotError::Malformed.into()),
        (
            body(vec![b' '; MAX_BYTES + 1]),
            SnapshotError::TooLarge.into(),
        ),
        (slow, SyncError::TimedOut),
    ] {
        answer(&server, response).await;
        assert_eq!(sync.pull().await, Err(error));
        assert_eq!(decision(&sync.registry), None);
    }
    assert!(elsewhere.received_requests().await.unwrap().is_empty());

    // A port that nobody listens to any more.
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap().to_string();
    drop(listener);
    sync.url = format!("http://{address}{URL}");
    let error = sync.pull().await.unwrap_err();
    assert_eq!(error, SyncError::Unreachable);
    assert!(!error.to_string().contains(&address));
    assert_eq!(decision(&sync.registry), None);
}

#[tokio::test]
async fn regression_cab3221_run_recovers_by_itself_without_overlap() {
    let server = MockServer::start().await;
    let sync = sync(&server);
    let registry = Arc::clone(&sync.registry);
    answer(&server, ResponseTemplate::new(503)).await;
    let task = tokio::spawn(Arc::new(sync).run(tokio::time::interval(Duration::from_millis(20))));
    let deadline = Instant::now() + Duration::from_secs(10);
    while server.received_requests().await.unwrap().len() < 2 {
        assert!(Instant::now() < deadline, "the first attempts never came");
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    answer(&server, body(snapshot(1, true))).await;
    while decision(&registry).is_some() {
        assert!(Instant::now() < deadline, "no recovery");
        tokio::time::sleep(Duration::from_millis(5)).await;
    }

    // Each answer takes five periods. Overlapping attempts would send about 25 requests.
    let slow = ResponseTemplate::new(503).set_delay(Duration::from_millis(100));
    answer(&server, slow).await;
    tokio::time::sleep(Duration::from_millis(500)).await;
    let sent = server.received_requests().await.unwrap().len();
    assert!((1..=6).contains(&sent), "{sent}");
    task.abort();
}

mod wiring;
