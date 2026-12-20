//! Structured Access Log Middleware
//!
//! Emits structured JSON access logs for every request via `tracing::info!`.
//! Uses verified tenant and client IDs for correlation alongside the request ID.
//!
//! Output target: `access_log` — can be filtered by Fluent Bit for shipping
//! to OpenSearch's `stoa-logs-*` index.

use axum::{
    extract::{Request, State},
    middleware::Next,
    response::Response,
};
use std::time::Instant;

use crate::diagnostics::latency::{new_shared_tracker, to_server_timing, Stage};

/// Trace ID captured inside the OTel span by `http_metrics_middleware`.
///
/// Injected into response extensions so `access_log_middleware` can read
/// the trace_id after the span has already closed. Without this, calling
/// `extract_trace_id()` in access_log always returns "-" because the OTel
/// span is already finished by the time the outer middleware sees the response.
#[derive(Clone, Debug)]
pub struct CapturedTraceId(pub String);

/// Span ID captured inside the OTel span by `http_metrics_middleware`.
///
/// Injected into response extensions with `CapturedTraceId` so access logs can
/// correlate directly to the Tempo span that handled the request.
#[derive(Clone, Debug)]
pub struct CapturedSpanId(pub String);

const SERVICE_NAME: &str = "stoa-gateway";
const SERVICE_VERSION: &str = env!("CARGO_PKG_VERSION");
const REQUEST_ID_HEADER: &str = "x-stoa-request-id";

fn resolve_trace_id(response: &Response) -> String {
    response
        .extensions()
        .get::<CapturedTraceId>()
        .map(|t| t.0.as_str())
        .filter(|trace_id| !trace_id.is_empty() && *trace_id != "-")
        .map(str::to_owned)
        .or_else(|| {
            response
                .headers()
                .get("x-stoa-trace-id")
                .and_then(|v| v.to_str().ok())
                .filter(|trace_id| !trace_id.is_empty() && *trace_id != "-")
                .map(str::to_owned)
        })
        .unwrap_or_else(|| "-".to_string())
}

fn resolve_span_id(response: &Response) -> String {
    response
        .extensions()
        .get::<CapturedSpanId>()
        .map(|s| s.0.clone())
        .unwrap_or_else(|| "-".to_string())
}

// Keep the verified client ID unless it would disclose a subject or email address.
fn log_consumer_id(identity: &crate::telemetry::VerifiedTelemetryIdentity) -> &str {
    if identity.consumer_id == identity.user_id || identity.consumer_id.contains('@') {
        ""
    } else {
        &identity.consumer_id
    }
}

