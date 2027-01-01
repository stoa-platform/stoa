//! Route hot-reload endpoint (CAB-1828).
//!
//! GW-1 P1-0: the admin response NEVER echoes reqwest/serde error details
//! back to the caller (would leak internal control-plane URLs, DNS names,
//! parser internals). Full errors are logged server-side with a
//! `request_id` for correlation; the HTTP body only carries a generic
//! message plus the id.

use axum::{extract::State, http::StatusCode, response::IntoResponse, Json};
use chrono::Utc;
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use thiserror::Error;
use tracing::{error, warn};
use uuid::Uuid;

use crate::state::AppState;

/// Typed reload errors so both the admin handler (HTTP status mapping)
/// and background callers (tracing Display) can act on them.
#[derive(Error, Debug)]
pub enum ReloadError {
    #[error("Remote route reload is disabled in standalone mode")]
    Standalone,
    #[error("STOA_CONTROL_PLANE_URL not configured")]
    NotConfigured,
    #[error("HTTP request to control plane failed")]
    CpUnreachable(#[source] reqwest::Error),
    #[error("Control plane returned non-success status {0}")]
    CpStatus(u16),
    #[error("Failed to parse control plane response")]
    ParseFailed(#[source] reqwest::Error),
    #[error("Route reload ack request to control plane failed")]
    AckUnreachable(#[source] reqwest::Error),
    #[error("Control plane route reload ack returned non-success status {0}")]
    AckStatus(u16),
}

impl ReloadError {
    /// HTTP status to surface on the admin endpoint.
    fn http_status(&self) -> StatusCode {
        match self {
            Self::Standalone => StatusCode::CONFLICT,
            Self::NotConfigured => StatusCode::SERVICE_UNAVAILABLE,
            Self::CpUnreachable(_)
            | Self::CpStatus(_)
            | Self::ParseFailed(_)
            | Self::AckUnreachable(_)
            | Self::AckStatus(_) => StatusCode::BAD_GATEWAY,
        }
    }

    /// Generic, non-leaky client message.
    fn client_message(&self) -> &'static str {
        match self {
            Self::Standalone => "Remote route reload is disabled in standalone mode",
            Self::NotConfigured => "Route reload unavailable: control plane URL not configured",
            Self::CpUnreachable(_) => "Route reload failed: control plane unreachable",
            Self::CpStatus(_) => "Route reload failed: control plane returned an error",
            Self::ParseFailed(_) => "Route reload failed: control plane response malformed",
            Self::AckUnreachable(_) => "Route reload failed: control plane ack unreachable",
            Self::AckStatus(_) => "Route reload failed: control plane rejected route ack",
        }
    }
}

#[derive(Debug, Deserialize)]
struct ControlPlaneRoute {
    #[serde(flatten)]
    route: crate::routes::ApiRoute,
    #[serde(default)]
    deployment_id: String,
    #[serde(default)]
    gateway_instance_id: String,
    #[serde(default)]
    generation: Option<u64>,
}

#[derive(Debug, Serialize)]
struct RouteSyncAckPayload {
    synced_routes: Vec<RouteSyncAckResult>,
    sync_timestamp: String,
}

#[derive(Debug, Serialize)]
struct RouteSyncAckResult {
    deployment_id: String,
    status: &'static str,
    error: Option<String>,
    steps: Vec<RouteSyncAckStep>,
    generation: Option<u64>,
}

#[derive(Debug, Serialize)]
struct RouteSyncAckStep {
    name: &'static str,
    status: &'static str,
    detail: &'static str,
}

/// Trigger a route table reload from the Control Plane.
///
/// POST /admin/routes/reload
///
/// Fetches all published APIs from the CP and atomically swaps the
/// route table using `ArcSwap`. Readers never block during the swap.
/// Requires `STOA_ROUTE_RELOAD_ENABLED=true`.
pub async fn routes_reload(State(state): State<AppState>) -> impl IntoResponse {
    if !state.config.standalone && !state.config.route_reload_enabled {
        return (
            StatusCode::CONFLICT,
            Json(serde_json::json!({
                "status": "error",
                "message": "Route reload is disabled (STOA_ROUTE_RELOAD_ENABLED=false)"
            })),
        );
    }

    match reload_routes_for(&state, "admin").await {
        Ok(result) => (
            StatusCode::OK,
            Json(serde_json::json!({
                "status": "ok",
                "routes_loaded": result.routes_loaded,
                "ack_status": result.ack_status
            })),
        ),
        Err(e) => {
            // Log the full error server-side with a correlation id.
            // The HTTP body never carries `e`'s internals (GW-1 P1-0).
            let request_id = Uuid::new_v4();
            error!(
                request_id = %request_id,
                error = ?e,
                "Route reload failed",
            );
            (
                e.http_status(),
                Json(serde_json::json!({
                    "status": "error",
                    "message": e.client_message(),
                    "request_id": request_id.to_string(),
                })),
            )
        }
    }
}

/// Fetch routes from Control Plane and swap the route table.
pub async fn reload_routes_from_cp(state: &AppState) -> Result<usize, ReloadError> {
    Ok(reload_routes_for(state, "manual").await?.routes_loaded)
}

#[derive(Debug)]
pub struct ReloadOutcome {
    pub routes_loaded: usize,
    pub ack_status: &'static str,
}

/// Registration runs concurrently, so a first snapshot may not be available yet.
pub(crate) async fn watch_routes(state: AppState) {
    let interval = state.config.route_reload_interval_secs.max(1);
    let mut startup_delays: &[u64] = &[1, 2, 4];
    loop {
        let delay = match reload_routes_for(&state, "watch").await {
            Ok(result) => {
                startup_delays = &[];
                tracing::debug!(
                    routes = result.routes_loaded,
                    ack_status = result.ack_status,
                    "Route table reloaded (watch loop)"
                );
                interval
            }
            Err(error) => {
                let delay = startup_delays
                    .split_off_first()
                    .copied()
                    .unwrap_or(interval)
                    .min(interval);
                warn!(%error, retry_secs = delay, "Route reload watch loop failed");
                delay
            }
        };
        tokio::time::sleep(std::time::Duration::from_secs(delay)).await;
    }
}

pub async fn reload_routes_for(
    state: &AppState,
    trigger: &'static str,
) -> Result<ReloadOutcome, ReloadError> {
    reload_routes_inner(state, trigger).await.inspect_err(|_| {
        crate::metrics::record_route_reload(trigger, "error", 0);
        let last = *state.last_route_sync.lock();
        let age = last.unwrap_or_else(|| state.start_time.into()).elapsed();
        if age.as_secs() > state.config.route_reload_interval_secs.saturating_mul(3) {
            warn!(
                trigger,
                age_seconds = age.as_secs(),
                synced = last.is_some(),
                "Route table is stale"
            );
        }
    })
}

async fn reload_routes_inner(
    state: &AppState,
    trigger: &'static str,
) -> Result<ReloadOutcome, ReloadError> {
    if state.config.standalone {
        return Err(ReloadError::Standalone);
    }
    let cp_url = state
        .config
        .control_plane_url
        .as_deref()
        .ok_or(ReloadError::NotConfigured)?;

    let url = format!(
        "{}/v1/internal/gateways/routes",
        cp_url.trim_end_matches('/')
    );

    let mut request = state.http_client.get(&url);
    if let Some(gateway_name) = current_gateway_name(&state.config) {
        request = request.query(&[("gateway_name", gateway_name.as_str())]);
    } else {
        warn!("Route reload is unfiltered because the gateway name could not be derived");
    }

    if let Some(ref token) = state.config.control_plane_api_key {
        request = request.header("X-Gateway-Key", token.as_str());
    }

    let response = request.send().await.map_err(ReloadError::CpUnreachable)?;

    if !response.status().is_success() {
        return Err(ReloadError::CpStatus(response.status().as_u16()));
    }

    let control_plane_routes: Vec<ControlPlaneRoute> =
        response.json().await.map_err(ReloadError::ParseFailed)?;

    let acks = build_route_sync_acks(&control_plane_routes);
    let mut routes: Vec<crate::routes::ApiRoute> = control_plane_routes
        .into_iter()
        .map(|item| item.route)
        .collect();
    let routes_loaded = {
        // Contract routes are bound locally (pushed or restored from the
        // snapshot) and never appear in the control plane list. Hold the
        // binding lock so a concurrent publish cannot interleave with the swap.
        let _bindings = state.contract_registry.bindings.read().await;
        let cp_ids: HashSet<String> = routes.iter().map(|r| r.id.clone()).collect();
        let kept: Vec<crate::routes::ApiRoute> = state
            .route_registry
            .list()
            .into_iter()
            .filter(|r| r.contract_key.is_some() && !cp_ids.contains(&r.id))
            .map(|r| (*r).clone())
            .collect();
        routes.extend(kept);
        state.route_registry.swap_all(routes)
    };
    *state.last_route_sync.lock() = Some(tokio::time::Instant::now());
    crate::metrics::record_route_reload(trigger, "success", routes_loaded);

    let ack_status = if acks.is_empty() {
        "skipped"
    } else {
        let status = match send_route_sync_acks(state, cp_url, acks).await {
            Ok(()) => "success",
            Err(error) => {
                warn!(trigger, routes_loaded, %error, "Route table applied but acknowledgement failed");
                "error"
            }
        };
        crate::metrics::ROUTE_RELOAD_ACK_TOTAL
            .with_label_values(&[trigger, status])
            .inc();
        status
    };
    Ok(ReloadOutcome {
        routes_loaded,
        ack_status,
    })
}

fn build_route_sync_acks(routes: &[ControlPlaneRoute]) -> HashMap<String, Vec<RouteSyncAckResult>> {
    let mut acks: HashMap<String, Vec<RouteSyncAckResult>> = HashMap::new();
    for route in routes {
        if route.deployment_id.is_empty() || route.gateway_instance_id.is_empty() {
            continue;
        }
        acks.entry(route.gateway_instance_id.clone())
            .or_default()
            .push(RouteSyncAckResult {
                deployment_id: route.deployment_id.clone(),
                status: "applied",
                error: None,
                steps: vec![
                    RouteSyncAckStep {
                        name: "gateway_routes_fetched",
                        status: "success",
                        detail: "route loaded from control plane",
                    },
                    RouteSyncAckStep {
                        name: "gateway_routes_applied",
                        status: "success",
                        detail: "route table swapped in stoa-gateway",
                    },
                ],
                generation: route.generation,
            });
    }
    acks
}

async fn send_route_sync_acks(
    state: &AppState,
    cp_url: &str,
    acks: HashMap<String, Vec<RouteSyncAckResult>>,
) -> Result<(), ReloadError> {
    for (gateway_id, synced_routes) in acks {
        let url = format!(
            "{}/v1/internal/gateways/{}/route-sync-ack",
            cp_url.trim_end_matches('/'),
            gateway_id
        );
        let payload = RouteSyncAckPayload {
            synced_routes,
            sync_timestamp: Utc::now().to_rfc3339(),
        };
        let mut request = state.http_client.post(&url).json(&payload);
        if let Some(ref token) = state.config.control_plane_api_key {
            request = request.header("X-Gateway-Key", token.as_str());
        }
        let response = request.send().await.map_err(ReloadError::AckUnreachable)?;
        if !response.status().is_success() {
            return Err(ReloadError::AckStatus(response.status().as_u16()));
        }
    }

    Ok(())
}

fn current_gateway_name(config: &crate::config::Config) -> Option<String> {
    let hostname = std::env::var("STOA_INSTANCE_NAME")
        .ok()
        .filter(|name| !name.is_empty())
        .or_else(|| {
            hostname::get()
                .ok()
                .map(|hostname| hostname.to_string_lossy().to_string())
        })?;

    Some(derive_gateway_name(
        &hostname,
        &config.gateway_mode.to_string(),
        &config.environment.to_string(),
    ))
}

fn derive_gateway_name(hostname: &str, mode: &str, environment: &str) -> String {
    let mode_clean = mode.replace('_', "");
    format!("{hostname}-{mode_clean}-{environment}")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::control_plane::tool_proxy::tests::LogBuffer;
    use axum::{
        body::{to_bytes, Body},
        http::Request,
        Router,
    };
    use std::time::Duration;
    use tower::ServiceExt;
    use wiremock::matchers::{body_string_contains, header, method, path};
    use wiremock::{Mock, MockServer, ResponseTemplate};

    fn reload_app(cp: &MockServer) -> (AppState, Router) {
        let state = AppState::new(crate::config::Config {
            admin_api_token: Some("local-admin".into()),
            control_plane_url: Some(cp.uri()),
            control_plane_api_key: Some("local-gateway".into()),
            route_reload_enabled: true,
            route_reload_interval_secs: 30,
            ..Default::default()
        });
        (state.clone(), crate::build_router(state))
    }

    async fn reload_http(app: &Router, status: StatusCode) -> serde_json::Value {
        let response = app
            .clone()
            .oneshot(
                Request::post("/admin/routes/reload")
                    .header("Authorization", "Bearer local-admin")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(response.status(), status);
        serde_json::from_slice(&to_bytes(response.into_body(), usize::MAX).await.unwrap()).unwrap()
    }

    async fn scrape(app: &Router) -> String {
        let response = app
            .clone()
            .oneshot(Request::get("/metrics").body(Body::empty()).unwrap())
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::OK);
        String::from_utf8(
            to_bytes(response.into_body(), usize::MAX)
                .await
                .unwrap()
                .to_vec(),
        )
        .unwrap()
    }

    fn snapshot() -> wiremock::MockBuilder {
        Mock::given(method("GET"))
            .and(path("/v1/internal/gateways/routes"))
            .and(header("X-Gateway-Key", "local-gateway"))
            .and(|r: &wiremock::Request| {
                r.url
                    .query_pairs()
                    .any(|(key, value)| key == "gateway_name" && !value.is_empty())
            })
    }

    #[tokio::test]
    async fn regression_reload_http_preserves_routes_on_read_errors() {
        let cp = MockServer::start().await;
        let (state, app) = reload_app(&cp);
        seed(&state, "old", "/old", None);
        let denied = app
            .clone()
            .oneshot(
                Request::post("/admin/routes/reload")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(denied.status(), StatusCode::UNAUTHORIZED);
        assert!(cp.received_requests().await.unwrap().is_empty());
        assert!(scrape(&app)
            .await
            .contains("stoa_route_reload_age_seconds -1\n"));

        for reply in [
            ResponseTemplate::new(404),
            ResponseTemplate::new(503),
            ResponseTemplate::new(200).set_body_string("invalid"),
        ] {
            snapshot().respond_with(reply).expect(1).mount(&cp).await;
            let response = reload_http(&app, StatusCode::BAD_GATEWAY).await;
            assert_eq!(response["status"], "error");
            assert!(response["request_id"].is_string());
            assert!(state.route_registry.get("old").is_some());
            cp.reset().await;
        }
        snapshot()
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!([])))
            .mount(&cp)
            .await;
        let response = reload_http(&app, StatusCode::OK).await;
        assert_eq!(response["routes_loaded"], 0);
        assert_eq!(state.route_registry.count(), 0);
        assert_eq!(response["ack_status"], "skipped");
    }

    #[tokio::test]
    async fn regression_reload_http_ack_failure_is_separate() {
        let cp = MockServer::start().await;
        let (state, app) = reload_app(&cp);
        let logs = LogBuffer::default();
        let _logs = tracing::subscriber::set_default(
            tracing_subscriber::fmt()
                .with_writer(logs.clone())
                .with_ansi(false)
                .finish(),
        );
        let mut route = route_json("new", "/new", None);
        route["deployment_id"] = serde_json::json!("deployment");
        route["gateway_instance_id"] = serde_json::json!("gateway");
        snapshot()
            .respond_with(ResponseTemplate::new(200).set_body_json([route]))
            .mount(&cp)
            .await;
        for (code, ack) in [(403, "error"), (200, "success")] {
            let _guard = Mock::given(method("POST"))
                .and(path("/v1/internal/gateways/gateway/route-sync-ack"))
                .and(header("X-Gateway-Key", "local-gateway"))
                .respond_with(
                    ResponseTemplate::new(code)
                        .set_body_json(serde_json::json!({"processed":1,"not_found":0})),
                )
                .expect(1)
                .mount_as_scoped(&cp)
                .await;
            let body = reload_http(&app, StatusCode::OK).await;
            assert_eq!(body["status"], "ok");
            assert_eq!(body["routes_loaded"], 1);
            assert_eq!(body["ack_status"], ack);
            assert!(state.route_registry.get("new").is_some());
            let metrics = scrape(&app).await;
            assert!(
                metrics.contains("stoa_route_reload_total{result=\"success\",trigger=\"admin\"}")
            );
            assert!(metrics.contains(&format!(
                "stoa_route_reload_ack_total{{result=\"{ack}\",trigger=\"admin\"}} 1"
            )));
            assert!(metrics.contains("stoa_route_reload_age_seconds 0\n"));
        }
        assert!(String::from_utf8(logs.0.lock().clone())
            .unwrap()
            .contains("Route table applied but acknowledgement failed"));
    }

    #[tokio::test]
    async fn regression_reload_http_age_survives_errors() {
        let cp = MockServer::start().await;
        let (state, app) = reload_app(&cp);
        snapshot()
            .respond_with(
                ResponseTemplate::new(200).set_body_json([route_json("old", "/old", None)]),
            )
            .mount(&cp)
            .await;
        reload_http(&app, StatusCode::OK).await;
        cp.reset().await;
        snapshot()
            .respond_with(ResponseTemplate::new(404))
            .mount(&cp)
            .await;
        tokio::time::pause();
        tokio::time::advance(Duration::from_secs(91)).await;
        tokio::time::resume();
        let logs = LogBuffer::default();
        let _guard = tracing::subscriber::set_default(
            tracing_subscriber::fmt()
                .with_writer(logs.clone())
                .with_ansi(false)
                .finish(),
        );
        reload_http(&app, StatusCode::BAD_GATEWAY).await;
        assert!(state.route_registry.get("old").is_some());
        assert!(scrape(&app)
            .await
            .contains("stoa_route_reload_age_seconds 91\n"));
        assert!(String::from_utf8(logs.0.lock().clone())
            .unwrap()
            .contains("Route table is stale"));
        cp.reset().await;
        snapshot()
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!([])))
            .mount(&cp)
            .await;
        reload_http(&app, StatusCode::OK).await;
        assert!(scrape(&app)
            .await
            .contains("stoa_route_reload_age_seconds 0\n"));
    }

    #[tokio::test]
    async fn regression_reload_watch_retries_registration_before_first_interval() {
        let cp = MockServer::start().await;
        let (state, app) = reload_app(&cp);
        snapshot()
            .respond_with(ResponseTemplate::new(404))
            .up_to_n_times(1)
            .expect(1)
            .mount(&cp)
            .await;
        snapshot()
            .respond_with(ResponseTemplate::new(200).set_body_json([route_json(
                "registered",
                "/new",
                None,
            )]))
            .expect(1)
            .mount(&cp)
            .await;
        let started = tokio::time::Instant::now();
        state.start_background_tasks();
        tokio::time::timeout(Duration::from_secs(8), async {
            while state.route_registry.get("registered").is_none() {
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
        })
        .await
        .expect("route loaded before the 30s interval");
        assert!(started.elapsed() >= Duration::from_secs(1));
        assert!(scrape(&app)
            .await
            .contains("stoa_route_reload_total{result=\"error\",trigger=\"watch\"}"));
    }

    #[test]
    fn regression_route_reload_gateway_name_matches_control_plane_registration() {
        assert_eq!(
            derive_gateway_name("stoa-gateway", "edge-mcp", "prod"),
            "stoa-gateway-edge-mcp-prod"
        );
        assert_eq!(
            derive_gateway_name("wm-link", "edge_mcp", "dev"),
            "wm-link-edgemcp-dev"
        );
    }

    #[test]
    fn test_not_configured_maps_to_503_and_generic_message() {
        let err = ReloadError::NotConfigured;
        assert_eq!(err.http_status(), StatusCode::SERVICE_UNAVAILABLE);
        assert!(!err.client_message().contains("STOA_CONTROL_PLANE_URL"));
        // Display still carries the detail for server-side logs.
        assert!(err.to_string().contains("STOA_CONTROL_PLANE_URL"));
    }

    #[test]
    fn test_cp_status_maps_to_502_without_echoing_status_code_in_client_message() {
        let err = ReloadError::CpStatus(418);
        assert_eq!(err.http_status(), StatusCode::BAD_GATEWAY);
        assert!(!err.client_message().contains("418"));
    }

    #[tokio::test]
    async fn reload_routes_posts_route_sync_ack_for_loaded_deployments() {
        let mock_server = MockServer::start().await;
        let deployment_id = Uuid::new_v4();
        let gateway_id = Uuid::new_v4();

        Mock::given(method("GET"))
            .and(path("/v1/internal/gateways/routes"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!([
                {
                    "id": "route-1",
                    "api_id": "payments-api",
                    "deployment_id": deployment_id.to_string(),
                    "gateway_instance_id": gateway_id.to_string(),
                    "generation": 7,
                    "name": "Payments API",
                    "tenant_id": "acme",
                    "path_prefix": "/apis/acme/payments",
                    "backend_url": "https://backend.test",
                    "methods": ["GET"],
                    "spec_hash": "abc123",
                    "activated": true
                }
            ])))
            .mount(&mock_server)
            .await;

        Mock::given(method("POST"))
            .and(path(format!(
                "/v1/internal/gateways/{gateway_id}/route-sync-ack"
            )))
            .and(header("X-Gateway-Key", "test-key"))
            .and(body_string_contains(deployment_id.to_string()))
            .and(body_string_contains("\"status\":\"applied\""))
            .and(body_string_contains("\"generation\":7"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "processed": 1,
                "not_found": 0
            })))
            .expect(1)
            .mount(&mock_server)
            .await;

        let config = crate::config::Config {
            control_plane_url: Some(mock_server.uri()),
            control_plane_api_key: Some("test-key".to_string()),
            ..crate::config::Config::default()
        };
        let state = AppState::new(config);

        let count = reload_routes_from_cp(&state)
            .await
            .expect("reload succeeds");

        assert_eq!(count, 1);
        assert_eq!(state.route_registry.count(), 1);
    }

    #[tokio::test]
    async fn reload_routes_keeps_routes_without_deployment_metadata_but_skips_ack() {
        let mock_server = MockServer::start().await;

        Mock::given(method("GET"))
            .and(path("/v1/internal/gateways/routes"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!([
                {
                    "id": "legacy-route",
                    "name": "Legacy API",
                    "tenant_id": "acme",
                    "path_prefix": "/legacy",
                    "backend_url": "https://legacy.test",
                    "methods": ["GET"],
                    "spec_hash": "abc123",
                    "activated": true
                }
            ])))
            .mount(&mock_server)
            .await;

        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/ignored/route-sync-ack"))
            .respond_with(ResponseTemplate::new(500))
            .expect(0)
            .mount(&mock_server)
            .await;

        let config = crate::config::Config {
            control_plane_url: Some(mock_server.uri()),
            control_plane_api_key: Some("test-key".to_string()),
            ..crate::config::Config::default()
        };
        let state = AppState::new(config);

        let count = reload_routes_from_cp(&state)
            .await
            .expect("reload succeeds");

        assert_eq!(count, 1);
        assert_eq!(state.route_registry.count(), 1);
    }

    fn route_json(id: &str, prefix: &str, contract_key: Option<&str>) -> serde_json::Value {
        serde_json::json!({
            "id": id,
            "name": id,
            "tenant_id": "demo",
            "path_prefix": prefix,
            "backend_url": "https://backend.test",
            "methods": ["GET"],
            "spec_hash": "abc123",
            "activated": true,
            "contract_key": contract_key
        })
    }

    async fn stub_cp(
        routes: Vec<serde_json::Value>,
        state_path: Option<std::path::PathBuf>,
    ) -> (MockServer, AppState) {
        let mock_server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path("/v1/internal/gateways/routes"))
            .respond_with(ResponseTemplate::new(200).set_body_json(routes))
            .mount(&mock_server)
            .await;
        let state = AppState::new(crate::config::Config {
            control_plane_url: Some(mock_server.uri()),
            contract_state_path: state_path,
            ..crate::config::Config::default()
        });
        (mock_server, state)
    }

    const CONTRACT_PREFIX: &str = "/apis/demo/catalog/tx";
    const CONTRACT_KEY: Option<&str> = Some("demo:catalog");

    fn seed(state: &AppState, id: &str, prefix: &str, key: Option<&str>) {
        let route = serde_json::from_value(route_json(id, prefix, key)).unwrap();
        state.route_registry.upsert(route);
    }

    #[tokio::test]
    async fn reload_keeps_contract_routes_absent_from_control_plane_list() {
        let cp_routes = vec![route_json("cp-1", "/apis/cp", None)];
        let (_cp, state) = stub_cp(cp_routes, None).await;
        seed(&state, "contract-1", CONTRACT_PREFIX, CONTRACT_KEY);

        assert_eq!(reload_routes_from_cp(&state).await.unwrap(), 2);

        let registry = &state.route_registry;
        assert!(registry.get("cp-1").is_some());
        let served = registry.find_by_path("/apis/demo/catalog/tx").unwrap();
        assert_eq!(served.contract_key.as_deref(), CONTRACT_KEY);
    }

    #[tokio::test]
    async fn regression_reload_applies_declared_paths() {
        let mut listed = route_json("listed", "/apis/listed", None);
        listed["declared_paths"] = serde_json::json!(["/items"]);
        let mut unlisted = route_json("unlisted", "/apis/unlisted", None);
        unlisted["declared_paths"] = serde_json::Value::Null;
        let (_cp, state) = stub_cp(vec![listed, unlisted], None).await;

        assert_eq!(reload_routes_from_cp(&state).await.unwrap(), 2);

        let served = |path: &str| state.route_registry.find_by_path(path).is_some();
        assert!(served("/apis/listed/items"));
        assert!(!served("/apis/listed/admin"));
        assert!(served("/apis/unlisted/admin"));
    }

    #[tokio::test]
    async fn reload_control_plane_route_wins_over_contract_route_with_same_id() {
        let cp_routes = vec![route_json("shared", "/apis/cp", None)];
        let (_cp, state) = stub_cp(cp_routes, None).await;
        seed(&state, "shared", CONTRACT_PREFIX, CONTRACT_KEY);

        assert_eq!(reload_routes_from_cp(&state).await.unwrap(), 1);

        let registry = &state.route_registry;
        let route = registry.get("shared").unwrap();
        assert_eq!(route.path_prefix, "/apis/cp");
        assert!(route.contract_key.is_none());
        assert!(registry.find_by_path("/apis/demo/catalog/tx").is_none());
    }

    #[tokio::test]
    async fn reload_drops_non_contract_routes_missing_from_control_plane_list() {
        let cp_routes = vec![route_json("cp-1", "/apis/cp", None)];
        let (_cp, state) = stub_cp(cp_routes, None).await;
        seed(&state, "admin-1", "/apis/admin", None);
        seed(&state, "cp-old", "/apis/old", None);

        assert_eq!(reload_routes_from_cp(&state).await.unwrap(), 1);

        let registry = &state.route_registry;
        assert!(registry.get("cp-1").is_some());
        assert!(registry.get("admin-1").is_none());
        assert!(registry.get("cp-old").is_none());
    }

    async fn restored_state(dir: &std::path::Path) -> (MockServer, AppState) {
        use crate::uac::schema::{ContractStatus, UacContractSpec, UacEndpoint};

        let snapshot = dir.join("contracts.json");
        let mut spec = UacContractSpec::new("catalog", "demo");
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
        let body = serde_json::to_string(&[spec]).unwrap();
        std::fs::write(&snapshot, body).unwrap();

        let (cp, state) = stub_cp(vec![], Some(snapshot)).await;
        super::super::restore_contracts(&state).await.unwrap();
        (cp, state)
    }

    #[tokio::test]
    async fn reload_after_restore_serves_restored_contract() {
        let dir = tempfile::tempdir().unwrap();
        let (_cp, state) = restored_state(dir.path()).await;
        let restored = state.route_registry.count();

        assert_eq!(reload_routes_from_cp(&state).await.unwrap(), restored);

        let served = state.route_registry.find_by_path("/apis/demo/catalog/tx");
        assert!(served.is_some_and(|route| route.contract_key.is_some()));
    }

    #[tokio::test]
    async fn regression_consecutive_reloads_keep_restored_contract_served() {
        let dir = tempfile::tempdir().unwrap();
        let (_cp, state) = restored_state(dir.path()).await;
        let restored = state.route_registry.count();

        for _ in 0..3 {
            assert_eq!(reload_routes_from_cp(&state).await.unwrap(), restored);
            let served = state.route_registry.find_by_path("/apis/demo/catalog/tx");
            assert!(served.is_some());
        }
    }

    #[test]
    fn regression_reload_client_messages_are_static_and_non_leaky() {
        // None of the generic messages should reveal reqwest/serde/DNS internals.
        for msg in [
            ReloadError::NotConfigured.client_message(),
            ReloadError::CpStatus(500).client_message(),
            ReloadError::AckStatus(500).client_message(),
        ] {
            for needle in ["reqwest", "connection refused", "dns", "expected field"] {
                assert!(
                    !msg.to_ascii_lowercase().contains(needle),
                    "client_message leaked `{}` via `{}`",
                    needle,
                    msg
                );
            }
        }
    }
}
