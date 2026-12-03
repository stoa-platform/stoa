//! Admin health endpoint.
//!
//! This endpoint is **not** a Kubernetes liveness or readiness probe.
//! It reports static metadata (version, git provider) plus registry
//! counters for dashboards and operator-driven checks. K8s probes live
//! on `/health`, `/health/live`, `/ready`, and `/health/ready` and are
//! wired separately in `src/lib.rs::build_router`.

use axum::{extract::State, Json};
use serde::Serialize;

use crate::state::AppState;

#[derive(Serialize)]
pub struct AdminHealthResponse {
    pub status: String,
    pub version: String,
    pub routes_count: usize,
    pub policies_count: usize,
    /// GW-1 P2-1: number of registered UAC contracts.
    pub contracts_count: usize,
    /// GW-1 P2-1: number of stored skills in the resolver.
    pub skills_count: usize,
    /// GW-1 P2-1: seconds since this process started. Useful for
    /// correlating admin observations with restart timestamps in
    /// dashboards and post-incident reviews.
    pub uptime_seconds: u64,
    pub git_provider: String,
}

pub async fn admin_health(State(state): State<AppState>) -> Json<AdminHealthResponse> {
    // Degraded if EITHER tool-permission readiness failed (GW-1, CAB-2227) OR
    // the policy engine is not ready in a regulated profile (GW-2, CAB-2227).
    let tool_permissions_degraded = state
        .tool_permissions
        .as_ref()
        .and_then(|svc| svc.readiness_failure_reason())
        .is_some();
    let status = if tool_permissions_degraded || !state.policy_ready() {
        "degraded"
    } else {
        "ok"
    };

    Json(AdminHealthResponse {
        status: status.to_string(),
        version: env!("CARGO_PKG_VERSION").to_string(),
        routes_count: state.route_registry.count(),
        policies_count: state.policy_registry.count(),
        contracts_count: state.contract_registry.count(),
        skills_count: state.skill_resolver.skill_count(),
        uptime_seconds: state.start_time.elapsed().as_secs(),
        git_provider: state.config.git_provider.to_string(),
    })
}

#[cfg(test)]
mod tests {
    use std::{sync::Arc, time::Duration};

    use axum::{
        body::Body,
        http::{Request, StatusCode},
        Router,
    };
    use tower::ServiceExt;
    use wiremock::{MockServer, ResponseTemplate};

    use crate::config::Config;
    use crate::control_plane::tool_permissions::{
        tests::{authenticated_service, ok_tool_policy, serve_policy_once},
        PermissionDenyReason, ToolPermissionService,
    };
    use crate::handlers::admin::test_helpers::{auth_req, build_admin_router, create_test_state};
    use crate::state::AppState;

    #[tokio::test]
    async fn test_admin_health() {
        let state = create_test_state(Some("secret"));
        let app = build_admin_router(state);

        let response = app
            .oneshot(
                Request::builder()
                    .uri("/health")
                    .header("Authorization", "Bearer secret")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
            .await
            .unwrap();
        let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(data["status"], "ok");
        assert!(data["version"].is_string());
        assert_eq!(data["routes_count"], 0);
        assert_eq!(data["policies_count"], 0);
        assert_eq!(data["git_provider"], "gitlab");
    }

    // GW-1 P2-1: enriched counters + uptime must be part of the response
    // shape so dashboards can plot them without flag-guarding on version.
    #[tokio::test]
    async fn regression_admin_health_exposes_contracts_skills_uptime() {
        let state = create_test_state(Some("secret"));
        let app = build_admin_router(state);
        let response = app
            .oneshot(
                Request::builder()
                    .uri("/health")
                    .header("Authorization", "Bearer secret")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
            .await
            .unwrap();
        let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(data["contracts_count"], 0);
        assert_eq!(data["skills_count"], 0);
        assert!(
            data["uptime_seconds"].is_u64(),
            "uptime_seconds must be a number, got {:?}",
            data["uptime_seconds"]
        );
    }

    #[tokio::test]
    async fn test_admin_health_reports_github_provider() {
        let config = Config {
            admin_api_token: Some("secret".into()),
            git_provider: crate::config::GitProvider::Github,
            ..Config::default()
        };
        let state = AppState::new(config);
        let app = build_admin_router(state);

        let response = app
            .oneshot(
                Request::builder()
                    .uri("/health")
                    .header("Authorization", "Bearer secret")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
            .await
            .unwrap();
        let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(data["git_provider"], "github");
    }

    // regression for CAB-2227
    #[tokio::test]
    async fn regression_admin_health_degraded_when_policy_not_loaded_in_regulated_profile() {
        let config = Config {
            admin_require_strong_auth: Some(false),
            admin_api_token: Some("secret".into()),
            policy_enabled: false,
            ..Config::default()
        };
        let mut state = AppState::new(config);
        state.config.environment = crate::config::Environment::Prod;
        let app = build_admin_router(state);

        let response = app
            .oneshot(
                Request::builder()
                    .uri("/health")
                    .header("Authorization", "Bearer secret")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
            .await
            .unwrap();
        let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(data["status"], "degraded");
    }

    #[tokio::test]
    async fn regression_admin_health_degraded_without_tool_policy_trust_set() {
        let mut state = create_test_state(Some("secret"));
        state.tool_permissions = Some(Arc::new(ToolPermissionService::new(
            state.http_client.clone(),
            "",
            Duration::from_secs(60),
        )));

        assert_admin_health_status(build_admin_router(state), "degraded").await;
    }

    #[tokio::test]
    async fn regression_admin_health_ok_after_tool_policy_load() {
        let server = MockServer::start().await;
        serve_policy_once(&server, ok_tool_policy()).await;
        let permissions = authenticated_service(&server, Duration::from_secs(60)).await;
        assert_eq!(permissions.load_policy("tenant1").await, Ok(()));

        let mut state = create_test_state(Some("secret"));
        state.tool_permissions = Some(Arc::new(permissions));
        assert_admin_health_status(build_admin_router(state), "ok").await;
    }

    #[tokio::test]
    async fn regression_admin_health_recovers_after_tool_policy_load_failure() {
        let server = MockServer::start().await;
        serve_policy_once(&server, ResponseTemplate::new(503)).await;
        let permissions = Arc::new(authenticated_service(&server, Duration::from_secs(60)).await);
        let mut state = create_test_state(Some("secret"));
        state.tool_permissions = Some(Arc::clone(&permissions));
        let app = build_admin_router(state);

        assert_eq!(
            permissions.load_policy("tenant1").await,
            Err(PermissionDenyReason::CpUnreachable)
        );
        assert_admin_health_status(app.clone(), "degraded").await;

        serve_policy_once(&server, ok_tool_policy()).await;
        assert_eq!(permissions.load_policy("tenant1").await, Ok(()));
        assert_admin_health_status(app, "ok").await;
    }

    async fn assert_admin_health_status(app: Router, expected: &str) {
        let response = app.oneshot(auth_req("GET", "/health")).await.unwrap();
        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024 * 1024)
            .await
            .unwrap();
        let data: serde_json::Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(data["status"], expected);
    }
}