/// Access log middleware — emits structured JSON for each request.
pub async fn access_log_middleware(
    State(state): State<crate::state::AppState>,
    mut request: Request,
    next: Next,
) -> Response {
    let path = request.uri().path().to_string();

    // Skip noisy endpoints
    if crate::is_infrastructure_path(&path) {
        return next.run(request).await;
    }

    let request_id = request
        .headers()
        .get(REQUEST_ID_HEADER)
        .filter(|value| (1..=64).contains(&value.len()))
        .and_then(|value| value.to_str().ok())
        .filter(|id| {
            id.bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
        })
        .map(str::to_owned)
        .unwrap_or_else(|| uuid::Uuid::new_v4().to_string());

    let method = request.method().to_string();

    // Validate independently of middleware order. A client cannot inject an
    // extension or select the tenant through X-Tenant-ID or a log message.
    let identity = crate::telemetry::verified_request_identity(&state, request.headers()).await;
    let (tenant_id, consumer_id) = match &identity {
        Some(identity) => {
            request.extensions_mut().insert(identity.clone());
            (identity.tenant_id.as_str(), log_consumer_id(identity))
        }
        None => ("__platform__", ""),
    };

    // Inject a shared LatencyTracker for downstream middlewares to record per-layer timings.
    // Each middleware calls begin_stage()/end_stage() on this tracker via request extensions.
    let tracker = new_shared_tracker();
    request.extensions_mut().insert(tracker.clone());

    let start = Instant::now();
    let mut response = next.run(request).await;
    let duration_ms = start.elapsed().as_secs_f64() * 1000.0;
    let status = response.status().as_u16();

    // Finalize the tracker and emit Server-Timing header (CAB-1790)
    let server_timing = {
        let mut t = tracker.lock().unwrap_or_else(|e| e.into_inner());
        // Record the total transport overhead (access_log layer itself)
        t.record_stage(Stage::Transport, duration_ms);
        let breakdown = t.finalize();
        to_server_timing(&breakdown)
    };
    if let Ok(value) = axum::http::HeaderValue::from_str(&server_timing) {
        response.headers_mut().insert("server-timing", value);
    }

    // Resolve trace_id in priority order (CAB-1866):
    // 1. OTel trace_id captured inside the span by http_metrics_middleware → response extensions
    // 2. Incoming W3C traceparent echoed back by trace_context_middleware → x-stoa-trace-id header
    // 3. Fallback "-"
    //
    // Reading from request extensions before next.run() doesn't work: trace_context_middleware
    // (inner layer) hasn't set RequestTraceContext yet when access_log (outer layer) starts.
    let trace_id = resolve_trace_id(&response);
    let span_id = resolve_span_id(&response);

    tracing::info!(
        target: "access_log",
        method = %method,
        path = %path,
        status = status,
        duration_ms = format!("{:.2}", duration_ms),
        tenant_id = %tenant_id,
        verified_tenant_id = %tenant_id,
        consumer_id = %consumer_id,
        request_id = %request_id,
        trace_id = %trace_id,
        span_id = %span_id,
        "service.name" = %SERVICE_NAME,
        "service.version" = %SERVICE_VERSION,
        log_type = "access_log",
        server_timing = %server_timing,
        "request completed"
    );

    // The id is validated ASCII or a UUID, so the conversion cannot fail;
    // drop any backend value either way so at most one header is returned.
    let headers = response.headers_mut();
    headers.remove(REQUEST_ID_HEADER);
    if let Ok(value) = axum::http::HeaderValue::from_str(&request_id) {
        headers.insert(REQUEST_ID_HEADER, value);
    }
    response
}

/// Marker type for tenant ID stored in request extensions.
#[derive(Clone, Debug)]
pub struct TenantId(pub String);

/// Marker type for consumer ID stored in request extensions.
#[derive(Clone, Debug)]
pub struct ConsumerId(pub String);

#[cfg(test)]
mod tests {
    use super::*;
    use axum::{body::Body, http::StatusCode, routing::get, Router};
    use tower::ServiceExt;

    async fn send_request(path: &str, incoming: Option<&str>) -> Response {
        let app = Router::new()
            .route(
                "/error",
                get(|| async {
                    Response::builder()
                        .status(StatusCode::BAD_GATEWAY)
                        .header("x-stoa-request-id", "backend-1")
                        .header("x-stoa-request-id", "backend-2")
                        .body(Body::empty())
                        .expect("backend response")
                }),
            )
            .fallback(|| async { "OK" })
            .layer(axum::middleware::from_fn_with_state(
                crate::state::AppState::new(crate::config::Config::default()),
                access_log_middleware,
            ));
        let mut req = Request::builder().uri(path);
        if let Some(id) = incoming {
            req = req.header("x-stoa-request-id", id);
        }
        app.oneshot(req.body(Body::empty()).expect("request"))
            .await
            .expect("response")
    }

    fn response_id(response: &Response) -> &str {
        let mut ids = response.headers().get_all("x-stoa-request-id").iter();
        let id = ids.next().expect("request ID");
        assert!(ids.next().is_none(), "multiple request IDs");
        id.to_str().expect("ASCII")
    }

