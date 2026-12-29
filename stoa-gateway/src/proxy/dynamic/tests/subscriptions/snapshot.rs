use super::*;
use crate::auth::{
    jwt::ValidatedToken,
    middleware::{subscription_middleware, AuthenticatedUser, SubscriptionState, TargetApiId},
    subscription_snapshot::tests::{publish, vector},
};
use chrono::Utc;
use serde_json::Value;
use tower::ServiceExt;
use wiremock::MockServer;

struct Gateway {
    state: AppState,
    issuer: String,
    cp: MockServer,
    backend: MockServer,
    _dir: tempfile::TempDir,
}
impl Gateway {
    async fn new() -> Self {
        let (validator, issuer, cp) = validator_against_test_key().await;
        let backend = ping_backend().await;
        let dir = tempfile::tempdir().unwrap();
        let mut state = AppState::new(crate::config::Config {
            control_plane_url: Some(cp.uri()),
            control_plane_api_key: Some("test".into()),
            subscription_snapshot_enabled: true,
            subscription_snapshot_gateway_id: Some(uuid::Uuid::from_u128(0xf1).to_string()),
            subscription_snapshot_path: Some(dir.path().join("saved")),
            poc_outbound_allowed_origins: vec![backend.uri()],
            ..Default::default()
        });
        state.jwt_validator = Some(Arc::new(validator));
        let mut route = require_auth_route(backend.uri());
        route.id = CATALOG_ID.into();
        state.credential_store.upsert(route_credential(CATALOG_ID));
        state.route_registry.upsert(route);
        Self {
            state,
            issuer,
            cp,
            backend,
            _dir: dir,
        }
    }
    fn load(&self, generation: u64, age: i64, entries: Vec<Value>) {
        let mut v = vector();
        let when = Utc::now() - chrono::Duration::seconds(age);
        v["generation"] = generation.into();
        v["generated_at"] = json!(when);
        v["subscriptions"] = entries.into();
        publish(
            &self.state.subscription_sync.as_ref().unwrap().registry,
            v,
            when,
        );
    }
    fn token(&self, client: &str, tenant: &str) -> String {
        mint_tenant_payload(&self.issuer, json!({"tenant_id":tenant,"azp":client}))
    }
    async fn request(&self, client: &str) -> u16 {
        call(self.state.clone(), Some(&self.token(client, "demo")))
            .await
            .status()
            .as_u16()
    }
    async fn middleware(&self, client: &str, tenant: &str, api: &str) -> u16 {
        let token = self.token(client, tenant);
        let claims = self
            .state
            .jwt_validator
            .as_ref()
            .unwrap()
            .validate(&token)
            .await
            .unwrap();
        let user = AuthenticatedUser::from_token(ValidatedToken::new(token, claims));
        let app = axum::Router::new()
            .route("/", axum::routing::get(|| async { "ok" }))
            .layer(axum::middleware::from_fn_with_state(
                SubscriptionState {
                    validator: self.state.subscription_validator.clone(),
                },
                subscription_middleware,
            ));
        let req = Request::builder()
            .extension(user)
            .extension(TargetApiId(api.into()))
            .body(Body::empty())
            .unwrap();
        app.oneshot(req).await.unwrap().status().as_u16()
    }
    fn refusals(&self, reason: &str) -> u64 {
        self.state
            .subscription_sync
            .as_ref()
            .unwrap()
            .metrics
            .unavailable
            .with_label_values(&[reason])
            .get()
    }
    async fn verify(&self, count: usize) {
        let requests = self.cp.received_requests().await.unwrap();
        assert_eq!(
            requests
                .iter()
                .filter(|r| r.url.path() == "/v1/subscriptions/validate-subscription")
                .count(),
            0
        );
        assert_eq!(self.backend.received_requests().await.unwrap().len(), count);
    }
}
fn grant(client: &str) -> Value {
    let mut entry = vector()["subscriptions"][0].clone();
    entry["tenant_id"] = "demo".into();
    entry["api_id"] = CATALOG_ID.into();
    entry["oauth_client_id"] = client.into();
    entry["security_profile"] = "oauth2_public".into();
    entry["expires_at"] = Value::Null;
    entry
}
#[tokio::test]
async fn regression_cab3221_snapshot_unavailable_routes() {
    let g = Gateway::new().await;
    assert_eq!(call(g.state.clone(), None).await.status(), 401);
    assert_eq!(call(g.state.clone(), Some("bad")).await.status(), 401);
    assert_eq!(
        call(g.state.clone(), Some(&g.token("known", "other")))
            .await
            .status(),
        403
    );
    assert_eq!(g.refusals("missing"), 0);
    assert_eq!(g.request("known").await, 503);
    assert_eq!(g.request("unknown").await, 503);
    assert_eq!(g.refusals("missing"), 2);
    g.load(1, 900, vec![grant("known")]);
    assert_eq!(g.request("known").await, 503);
    assert_eq!(g.request("unknown").await, 503);
    assert_eq!(g.refusals("expired"), 2);
    g.load(2, 30, vec![grant("known")]);
    assert_eq!(g.request("known").await, 200);
    g.verify(1).await;
}

