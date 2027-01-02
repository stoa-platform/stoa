//! STOA Gateway Library
//!
//! Public modules and router builder for integration testing and the binary entry point.

pub mod a2a;
pub mod access_log;
pub mod audit;
pub mod auth;
pub mod authz;
pub mod cache;
pub mod config;
pub mod control_plane;
pub mod diagnostics;
pub mod ebpf;
pub mod events;
pub mod federation;
pub mod git;
pub mod governance;
pub mod graphql;
pub mod grpc;
pub mod guardrails;
pub mod handlers;
pub mod hegemon;
pub mod k8s;
pub mod kafka;
pub mod lb;
pub mod llm;
pub mod mcp;
pub mod memory;
pub mod metering;
pub mod metrics;
pub mod mode;
pub mod oauth;
pub mod observability;
pub mod optimization;
#[cfg(feature = "phases")]
pub mod phases;
pub mod plugin;
pub mod policy;
pub mod proxy;
pub mod quota;
pub mod rag;
pub mod rate_limit;
pub mod resilience;
pub mod routes;
pub mod security_headers;
pub mod server;
pub mod shadow;
pub mod skills;
pub mod soap;
pub mod state;
pub mod supervision;
pub mod tcp_filter;
pub mod telemetry;
pub mod trace_context;
pub mod uac;
pub mod ws;

use axum::{
    routing::{get, post},
    Router,
};
use tracing::warn;

use auth::sender_constraint::sender_constraint_middleware;
use events::polling::poll_events;
use handlers::admin;
use mcp::{
    discovery::{mcp_capabilities, mcp_discovery, mcp_health},
    handlers::{mcp_rest_tools_invoke, mcp_rest_tools_list, mcp_tools_call, mcp_tools_list},
    resources::{
        mcp_completion_complete, mcp_prompts_get, mcp_prompts_list, mcp_resources_list,
        mcp_resources_read, mcp_resources_templates_list,
    },
    sse::{handle_sse_delete, handle_sse_get, handle_sse_post, handle_streamable_http_post},
    ws::handle_ws_upgrade,
};
use proxy::{api_proxy_handler, dynamic_proxy, llm_proxy_handler};
use state::AppState;

/// Match the infrastructure routes shared by all gateway modes.
fn is_infrastructure_path(path: &str) -> bool {
    matches!(
        path,
        "/health" | "/health/live" | "/health/ready" | "/ready" | "/metrics"
    )
}