    fn assert_uuid_v4(id: &str) {
        let uuid = uuid::Uuid::parse_str(id).expect("UUID");
        assert_eq!(uuid.get_version(), Some(uuid::Version::Random));
        assert_eq!(uuid.get_variant(), uuid::Variant::RFC4122);
    }

    #[tokio::test]
    async fn response_carries_generated_request_id() {
        let first = send_request("/api", None).await;
        let second = send_request("/api", None).await;
        assert_uuid_v4(response_id(&first));
        assert_ne!(response_id(&first), response_id(&second));
    }

    #[tokio::test]
    async fn valid_incoming_request_id_is_echoed() {
        for id in ["a", "AbC.012_-xyz", &"Z".repeat(64)] {
            let response = send_request("/api", Some(id)).await;
            assert_eq!(response_id(&response), id);
        }
    }

    #[tokio::test]
    async fn invalid_incoming_request_id_is_replaced() {
        for id in ["", "a b", "a/b", "é", &"Z".repeat(65)] {
            let response = send_request("/api", Some(id)).await;
            assert_uuid_v4(response_id(&response));
        }
    }

    #[tokio::test]
    async fn backend_request_id_header_is_overwritten() {
        let response = send_request("/error", Some("client-id")).await;
        assert_eq!(response.status(), StatusCode::BAD_GATEWAY);
        assert_eq!(response_id(&response), "client-id");
    }

    #[test]
    fn logging_gw3_consumer_id_preserves_client_but_excludes_subject_and_email() {
        let mut identity = crate::telemetry::VerifiedTelemetryIdentity {
            tenant_id: "demo".into(),
            user_id: "fake-private-subject".into(),
            consumer_id: "demo-client".into(),
        };
        assert_eq!(log_consumer_id(&identity), "demo-client");
        identity.consumer_id = identity.user_id.clone();
        assert_eq!(log_consumer_id(&identity), "");
        identity.consumer_id = "fake-private@example.invalid".into();
        assert_eq!(log_consumer_id(&identity), "");
    }