#[tokio::test]
async fn regression_cab3221_snapshot_offline_decisions() {
    let g = Gateway::new().await;
    let mut expired = grant("expired");
    expired["expires_at"] = json!(Utc::now() - chrono::Duration::seconds(1));
    let mut previous = grant("previous");
    previous["using_previous_key"] = true.into();
    previous["key_expires_at"] = expired["expires_at"].clone();
    g.load(1, 50, vec![grant("active"), expired, previous]);
    for _ in 0..3 {
        let results = tokio::join!(
            g.request("active"),
            g.request("expired"),
            g.request("previous"),
            g.request("unknown")
        );
        assert_eq!(results, (200, 403, 403, 403));
    }
    assert_eq!(g.refusals("missing") + g.refusals("expired"), 0);
    g.verify(3).await;
}
#[tokio::test]
async fn regression_cab3221_snapshot_revocation_replaces_cache() {
    let g = Gateway::new().await;
    g.load(1, 0, vec![grant("active")]);
    assert_eq!(g.request("active").await, 200);
    let info = g
        .state
        .subscription_sync
        .as_ref()
        .unwrap()
        .registry
        .decide("demo", CATALOG_ID, "active")
        .unwrap();
    g.state
        .subscription_validator
        .seed_positive((*info).clone());
    g.load(2, 0, vec![grant("other")]);
    assert_eq!(g.request("active").await, 403);
    g.load(3, 0, vec![]);
    assert_eq!(g.request("active").await, 403);
    g.verify(1).await;
}
#[tokio::test]
async fn regression_cab3221_snapshot_middleware_and_isolation() {
    let g = Gateway::new().await;
    assert_eq!(g.middleware("active", "demo", CATALOG_ID).await, 503);
    assert_eq!(g.refusals("missing"), 1);
    g.load(1, 901, vec![grant("active")]);
    assert_eq!(g.middleware("active", "demo", CATALOG_ID).await, 503);
    assert_eq!(g.refusals("expired"), 1);
    g.load(2, 2, vec![grant("active")]);
    assert_eq!(g.middleware("active", "demo", CATALOG_ID).await, 200);
    assert_eq!(g.middleware("other", "demo", CATALOG_ID).await, 403);
    assert_eq!(g.middleware("active", "demo", "live-api").await, 403);
    assert_eq!(g.middleware("active", "other", CATALOG_ID).await, 403);
    let mut other = grant("active");
    other["tenant_id"] = "other".into();
    g.load(3, 2, vec![other]);
    assert_eq!(g.middleware("active", "other", CATALOG_ID).await, 200);
    assert_eq!(g.request("active").await, 403);
    let mut slug = grant("active");
    slug["api_id"] = "live-api".into();
    g.load(4, 2, vec![slug]);
    assert_eq!(g.request("active").await, 403);
    g.verify(0).await;
}

#[tokio::test]
async fn regression_cab3221_snapshot_public_and_api_key() {
    let g = Gateway::new().await;
    let body = json!({
        "valid":true,"api_id":CATALOG_ID,"tenant_id":"demo","subscription_id":"sub","expires_at":null
    });
    Mock::given(method("POST"))
        .and(path("/v1/subscriptions/validate-key"))
        .respond_with(ResponseTemplate::new(200).set_body_json(body))
        .expect(1)
        .mount(&g.cp)
        .await;
    let request = Request::builder()
        .uri("/apis/demo/live-api/ping")
        .header("X-Api-Key", uuid::Uuid::new_v4().to_string())
        .body(Body::empty())
        .unwrap();
    assert_eq!(
        dynamic_proxy(State(g.state.clone()), request)
            .await
            .status(),
        200
    );
    g.state.credential_store.remove(CATALOG_ID);
    let mut route = admin_ping_route(g.backend.uri());
    route.id = CATALOG_ID.into();
    route.public = true;
    g.state.route_registry.upsert(route);
    assert_eq!(call(g.state.clone(), None).await.status(), 200);
    assert_eq!(g.refusals("missing"), 0);
    g.verify(2).await;
}