/// Build the Axum router with all routes.
///
/// Phase 8: Router is built based on gateway mode (ADR-024).
/// - EdgeMcp: Full MCP protocol, SSE transport, tool execution (default)
/// - Sidecar: Policy enforcement only (ext_authz style)
/// - Proxy: Inline proxy with request/response transformation
/// - Shadow: Passive traffic capture and UAC generation
pub fn build_router(state: AppState) -> Router {
    use mode::GatewayMode;

    let access_log_enabled = state.config.access_log_enabled;
    let memory_monitor = state.memory_monitor.clone();

    // Build TCP filter early (before state is moved into with_state)
    let tcp_filter = std::sync::Arc::new(tcp_filter::TcpFilter::from_config(&state.config));

    // Common routes for all modes: health, metrics, and optional admin
    let mut base = Router::new()
        .route("/health", get(health))
        .route("/health/ready", get(ready))
        .route("/health/live", get(live))
        .route("/ready", get(ready))
        .route("/metrics", get(prometheus_metrics));

    if !state.config.admin_routes_disabled {
        // GW-1 P2-test-1: single source of truth for the `/admin/*` wiring.
        // See `src/handlers/admin/router.rs` — the same factory is reused by
        // the test harness so unit tests exercise every production route.
        let admin_router = admin::build_admin_router(state.clone());
        base = base.nest("/admin", admin_router);
    }

    if state.config.poc_agents_enabled {
        base = base
            .route("/mcp/poc/bootstrap", post(mcp::poc::handle_poc_bootstrap))
            .route("/mcp/poc/delegate", post(mcp::poc::handle_poc_delegate))
            .route("/mcp/poc/revoke", post(mcp::poc::handle_poc_revoke))
            .route("/mcp/poc", post(mcp::poc::handle_poc_mcp));
    }

    // Build mTLS layers only when mTLS is enabled (CAB-864, CAB-1359 perf).
    // When disabled, skip the middleware entirely — avoids 2 async fn calls per request.
    let mtls_enabled = state.config.mtls.enabled;
    let mtls_extraction_layer = if mtls_enabled {
        let mtls_config_s1 = state.config.mtls.clone();
        let mtls_stats_s1 = state.mtls_stats.clone();
        let journal_state = state.clone();
        Some(axum::middleware::from_fn(
            move |request: axum::extract::Request, next| {
                let config = mtls_config_s1.clone();
                let stats = mtls_stats_s1.clone();
                let state = journal_state.clone();
                async move {
                    let (method, uri) = (request.method().clone(), request.uri().clone());
                    match auth::mtls::mtls_extraction_middleware(config, stats, request, next).await
                    {
                        Ok(response) => response,
                        Err(error) => {
                            let response = axum::response::IntoResponse::into_response(error);
                            mcp::refusals::certificate(&state, &method, uri.path(), response).await
                        }
                    }
                }
            },
        ))
    } else {
        None
    };
    let mtls_binding_layer = if mtls_enabled {
        let jwt_validator_s3 = state.jwt_validator.clone();
        let mtls_config_s3 = state.config.mtls.clone();
        let mtls_stats_s3 = state.mtls_stats.clone();
        Some(axum::middleware::from_fn(move |request, next| {
            let config = mtls_config_s3.clone();
            let stats = mtls_stats_s3.clone();
            let validator = jwt_validator_s3.clone();
            auth::mtls::mtls_binding_middleware(validator, config, stats, request, next)
        }))
    } else {
        None
    };

    let metrics_state = state.clone();
    let mode_router = match state.config.gateway_mode {
        GatewayMode::EdgeMcp => {
            // CAB-2121: MCP REST routes behind JWT gate. Build as a sub-router
            // so the auth layer applies only to protected endpoints; public
            // discovery (/mcp, /mcp/capabilities, /mcp/health) stays anon.
            let mcp_routes = Router::new()
                // MCP Tools (JSON-RPC style)
                .route("/mcp/tools/list", post(mcp_tools_list))
                .route("/mcp/tools/call", post(mcp_tools_call))
                // MCP Resources, Prompts, Completion (REST — CAB-1472)
                .route("/mcp/resources/list", post(mcp_resources_list))
                .route("/mcp/resources/read", post(mcp_resources_read))
                .route(
                    "/mcp/resources/templates/list",
                    post(mcp_resources_templates_list),
                )
                .route("/mcp/prompts/list", post(mcp_prompts_list))
                .route("/mcp/prompts/get", post(mcp_prompts_get))
                .route("/mcp/completion/complete", post(mcp_completion_complete))
                // MCP v1 REST API (demo + simple HTTP clients)
                .route("/mcp/v1/tools", get(mcp_rest_tools_list))
                .route("/mcp/v1/tools/invoke", post(mcp_rest_tools_invoke))
                // MCP Event Polling Fallback (CAB-1179)
                .route("/mcp/events", get(poll_events));

            // Full MCP protocol: OAuth discovery, MCP tools, SSE transport
            let edge_base = base
                // OAuth Discovery + Proxy (RFC 9728, RFC 8414, OIDC, DCR)
                .route(
                    "/.well-known/oauth-protected-resource",
                    get(oauth::discovery::protected_resource_metadata),
                )
                .route(
                    "/.well-known/oauth-authorization-server",
                    get(oauth::discovery::authorization_server_metadata),
                )
                .route(
                    "/.well-known/openid-configuration",
                    get(oauth::discovery::openid_configuration),
                )
                .route("/oauth/token", post(oauth::proxy::token_proxy))
                // RFC 9126 — Pushed Authorization Requests (CAB-1733, FAPI 2.0)
                .route("/oauth/par", post(oauth::proxy::par_proxy))
                .route("/oauth/register", post(oauth::proxy::register_proxy))
                // RFC 7592 — Dynamic Client Registration Management (CAB-1606)
                .route(
                    "/oauth/register/:client_id",
                    get(oauth::proxy::register_get_proxy)
                        .put(oauth::proxy::register_update_proxy)
                        .delete(oauth::proxy::register_delete_proxy),
                )
                // MCP Discovery (public — no tool enumeration in GET /mcp)
                .route("/mcp", get(mcp_discovery).post(handle_streamable_http_post))
                .route("/mcp/capabilities", get(mcp_capabilities))
                .route("/mcp/health", get(mcp_health))
                // MCP SSE Transport (Streamable HTTP) — auth handled in-handler
                // with stateless anonymous negotiation (see mcp/sse.rs)
                .route(
                    "/mcp/sse",
                    get(handle_sse_get)
                        .post(handle_sse_post)
                        .delete(handle_sse_delete),
                )
                // MCP WebSocket Transport (CAB-1345: bidirectional)
                .route("/mcp/ws", get(handle_ws_upgrade))
                // LLM API Proxy (CAB-1568: STOA Dogfood) — before fallback
                .route("/v1/messages", post(llm_proxy_handler))
                .route("/v1/messages/count_tokens", post(llm_proxy_handler))
                // OpenAI-compatible LLM proxy (Mistral, OpenAI, vLLM, etc.)
                .route("/v1/chat/completions", post(llm_proxy_handler))
                // `/admin/api-proxy/backends` lives inside `admin_router` (see above)
                // so it inherits the admin_auth middleware — GW-1 P0-2.
                // CAB-1713/1714: HEGEMON dispatch endpoints
                .route("/hegemon/dispatch", post(hegemon::dispatch::dispatch_job))
                .route(
                    "/hegemon/dispatch/:id",
                    get(hegemon::dispatch::get_dispatch_status),
                )
                .route(
                    "/hegemon/dispatch/:id/result",
                    post(hegemon::dispatch::dispatch_result),
                )
                // CAB-1716: HEGEMON budget endpoints
                .route("/hegemon/budget/check", post(hegemon::budget::budget_check))
                .route(
                    "/hegemon/budget/record",
                    post(hegemon::budget::budget_record),
                )
                // CAB-1718: HEGEMON claim coordination endpoints
                .route(
                    "/hegemon/claims/:mega_id/reserve",
                    post(hegemon::claims::reserve_claim),
                )
                .route(
                    "/hegemon/claims/:mega_id/release",
                    post(hegemon::claims::release_claim),
                )
                .route(
                    "/hegemon/claims/:mega_id/heartbeat",
                    post(hegemon::claims::heartbeat_claim),
                )
                // CAB-1709 P6: HEGEMON messaging endpoints
                .route("/hegemon/messages", post(hegemon::messaging::send_message))
                .route(
                    "/hegemon/messages/:agent_name",
                    get(hegemon::messaging::get_inbox),
                )
                .route(
                    "/hegemon/messages/:agent_name/read",
                    post(hegemon::messaging::mark_message_read),
                )
                .route(
                    "/hegemon/messages/:agent_name/read-all",
                    post(hegemon::messaging::mark_all_messages_read),
                )
                // A2A (Agent-to-Agent) Protocol — Google A2A spec (CAB-1754)
                .route("/.well-known/agent.json", get(a2a::discovery::agent_card))
                .route("/a2a/agents", get(a2a::discovery::list_agents))
                // WebSocket Proxy (CAB-1758): bidirectional relay with governance
                .route("/ws/:route_id", get(ws::proxy::ws_proxy_upgrade))
                // SOAP Proxy (CAB-1762): passthrough with auth + fault detection
                .route("/soap/:route_id", post(soap::proxy::soap_proxy))
                // Dynamic proxy fallback — must be LAST
                .fallback(dynamic_proxy);

            let edge_policies = |routes: Router<AppState>, authenticated: bool| {
                let sender = |routes: Router<AppState>| {
                    if authenticated || state.config.sender_constraint.enabled {
                        let verifier = state
                            .jwt_validator
                            .as_ref()
                            .map(|jwt| jwt.sender.clone())
                            .unwrap_or_default();
                        let sc_config = state.config.sender_constraint.clone();
                        routes.layer(axum::middleware::from_fn(move |request, next| {
                            let config = sc_config.clone();
                            sender_constraint_middleware(config, verifier.clone(), request, next)
                        }))
                    } else {
                        routes
                    }
                };
                let edge_base = routes
                    .layer(axum::middleware::from_fn(
                        auth::profile_enforcement::profile_enforcement_middleware,
                    ))
                    .layer(axum::middleware::from_fn_with_state(
                        state.clone(),
                        quota::quota_middleware,
                    ))
                    .layer(axum::middleware::from_fn_with_state(
                        state.clone(),
                        supervision::supervision_middleware,
                    ));
                let edge_base = if authenticated {
                    sender(edge_base.layer(axum::middleware::from_fn_with_state(
                        state.clone(),
                        auth::middleware::check_challenge_tool,
                    )))
                } else {
                    edge_base
                };
                let edge_with_mtls = if let (Some(binding), Some(extraction)) =
                    (mtls_binding_layer.clone(), mtls_extraction_layer.clone())
                {
                    edge_base.layer(binding).layer(extraction)
                } else {
                    edge_base
                };
                if authenticated {
                    edge_with_mtls
                } else {
                    sender(edge_with_mtls)
                }
            };
            let protected_mcp =
                edge_policies(mcp_routes, true).layer(axum::middleware::from_fn_with_state(
                    state.clone(),
                    auth::middleware::mcp_jwt_required,
                ));
            let protected_a2a = edge_policies(
                Router::new().route("/a2a", post(a2a::handlers::a2a_handler)),
                true,
            )
            .layer(axum::middleware::from_fn_with_state(
                state.clone(),
                auth::middleware::jwt_required,
            ));
            let proxy_routes =
                Router::new().route("/proxy/*path", axum::routing::any(api_proxy_handler));
            let proxy_auth = axum::middleware::from_fn_with_state(
                state.clone(),
                auth::middleware::api_proxy_jwt_required,
            );
            // Identity bootstrap precedes the edge policies whatever
            // api_proxy.require_auth says; see api_proxy_jwt_required.
            let protected_proxy = edge_policies(proxy_routes, true).layer(proxy_auth);
            edge_policies(edge_base, false)
                .merge(protected_mcp)
                .merge(protected_a2a)
                .merge(protected_proxy)
                .with_state(state)
        }
        GatewayMode::Sidecar => {
            // Sidecar: policy enforcement, ext_authz style
            let sidecar_settings = mode::SidecarSettings::from_env();
            let mut sidecar_service = mode::sidecar::SidecarService::new(sidecar_settings);
            if state.config.quota_enforcement_enabled {
                sidecar_service =
                    sidecar_service.with_rate_limiter(state.consumer_rate_limiter.clone());
            }
            let sidecar_service = std::sync::Arc::new(sidecar_service);

            // Use closure to capture sidecar service (avoids state type mismatch)
            let svc = sidecar_service.clone();
            base.route(
                "/authz",
                post(
                    move |axum::Json(request): axum::Json<mode::sidecar::AuthzRequest>| {
                        let svc = svc.clone();
                        async move {
                            let response = svc.authorize(request).await;
                            svc.format_response(response)
                        }
                    },
                ),
            )
            .with_state(state)
        }
        GatewayMode::Proxy => {
            // Proxy: inline request/response transformation
            let proxy_settings = mode::ProxySettings::from_env();
            let proxy_routes = mode::proxy::RouteRegistry::new();
            let proxy_service =
                std::sync::Arc::new(mode::proxy::ProxyService::new(proxy_settings, proxy_routes));

            // Use closure to capture proxy service as fallback handler
            let svc = proxy_service.clone();
            base.fallback(move |request: axum::http::Request<axum::body::Body>| {
                let svc = svc.clone();
                async move {
                    use axum::response::IntoResponse;
                    match svc.handle(request).await {
                        Ok(response) => response,
                        Err(e) => {
                            warn!(error = %e, "Proxy error");
                            axum::http::StatusCode::BAD_GATEWAY.into_response()
                        }
                    }
                }
            })
            .with_state(state)
        }
        GatewayMode::Shadow => {
            // Shadow: passive traffic capture and UAC generation
            let shadow_settings = mode::ShadowSettings::from_env();

            // Dispatch git client by git_provider config (CAB-1891)
            let shadow_service = match state.config.git_provider.as_str() {
                "github" => {
                    // GitHub: log that PR submission will use GitHub (future: integrate GitHubClient)
                    tracing::info!("Shadow mode: git_provider=github, PR submission via GitHub");
                    std::sync::Arc::new(mode::shadow::ShadowService::new(shadow_settings))
                }
                _ => {
                    // GitLab (default): existing behavior (CAB-1109 Phase 5)
                    if let (Some(api_url), Some(token), Some(project_id)) = (
                        &state.config.gitlab_api_url,
                        &state.config.gitlab_token,
                        &state.config.gitlab_project_id,
                    ) {
                        use crate::git::{GitClient, GitClientConfig};
                        match GitClient::new(GitClientConfig {
                            api_url: api_url.clone(),
                            project_id: project_id.clone(),
                            token: token.clone(),
                            ..GitClientConfig::default()
                        }) {
                            Ok(client) => {
                                tracing::info!(
                                    "Shadow mode: GitLab client configured for UAC MR submission"
                                );
                                std::sync::Arc::new(mode::shadow::ShadowService::with_git_client(
                                    shadow_settings,
                                    std::sync::Arc::new(client),
                                ))
                            }
                            Err(e) => {
                                warn!(error = %e, "Shadow mode: GitLab client init failed, MR submission disabled");
                                std::sync::Arc::new(mode::shadow::ShadowService::new(
                                    shadow_settings,
                                ))
                            }
                        }
                    } else {
                        tracing::info!(
                            "Shadow mode: GitLab not configured, MR submission disabled"
                        );
                        std::sync::Arc::new(mode::shadow::ShadowService::new(shadow_settings))
                    }
                }
            };

            let svc_status = shadow_service.clone();
            let svc_generate = shadow_service.clone();
            let svc_submit = shadow_service.clone();

            base.route(
                "/shadow/status",
                get(move || {
                    let svc = svc_status.clone();
                    async move {
                        let status = svc.status().await;
                        axum::Json(status)
                    }
                }),
            )
            .route(
                "/shadow/generate",
                post(move || {
                    let svc = svc_generate.clone();
                    async move {
                        match svc
                            .generate_uac("shadow-api", "https://api.example.com")
                            .await
                        {
                            Some(uac) => axum::Json(
                                serde_json::json!({"status": "generated", "api_id": uac.api_id}),
                            ),
                            None => axum::Json(serde_json::json!({"status": "insufficient_data"})),
                        }
                    }
                }),
            )
            .route(
                "/shadow/submit-uac",
                post(
                    move |axum::Json(req): axum::Json<mode::shadow::SubmitUacRequest>| {
                        let svc = svc_submit.clone();
                        async move {
                            use axum::http::StatusCode;
                            use axum::response::IntoResponse;

                            match svc.submit_uac_to_git(req).await {
                                Ok(result) => axum::Json(serde_json::json!(result)).into_response(),
                                Err(e) => {
                                    let error_msg = e.to_string();
                                    (
                                        StatusCode::SERVICE_UNAVAILABLE,
                                        axum::Json(serde_json::json!({
                                            "success": false,
                                            "error": error_msg
                                        })),
                                    )
                                        .into_response()
                                }
                            }
                        }
                    },
                ),
            )
            .with_state(state)
        }
    };

    // HTTP metrics middleware: records method, path, status, duration for ALL requests.
    // Also triggers auto-RCA on 5xx responses (CAB-1542 Phase 3).
    // Applied AFTER all routes are registered so every route (MCP, proxy, admin) gets metrics.
    let with_metrics = mode_router.layer(axum::middleware::from_fn_with_state(
        metrics_state.clone(),
        http_metrics_middleware,
    ));

    // Memory backpressure: reject early with 503 when RSS exceeds threshold (CAB-1829).
    // Runs BEFORE trace context / access log to short-circuit without overhead.
    let with_backpressure = with_metrics.layer(axum::middleware::from_fn(move |request, next| {
        let m = memory_monitor.clone();
        memory_backpressure_middleware(m, request, next)
    }));

    // W3C Trace Context: extract incoming traceparent header into request extensions.
    // Runs BEFORE access_log so trace_id is available for structured logging.
    let with_trace_ctx = with_backpressure.layer(axum::middleware::from_fn(
        trace_context::trace_context_middleware,
    ));

    // Access log: structured JSON for every request (shipped to OpenSearch via Fluent Bit).
    // Runs after auth so tenant_id/consumer_id are available from extensions.
    let with_access_log = if access_log_enabled {
        with_trace_ctx.layer(axum::middleware::from_fn_with_state(
            metrics_state,
            access_log::access_log_middleware,
        ))
    } else {
        with_trace_ctx
    };

    // Security headers: applied AFTER all routes are registered.
    // Adds X-Content-Type-Options, X-Frame-Options, etc. to every response.
    let with_security = with_access_log.layer(axum::middleware::from_fn(
        security_headers::security_headers_middleware,
    ));

    // TCP early filter (CAB-1830): outermost layer — rejects blocked/rate-limited IPs
    // before any HTTP processing. Requires into_make_service_with_connect_info in main.
    if tcp_filter.is_enabled() {
        let filter = tcp_filter.clone();
        with_security.layer(axum::middleware::from_fn(move |request, next| {
            let filter = filter.clone();
            tcp_filter::pre_tls_filter(filter, request, next)
        }))
    } else {
        with_security
    }
}