    #[tokio::test]
    async fn access_log_event_contains_request_id() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        // Keep two dispatchers alive so tracing checks both when a parallel test
        // registers the access log callsite first on a thread without a subscriber.
        let _quiet = tracing::Dispatch::new(tracing::subscriber::NoSubscriber::new());
        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .json()
            .with_writer(logs.clone())
            .finish();
        let _guard = tracing::subscriber::set_default(subscriber);
        let response = send_request("/api?hint=fake-private", None).await;
        let event = serde_json::Deserializer::from_slice(&logs.0.lock())
            .into_iter::<serde_json::Value>()
            .map(|event| event.expect("JSON log"))
            .find(|event| event["target"] == "access_log")
            .expect("access log event");
        assert_eq!(event["fields"]["request_id"], response_id(&response));
        assert_eq!(event["fields"]["consumer_id"], "");
        assert!(event["fields"].get("user_id").is_none());
        assert!(event["fields"].get("user_agent").is_none());
        assert!(!event.to_string().contains("fake-private"));
    }

    #[tokio::test]
    async fn skipped_paths_have_no_request_id_header() {
        for path in [
            "/health",
            "/health/ready",
            "/health/live",
            "/ready",
            "/metrics",
        ] {
            let response = send_request(path, Some("client-id")).await;
            assert!(!response.headers().contains_key("x-stoa-request-id"));
        }
    }

    #[tokio::test]
    async fn regression_infrastructure_path_variants_keep_request_id() {
        for path in [
            "/healthz",
            "/health-x/api",
            "/readyz",
            "/metrics2",
            "/health%2Flive",
        ] {
            let response = send_request(path, Some("client-id")).await;
            assert_eq!(
                response
                    .headers()
                    .get(REQUEST_ID_HEADER)
                    .and_then(|id| id.to_str().ok()),
                Some("client-id"),
                "{path}"
            );
        }
    }

    #[tokio::test]
    async fn regression_demo_smoke_request_id_matches_access_log() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        let path = "/apis/demo-httpbin/get";
        let app = Router::new().route(path, get(|| async { "ok" })).layer(
            axum::middleware::from_fn_with_state(
                crate::state::AppState::new(crate::config::Config::default()),
                access_log_middleware,
            ),
        );
        let _quiet = tracing::Dispatch::new(tracing::subscriber::NoSubscriber::new());
        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .json()
            .with_writer(logs.clone())
            .finish();
        let _guard = tracing::subscriber::set_default(subscriber);

        let mut ids = Vec::new();
        for _ in 0..2 {
            let req = Request::builder().uri(path).body(Body::empty()).unwrap();
            let resp = app.clone().oneshot(req).await.unwrap();
            assert_eq!(resp.status(), StatusCode::OK);
            let id = resp.headers()["x-stoa-request-id"].to_str().unwrap();
            assert!(!id.is_empty());
            ids.push(id.to_owned());
        }
        assert_ne!(ids[0], ids[1]);

        let captured = String::from_utf8(logs.0.lock().clone()).unwrap();
        let events: Vec<serde_json::Value> = captured
            .lines()
            .map(|line| serde_json::from_str::<serde_json::Value>(line).unwrap())
            .filter(|event| event["target"] == "access_log")
            .collect();
        assert_eq!(events.len(), ids.len());
        for (event, id) in events.iter().zip(ids) {
            assert_eq!(event["fields"]["request_id"], id);
        }
    }

    #[test]
    fn regression_access_log_prefers_captured_trace_id_extension() {
        let mut response = Response::new(Body::empty());
        response.extensions_mut().insert(CapturedTraceId(
            "abc123def456abc123def456abc123de".to_string(),
        ));
        response.headers_mut().insert(
            "x-stoa-trace-id",
            axum::http::HeaderValue::from_static("4bf92f3577b34da6a3ce929d0e0e4736"),
        );

        assert_eq!(
            resolve_trace_id(&response),
            "abc123def456abc123def456abc123de"
        );
    }

    #[test]
    fn regression_access_log_trace_id_falls_back_to_x_stoa_trace_id_header() {
        let mut response = Response::new(Body::empty());
        response.headers_mut().insert(
            "x-stoa-trace-id",
            axum::http::HeaderValue::from_static("4bf92f3577b34da6a3ce929d0e0e4736"),
        );

        assert_eq!(
            resolve_trace_id(&response),
            "4bf92f3577b34da6a3ce929d0e0e4736"
        );
    }

    #[test]
    fn regression_access_log_ignores_dash_captured_trace_id_and_falls_back_to_header() {
        let mut response = Response::new(Body::empty());
        response
            .extensions_mut()
            .insert(CapturedTraceId("-".to_string()));
        response.headers_mut().insert(
            "x-stoa-trace-id",
            axum::http::HeaderValue::from_static("4bf92f3577b34da6a3ce929d0e0e4736"),
        );

        assert_eq!(
            resolve_trace_id(&response),
            "4bf92f3577b34da6a3ce929d0e0e4736"
        );
    }

    #[test]
    fn regression_access_log_resolves_span_id_from_response_extension() {
        let mut response = Response::new(Body::empty());
        response
            .extensions_mut()
            .insert(CapturedSpanId("00f067aa0ba902b7".to_string()));

        assert_eq!(resolve_span_id(&response), "00f067aa0ba902b7");
    }

    #[test]
    fn test_resolve_correlation_ids_fallback_to_dash() {
        let response = Response::new(Body::empty());

        assert_eq!(resolve_trace_id(&response), "-");
        assert_eq!(resolve_span_id(&response), "-");
    }

    #[tokio::test]
    async fn test_access_log_skips_health() {
        let app = Router::new()
            .route("/health", get(|| async { "OK" }))
            .layer(axum::middleware::from_fn_with_state(
                crate::state::AppState::new(crate::config::Config::default()),
                access_log_middleware,
            ));

        let req = Request::builder()
            .uri("/health")
            .body(Body::empty())
            .expect("request");
        let resp = app.oneshot(req).await.expect("response");
        assert_eq!(resp.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn test_access_log_passes_through() {
        let app = Router::new()
            .route("/mcp/tools/list", get(|| async { "tools" }))
            .layer(axum::middleware::from_fn_with_state(
                crate::state::AppState::new(crate::config::Config::default()),
                access_log_middleware,
            ));

        let req = Request::builder()
            .uri("/mcp/tools/list")
            .body(Body::empty())
            .expect("request");
        let resp = app.oneshot(req).await.expect("response");
        assert_eq!(resp.status(), StatusCode::OK);
    }

    // Regression test: CAB-1866 — trace_id in access logs was always "-" because:
    // 1. RequestTraceContext was read from request extensions before next.run() (so always None)
    // 2. extract_trace_id() called after inner span closed (Span::current() == Span::none())
    // Fix: read CapturedTraceId from response extensions (set inside the OTel span by
    // http_metrics_middleware) and x-stoa-trace-id from response headers (set by trace_context).
    #[tokio::test]
    async fn test_regression_cab_1866_trace_id_from_response_extensions() {
        use axum::middleware;

        // Simulate http_metrics_middleware injecting CapturedTraceId into response extensions
        async fn inner_with_trace_id(request: Request, next: Next) -> Response {
            let mut response = next.run(request).await;
            response.extensions_mut().insert(CapturedTraceId(
                "abc123def456abc123def456abc123de".to_string(),
            ));
            response
                .extensions_mut()
                .insert(CapturedSpanId("00f067aa0ba902b7".to_string()));
            response
        }

        let app = Router::new()
            .route("/api/v1/tools", get(|| async { "ok" }))
            .layer(middleware::from_fn_with_state(
                crate::state::AppState::new(crate::config::Config::default()),
                access_log_middleware,
            ))
            .layer(middleware::from_fn(inner_with_trace_id));

        let req = Request::builder()
            .uri("/api/v1/tools")
            .body(Body::empty())
            .expect("request");
        let resp = app.oneshot(req).await.expect("response");
        // Response should pass through; access_log reads CapturedTraceId (not "-")
        assert_eq!(resp.status(), StatusCode::OK);
        // CapturedTraceId is consumed by access_log (just verifying no panic)
    }

    #[tokio::test]
    async fn test_regression_cab_1866_trace_id_from_x_stoa_trace_id_header() {
        use axum::middleware;

        // Simulate trace_context_middleware echoing the incoming traceparent as x-stoa-trace-id
        async fn inner_with_x_trace(request: Request, next: Next) -> Response {
            let mut response = next.run(request).await;
            response.headers_mut().insert(
                "x-stoa-trace-id",
                axum::http::HeaderValue::from_static("4bf92f3577b34da6a3ce929d0e0e4736"),
            );
            response
        }

        let app = Router::new()
            .route("/api/v1/tools", get(|| async { "ok" }))
            .layer(middleware::from_fn_with_state(
                crate::state::AppState::new(crate::config::Config::default()),
                access_log_middleware,
            ))
            .layer(middleware::from_fn(inner_with_x_trace));

        let req = Request::builder()
            .uri("/api/v1/tools")
            .body(Body::empty())
            .expect("request");
        let resp = app.oneshot(req).await.expect("response");
        assert_eq!(resp.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn test_access_log_skips_metrics() {
        let app = Router::new()
            .route("/metrics", get(|| async { "prom" }))
            .layer(axum::middleware::from_fn_with_state(
                crate::state::AppState::new(crate::config::Config::default()),
                access_log_middleware,
            ));

        let req = Request::builder()
            .uri("/metrics")
            .body(Body::empty())
            .expect("request");
        let resp = app.oneshot(req).await.expect("response");
        assert_eq!(resp.status(), StatusCode::OK);
    }
}