// === HTTP Metrics Middleware ===

/// Replays buffered HTTP body frames before delegating to the remaining stream.
///
/// Used when error snapshot capture stops buffering a streamed body that exceeded
/// `snapshot_body_max_bytes`, ensuring no already-read bytes, trailers, or errors
/// are lost when forwarding the request or returning the response.
struct PrefixedBody {
    prefix: std::collections::VecDeque<http_body::Frame<axum::body::Bytes>>,
    rest: Option<axum::body::Body>,
    terminal_error: Option<axum::Error>,
}

impl http_body::Body for PrefixedBody {
    type Data = axum::body::Bytes;
    type Error = axum::Error;

    fn poll_frame(
        mut self: std::pin::Pin<&mut Self>,
        cx: &mut std::task::Context<'_>,
    ) -> std::task::Poll<Option<Result<http_body::Frame<Self::Data>, Self::Error>>> {
        if let Some(frame) = self.prefix.pop_front() {
            return std::task::Poll::Ready(Some(Ok(frame)));
        }
        if let Some(err) = self.terminal_error.take() {
            return std::task::Poll::Ready(Some(Err(err)));
        }
        match self.rest.as_mut() {
            Some(rest) => match std::pin::Pin::new(rest).poll_frame(cx) {
                std::task::Poll::Ready(None) => {
                    self.rest = None;
                    std::task::Poll::Ready(None)
                }
                other => other,
            },
            None => std::task::Poll::Ready(None),
        }
    }

    fn is_end_stream(&self) -> bool {
        self.prefix.is_empty()
            && self.terminal_error.is_none()
            && self
                .rest
                .as_ref()
                .is_none_or(http_body::Body::is_end_stream)
    }

    fn size_hint(&self) -> http_body::SizeHint {
        let prefix_bytes: u64 = self.prefix.iter().fold(0u64, |acc, frame| {
            let len = frame
                .data_ref()
                .map_or(0, |d| u64::try_from(d.len()).unwrap_or(u64::MAX));
            acc.saturating_add(len)
        });

        let mut hint = http_body::SizeHint::new();
        match &self.rest {
            Some(rest) => {
                let rest_hint = rest.size_hint();
                hint.set_lower(prefix_bytes.saturating_add(rest_hint.lower()));
                if let Some(upper) = rest_hint.upper() {
                    if let Some(total_upper) = prefix_bytes.checked_add(upper) {
                        hint.set_upper(total_upper);
                    }
                }
            }
            None if self.terminal_error.is_none() => {
                hint.set_exact(prefix_bytes);
            }
            None => {
                hint.set_lower(prefix_bytes);
            }
        }
        hint
    }
}

/// Capture a bounded copy of an HTTP body for error snapshots without truncating
/// or dropping application traffic (CAB-3169).
///
/// - When `max_bytes == 0`, `Content-Length > max_bytes`, or `body.size_hint().lower() > max_bytes`,
///   body capture is skipped immediately and the original body is returned untouched.
/// - For streamed/chunked bodies without an exact size hint, frames are buffered until
///   either EOF (if total bytes `<= max_bytes`) or the first frame that pushes the total
///   above `max_bytes`, at which point capture is skipped and buffered frames are stitched
///   back in front of the remaining body stream so no bytes are ever lost.
async fn capture_body_for_snapshot(
    mut body: axum::body::Body,
    headers: &axum::http::HeaderMap,
    max_bytes: usize,
) -> (axum::body::Bytes, axum::body::Body) {
    let max_bytes_u64 = u64::try_from(max_bytes).unwrap_or(u64::MAX);

    if max_bytes == 0 {
        return (axum::body::Bytes::new(), body);
    }

    if let Some(content_length) = headers
        .get(axum::http::header::CONTENT_LENGTH)
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.trim().parse::<u64>().ok())
    {
        if content_length > max_bytes_u64 {
            return (axum::body::Bytes::new(), body);
        }
    }

    if http_body::Body::size_hint(&body).lower() > max_bytes_u64 {
        return (axum::body::Bytes::new(), body);
    }

    let mut buffered_frames = std::collections::VecDeque::new();
    let mut total_data_bytes: usize = 0;

    while let Some(frame_result) =
        std::future::poll_fn(|cx| http_body::Body::poll_frame(std::pin::Pin::new(&mut body), cx))
            .await
    {
        match frame_result {
            Ok(frame) => {
                let frame_len = frame.data_ref().map_or(0, axum::body::Bytes::len);
                total_data_bytes = total_data_bytes.saturating_add(frame_len);
                buffered_frames.push_back(frame);
                if total_data_bytes > max_bytes {
                    let rebuilt = axum::body::Body::new(PrefixedBody {
                        prefix: buffered_frames,
                        rest: Some(body),
                        terminal_error: None,
                    });
                    return (axum::body::Bytes::new(), rebuilt);
                }
            }
            Err(err) => {
                let rebuilt = axum::body::Body::new(PrefixedBody {
                    prefix: buffered_frames,
                    rest: None,
                    terminal_error: Some(err),
                });
                return (axum::body::Bytes::new(), rebuilt);
            }
        }
    }

    let has_trailers = buffered_frames.iter().any(http_body::Frame::is_trailers);
    let captured = if total_data_bytes == 0 {
        axum::body::Bytes::new()
    } else if buffered_frames.len() == 1 && !has_trailers {
        buffered_frames[0].data_ref().cloned().unwrap_or_default()
    } else {
        let mut buf = Vec::with_capacity(total_data_bytes);
        for frame in &buffered_frames {
            if let Some(data) = frame.data_ref() {
                buf.extend_from_slice(data);
            }
        }
        axum::body::Bytes::from(buf)
    };

    let rebuilt = if has_trailers {
        axum::body::Body::new(PrefixedBody {
            prefix: buffered_frames,
            rest: None,
            terminal_error: None,
        })
    } else {
        axum::body::Body::from(captured.clone())
    };

    (captured, rebuilt)
}

/// Middleware that records Prometheus metrics for every HTTP request.
/// On 5xx responses, triggers the diagnostic engine for automatic root-cause analysis (CAB-1542)
/// and optionally captures an error snapshot with PII-masked body data (CAB-1645).
///
/// Health, readiness, and metrics endpoints are excluded to avoid unnecessary
/// overhead on high-frequency probes (K8s liveness/readiness, arena benchmarks).
async fn http_metrics_middleware(
    axum::extract::State(state): axum::extract::State<AppState>,
    request: axum::extract::Request,
    next: axum::middleware::Next,
) -> axum::response::Response {
    // Skip metrics recording for infrastructure endpoints
    let raw_path = request.uri().path();
    if is_infrastructure_path(raw_path) {
        return next.run(request).await;
    }

    // Fast path: skip metrics + tracing overhead when both are disabled (pure proxy mode).
    // Env: STOA_PROXY_METRICS_ENABLED=false + STOA_PROXY_TRACING_ENABLED=false
    let metrics_enabled = state.config.proxy_metrics_enabled;
    let tracing_enabled = state.config.proxy_tracing_enabled;
    if !metrics_enabled && !tracing_enabled {
        return next.run(request).await;
    }

    let method = request.method().to_string();
    // Path normalization replaces UUIDs/numeric IDs with :id to prevent Prometheus label
    // cardinality explosion. Skip when metrics are disabled to save ~0.5ms per request.
    let path = if metrics_enabled {
        metrics::normalize_path(raw_path)
    } else {
        raw_path.to_string()
    };
    let request_id = request
        .headers()
        .get("x-request-id")
        .and_then(|v| v.to_str().ok())
        .unwrap_or("unknown")
        .to_string();
    let start = std::time::Instant::now();

    let identity = match request
        .extensions()
        .get::<telemetry::VerifiedTelemetryIdentity>()
    {
        Some(identity) => Some(identity.clone()),
        None => telemetry::verified_request_identity(&state, request.headers()).await,
    };
    let telemetry_tenant = identity
        .as_ref()
        .map(|identity| identity.tenant_id.as_str())
        .unwrap_or("__platform__");

    // CAB-1645: Buffer request body + headers for snapshot capture (only when enabled).
    // When disabled, this block is a no-op boolean check — zero overhead.
    let snapshot_enabled = state.snapshot_store.is_enabled();
    let (request_headers_clone, request_body_bytes, request) = if snapshot_enabled {
        let (parts, body) = request.into_parts();
        let req_headers = parts.headers.clone();
        // Cap snapshot body buffering at configured max without truncating forwarded traffic (CAB-3169)
        let max_bytes = state.config.snapshot_body_max_bytes;
        let (body_bytes, preserved_body) =
            capture_body_for_snapshot(body, &parts.headers, max_bytes).await;
        // Rebuild the request with the preserved body
        let rebuilt = axum::http::Request::from_parts(parts, preserved_body);
        (Some(req_headers), Some(body_bytes), rebuilt)
    } else {
        (None, None, request)
    };

    // CAB-1842: inject deployment mode as span attribute for Tempo service graph.
    // Uses Instrument (not Span::enter) because next.run().await is async —
    // Span::enter guard is dropped at the first yield point.
    // Skip span creation when proxy tracing is disabled to save ~0.4ms per request.
    // Env: STOA_PROXY_TRACING_ENABLED (default: true)
    use tracing::Instrument;
    // Extract remote IP (TCP peer) and client IP (X-Forwarded-For / X-Real-IP)
    let remote_ip = request
        .extensions()
        .get::<axum::extract::ConnectInfo<std::net::SocketAddr>>()
        .map(|ci| ci.0.ip().to_string())
        .unwrap_or_else(|| "-".to_string());
    let client_ip = request
        .headers()
        .get("x-forwarded-for")
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.split(',').next())
        .map(|s| s.trim().to_string())
        .or_else(|| {
            request
                .headers()
                .get("x-real-ip")
                .and_then(|v| v.to_str().ok())
                .map(|s| s.to_string())
        })
        .unwrap_or_else(|| remote_ip.clone());
    let (response, captured_trace_id, captured_span_id) = if tracing_enabled {
        let deployment_mode = state.config.gateway_mode.to_string();
        let request_span = tracing::span!(
            tracing::Level::INFO,
            "http.request",
            "stoa.tenant_id" = %telemetry_tenant,
            otel.kind = "server",
            "stoa.deployment_mode" = %deployment_mode,
            http.method = %method,
            http.route = %path,
            "net.peer.ip" = %remote_ip,
            "http.client_ip" = %client_ip,
            http.status_code = tracing::field::Empty,
            otel.status_code = tracing::field::Empty,
            otel.status_message = tracing::field::Empty,
            "process.rss_bytes" = tracing::field::Empty,
            "process.fd_count" = tracing::field::Empty,
            "process.thread_count" = tracing::field::Empty,
        );
        // Snapshot process metrics on the parent span so they appear on all
        // request types (MCP tool calls, proxy, discovery).
        request_span.record("process.rss_bytes", crate::memory::read_rss_bytes());
        request_span.record("process.fd_count", crate::memory::read_fd_count());
        request_span.record("process.thread_count", crate::memory::read_thread_count());
        // CAB-1866/PR3: capture trace/span IDs inside the span so access_log_middleware can read them.
        // access_log is an outer layer — by the time it sees the response, this span has
        // already closed and tracing::Span::current() returns Span::none().
        // Status code + OTel status are recorded inside the span before it closes.
        let (resp, trace_id, span_id) = async {
            let r = next.run(request).await;
            let status = r.status().as_u16();
            let current = tracing::Span::current();
            current.record("http.status_code", status);
            if status >= 500 {
                current.record("otel.status_code", "ERROR");
                current.record("otel.status_message", &format!("HTTP {status}") as &str);
            } else {
                current.record("otel.status_code", "OK");
            }
            let tid = crate::telemetry::extract_trace_id();
            let sid = crate::telemetry::extract_span_id();
            (r, tid, sid)
        }
        .instrument(request_span)
        .await;
        (resp, trace_id, span_id)
    } else {
        let resp = next.run(request).await;
        (resp, "-".to_string(), "-".to_string())
    };
    let mut response = response;
    response
        .extensions_mut()
        .insert(crate::access_log::CapturedTraceId(captured_trace_id));
    response
        .extensions_mut()
        .insert(crate::access_log::CapturedSpanId(captured_span_id));

    let duration = start.elapsed().as_secs_f64();
    let status = response.status().as_u16();
    if metrics_enabled {
        metrics::record_http_request(&method, &path, status, duration);
    }

    // Auto-RCA + snapshot capture on server errors
    if status >= 500 {
        // Auto-RCA: trigger diagnostic engine (CAB-1542)
        let input = diagnostics::engine::DiagnosticInput {
            request_id: request_id.clone(),
            method: method.clone(),
            path: path.clone(),
            status_code: status,
            error_message: None,
            hop_headers: diagnostics::hops::HopHeaders::default(),
            timing: diagnostics::latency::TimingBreakdown {
                total_ms: duration * 1000.0,
                ..diagnostics::latency::TimingBreakdown::default()
            },
            timestamp: chrono::Utc::now().to_rfc3339(),
        };
        let _report = state.diagnostic_engine.diagnose(input);
        tracing::warn!(
            status = status,
            path = %path,
            method = %method,
            duration_ms = duration * 1000.0,
            "auto-RCA triggered for 5xx response"
        );

        // CAB-1645: Capture error snapshot with PII-masked body data.
        // Skip for streaming responses (SSE, WebSocket upgrades).
        if snapshot_enabled {
            let is_streaming = status == 101
                || response
                    .headers()
                    .get("content-type")
                    .and_then(|v| v.to_str().ok())
                    .map(|ct| ct.contains("text/event-stream"))
                    .unwrap_or(false);

            if !is_streaming {
                // Capture bounded response body excerpt without truncating traffic (CAB-3169)
                let (resp_parts, resp_body) = response.into_parts();
                let max_bytes = state.config.snapshot_body_max_bytes;
                let (resp_body_bytes, preserved_resp_body) =
                    capture_body_for_snapshot(resp_body, &resp_parts.headers, max_bytes).await;

                // Compile extra PII patterns
                let extra_patterns: Vec<regex::Regex> = state
                    .config
                    .snapshot_extra_pii_patterns
                    .iter()
                    .filter_map(|p| regex::Regex::new(p).ok())
                    .collect();

                let error_category =
                    diagnostics::taxonomy::ErrorCategory::classify(Some(status), None);

                let empty_headers = axum::http::HeaderMap::new();
                let req_hdrs = request_headers_clone.as_ref().unwrap_or(&empty_headers);
                let empty_bytes = axum::body::Bytes::new();
                let req_body = request_body_bytes.as_ref().unwrap_or(&empty_bytes);

                let snapshot =
                    observability::capture::build_snapshot(observability::capture::SnapshotInput {
                        request_id,
                        method,
                        path,
                        status_code: status,
                        error_category: format!("{:?}", error_category).to_lowercase(),
                        duration_ms: duration * 1000.0,
                        request_headers: req_hdrs,
                        request_body: req_body,
                        response_headers: &resp_parts.headers,
                        response_body: &resp_body_bytes,
                        max_body_bytes: max_bytes,
                        extra_patterns: &extra_patterns,
                    });

                state.snapshot_store.push(snapshot);

                // Rebuild the response with the preserved body
                return axum::http::Response::from_parts(resp_parts, preserved_resp_body);
            }
        }
    }

    response
}

// === Health Endpoints ===

async fn health() -> &'static str {
    "OK"
}

async fn live(
    axum::extract::State(state): axum::extract::State<AppState>,
) -> impl axum::response::IntoResponse {
    use axum::http::StatusCode;

    if state
        .memory_monitor
        .liveness_failed(state.config.backpressure_liveness_fail_after_secs)
    {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            "NOT LIVE: sustained memory backpressure",
        );
    }
    (StatusCode::OK, "OK")
}

async fn ready(
    axum::extract::State(state): axum::extract::State<AppState>,
) -> axum::response::Response {
    use axum::http::StatusCode;
    use axum::response::IntoResponse;

    if state.memory_monitor.under_pressure() {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            "NOT READY: memory backpressure",
        )
            .into_response();
    }

    if state.config.ext_authz_grpc_addr.is_some()
        && state
            .config
            .ext_authz_audience
            .as_deref()
            .is_none_or(|a| a.trim().is_empty())
    {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            "NOT READY: ext_authz audience missing",
        )
            .into_response();
    }
    if !state.policy_ready() {
        warn!("Policy engine is not ready");
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            "NOT READY: Policy engine unavailable",
        )
            .into_response();
    }

    if matches!(&state.audit_forwarder, Some(f) if f.is_over_high_water()) {
        warn!("Audit queue is above its high-water mark");
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            "NOT READY: audit queue is above its high-water mark",
        )
            .into_response();
    }

    // Check Control Plane connectivity (non-blocking, short timeout)
    if let Some(cp_url) = state
        .config
        .control_plane_url
        .as_deref()
        .map(str::trim)
        .filter(|url| !url.is_empty())
    {
        let health_url = format!("{}/health", cp_url);
        match state.http_client.get(&health_url).send().await {
            Ok(resp) if resp.status().is_success() => {}
            Ok(resp) => {
                warn!(status = %resp.status(), "Control Plane health check returned non-200");
                return (
                    StatusCode::SERVICE_UNAVAILABLE,
                    "NOT READY: Control Plane unhealthy",
                )
                    .into_response();
            }
            Err(e) => {
                warn!(error = %e, "Control Plane unreachable");
                return (
                    StatusCode::SERVICE_UNAVAILABLE,
                    "NOT READY: Control Plane unreachable",
                )
                    .into_response();
            }
        }
    }

    // Readiness is gated on a real startup policy load (ADR-070 §1, §4). Missing
    // inputs (no permission service, no startup tenants) fail closed whenever a
    // Control Plane URL or startup tenants are configured, and in staging/prod.
    // Standalone dev runs without a Control Plane are the sole scoped exception.
    let policy_failure = match &state.tool_permissions {
        None if state.is_standalone_dev() => None,
        None => Some("permission_service_missing"),
        Some(_) if state.config.policy_boot_tenants.is_empty() => Some("boot_tenants_missing"),
        Some(_) if state.config.serves_mcp_tools() && !state.config.has_mcp_tool_server_ids() => {
            Some(
                control_plane::tool_permissions::PermissionDenyReason::ServerIdNotConfigured
                    .as_str(),
            )
        }
        Some(perm_svc) => perm_svc.policy_readiness_failure_for(&state.config.policy_boot_tenants),
    };
    if let Some(reason) = policy_failure {
        warn!(reason = %reason, "Tool policy unavailable; not ready");
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            "NOT READY: tool policy unavailable",
        )
            .into_response();
    }
    if let Some(ref perm_svc) = state.tool_permissions {
        if let Some(reason) = perm_svc.readiness_failure_reason() {
            warn!(
                reason = %reason,
                "Tool permission state degraded — data-plane fail-closed"
            );
        }
    }

    // Check JWKS is reachable (if auth is enabled)
    if let Some(ref jwt) = state.jwt_validator {
        match jwt.oidc_provider().get_config().await {
            Ok(_) => {}
            Err(e) => {
                warn!(error = %e, "OIDC provider unreachable");
                return (
                    StatusCode::SERVICE_UNAVAILABLE,
                    "NOT READY: OIDC provider unreachable",
                )
                    .into_response();
            }
        }
    }

    (StatusCode::OK, "READY").into_response()
}

// === Memory Backpressure Middleware (CAB-1829) ===

/// Rejects requests with 503 + Retry-After + `Connection: close` when memory
/// is under pressure, and counts them in `gateway_backpressure_rejections_total`.
/// Health and metrics endpoints are exempt to keep probes and scraping alive.
async fn memory_backpressure_middleware(
    monitor: memory::MemoryMonitor,
    request: axum::extract::Request,
    next: axum::middleware::Next,
) -> axum::response::Response {
    // Always allow health/metrics so K8s probes and Prometheus scraping work
    if is_infrastructure_path(request.uri().path()) {
        return next.run(request).await;
    }

    if monitor.under_pressure() {
        // Counted here: this layer sits outside http_metrics_middleware.
        memory::BACKPRESSURE_REJECTIONS_TOTAL.inc();
        return memory::backpressure_response();
    }

    next.run(request).await
}

async fn prometheus_metrics(axum::extract::State(state): axum::extract::State<AppState>) -> String {
    use prometheus::{core::Collector, Encoder, IntGauge};
    // Sync OTel spans counter before scrape (CAB-1831)
    metrics::sync_otel_spans_gauge();
    // Materialize any elapsed Open -> HalfOpen breaker transitions before scrape
    state.cp_circuit_breaker.sync_state();
    state.circuit_breakers.sync_all();
    let encoder = prometheus::TextEncoder::new();
    let mut metric_families = prometheus::gather();
    if let Some(sync) = &state.subscription_sync {
        metric_families.extend(sync.metrics.collect(sync.registry.observation()));
    }
    // Export independently of the optional policy families, including in standalone mode.
    let configured = IntGauge::new(
        "stoa_tool_permission_service_configured",
        "Whether the gateway has a tool permission service (1 if configured, 0 otherwise)",
    )
    .expect("Failed to create tool permission service gauge");
    configured.set(i64::from(state.tool_permissions.is_some()));
    metric_families.extend(configured.collect());
    if let Some(permissions) = &state.tool_permissions {
        metric_families
            .extend(permissions.collect_policy_metrics(&state.config.policy_boot_tenants));
    }
    let mut buffer = Vec::new();
    metrics::canonicalize_tenant_labels(&mut metric_families);
    encoder.encode(&metric_families, &mut buffer).unwrap();
    String::from_utf8(buffer).unwrap()
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::body::Body;
    use axum::http::{Request, StatusCode};
    use tower::ServiceExt;
    use wiremock::matchers::{method, path};
    use wiremock::{Mock, MockServer, ResponseTemplate};

    fn backpressure_app(monitor: memory::MemoryMonitor) -> Router {
        Router::new()
            .route("/work", axum::routing::get(|| async { "ok" }))
            .route("/health", axum::routing::get(|| async { "ok" }))
            .layer(axum::middleware::from_fn(move |request, next| {
                memory_backpressure_middleware(monitor.clone(), request, next)
            }))
    }

    #[tokio::test]
    async fn regression_only_exact_infrastructure_paths_are_exempt() {
        let mut config = config::Config {
            control_plane_url: None,
            ..config::Config::default()
        };
        config.mtls.enabled = true;
        config.mtls.required_routes = vec!["/*".into()];
        let state = AppState::new(config);
        let monitor = state.memory_monitor.clone();
        let app = build_router(state);
        let get = |uri: &'static str| {
            app.clone()
                .oneshot(Request::get(uri).body(Body::empty()).unwrap())
        };

        let variants = [
            "/health-check",
            "/ready2",
            "/metrics.json",
            "/health/live/detail",
            "/ready/status",
            "/metrics/prometheus",
            "/health/",
            "/health/ready/",
            "/ready/",
            "/metrics/",
            "/health%2flive",
            "/health/%72eady",
            "/Health",
            "/health/Live",
            "/READY",
            "/health//ready",
            "//ready",
        ];
        for uri in [
            "/health",
            "/health/live",
            "/health/ready",
            "/ready",
            "/metrics",
            "/ready?check=1",
        ] {
            assert_eq!(get(uri).await.unwrap().status(), StatusCode::OK, "{uri}");
        }
        for uri in variants {
            assert_eq!(
                get(uri).await.unwrap().status(),
                StatusCode::UNAUTHORIZED,
                "{uri}"
            );
        }

        monitor.observe(monitor.threshold_bytes());
        for uri in ["/health", "/health/live", "/metrics"] {
            assert_eq!(get(uri).await.unwrap().status(), StatusCode::OK, "{uri}");
        }
        for uri in variants {
            let response = get(uri).await.unwrap();
            assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE, "{uri}");
            assert!(
                response
                    .headers()
                    .contains_key(axum::http::header::RETRY_AFTER),
                "{uri}"
            );
        }
    }

    #[tokio::test(start_paused = true)]
    async fn memory_pressure_probes_respect_grace_and_recovery() {
        use std::time::Duration;

        for grace in [300, 0] {
            let mut config = config::Config {
                backpressure_liveness_fail_after_secs: grace,
                control_plane_url: None,
                ..config::Config::default()
            };
            config.mtls.enabled = true;
            config.mtls.trusted_proxies = vec!["192.0.2.0/24".to_string()];
            config.sender_constraint.enabled = true;
            let state = AppState::new(config);
            let monitor = state.memory_monitor.clone();
            let app = build_router(state);

            let probe = |uri: &'static str| {
                app.clone()
                    .oneshot(Request::builder().uri(uri).body(Body::empty()).unwrap())
            };
            assert_eq!(
                probe("/health/ready").await.unwrap().status(),
                StatusCode::OK
            );

            monitor.observe(monitor.threshold_bytes());
            for uri in ["/ready", "/health/ready"] {
                let response = probe(uri).await.unwrap();
                assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
                assert_eq!(
                    &axum::body::to_bytes(response.into_body(), 1024)
                        .await
                        .unwrap()[..],
                    b"NOT READY: memory backpressure"
                );
            }

            tokio::time::advance(Duration::from_secs(299)).await;
            monitor.observe(monitor.release_bytes()); // The hysteresis band keeps the timer running.
            assert_eq!(
                probe("/health/live").await.unwrap().status(),
                StatusCode::OK
            );

            tokio::time::advance(Duration::from_secs(1)).await;
            let response = probe("/health/live").await.unwrap();
            if grace > 0 {
                assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
                assert_eq!(
                    &axum::body::to_bytes(response.into_body(), 1024)
                        .await
                        .unwrap()[..],
                    b"NOT LIVE: sustained memory backpressure"
                );
            } else {
                assert_eq!(response.status(), StatusCode::OK);
            }
            assert_eq!(probe("/health").await.unwrap().status(), StatusCode::OK);

            monitor.observe(monitor.release_bytes() - 1);
            assert_eq!(
                probe("/health/ready").await.unwrap().status(),
                StatusCode::OK
            );
            assert_eq!(
                probe("/health/live").await.unwrap().status(),
                StatusCode::OK
            );
            monitor.observe(monitor.threshold_bytes());
            assert_eq!(
                probe("/health/live").await.unwrap().status(),
                StatusCode::OK
            );
        }
    }

    #[tokio::test]
    async fn regression_backpressure_rejections_counter_increments() {
        let monitor = memory::MemoryMonitor::new(100);
        monitor.observe(90 * 1024 * 1024);
        assert!(monitor.under_pressure());
        let app = backpressure_app(monitor.clone());

        let before = memory::BACKPRESSURE_REJECTIONS_TOTAL.get();
        let resp = app
            .clone()
            .oneshot(Request::builder().uri("/work").body(Body::empty()).unwrap())
            .await
            .unwrap();
        assert_eq!(resp.status(), StatusCode::SERVICE_UNAVAILABLE);
        assert_eq!(
            resp.headers().get(axum::http::header::CONNECTION).unwrap(),
            "close"
        );
        assert!(memory::BACKPRESSURE_REJECTIONS_TOTAL.get() > before);

        // Exempt probes are served and not counted as rejections.
        let resp = app
            .clone()
            .oneshot(
                Request::builder()
                    .uri("/health")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(resp.status(), StatusCode::OK);

        // Once released, requests pass again.
        monitor.observe(10 * 1024 * 1024);
        let resp = app
            .oneshot(Request::builder().uri("/work").body(Body::empty()).unwrap())
            .await
            .unwrap();
        assert_eq!(resp.status(), StatusCode::OK);
    }

    #[tokio::test]
    async fn regression_backpressure_503_closes_connection_end_to_end() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};

        let monitor = memory::MemoryMonitor::new(100);
        monitor.observe(90 * 1024 * 1024);
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let (stop_tx, stop_rx) = tokio::sync::oneshot::channel::<()>();
        let server = tokio::spawn(server::serve(
            listener,
            backpressure_app(monitor),
            server::ServerLimits::default(),
            async move {
                let _ = stop_rx.await;
            },
        ));

        // Keep-alive request: the server must still close the socket after the 503.
        let mut stream = tokio::net::TcpStream::connect(addr).await.unwrap();
        stream
            .write_all(b"GET /work HTTP/1.1\r\nHost: t\r\n\r\n")
            .await
            .unwrap();
        let mut out = Vec::new();
        tokio::time::timeout(
            std::time::Duration::from_secs(5),
            stream.read_to_end(&mut out),
        )
        .await
        .expect("server closes the connection after the 503")
        .unwrap();
        let text = String::from_utf8_lossy(&out).to_ascii_lowercase();
        assert!(text.starts_with("http/1.1 503"), "{text}");
        assert!(text.contains("connection: close"), "{text}");

        let _ = stop_tx.send(());
        server.await.unwrap().unwrap();
    }

    fn sidecar_app() -> Router {
        let config = config::Config {
            gateway_mode: mode::GatewayMode::Sidecar,
            quota_enforcement_enabled: false,
            ..config::Config::default()
        };
        build_router(AppState::new(config))
    }

    #[tokio::test]
    async fn sidecar_mode_exposes_authz_without_mcp_routes() {
        let app = sidecar_app();
        let body = serde_json::json!({
            "method": "GET",
            "path": "/api/v1/accounts",
            "tenant_id": "acme",
            "user": {
                "id": "user-456",
                "email": "user@example.com",
                "roles": ["admin"],
                "scopes": ["read"]
            }
        });

        let authz = app
            .clone()
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/authz")
                    .header("content-type", "application/json")
                    .body(Body::from(body.to_string()))
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(authz.status(), StatusCode::OK);

        let mcp = app
            .oneshot(
                Request::builder()
                    .method("GET")
                    .uri("/mcp")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(mcp.status(), StatusCode::NOT_FOUND);
    }

    #[tokio::test]
    async fn sidecar_route_surface_preserves_operational_routes_and_method_gates() {
        let app = sidecar_app();
        for (method, path, expected) in [
            ("GET", "/health", StatusCode::OK),
            ("HEAD", "/health", StatusCode::OK),
            ("GET", "/health/live", StatusCode::OK),
            ("GET", "/ready", StatusCode::OK),
            ("GET", "/health/ready", StatusCode::OK),
            ("GET", "/metrics", StatusCode::OK),
            ("GET", "/admin/health", StatusCode::SERVICE_UNAVAILABLE),
            ("GET", "/authz", StatusCode::METHOD_NOT_ALLOWED),
            ("POST", "/health", StatusCode::METHOD_NOT_ALLOWED),
            ("POST", "/authz", StatusCode::UNSUPPORTED_MEDIA_TYPE),
            ("GET", "/mcp", StatusCode::NOT_FOUND),
            ("POST", "/mcp", StatusCode::NOT_FOUND),
            ("POST", "/mcp/tools/call", StatusCode::NOT_FOUND),
            ("GET", "/mcp/sse", StatusCode::NOT_FOUND),
            ("GET", "/oauth/authorize", StatusCode::NOT_FOUND),
            ("GET", "/v1/messages", StatusCode::NOT_FOUND),
            ("GET", "/unknown", StatusCode::NOT_FOUND),
        ] {
            let response = app
                .clone()
                .oneshot(
                    Request::builder()
                        .method(method)
                        .uri(path)
                        .body(Body::empty())
                        .unwrap(),
                )
                .await
                .unwrap();
            assert_eq!(response.status(), expected, "{method} {path}");
        }
    }

    async fn sidecar_authz(app: Router, body: serde_json::Value) -> axum::response::Response {
        app.oneshot(
            Request::builder()
                .method("POST")
                .uri("/authz")
                .header("content-type", "application/json")
                .body(Body::from(body.to_string()))
                .unwrap(),
        )
        .await
        .unwrap()
    }

    #[tokio::test]
    async fn sidecar_router_authorization_decisions() {
        // The upstream gateway supplies pre-validated identity; no JWT service is used here.
        let cases = [
            (
                serde_json::json!({"id": "proof-user"}),
                serde_json::json!("proof-tenant"),
                StatusCode::OK,
            ),
            (
                serde_json::json!({"id": "proof-user"}),
                serde_json::Value::Null,
                StatusCode::FORBIDDEN,
            ),
            (
                serde_json::Value::Null,
                serde_json::json!("proof-tenant"),
                StatusCode::UNAUTHORIZED,
            ),
        ];
        let app = sidecar_app();
        for (user, tenant_id, expected) in cases {
            let response = sidecar_authz(
                app.clone(),
                serde_json::json!({
                    "method": "GET", "path": "/proof", "user": user, "tenant_id": tenant_id
                }),
            )
            .await;
            assert_eq!(response.status(), expected);
            // The production router currently selects StatusCode, so it returns no JSON.
            let body = axum::body::to_bytes(response.into_body(), 1024)
                .await
                .unwrap();
            assert!(body.is_empty());
        }
    }

    #[tokio::test]
    async fn sidecar_router_enforces_optional_consumer_quota() {
        for enabled in [false, true] {
            let state = AppState::new(config::Config {
                gateway_mode: mode::GatewayMode::Sidecar,
                quota_enforcement_enabled: enabled,
                ..config::Config::default()
            });
            state.consumer_rate_limiter.set_plan_quota(
                "proof-tenant:proof-user",
                quota::PlanQuota {
                    rate_limit_per_minute: 1,
                    ..quota::PlanQuota::default()
                },
            );
            let app = build_router(state);
            let body = serde_json::json!({
                "method": "GET", "path": "/proof", "tenant_id": "proof-tenant",
                "user": {"id": "proof-user"}
            });
            assert_eq!(
                sidecar_authz(app.clone(), body.clone()).await.status(),
                StatusCode::OK
            );
            assert_eq!(
                sidecar_authz(app, body).await.status(),
                if enabled {
                    StatusCode::TOO_MANY_REQUESTS
                } else {
                    StatusCode::OK
                }
            );
        }
    }

    // regression for CAB-2227
    #[tokio::test]
    async fn regression_gateway_readiness_fails_when_policy_not_loaded_in_regulated_profile() {
        let mut state = AppState::new(config::Config {
            policy_enabled: false,
            quota_enforcement_enabled: false,
            ..config::Config::default()
        });
        state.config.environment = config::Environment::Prod;

        let response = ready(axum::extract::State(state)).await;

        assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    }

    #[tokio::test]
    async fn regression_tool_policy_metrics_without_permission_service() {
        let state = AppState::new(config::Config {
            control_plane_url: None,
            quota_enforcement_enabled: false,
            ..config::Config::default()
        });
        assert!(state.tool_permissions.is_none());
        let body = prometheus_metrics(axum::extract::State(state)).await;
        assert!(body
            .lines()
            .any(|line| line == "stoa_tool_permission_service_configured 0"));
        assert!(!body.contains("stoa_tool_policy_readiness"));
        assert!(!body.contains("stoa_tool_policy_refresh_failures_total"));
    }

    #[tokio::test]
    async fn tool_policy_metrics_are_exposed_on_metrics_endpoint() {
        let mut state = AppState::new(config::Config {
            control_plane_url: None,
            quota_enforcement_enabled: false,
            ..config::Config::default()
        });
        state.tool_permissions = Some(std::sync::Arc::new(
            control_plane::tool_permissions::ToolPermissionService::new(
                state.http_client.clone(),
                "",
                std::time::Duration::from_secs(60),
            ),
        ));
        let response = build_router(state)
            .oneshot(Request::get("/metrics").body(Body::empty()).unwrap())
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), usize::MAX)
            .await
            .unwrap();
        let body = std::str::from_utf8(&body).unwrap();
        assert!(body
            .lines()
            .any(|line| line == "stoa_tool_permission_service_configured 1"));
        assert!(body.lines().any(|line| {
            line == r#"stoa_tool_policy_readiness{reason="trust_set_not_loaded"} 1"#
        }));
        assert!(body.lines().any(|line| {
            line == r#"stoa_tool_policy_refresh_failures_total{reason="trust_set_not_loaded"} 0"#
        }));
    }

    #[tokio::test]
    async fn regression_gateway_readiness_fails_until_startup_policy_loaded() {
        use control_plane::tool_permissions::tests::{
            authenticated_service, ok_tool_policy, serve_policy_once,
        };
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path("/health"))
            .respond_with(ResponseTemplate::new(200))
            .mount(&server)
            .await;
        serve_policy_once(&server, ResponseTemplate::new(503)).await;
        serve_policy_once(&server, ok_tool_policy()).await;
        serve_policy_once(&server, ok_tool_policy()).await;
        let config = config::Config {
            control_plane_url: Some(server.uri()),
            policy_boot_tenants: vec!["tenant1".into(), "tenant2".into()],
            mcp_server_id: Some("srv1".into()),
            quota_enforcement_enabled: false,
            ..config::Config::default()
        };
        let mut state = AppState::new(config);
        let permissions = std::sync::Arc::new(
            authenticated_service(&server, std::time::Duration::from_secs(60)).await,
        );
        state.tool_permissions = Some(permissions.clone());

        // First load fails: not ready, and the data plane denies.
        assert!(permissions.load_policy("tenant1").await.is_err());
        let response = ready(axum::extract::State(state.clone())).await;
        assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);

        // A successful retry covers only the first configured tenant.
        assert_eq!(permissions.load_policy("tenant1").await, Ok(()));
        let response = ready(axum::extract::State(state.clone())).await;
        assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);

        assert_eq!(permissions.load_policy("tenant2").await, Ok(()));
        let response = ready(axum::extract::State(state.clone())).await;
        assert_eq!(response.status(), StatusCode::OK);
        assert!(
            permissions
                .is_tool_allowed("tenant1", Some("srv1"), "ok_tool")
                .await
        );

        state.config.mcp_server_id = None;
        let response = ready(axum::extract::State(state.clone())).await;
        assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
        state.config.mcp_server_id = Some("srv1".into());

        // No startup tenants: a loaded policy does not bypass the gate.
        state.config.policy_boot_tenants.clear();
        let response = ready(axum::extract::State(state)).await;
        assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    }

    // Missing or refused signer trust keeps readiness failed even after the startup policy loads.
    #[tokio::test]
    async fn regression_gateway_readiness_fails_while_trust_set_not_loaded() {
        use control_plane::tool_permissions::tests::{
            authenticated_service, ok_tool_policy, serve_policy_once, VALID_JWKS,
        };
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path("/health"))
            .respond_with(ResponseTemplate::new(200))
            .mount(&server)
            .await;
        serve_policy_once(&server, ok_tool_policy()).await;
        let dir = tempfile::tempdir().unwrap();
        let trust_path = dir.path().join("trust.json");
        let trust = control_plane::policy_trust::PolicyTrustStore::open(&trust_path);
        let mut state = AppState::new(config::Config {
            control_plane_url: Some(server.uri()),
            policy_boot_tenants: vec!["tenant1".into()],
            mcp_server_id: Some("srv1".into()),
            quota_enforcement_enabled: false,
            ..config::Config::default()
        });
        let permissions = authenticated_service(&server, std::time::Duration::from_secs(60))
            .await
            .with_trust_store(Some(trust.clone()));
        state.tool_permissions = Some(std::sync::Arc::new(permissions.clone()));
        let readiness = || ready(axum::extract::State(state.clone()));

        // Missing and then refused trust prevent loading a startup policy.
        assert!(permissions.load_policy("tenant1").await.is_err());
        assert_eq!(readiness().await.status(), StatusCode::SERVICE_UNAVAILABLE);
        std::fs::write(&trust_path, "not json").unwrap();
        assert!(trust.reload().is_err());
        assert_eq!(readiness().await.status(), StatusCode::SERVICE_UNAVAILABLE);

        // A valid set recovers; refusing it again fails readiness despite the cached policy.
        std::fs::write(&trust_path, VALID_JWKS).unwrap();
        assert_eq!(trust.reload(), Ok(1));
        assert_eq!(permissions.load_policy("tenant1").await, Ok(()));
        assert_eq!(readiness().await.status(), StatusCode::OK);
        std::fs::write(&trust_path, r#"{"keys":[]}"#).unwrap();
        assert!(trust.reload().is_err());
        assert_eq!(readiness().await.status(), StatusCode::SERVICE_UNAVAILABLE);
    }

    // Unset, empty, whitespace-only or empty-array tenants, or no Control Plane URL: never ready.
    #[tokio::test]
    async fn regression_gateway_readiness_fails_without_startup_policy_inputs() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path("/health"))
            .respond_with(ResponseTemplate::new(200))
            .mount(&server)
            .await;
        for value in [
            serde_json::json!({ "control_plane_url": server.uri() }),
            serde_json::json!({ "control_plane_url": server.uri(), "policy_boot_tenants": "" }),
            serde_json::json!({ "control_plane_url": server.uri(), "policy_boot_tenants": "  " }),
            serde_json::json!({ "control_plane_url": server.uri(), "policy_boot_tenants": "[]" }),
            serde_json::json!({ "policy_boot_tenants": "tenant1" }),
        ] {
            let state = AppState::new(serde_json::from_value(value.clone()).unwrap());
            let status = ready(axum::extract::State(state)).await.status();
            assert_eq!(status, StatusCode::SERVICE_UNAVAILABLE, "{value}");
        }
    }

    #[tokio::test]
    async fn ready_succeeds_in_dev_without_control_plane() {
        let state = AppState::new(config::Config {
            environment: config::Environment::Dev,
            control_plane_url: None,
            policy_boot_tenants: Vec::new(),
            quota_enforcement_enabled: false,
            ..config::Config::default()
        });
        assert!(state.control_plane.is_none());
        assert!(state.tool_permissions.is_none());

        let app = build_router(state);
        for uri in ["/ready", "/health/ready"] {
            let response = app
                .clone()
                .oneshot(Request::builder().uri(uri).body(Body::empty()).unwrap())
                .await
                .unwrap();
            assert_eq!(response.status(), StatusCode::OK, "{uri}");
            let body = axum::body::to_bytes(response.into_body(), 1024)
                .await
                .unwrap();
            assert_eq!(&body[..], b"READY", "{uri}");
        }
    }

    #[tokio::test]
    async fn regression_ready_requires_the_canonical_oidc_issuer() {
        let server = MockServer::start().await;
        let state = AppState::new(config::Config {
            environment: config::Environment::Dev,
            control_plane_url: None,
            policy_boot_tenants: Vec::new(),
            quota_enforcement_enabled: false,
            keycloak_url: Some("https://issuer.example".into()),
            keycloak_internal_url: Some(server.uri()),
            keycloak_realm: Some("stoa".into()),
            ..config::Config::default()
        });
        for (scheme, status, expected) in [
            (
                "http",
                StatusCode::SERVICE_UNAVAILABLE,
                "NOT READY: OIDC provider unreachable",
            ),
            ("https", StatusCode::OK, "READY"),
        ] {
            server.reset().await;
            Mock::given(path("/realms/stoa/.well-known/openid-configuration"))
                .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                    "issuer": format!("{scheme}://issuer.example/realms/stoa"),
                    "authorization_endpoint": "https://issuer.example/auth",
                    "token_endpoint": "https://issuer.example/token",
                    "jwks_uri": "https://issuer.example/jwks"
                })))
                .mount(&server)
                .await;
            let response = ready(axum::extract::State(state.clone())).await;
            assert_eq!(response.status(), status, "{scheme}");
            let body = axum::body::to_bytes(response.into_body(), 1024)
                .await
                .unwrap();
            assert_eq!(&body[..], expected.as_bytes(), "{scheme}");
        }
    }

    #[tokio::test]
    async fn ready_fails_closed_in_regulated_profiles_without_control_plane() {
        use std::io::Write;
        let mut policy_file = tempfile::NamedTempFile::new().expect("temp policy file");
        write!(
            policy_file,
            "{}",
            policy::PolicyEngineConfig::default().default_policy
        )
        .expect("write policy");
        let policy_path = policy_file.path().display().to_string();

        for environment in [config::Environment::Staging, config::Environment::Prod] {
            let state = AppState::new(config::Config {
                environment,
                policy_enabled: true,
                policy_path: Some(policy_path.clone()),
                control_plane_url: None,
                policy_boot_tenants: Vec::new(),
                quota_enforcement_enabled: false,
                ..config::Config::default()
            });
            assert!(state.policy_ready(), "{environment:?}");
            assert!(state.control_plane.is_none(), "{environment:?}");

            let response = ready(axum::extract::State(state)).await;
            assert_eq!(
                response.status(),
                StatusCode::SERVICE_UNAVAILABLE,
                "{environment:?}"
            );
            let body = axum::body::to_bytes(response.into_body(), 1024)
                .await
                .unwrap();
            assert_eq!(
                &body[..],
                b"NOT READY: tool policy unavailable",
                "{environment:?}"
            );
        }
    }

    #[tokio::test]
    async fn regression_cab3169_snapshot_preserves_oversized_http_bodies() {
        let state = AppState::new(config::Config {
            snapshot_enabled: true,
            snapshot_body_max_bytes: 16,
            ..config::Config::default()
        });
        let req_payload: Vec<u8> = (0u8..64).collect();
        let resp_payload: Vec<u8> = (64u8..128).collect();
        let observed_req = std::sync::Arc::new(tokio::sync::Mutex::new(None::<Vec<u8>>));

        let observed_req_handler = observed_req.clone();
        let resp_payload_handler = resp_payload.clone();
        let app = Router::new()
            .route(
                "/fail",
                post(move |body: axum::body::Bytes| {
                    let observed = observed_req_handler.clone();
                    let resp_body = resp_payload_handler.clone();
                    async move {
                        *observed.lock().await = Some(body.to_vec());
                        (StatusCode::INTERNAL_SERVER_ERROR, resp_body)
                    }
                }),
            )
            .layer(axum::middleware::from_fn_with_state(
                state.clone(),
                http_metrics_middleware,
            ));

        let response = app
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/fail")
                    .header("x-request-id", "cab-3169-oversized")
                    .body(Body::from(req_payload.clone()))
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let received_req = observed_req
            .lock()
            .await
            .clone()
            .expect("handler should receive request body");
        assert_eq!(
            received_req, req_payload,
            "handler must receive all 64 request bytes intact"
        );

        let received_resp = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(
            received_resp.as_ref(),
            resp_payload.as_slice(),
            "client must receive all 64 response bytes intact"
        );

        let snapshot = state
            .snapshot_store
            .get("cab-3169-oversized")
            .expect("5xx error snapshot should still be recorded");
        assert!(snapshot.request_body_excerpt.is_none());
        assert!(snapshot.response_body_excerpt.is_none());
    }

    #[tokio::test]
    async fn regression_cab3169_snapshot_preserves_oversized_streamed_bodies() {
        let state = AppState::new(config::Config {
            snapshot_enabled: true,
            snapshot_body_max_bytes: 16,
            ..config::Config::default()
        });
        let req_payload: Vec<u8> = (0u8..64).collect();
        let resp_payload: Vec<u8> = (64u8..128).collect();
        let observed_req = std::sync::Arc::new(tokio::sync::Mutex::new(None::<Vec<u8>>));

        let observed_req_handler = observed_req.clone();
        let resp_payload_handler = resp_payload.clone();
        let app = Router::new()
            .route(
                "/fail-stream",
                post(move |body: axum::body::Bytes| {
                    let observed = observed_req_handler.clone();
                    let chunks: Vec<Result<axum::body::Bytes, std::io::Error>> =
                        resp_payload_handler
                            .chunks(8)
                            .map(|c| Ok(axum::body::Bytes::copy_from_slice(c)))
                            .collect();
                    async move {
                        *observed.lock().await = Some(body.to_vec());
                        axum::http::Response::builder()
                            .status(StatusCode::INTERNAL_SERVER_ERROR)
                            .body(Body::from_stream(futures::stream::iter(chunks)))
                            .unwrap()
                    }
                }),
            )
            .layer(axum::middleware::from_fn_with_state(
                state.clone(),
                http_metrics_middleware,
            ));

        let req_chunks: Vec<Result<axum::body::Bytes, std::io::Error>> = req_payload
            .chunks(8)
            .map(|c| Ok(axum::body::Bytes::copy_from_slice(c)))
            .collect();
        let req_body = Body::from_stream(futures::stream::iter(req_chunks));
        assert_eq!(http_body::Body::size_hint(&req_body).exact(), None);

        let response = app
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/fail-stream")
                    .header("x-request-id", "cab-3169-streamed")
                    .body(req_body)
                    .unwrap(),
            )
            .await
            .unwrap();

        assert_eq!(response.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let received_req = observed_req
            .lock()
            .await
            .clone()
            .expect("handler should receive streamed request body");
        assert_eq!(
            received_req, req_payload,
            "handler must receive all 64 streamed request bytes intact"
        );

        let received_resp = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(
            received_resp.as_ref(),
            resp_payload.as_slice(),
            "client must receive all 64 streamed response bytes intact"
        );

        let snapshot = state
            .snapshot_store
            .get("cab-3169-streamed")
            .expect("5xx error snapshot should still be recorded");
        assert!(snapshot.request_body_excerpt.is_none());
        assert!(snapshot.response_body_excerpt.is_none());
    }

    #[tokio::test]
    async fn regression_cab3169_snapshot_captures_bodies_within_limit() {
        let state = AppState::new(config::Config {
            snapshot_enabled: true,
            snapshot_body_max_bytes: 16,
            ..config::Config::default()
        });
        let observed_req = std::sync::Arc::new(tokio::sync::Mutex::new(None::<Vec<u8>>));
        let observed_req_handler = observed_req.clone();

        let app = Router::new()
            .route(
                "/fail-small",
                post(move |body: axum::body::Bytes| {
                    let observed = observed_req_handler.clone();
                    async move {
                        *observed.lock().await = Some(body.to_vec());
                        (StatusCode::INTERNAL_SERVER_ERROR, "rsp-exact-16byte")
                    }
                }),
            )
            .route(
                "/fail-small-stream",
                post(move |body: axum::body::Bytes| {
                    let chunks: Vec<Result<axum::body::Bytes, std::io::Error>> = b"stream-12-ok"
                        .chunks(4)
                        .map(|c| Ok(axum::body::Bytes::copy_from_slice(c)))
                        .collect();
                    async move {
                        let _ = body;
                        axum::http::Response::builder()
                            .status(StatusCode::INTERNAL_SERVER_ERROR)
                            .body(Body::from_stream(futures::stream::iter(chunks)))
                            .unwrap()
                    }
                }),
            )
            .layer(axum::middleware::from_fn_with_state(
                state.clone(),
                http_metrics_middleware,
            ));

        // 1. Exact boundary (16 bytes == max_bytes) with known-size bodies.
        let resp = app
            .clone()
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/fail-small")
                    .header("x-request-id", "cab-3169-exact-16")
                    .body(Body::from("req-exact-16byte"))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        assert_eq!(
            observed_req.lock().await.as_deref(),
            Some(b"req-exact-16byte".as_slice())
        );
        let resp_bytes = axum::body::to_bytes(resp.into_body(), 1024).await.unwrap();
        assert_eq!(&resp_bytes[..], b"rsp-exact-16byte");
        let snap = state
            .snapshot_store
            .get("cab-3169-exact-16")
            .expect("snapshot for exact-boundary 5xx");
        assert_eq!(
            snap.request_body_excerpt.as_deref(),
            Some("req-exact-16byte")
        );
        assert_eq!(
            snap.response_body_excerpt.as_deref(),
            Some("rsp-exact-16byte")
        );

        // 2. Streamed bodies within limit (12 bytes <= 16).
        let req_chunks: Vec<Result<axum::body::Bytes, std::io::Error>> = b"req-stream12"
            .chunks(4)
            .map(|c| Ok(axum::body::Bytes::copy_from_slice(c)))
            .collect();
        let resp = app
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/fail-small-stream")
                    .header("x-request-id", "cab-3169-small-stream")
                    .body(Body::from_stream(futures::stream::iter(req_chunks)))
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(resp.status(), StatusCode::INTERNAL_SERVER_ERROR);
        let resp_bytes = axum::body::to_bytes(resp.into_body(), 1024).await.unwrap();
        assert_eq!(&resp_bytes[..], b"stream-12-ok");
        let snap = state
            .snapshot_store
            .get("cab-3169-small-stream")
            .expect("snapshot for small streamed 5xx");
        assert_eq!(snap.request_body_excerpt.as_deref(), Some("req-stream12"));
        assert_eq!(snap.response_body_excerpt.as_deref(), Some("stream-12-ok"));
    }
}
