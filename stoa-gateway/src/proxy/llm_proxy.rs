//! LLM API Proxy (CAB-1568: STOA Dogfood)
//!
//! Transparent proxy for LLM API calls (Anthropic /v1/messages).
//! - Authenticates consumers via STOA API keys
//! - Injects real upstream API key
//! - Streams SSE responses transparently
//! - Extracts token usage for async metering

use crate::llm::providers::Capacity;
use axum::{
    body::Body,
    extract::{Request, State},
    http::{header, HeaderMap, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use reqwest::Client;
use serde::Deserialize;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tracing::{debug, error, info, warn};

use crate::llm::{CostCalculator, LlmProvider, TokenUsage};
use crate::state::AppState;

fn llm_budget_key(tenant: &str, subscription: &str) -> Option<String> {
    if [tenant, subscription]
        .iter()
        .any(|id| id.is_empty() || id.trim() != *id)
    {
        return None;
    }
    // Length-prefix the tenant so embedded separators cannot alias another pair.
    Some(format!("llm:{}:{tenant}:{subscription}", tenant.len()))
}

#[derive(Deserialize)]
struct RequestMetadata {
    model: Option<String>,
    #[serde(alias = "max_completion_tokens")]
    max_tokens: Option<u64>,
    n: Option<u64>,
    #[serde(flatten)]
    fields: serde_json::Map<String, serde_json::Value>,
}

/// Reserve one token per request byte for prompt and framing, plus the provider's
/// output cap for every choice. Fail closed on ambiguous or unbounded generation.
fn request_tokens(limits: &RequestMetadata, bytes: u64) -> Option<u64> {
    // Remote content and provider-side tools can expand independently of body size.
    let fields = &limits.fields;
    if [
        "best_of",
        "web_search_options",
        "mcp_servers",
        "previous_response_id",
    ]
    .iter()
    .any(|key| fields.contains_key(*key))
    {
        return None;
    }
    for message in fields.get("messages")?.as_array()? {
        let content = &message["content"];
        if !content.is_string()
            && !content
                .as_array()?
                .iter()
                .all(|block| block["type"] == "text")
        {
            return None;
        }
    }
    if let Some(tools) = fields.get("tools") {
        for tool in tools.as_array()? {
            if tool
                .get("type")
                .is_some_and(|kind| kind != "function" && kind != "custom")
            {
                return None;
            }
        }
    }
    let output = limits.max_tokens?.checked_mul(limits.n.unwrap_or(1))?;
    if output == 0 {
        return None;
    }
    output.checked_add(bytes)
}

fn token_budget_exceeded(api_format: LlmApiFormat, retry_after: u64) -> Response {
    let message = "Token budget exceeded";
    let body = match api_format {
        LlmApiFormat::Anthropic => serde_json::json!({
            "type": "error",
            "error": {"type": "rate_limit_error", "message": message}
        }),
        LlmApiFormat::OpenAiCompat => serde_json::json!({
            "error": {
                "message": message,
                "type": "rate_limit_error",
                "code": "token_budget_exceeded"
            }
        }),
    };
    (
        StatusCode::TOO_MANY_REQUESTS,
        [
            (header::RETRY_AFTER, HeaderValue::from(retry_after.max(1))),
            (
                header::HeaderName::from_static("x-stoa-budget-exceeded"),
                HeaderValue::from_static("true"),
            ),
        ],
        Json(body),
    )
        .into_response()
}

/// Proxy handler for POST /v1/messages, /v1/messages/count_tokens, /v1/chat/completions.
///
/// Flow:
/// 1. Detect API format from request path (Anthropic vs OpenAI-compatible)
/// 2. Extract and validate STOA API key (X-API-Key or Authorization: Bearer)
/// 3. Check the subscription's token budget and inject upstream authentication
/// 4. Forward request to upstream (provider-aware URL routing)
/// 5. Stream response back to client
/// 6. Async: extract token usage (format-aware) and POST to CP API for metering
pub async fn llm_proxy_handler(State(state): State<AppState>, request: Request<Body>) -> Response {
    if !state.config.llm_proxy_enabled {
        return (StatusCode::NOT_FOUND, "LLM proxy not enabled").into_response();
    }

    // Step 0: Detect API format from request path
    let request_path = request.uri().path().to_string();
    let api_format = LlmApiFormat::from_path(&request_path);

    // Step 1: Extract consumer API key from request
    let consumer_key = extract_api_key(request.headers()).filter(|key| !key.trim().is_empty());
    let consumer_key = match consumer_key {
        Some(key) => key,
        None => {
            return (
                StatusCode::UNAUTHORIZED,
                "Missing API key (x-api-key or Authorization: Bearer header required)",
            )
                .into_response();
        }
    };

    // Step 2: Validate consumer against Control Plane (or skip in dogfood mode)
    let (tenant_id, subscription_id) = if state.config.llm_proxy_skip_validation {
        debug!("LLM proxy: skipping API key validation (dogfood mode)");
        ("local-dogfood".to_string(), "local-dogfood".to_string())
    } else {
        let consumer_info = match state.api_key_validator.validate(&consumer_key).await {
            Ok(info) => info,
            Err(e) => {
                warn!(error = %e, "LLM proxy: API key validation failed");
                return (StatusCode::UNAUTHORIZED, "Invalid API key").into_response();
            }
        };
        (
            consumer_info.tenant_id.clone(),
            consumer_info.subscription_id.clone(),
        )
    };

    debug!(
        tenant_id = %tenant_id,
        subscription_id = %subscription_id,
        format = ?api_format,
        "LLM proxy: consumer authenticated"
    );

    let Some(key) = llm_budget_key(&tenant_id, &subscription_id) else {
        return (StatusCode::UNAUTHORIZED, "Invalid consumer identity").into_response();
    };

    // Step 3: Resolve upstream — subscription-aware Azure routing or static fallback (CAB-1615)
    let resolved = resolve_upstream(&state, api_format, &subscription_id, &request_path);
    let (upstream_url, upstream_headers_preset, resolved_provider, slots) = match resolved {
        UpstreamResolution::Azure {
            url,
            headers,
            provider,
            slots,
        } => (url, Some(headers), provider, slots),
        UpstreamResolution::Static {
            url,
            provider,
            slots,
        } => (url, None::<Vec<(String, String)>>, provider, slots),
        UpstreamResolution::Error(msg) => {
            return (StatusCode::SERVICE_UNAVAILABLE, msg).into_response();
        }
    };

    // Re-resolve the static API key for header building (only when not Azure-routed)
    let static_api_key = if upstream_headers_preset.is_none() {
        let key = match api_format {
            LlmApiFormat::OpenAiCompat => state
                .config
                .llm_proxy_mistral_api_key
                .clone()
                .or_else(|| state.config.llm_proxy_api_key.clone()),
            LlmApiFormat::Anthropic => state.config.llm_proxy_api_key.clone(),
        };
        match key {
            Some(k) if !k.is_empty() => Some(k),
            _ => {
                error!("LLM proxy: upstream API key not configured");
                return (
                    StatusCode::SERVICE_UNAVAILABLE,
                    "LLM proxy upstream not configured",
                )
                    .into_response();
            }
        }
    } else {
        None // Azure route already has headers with api-key
    };

    let client = &state.llm_proxy_client;

    // Collect request body
    let (parts, body) = request.into_parts();
    let body_bytes = match axum::body::to_bytes(body, 10 * 1024 * 1024).await {
        Ok(bytes) => bytes,
        Err(e) => {
            warn!(error = %e, "LLM proxy: failed to read request body");
            return (StatusCode::BAD_REQUEST, "Failed to read request body").into_response();
        }
    };

    let metadata = serde_json::from_slice::<RequestMetadata>(&body_bytes).ok();

    // Build upstream headers (format-aware)
    let mut upstream_headers = HeaderMap::new();
    if let Some(azure_headers) = upstream_headers_preset {
        // Azure-routed: use pre-built headers from transform_request
        for (key, val) in &azure_headers {
            if let (Ok(name), Ok(value)) = (
                header::HeaderName::from_bytes(key.as_bytes()),
                HeaderValue::from_str(val),
            ) {
                upstream_headers.insert(name, value);
            }
        }
    } else {
        // Static routing: build headers based on API format
        let api_key = static_api_key.as_deref().unwrap_or("");
        match api_format {
            LlmApiFormat::Anthropic => {
                for key in &[
                    "anthropic-version",
                    "anthropic-beta",
                    "content-type",
                    "accept",
                ] {
                    if let Some(val) = parts.headers.get(*key) {
                        if let Ok(name) = header::HeaderName::from_bytes(key.as_bytes()) {
                            upstream_headers.insert(name, val.clone());
                        }
                    }
                }
                upstream_headers.insert(
                    "x-api-key",
                    HeaderValue::from_str(api_key).unwrap_or_else(|_| HeaderValue::from_static("")),
                );
            }
            LlmApiFormat::OpenAiCompat => {
                for key in &["content-type", "accept"] {
                    if let Some(val) = parts.headers.get(*key) {
                        if let Ok(name) = header::HeaderName::from_bytes(key.as_bytes()) {
                            upstream_headers.insert(name, val.clone());
                        }
                    }
                }
                let bearer = format!("Bearer {}", api_key);
                upstream_headers.insert(
                    header::AUTHORIZATION,
                    HeaderValue::from_str(&bearer)
                        .unwrap_or_else(|_| HeaderValue::from_static("Bearer ")),
                );
            }
        }
    }

    // Reject before reserving tokens or dispatching. Only configured providers have a cap.
    let permit = match slots.map(|s| s.acquire(&key)).transpose() {
        Ok(permit) => permit,
        Err(reason) => {
            crate::metrics::LLM_CONCURRENCY_REJECTIONS
                .with_label_values(&[&resolved_provider.to_string(), reason])
                .inc();
            let body = serde_json::json!({"error": {
                "type": "rate_limit_error",
                "message": "Provider concurrency limit reached"
            }});
            return (
                StatusCode::TOO_MANY_REQUESTS,
                [(header::RETRY_AFTER, "1")],
                Json(body),
            )
                .into_response();
        }
    };

    let count_only = request_path == "/v1/messages/count_tokens";
    let reservation = if let Some(tracker) = &state.token_budget {
        let bytes = body_bytes.len() as u64;
        let amount = if count_only || tracker.is_unlimited() {
            bytes
        } else if let Some(tokens) = metadata.as_ref().and_then(|m| request_tokens(m, bytes)) {
            tokens
        } else {
            return (
                StatusCode::BAD_REQUEST,
                "Token budget requires bounded text input and a positive output limit",
            )
                .into_response();
        };
        let Some(hold) = tracker.reserve(&key, amount) else {
            crate::metrics::record_token_budget_exceeded(&tenant_id);
            return token_budget_exceeded(api_format, tracker.window_remaining_secs(&key));
        };
        Some(hold)
    } else {
        None
    };

    let request_model = metadata
        .and_then(|m| m.model)
        .unwrap_or_else(|| "unknown".to_string());
    let start = Instant::now();

    // Step 4: Send to upstream
    let upstream_resp = match client
        .post(&upstream_url)
        .headers(upstream_headers)
        .body(body_bytes.to_vec())
        .send()
        .await
    {
        Ok(resp) => resp,
        Err(e) => {
            error!(error = %e, upstream_url = %upstream_url, "LLM proxy: upstream request failed");
            return (StatusCode::BAD_GATEWAY, format!("Upstream error: {e}")).into_response();
        }
    };

    let upstream_status = upstream_resp.status();
    let upstream_headers = upstream_resp.headers().clone();
    let is_streaming = upstream_headers
        .get("content-type")
        .and_then(|v| v.to_str().ok())
        .map(|ct| ct.contains("text/event-stream"))
        .unwrap_or(false);

    // Build response headers (forward relevant headers from upstream response)
    let mut response_headers = HeaderMap::new();
    for (key, val) in &upstream_headers {
        let key_str = key.as_str();
        if key_str.starts_with("content-type")
            || key_str.starts_with("anthropic-")
            || key_str.starts_with("x-ratelimit-")
            || key_str == "request-id"
            || key_str == "retry-after"
            // OpenAI-compatible headers
            || key_str == "x-request-id"
            || key_str.starts_with("openai-")
        {
            response_headers.insert(key.clone(), val.clone());
        }
    }

    if is_streaming {
        // SSE streaming: passthrough stream, capture body for metering
        let metering_url = state
            .config
            .llm_proxy_metering_url
            .clone()
            .or_else(|| state.config.control_plane_url.clone());
        let cp_api_key = state.config.control_plane_api_key.clone();
        let http_client = state.http_client.clone();

        let byte_stream = upstream_resp.bytes_stream();

        // Collect chunks for metering while streaming to client
        let (tx, mut rx) = tokio::sync::mpsc::channel(1);
        let metering_tenant = tenant_id;
        let metering_sub = subscription_id;
        let metering_path = request_path;
        let budget_enabled = reservation.is_some();

        // Drop the upstream and its slot synchronously on body drop. The worker
        // can also cancel both on timeout, without waiting for another HTTP poll.
        let delivery = Arc::new(parking_lot::Mutex::new(Some((
            Box::pin(byte_stream),
            permit,
        ))));
        let worker = Arc::downgrade(&delivery);
        let forwarding = tokio::spawn(async move {
            let mut collected = Vec::new();
            let mut completed = false;
            loop {
                let next = futures::future::poll_fn(|cx| {
                    let Some(active) = worker.upgrade() else {
                        // The body was dropped. tx.closed() will win the select.
                        return std::task::Poll::Pending;
                    };
                    let mut guard = active.lock();
                    let (stream, _) = guard.as_mut().expect("active stream");
                    futures::Stream::poll_next(stream.as_mut(), cx)
                });
                let chunk = tokio::select! {
                    chunk = next => chunk,
                    _ = tx.closed() => break,
                };
                let Some(chunk) = chunk else {
                    completed = true;
                    break;
                };
                let item = chunk
                    .inspect(|bytes| collected.extend_from_slice(bytes))
                    .inspect_err(|e| warn!(error = %e, "LLM proxy stream chunk error"))
                    .map_err(std::io::Error::other);
                let failed = item.is_err();
                // One outstanding chunk. Start the clock only when data is ready.
                let (ack, delivered) = tokio::sync::oneshot::channel::<()>();
                if tx.send((item, ack)).await.is_err()
                    || !matches!(
                        tokio::time::timeout(Duration::from_secs(30), delivered).await,
                        Ok(Ok(()))
                    )
                    || failed
                {
                    break;
                }
            }

            if let Some(active) = worker.upgrade() {
                active.lock().take();
            }
            // Hold the response open for budget accounting only when the budget is enabled.
            (collected, completed, budget_enabled.then_some(tx))
        });

        // Convert mpsc receiver to a Stream for axum
        let body_stream = futures::stream::poll_fn(move |cx| {
            rx.poll_recv(cx).map(|item| {
                item.map(|(chunk, ack)| {
                    if chunk.is_err() {
                        delivery.lock().take();
                    }
                    ack.send(()).map_err(|_| std::io::ErrorKind::TimedOut)?;
                    chunk
                })
            })
        });

        let body = Body::from_stream(body_stream);
        let mut response = Response::new(body);
        *response.status_mut() =
            StatusCode::from_u16(upstream_status.as_u16()).unwrap_or(StatusCode::BAD_GATEWAY);
        *response.headers_mut() = response_headers;

        // Clone cost tracking context for the async metering task (CAB-1487 wiring)
        let sse_cost_calculator = state.cost_calculator.clone();
        let sse_request_model = request_model;
        let sse_provider = resolved_provider;

        tokio::spawn(async move {
            // A blank line terminates each SSE event. Meter only after forwarding ends.
            match forwarding.await {
                Ok((data, completed, response_sender)) => {
                    let elapsed = start.elapsed();
                    let body_str = String::from_utf8_lossy(&data);
                    let usage = extract_sse_usage(&body_str);
                    if let Some(hold) = reservation {
                        if upstream_status.is_success() && (completed || !data.is_empty()) {
                            hold.finish(usage.as_ref().map(LlmUsage::budget_total));
                        }
                    }
                    if let Some(usage) = usage {
                        if budget_enabled {
                            record_budget_metrics(&metering_tenant, &usage);
                        }
                        // Close the response after updating the budget and before CP metering.
                        drop(response_sender);
                        info!(
                            tenant_id = %metering_tenant,
                            subscription_id = %metering_sub,
                            input_tokens = usage.input_tokens,
                            output_tokens = usage.output_tokens,
                            cache_read_input_tokens = usage.cache_read_input_tokens,
                            cache_creation_input_tokens = usage.cache_creation_input_tokens,
                            latency_ms = elapsed.as_millis() as u64,
                            "LLM proxy: usage extracted from SSE stream"
                        );

                        // Track cost to Prometheus (CAB-1487 wiring — SSE path)
                        track_cost(
                            &sse_cost_calculator,
                            &usage,
                            sse_provider,
                            &sse_request_model,
                            elapsed.as_secs_f64(),
                        );

                        record_usage_to_cp(&MeteringParams {
                            client: &http_client,
                            metering_url: metering_url.as_deref(),
                            api_key: cp_api_key.as_deref(),
                            tenant_id: &metering_tenant,
                            subscription_id: &metering_sub,
                            path: &metering_path,
                            usage: &usage,
                            latency_ms: elapsed.as_millis() as u64,
                        })
                        .await;
                    }
                }
                Err(e) => warn!(error = %e, "LLM proxy: forwarding task failed"),
            }
        });

        response
    } else {
        // Non-streaming: read full body, extract usage, return
        let body_bytes = match upstream_resp.bytes().await {
            Ok(b) => b,
            Err(e) => {
                error!(error = %e, "LLM proxy: failed to read upstream response");
                return (StatusCode::BAD_GATEWAY, "Failed to read upstream response")
                    .into_response();
            }
        };

        let elapsed = start.elapsed();

        // Extract usage from JSON response
        let usage = extract_json_usage(&body_bytes);
        if let Some(hold) = reservation {
            if upstream_status.is_success() && !count_only {
                hold.finish(usage.as_ref().map(LlmUsage::budget_total));
            }
        }
        if let Some(usage) = usage {
            if state.token_budget.is_some() {
                record_budget_metrics(&tenant_id, &usage);
            }
            info!(
                tenant_id = %tenant_id,
                subscription_id = %subscription_id,
                input_tokens = usage.input_tokens,
                output_tokens = usage.output_tokens,
                cache_read_input_tokens = usage.cache_read_input_tokens,
                cache_creation_input_tokens = usage.cache_creation_input_tokens,
                latency_ms = elapsed.as_millis() as u64,
                "LLM proxy: usage extracted from response"
            );

            // Track cost to Prometheus (CAB-1487 wiring)
            track_cost(
                &state.cost_calculator,
                &usage,
                resolved_provider,
                &request_model,
                elapsed.as_secs_f64(),
            );

            let metering_url = state
                .config
                .llm_proxy_metering_url
                .clone()
                .or_else(|| state.config.control_plane_url.clone());
            let cp_api_key = state.config.control_plane_api_key.clone();
            let http_client = state.http_client.clone();

            // Async metering (non-blocking)
            tokio::spawn(async move {
                record_usage_to_cp(&MeteringParams {
                    client: &http_client,
                    metering_url: metering_url.as_deref(),
                    api_key: cp_api_key.as_deref(),
                    tenant_id: &tenant_id,
                    subscription_id: &subscription_id,
                    path: &request_path,
                    usage: &usage,
                    latency_ms: elapsed.as_millis() as u64,
                })
                .await;
            });
        }

        let mut response = Response::new(Body::from(body_bytes));
        *response.status_mut() =
            StatusCode::from_u16(upstream_status.as_u16()).unwrap_or(StatusCode::BAD_GATEWAY);
        *response.headers_mut() = response_headers;
        response
    }
}

/// Resolved upstream target — either Azure (subscription-routed) or static (config-based).
#[derive(Debug)]
enum UpstreamResolution {
    /// Azure OpenAI: custom URL + api-key headers from transform_request.
    Azure {
        url: String,
        headers: Vec<(String, String)>,
        provider: LlmProvider,
        slots: Option<Arc<Capacity>>,
    },
    /// Static routing: base_url + request_path, API key resolved separately.
    Static {
        url: String,
        provider: LlmProvider,
        slots: Option<Arc<Capacity>>,
    },
    /// Configuration error — return to caller as SERVICE_UNAVAILABLE.
    Error(String),
}

/// Convert proxy-local `LlmUsage` to cost module `TokenUsage` for Prometheus tracking.
fn to_token_usage(usage: &LlmUsage, provider: LlmProvider, model: &str) -> TokenUsage {
    TokenUsage {
        input_tokens: usage.input_tokens,
        output_tokens: usage.output_tokens,
        cache_read_input_tokens: usage.cache_read_input_tokens,
        cache_creation_input_tokens: usage.cache_creation_input_tokens,
        provider,
        model: model.to_string(),
    }
}

/// Track cost via Prometheus if CostCalculator is available.
fn track_cost(
    cost_calculator: &Option<std::sync::Arc<CostCalculator>>,
    usage: &LlmUsage,
    provider: LlmProvider,
    model: &str,
    latency_secs: f64,
) {
    if let Some(ref calc) = cost_calculator {
        let token_usage = to_token_usage(usage, provider, model);
        let result = calc.track(&token_usage);
        crate::llm::record_latency(provider, model, latency_secs);
        debug!(
            provider = %provider,
            model = %model,
            cost_usd = result.total_usd,
            "LLM cost tracked"
        );
    }
}

/// Resolve the upstream URL and auth for a request (CAB-1615).
///
/// Priority:
/// 1. If LLM router is enabled and subscription has a mapping → Azure transform
/// 2. Else → static config (Mistral or Anthropic upstream)
fn resolve_upstream(
    state: &AppState,
    api_format: LlmApiFormat,
    subscription_id: &str,
    request_path: &str,
) -> UpstreamResolution {
    // Try subscription-aware routing for OpenAI-compatible requests
    if api_format == LlmApiFormat::OpenAiCompat {
        if let Some(ref router) = state.llm_router {
            let mapping = &state.config.llm_router.subscription_mapping;
            if !mapping.is_empty() {
                if let Some(provider) = router.select_for_subscription(subscription_id, mapping) {
                    let slots = router
                        .registry()
                        .capacity_for(|p| p.backend_id == provider.backend_id);
                    if (provider.max_concurrent != 0
                        || provider.max_concurrent_per_subscription != 0)
                        && slots.is_none()
                    {
                        return UpstreamResolution::Error("LLM backend unavailable".into());
                    }
                    // Azure OpenAI provider — use transform_request for URL + headers
                    if provider.provider == crate::llm::LlmProvider::AzureOpenAi {
                        match crate::llm::transform_request(provider) {
                            Ok(azure_req) => {
                                info!(
                                    subscription_id = %subscription_id,
                                    backend_id = ?provider.backend_id,
                                    url = %azure_req.url,
                                    "LLM proxy: subscription routed to Azure OpenAI"
                                );
                                return UpstreamResolution::Azure {
                                    url: azure_req.url,
                                    headers: azure_req.headers,
                                    provider: provider.provider,
                                    slots,
                                };
                            }
                            Err(e) => {
                                error!(
                                    error = %e,
                                    subscription_id = %subscription_id,
                                    backend_id = ?provider.backend_id,
                                    "LLM proxy: Azure transform failed"
                                );
                                return UpstreamResolution::Error(format!(
                                    "Azure OpenAI configuration error: {e}"
                                ));
                            }
                        }
                    }
                    // Non-Azure provider from router — use its base_url with standard path
                    let url = format!(
                        "{}{}",
                        provider.base_url.trim_end_matches('/'),
                        request_path
                    );
                    return UpstreamResolution::Static {
                        url,
                        provider: provider.provider,
                        slots,
                    };
                }
                // Subscription not in mapping — fall through to static routing
                debug!(
                    subscription_id = %subscription_id,
                    "LLM proxy: subscription not in routing map, using static upstream"
                );
            }
        }
    }

    // Static routing fallback
    let (base_url, provider) = match api_format {
        LlmApiFormat::OpenAiCompat => {
            if state.config.llm_proxy_mistral_api_key.is_some() {
                (
                    state.config.llm_proxy_mistral_upstream_url.clone(),
                    LlmProvider::Mistral,
                )
            } else {
                (
                    state.config.llm_proxy_upstream_url.clone(),
                    LlmProvider::OpenAi,
                )
            }
        }
        LlmApiFormat::Anthropic => (
            state.config.llm_proxy_upstream_url.clone(),
            LlmProvider::Anthropic,
        ),
    };

    let url = format!("{}{}", base_url.trim_end_matches('/'), request_path);
    // Static fallbacks must not bypass a limit on the same configured endpoint.
    // Keep unrelated static targets outside the registry.
    let slots = state.llm_router.as_ref().and_then(|router| {
        let registry = router.registry();
        let base = base_url.trim_end_matches('/');
        registry.capacity_for(|p| {
            let endpoint = p.base_url.trim_end_matches('/');
            p.provider == provider
                && (endpoint == base || endpoint.strip_suffix("/v1") == Some(base))
        })
    });
    UpstreamResolution::Static {
        url,
        provider,
        slots,
    }
}

/// Extract API key from request headers (x-api-key or Authorization: Bearer).
fn extract_api_key(headers: &HeaderMap) -> Option<String> {
    // x-api-key header (Anthropic SDK style)
    if let Some(val) = headers.get("x-api-key").and_then(|v| v.to_str().ok()) {
        return Some(val.to_string());
    }
    // Authorization: Bearer (alternative)
    if let Some(val) = headers
        .get(header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
    {
        if let Some(token) = val.strip_prefix("Bearer ") {
            return Some(token.to_string());
        }
    }
    None
}

/// Token usage from LLM response, including Anthropic prompt caching fields.
#[derive(Debug, Clone)]
pub struct LlmUsage {
    pub input_tokens: u64,
    pub output_tokens: u64,
    /// Tokens read from Anthropic prompt cache (cheaper than regular input).
    pub cache_read_input_tokens: u64,
    /// Tokens written to Anthropic prompt cache (more expensive than regular input).
    pub cache_creation_input_tokens: u64,
}

impl LlmUsage {
    fn budget_total(&self) -> u64 {
        self.input_tokens
            .saturating_add(self.output_tokens)
            .saturating_add(self.cache_read_input_tokens)
            .saturating_add(self.cache_creation_input_tokens)
    }
}

fn record_budget_metrics(tenant_id: &str, usage: &LlmUsage) {
    for (direction, tokens) in [
        ("input", usage.input_tokens),
        ("output", usage.output_tokens),
        ("cache_read", usage.cache_read_input_tokens),
        ("cache_creation", usage.cache_creation_input_tokens),
    ] {
        crate::metrics::record_token_budget_usage(tenant_id, direction, tokens);
    }
}

/// Anthropic response usage block.
#[derive(Debug, Deserialize)]
struct AnthropicUsage {
    input_tokens: u64,
    output_tokens: u64,
    #[serde(default)]
    cache_read_input_tokens: u64,
    #[serde(default)]
    cache_creation_input_tokens: u64,
}

/// Anthropic response (partial — only what we need).
#[derive(Debug, Deserialize)]
struct AnthropicResponse {
    usage: Option<AnthropicUsage>,
}

/// OpenAI-compatible response usage block (used by Mistral, OpenAI, vLLM, etc.).
#[derive(Debug, Deserialize)]
struct OpenAiUsage {
    prompt_tokens: u64,
    completion_tokens: u64,
}

/// OpenAI-compatible response (partial — only what we need).
#[derive(Debug, Deserialize)]
struct OpenAiResponse {
    usage: Option<OpenAiUsage>,
}

/// API format detected from request path or configuration.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LlmApiFormat {
    /// Anthropic: /v1/messages, x-api-key header, AnthropicResponse schema.
    Anthropic,
    /// OpenAI-compatible: /v1/chat/completions, Authorization: Bearer, OpenAiResponse schema.
    OpenAiCompat,
}

impl LlmApiFormat {
    /// Detect API format from request path.
    pub fn from_path(path: &str) -> Self {
        if path.starts_with("/v1/chat/completions") {
            LlmApiFormat::OpenAiCompat
        } else {
            // Default to Anthropic for /v1/messages and other paths
            LlmApiFormat::Anthropic
        }
    }
}

/// Extract usage from a non-streaming JSON response.
///
/// Tries Anthropic format first (`usage.input_tokens/output_tokens`),
/// then falls back to OpenAI-compatible format (`usage.prompt_tokens/completion_tokens`).
fn extract_json_usage(body: &[u8]) -> Option<LlmUsage> {
    // Try Anthropic format first
    if let Ok(resp) = serde_json::from_slice::<AnthropicResponse>(body) {
        if let Some(usage) = resp.usage {
            return Some(LlmUsage {
                input_tokens: usage.input_tokens,
                output_tokens: usage.output_tokens,
                cache_read_input_tokens: usage.cache_read_input_tokens,
                cache_creation_input_tokens: usage.cache_creation_input_tokens,
            });
        }
    }

    // Fallback to OpenAI-compatible format (Mistral, OpenAI, vLLM, etc.)
    if let Ok(resp) = serde_json::from_slice::<OpenAiResponse>(body) {
        if let Some(usage) = resp.usage {
            return Some(LlmUsage {
                input_tokens: usage.prompt_tokens,
                output_tokens: usage.completion_tokens,
                cache_read_input_tokens: 0,
                cache_creation_input_tokens: 0,
            });
        }
    }

    None
}

/// Extract usage from SSE stream body.
///
/// Supports two SSE formats:
///
/// **Anthropic SSE** — usage split across events:
/// ```text
/// event: message_start
/// data: {"type":"message_start","message":{"usage":{"input_tokens":15,"output_tokens":0},...}}
///
/// event: message_delta
/// data: {"type":"message_delta","usage":{"output_tokens":42}}
/// ```
///
/// **OpenAI-compatible SSE** (Mistral, OpenAI, vLLM) — usage in final chunk:
/// ```text
/// data: {"choices":[...],"usage":{"prompt_tokens":10,"completion_tokens":25}}
///
/// data: [DONE]
/// ```
fn extract_sse_usage(body: &str) -> Option<LlmUsage> {
    let mut input_tokens = None;
    let mut output_tokens = None;
    let mut cache_read_input_tokens: u64 = 0;
    let mut cache_creation_input_tokens: u64 = 0;

    let mut event_data = String::new();
    for line in body.lines().chain(std::iter::once("")) {
        if let Some(data) = line.strip_prefix("data:") {
            event_data.push_str(data.strip_prefix(' ').unwrap_or(data));
            event_data.push('\n');
        }
        if !line.is_empty() {
            continue;
        }

        let json_str = event_data.trim_end();
        if json_str.is_empty() || json_str == "[DONE]" {
            event_data.clear();
            continue;
        }

        if let Ok(val) = serde_json::from_str::<serde_json::Value>(json_str) {
            let event_type = val.get("type").and_then(|v| v.as_str()).unwrap_or("");

            match event_type {
                // Anthropic SSE format
                "message_start" => {
                    if let Some(msg_usage) = val.get("message").and_then(|m| m.get("usage")) {
                        if let Some(it) = msg_usage.get("input_tokens").and_then(|v| v.as_u64()) {
                            input_tokens = Some(it);
                        }
                        if let Some(cr) = msg_usage
                            .get("cache_read_input_tokens")
                            .and_then(|v| v.as_u64())
                        {
                            cache_read_input_tokens = cr;
                        }
                        if let Some(cw) = msg_usage
                            .get("cache_creation_input_tokens")
                            .and_then(|v| v.as_u64())
                        {
                            cache_creation_input_tokens = cw;
                        }
                    }
                }
                "message_delta" => {
                    if let Some(delta_usage) = val.get("usage") {
                        if let Some(ot) = delta_usage.get("output_tokens").and_then(|v| v.as_u64())
                        {
                            output_tokens = Some(ot);
                        }
                    }
                }
                _ => {
                    // OpenAI-compatible SSE format: usage in final chunk
                    // (no "type" field, but has "usage.prompt_tokens")
                    if let Some(usage) = val.get("usage") {
                        if let Some(pt) = usage.get("prompt_tokens").and_then(|v| v.as_u64()) {
                            input_tokens = Some(pt);
                        }
                        if let Some(ct) = usage.get("completion_tokens").and_then(|v| v.as_u64()) {
                            output_tokens = Some(ct);
                        }
                    }
                }
            }
        }
        event_data.clear();
    }

    Some(LlmUsage {
        input_tokens: input_tokens?,
        output_tokens: output_tokens?,
        cache_read_input_tokens,
        cache_creation_input_tokens,
    })
}

/// Parameters for usage recording.
struct MeteringParams<'a> {
    client: &'a Client,
    metering_url: Option<&'a str>,
    api_key: Option<&'a str>,
    tenant_id: &'a str,
    subscription_id: &'a str,
    path: &'a str,
    usage: &'a LlmUsage,
    latency_ms: u64,
}

/// Record usage to Control Plane API (fire-and-forget).
async fn record_usage_to_cp(params: &MeteringParams<'_>) {
    let base_url = match params.metering_url {
        Some(url) if !url.is_empty() => url,
        _ => {
            debug!("LLM proxy metering: no CP URL configured, skipping");
            return;
        }
    };

    let url = format!("{}/v1/usage/record", base_url.trim_end_matches('/'));
    let total_tokens = params
        .usage
        .input_tokens
        .saturating_add(params.usage.output_tokens);

    let payload = serde_json::json!({
        "tenant_id": params.tenant_id,
        "subscription_id": params.subscription_id,
        "endpoint": params.path,
        "request_count": 1,
        "total_tokens": total_tokens,
        "input_tokens": params.usage.input_tokens,
        "output_tokens": params.usage.output_tokens,
        "cache_read_input_tokens": params.usage.cache_read_input_tokens,
        "cache_creation_input_tokens": params.usage.cache_creation_input_tokens,
        "total_latency_ms": params.latency_ms,
    });

    let mut req = params.client.post(&url).json(&payload);
    if let Some(key) = params.api_key {
        req = req.header("X-API-Key", key);
    }

    match req.timeout(Duration::from_secs(5)).send().await {
        Ok(resp) if resp.status().is_success() => {
            debug!(tenant_id = %params.tenant_id, total_tokens, "Usage recorded to CP");
        }
        Ok(resp) => {
            warn!(
                status = resp.status().as_u16(),
                tenant_id = %params.tenant_id,
                "Usage recording failed (non-2xx)"
            );
        }
        Err(e) => {
            warn!(error = %e, "Usage recording request failed");
        }
    }
}

#[cfg(test)]
mod tests {
    mod concurrency;
    use super::*;
    use crate::auth::api_key::ApiKeyValidator;
    use crate::guardrails::BudgetStatus;
    use crate::metrics::{TOKEN_BUDGET_EXCEEDED_TOTAL, TOKEN_BUDGET_TOKENS_TOTAL};
    use serde_json::json;
    use wiremock::matchers::path;
    use wiremock::{Mock, MockServer, ResponseTemplate};

    // All budget tests using the dogfood tenant share these Prometheus counters.
    static DOGFOOD_BUDGET_TEST_LOCK: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
    const ANTHROPIC_USAGE_STREAM: &str = concat!(
        "event: message_start\n",
        r#"data: {"type":"message_start","message":{"usage":{"input_tokens":2,"cache_read_input_tokens":5,"cache_creation_input_tokens":7}}}"#,
        "\n\nevent: message_delta\n",
        r#"data: {"type":"message_delta","usage":{"output_tokens":3}}"#,
        "\n\n"
    );

    fn budget_counters() -> [f64; 5] {
        let tenant = "local-dogfood";
        [
            TOKEN_BUDGET_TOKENS_TOTAL
                .with_label_values(&[tenant, "input"])
                .get(),
            TOKEN_BUDGET_TOKENS_TOTAL
                .with_label_values(&[tenant, "output"])
                .get(),
            TOKEN_BUDGET_TOKENS_TOTAL
                .with_label_values(&[tenant, "cache_read"])
                .get(),
            TOKEN_BUDGET_TOKENS_TOTAL
                .with_label_values(&[tenant, "cache_creation"])
                .get(),
            TOKEN_BUDGET_EXCEEDED_TOTAL
                .with_label_values(&[tenant])
                .get(),
        ]
    }

    fn budget_counter_deltas(before: [f64; 5]) -> [f64; 5] {
        let after = budget_counters();
        std::array::from_fn(|i| after[i] - before[i])
    }

    fn budget_test_state(upstream: &MockServer, enabled: bool, limit: u64) -> AppState {
        AppState::new(crate::config::Config {
            llm_proxy_enabled: true,
            llm_proxy_skip_validation: true,
            llm_proxy_upstream_url: upstream.uri(),
            llm_proxy_api_key: Some("test-upstream-key".to_string()),
            token_budget_enabled: enabled,
            token_budget_default_limit: limit,
            token_budget_window_hours: 1,
            ..Default::default()
        })
    }

    fn validated_budget_test_state(
        upstream: &MockServer,
        control_plane: &MockServer,
        limit: u64,
    ) -> AppState {
        let mut state = budget_test_state(upstream, true, limit);
        state.config.llm_proxy_skip_validation = false;
        state.api_key_validator =
            std::sync::Arc::new(ApiKeyValidator::new(&crate::config::Config {
                control_plane_url: Some(control_plane.uri()),
                standalone: false,
                ..Default::default()
            }));
        state
    }

    const REQUEST: &str = r#"{"model":"test-model","max_tokens":20,"messages":[]}"#;
    const RESERVE: u64 = REQUEST.len() as u64 + 20;
    const KEY: &str = "llm:13:local-dogfood:local-dogfood";

    async fn call_llm_proxy(state: &AppState, path: &str) -> Response {
        call_llm_proxy_with_key(state, path, "test-consumer-key").await
    }

    async fn call_llm_proxy_with_key(state: &AppState, path: &str, key: &str) -> Response {
        let request = Request::post(path)
            .header("x-api-key", key)
            .header(header::CONTENT_TYPE, "application/json")
            .body(Body::from(REQUEST))
            .unwrap();
        llm_proxy_handler(State(state.clone()), request).await
    }

    async fn response_json(response: Response) -> serde_json::Value {
        let body = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        serde_json::from_slice(&body).unwrap()
    }

    #[test]
    fn budget_total_sums_all_token_types_and_saturates() {
        let usage = LlmUsage {
            input_tokens: 2,
            output_tokens: 3,
            cache_read_input_tokens: 5,
            cache_creation_input_tokens: 7,
        };
        assert_eq!(usage.budget_total(), 17);

        let overflowing_usage = LlmUsage {
            input_tokens: u64::MAX,
            ..usage
        };
        assert_eq!(overflowing_usage.budget_total(), u64::MAX);
    }

    #[tokio::test]
    async fn token_budget_exceeded_clamps_zero_retry_after_to_one() {
        let response = token_budget_exceeded(LlmApiFormat::Anthropic, 0);

        assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
        assert_eq!(response.headers()[header::RETRY_AFTER], "1");
        assert_eq!(response.headers()["x-stoa-budget-exceeded"], "true");
        assert_eq!(
            response_json(response).await,
            json!({
                "type": "error",
                "error": {"type": "rate_limit_error", "message": "Token budget exceeded"}
            })
        );
    }

    #[tokio::test]
    async fn token_budget_exceeded_passes_retry_after_through_unchanged() {
        let response = token_budget_exceeded(LlmApiFormat::OpenAiCompat, 1800);

        assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
        assert_eq!(response.headers()[header::RETRY_AFTER], "1800");
        assert_eq!(response.headers()["x-stoa-budget-exceeded"], "true");
        assert_eq!(
            response_json(response).await,
            json!({"error": {
                "message": "Token budget exceeded",
                "type": "rate_limit_error",
                "code": "token_budget_exceeded"
            }})
        );
    }

    #[test]
    fn extract_json_usage_openai_with_cached_tokens_pins_current_fields() {
        let body = json!({
            "id": "chatcmpl-1",
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "prompt_tokens_details": {"cached_tokens": 40}
            }
        })
        .to_string();

        let usage = extract_json_usage(body.as_bytes()).expect("OpenAI usage");

        // Pins current behaviour: `prompt_tokens_details.cached_tokens` is ignored.
        // OpenAI's `prompt_tokens` already includes cached tokens, so the budget is
        // not under-counted, but cached tokens are not surfaced as `cache_read`.
        assert_eq!(usage.input_tokens, 100);
        assert_eq!(usage.output_tokens, 20);
        assert_eq!(usage.cache_read_input_tokens, 0);
        assert_eq!(usage.cache_creation_input_tokens, 0);
        assert_eq!(usage.budget_total(), 100 + 20);
    }

    #[test]
    fn extract_json_usage_anthropic_without_cache_fields_defaults_to_zero() {
        let body = json!({
            "type": "message",
            "usage": {"input_tokens": 12, "output_tokens": 8}
        })
        .to_string();

        let usage = extract_json_usage(body.as_bytes()).expect("Anthropic usage");

        assert_eq!(usage.input_tokens, 12);
        assert_eq!(usage.output_tokens, 8);
        assert_eq!(usage.cache_read_input_tokens, 0);
        assert_eq!(usage.cache_creation_input_tokens, 0);
        assert_eq!(usage.budget_total(), 20);
    }

    #[test]
    fn regression_sse_multiline_usage() {
        let stream = r#"data: {"choices":[]}

data: {"choices":[],"usage":{
data: "prompt_tokens":10,
data: "completion_tokens":25}}"#;
        for suffix in ["\n\ndata: [DONE]\n\n", ""] {
            let usage = extract_sse_usage(&format!("{stream}{suffix}")).expect("multiline usage");
            assert_eq!(usage.input_tokens, 10);
            assert_eq!(usage.output_tokens, 25);
        }
    }

    #[test]
    fn regression_sse_usage_without_space() {
        let payload = r#"{"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":25}}"#;
        for prefix in ["data:", "data: "] {
            let stream = format!("{prefix}{payload}\n\n{prefix}[DONE]\n\n");
            let usage = extract_sse_usage(&stream).expect("OpenAI SSE usage");
            assert_eq!(usage.input_tokens, 10);
            assert_eq!(usage.output_tokens, 25);
        }
        assert!(extract_sse_usage(&format!("metadata:{payload}\n\n")).is_none());

        let stream = ANTHROPIC_USAGE_STREAM.replace("data: ", "data:");
        let usage = extract_sse_usage(&stream).expect("Anthropic SSE usage");
        assert_eq!(usage.input_tokens, 2);
        assert_eq!(usage.output_tokens, 3);
        assert_eq!(usage.cache_read_input_tokens, 5);
        assert_eq!(usage.cache_creation_input_tokens, 7);
    }

    #[test]
    fn extract_sse_usage_anthropic_multiple_message_deltas_keeps_last_cumulative_value() {
        let stream = concat!(
            "event: message_start\n",
            r#"data: {"type":"message_start","message":{"usage":{"input_tokens":10,"output_tokens":1}}}"#,
            "\n\nevent: message_delta\n",
            r#"data: {"type":"message_delta","usage":{"output_tokens":5}}"#,
            "\n\nevent: message_delta\n",
            r#"data: {"type":"message_delta","usage":{"output_tokens":15}}"#,
            "\n\nevent: message_stop\n",
            r#"data: {"type":"message_stop"}"#,
            "\n\n"
        );

        let usage = extract_sse_usage(stream).expect("Anthropic SSE usage");

        // Anthropic `message_delta.usage.output_tokens` is cumulative, so the last
        // value wins rather than being summed (5 + 15).
        assert_eq!(usage.input_tokens, 10);
        assert_eq!(usage.output_tokens, 15);
        assert_eq!(usage.cache_read_input_tokens, 0);
        assert_eq!(usage.cache_creation_input_tokens, 0);
        assert_eq!(usage.budget_total(), 25);
    }

    #[test]
    fn regression_budget_requires_bounded_generation() {
        let tokens =
            |body: &[u8]| request_tokens(&serde_json::from_slice(body).ok()?, body.len() as u64);
        let body = br#"{"messages":[],"max_completion_tokens":12,"n":3}"#;
        assert_eq!(tokens(body), Some(body.len() as u64 + 36));
        for body in [
            r#"{"messages":[],"stream":true}"#,
            r#"{"messages":[],"max_tokens":0}"#,
            r#"{"messages":[],"max_tokens":18446744073709551615,"n":2}"#,
            r#"{"messages":[{"content":[{"type":"image_url"}]}],"max_tokens":1}"#,
        ] {
            assert!(tokens(body.as_bytes()).is_none());
        }
    }

    #[test]
    fn regression_budget_key_requires_both_ids_and_isolates_tenants() {
        for invalid in ["", " ", " padded"] {
            assert!(llm_budget_key(invalid, "sub").is_none());
            assert!(llm_budget_key("tenant", invalid).is_none());
        }
        let tracker = crate::guardrails::TokenBudgetTracker::new(1, 60);
        let hold = tracker
            .reserve(&llm_budget_key("a", "sub").unwrap(), 1)
            .unwrap();
        assert!(tracker
            .reserve(&llm_budget_key("b", "sub").unwrap(), 1)
            .is_some());
        assert_ne!(llm_budget_key("a:b", "c"), llm_budget_key("a", "b:c"));
        drop(hold);
    }

    #[tokio::test]
    async fn regression_budget_charges_incomplete_streams_before_eof() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        for data in [
            r#"{"choices":[],"usage":null}"#,
            r#"{"type":"message_start","message":{"usage":{"input_tokens":2,"output_tokens":0}}}"#,
            r#"{"usage":{"completion_tokens":3}}"#,
        ] {
            let upstream = MockServer::start().await;
            let stream = format!("data: {data}\n\ndata: [DONE]\n\n");
            Mock::given(path("/v1/messages"))
                .respond_with(
                    ResponseTemplate::new(200).set_body_raw(stream.clone(), "text/event-stream"),
                )
                .expect(1)
                .mount(&upstream)
                .await;
            let state = budget_test_state(&upstream, true, RESERVE);
            let response = call_llm_proxy(&state, "/v1/messages").await;
            let bytes = axum::body::to_bytes(response.into_body(), 1024)
                .await
                .unwrap();
            assert_eq!(bytes, stream);
            assert_eq!(state.token_budget.as_ref().unwrap().usage_pct(KEY), 100.0);
            assert_eq!(
                call_llm_proxy(&state, "/v1/messages").await.status(),
                StatusCode::TOO_MANY_REQUESTS
            );
        }
    }

    #[tokio::test]
    async fn regression_budget_reserves_before_dispatch_and_releases_on_error() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        Mock::given(path("/v1/messages"))
            .respond_with(ResponseTemplate::new(503))
            .expect(1)
            .mount(&upstream)
            .await;
        let state = budget_test_state(&upstream, true, RESERVE);
        let (a, b) = tokio::join!(
            call_llm_proxy(&state, "/v1/messages"),
            call_llm_proxy(&state, "/v1/messages")
        );
        let mut statuses = [a.status(), b.status()];
        statuses.sort();
        assert_eq!(
            statuses,
            [
                StatusCode::TOO_MANY_REQUESTS,
                StatusCode::SERVICE_UNAVAILABLE
            ]
        );
        assert_eq!(state.token_budget.as_ref().unwrap().usage_pct(KEY), 0.0);
    }

    #[tokio::test]
    async fn regression_budget_rejects_at_exact_limit_before_calling_upstream() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        let limit = 10;
        let state = budget_test_state(&upstream, true, limit);
        let tracker = state.token_budget.as_ref().unwrap();
        tracker.record_usage(KEY, limit);

        let response = call_llm_proxy(&state, "/v1/chat/completions").await;

        assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
        assert_eq!(response.headers()["x-stoa-budget-exceeded"], "true");
        assert!(response.headers().contains_key(header::RETRY_AFTER));
        assert!(upstream.received_requests().await.unwrap().is_empty());
    }

    #[tokio::test]
    async fn regression_llm_proxy_token_budget_isolated_per_subscription() {
        let control_plane = MockServer::start().await;
        let upstream = MockServer::start().await;
        let tenant = "shared-tenant";
        for (api_key, subscription) in [("key-a", "sub-a"), ("key-b", "sub-b")] {
            Mock::given(path("/v1/subscriptions/validate-key"))
                .and(wiremock::matchers::body_json(json!({"api_key": api_key})))
                .respond_with(ResponseTemplate::new(200).set_body_json(json!({
                    "valid": true,
                    "tenant_id": tenant,
                    "subscription_id": subscription
                })))
                .mount(&control_plane)
                .await;
        }

        let completions = "/v1/chat/completions";
        let body = json!({"usage": {"prompt_tokens": REQUEST.len(), "completion_tokens": 20}});
        Mock::given(path(completions))
            .respond_with(ResponseTemplate::new(200).set_body_json(&body))
            .expect(2)
            .mount(&upstream)
            .await;
        let state = validated_budget_test_state(&upstream, &control_plane, RESERVE);
        let tracker = state.token_budget.as_ref().unwrap();
        let key_a = llm_budget_key(tenant, "sub-a").unwrap();
        let key_b = llm_budget_key(tenant, "sub-b").unwrap();

        let first = call_llm_proxy_with_key(&state, completions, "key-a").await;
        assert_eq!(first.status(), StatusCode::OK);
        assert_eq!(tracker.check_budget(&key_a), BudgetStatus::Exceeded);
        assert_eq!(tracker.check_budget(&key_b), BudgetStatus::OK);

        let rejected = call_llm_proxy_with_key(&state, completions, "key-a").await;
        assert_eq!(rejected.status(), StatusCode::TOO_MANY_REQUESTS);
        assert_eq!(rejected.headers()["x-stoa-budget-exceeded"], "true");
        let retry_after: u64 = rejected.headers()[header::RETRY_AFTER]
            .to_str()
            .unwrap()
            .parse()
            .unwrap();
        assert!((1..=3600).contains(&retry_after));
        assert_eq!(upstream.received_requests().await.unwrap().len(), 1);

        let accepted = call_llm_proxy_with_key(&state, completions, "key-b").await;
        assert_eq!(accepted.status(), StatusCode::OK);
        assert!(!accepted.headers().contains_key("x-stoa-budget-exceeded"));
        assert_eq!(response_json(accepted).await, body);
        assert_eq!(tracker.check_budget(&key_b), BudgetStatus::Exceeded);
    }

    #[tokio::test]
    async fn regression_budget_rejects_both_api_formats_before_calling_upstream() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        let state = budget_test_state(&upstream, true, 10);
        let tracker = state.token_budget.as_ref().unwrap();
        tracker.record_usage(KEY, 11);

        let anthropic = json!({
            "type": "error",
            "error": {"type": "rate_limit_error", "message": "Token budget exceeded"}
        });
        let openai = json!({"error": {
            "message": "Token budget exceeded", "type": "rate_limit_error", "code": "token_budget_exceeded"
        }});
        for (path, expected) in [
            ("/v1/messages", anthropic),
            ("/v1/chat/completions", openai),
        ] {
            let before = budget_counters();
            let response = call_llm_proxy(&state, path).await;
            assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
            assert_eq!(response.headers()["x-stoa-budget-exceeded"], "true");
            let retry_after: u64 = response.headers()[header::RETRY_AFTER]
                .to_str()
                .unwrap()
                .parse()
                .unwrap();
            assert!((1..=3600).contains(&retry_after));
            assert_eq!(response.headers()[header::CONTENT_TYPE], "application/json");
            assert_eq!(response_json(response).await, expected);
            assert_eq!(budget_counter_deltas(before), [0.0, 0.0, 0.0, 0.0, 1.0]);
        }

        assert!(upstream.received_requests().await.unwrap().is_empty());
    }

    #[tokio::test]
    async fn regression_budget_warning_forwards_json_and_accounts_for_all_token_types() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        Mock::given(path("/v1/subscriptions/validate-key"))
            .respond_with(ResponseTemplate::new(200).set_body_json(json!({
                "valid": true,
                "tenant_id": "local-dogfood",
                "subscription_id": "test-subscription"
            })))
            .expect(1)
            .mount(&upstream)
            .await;
        let body = json!({"usage": {
            "input_tokens": 2, "output_tokens": 3,
            "cache_read_input_tokens": 5, "cache_creation_input_tokens": 7
        }});
        Mock::given(path("/v1/messages"))
            .respond_with(ResponseTemplate::new(200).set_body_json(&body))
            .expect(1)
            .mount(&upstream)
            .await;

        let state = validated_budget_test_state(&upstream, &upstream, 500);
        let tracker = state.token_budget.as_ref().unwrap();
        let key = llm_budget_key("local-dogfood", "test-subscription").unwrap();
        tracker.record_usage(&key, 400);

        let before = budget_counters();
        let response = call_llm_proxy(&state, "/v1/messages").await;
        assert_eq!(response.status(), StatusCode::OK);
        assert!(!response.headers().contains_key("x-stoa-budget-exceeded"));
        assert_eq!(response_json(response).await, body);
        assert_eq!(budget_counter_deltas(before), [2.0, 3.0, 5.0, 7.0, 0.0]);
        assert!((tracker.usage_pct(&key) - 83.4).abs() < 0.01);
        assert_eq!(tracker.check_budget(KEY), BudgetStatus::OK);
        assert_eq!(tracker.check_budget("local-dogfood"), BudgetStatus::OK);
    }

    #[tokio::test]
    async fn regression_budget_records_openai_json_usage() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        let body = json!({
            "usage": {"prompt_tokens": 2, "completion_tokens": 3}
        });
        let completions_path = "/v1/chat/completions";
        Mock::given(path(completions_path))
            .respond_with(ResponseTemplate::new(200).set_body_json(&body))
            .expect(1)
            .mount(&upstream)
            .await;

        let state = budget_test_state(&upstream, true, 100);
        let tracker = state.token_budget.as_ref().unwrap();
        let response = call_llm_proxy(&state, completions_path).await;

        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(response_json(response).await, body);
        assert_eq!(tracker.usage_pct(KEY), 5.0);
    }

    #[tokio::test]
    async fn regression_budget_records_usage_from_sse() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        Mock::given(path("/v1/messages"))
            .respond_with(
                ResponseTemplate::new(200)
                    .set_body_raw(ANTHROPIC_USAGE_STREAM, "text/event-stream"),
            )
            .expect(1)
            .mount(&upstream)
            .await;

        let state = budget_test_state(&upstream, true, 100);
        let tracker = state.token_budget.as_ref().unwrap();
        let before = budget_counters();
        let response = call_llm_proxy(&state, "/v1/messages").await;
        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(
            response.headers()[header::CONTENT_TYPE],
            "text/event-stream"
        );
        let body = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(body.as_ref(), ANTHROPIC_USAGE_STREAM.as_bytes());
        assert_eq!(tracker.usage_pct(KEY), 17.0);
        assert_eq!(budget_counter_deltas(before), [2.0, 3.0, 5.0, 7.0, 0.0]);
    }

    #[tokio::test]
    async fn regression_budget_records_usage_from_openai_sse() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let stream = concat!(
            r#"data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"content":"Hello"},"finish_reason":null}],"usage":null}"#,
            "\n\n",
            r#"data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":null}"#,
            "\n\n",
            r#"data: {"id":"chatcmpl-1","choices":[],"usage":{"prompt_tokens":11,"completion_tokens":14,"total_tokens":25}}"#,
            "\n\ndata: [DONE]\n\n"
        );
        let upstream = MockServer::start().await;
        Mock::given(path("/v1/chat/completions"))
            .respond_with(ResponseTemplate::new(200).set_body_raw(stream, "text/event-stream"))
            .expect(1)
            .mount(&upstream)
            .await;

        let state = budget_test_state(&upstream, true, 100);
        let tracker = state.token_budget.as_ref().unwrap();
        let response = call_llm_proxy(&state, "/v1/chat/completions").await;
        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(
            response.headers()[header::CONTENT_TYPE],
            "text/event-stream"
        );
        let body = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(body.as_ref(), stream.as_bytes());
        assert_eq!(tracker.usage_pct(KEY), 25.0);
    }

    #[tokio::test]
    async fn regression_budget_counters_stay_unchanged_for_sse_when_disabled() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        Mock::given(path("/v1/messages"))
            .respond_with(
                ResponseTemplate::new(200)
                    .set_body_raw(ANTHROPIC_USAGE_STREAM, "text/event-stream"),
            )
            .expect(1)
            .mount(&upstream)
            .await;

        let metering_started = std::sync::Arc::new(tokio::sync::Notify::new());
        let notify = metering_started.clone();
        Mock::given(path("/v1/usage/record"))
            .respond_with(move |_: &wiremock::Request| {
                notify.notify_one();
                ResponseTemplate::new(204)
            })
            .expect(1)
            .mount(&upstream)
            .await;

        let mut state = budget_test_state(&upstream, false, 1);
        state.config.llm_proxy_metering_url = Some(upstream.uri());
        let before = budget_counters();
        let response = call_llm_proxy(&state, "/v1/messages").await;
        assert_eq!(response.status(), StatusCode::OK);
        let body = axum::body::to_bytes(response.into_body(), 1024)
            .await
            .unwrap();
        assert_eq!(body.as_ref(), ANTHROPIC_USAGE_STREAM.as_bytes());
        // With the budget disabled, EOF can arrive before the metering task extracts usage.
        tokio::time::timeout(Duration::from_secs(5), metering_started.notified())
            .await
            .expect("SSE usage metering did not start");
        assert_eq!(budget_counter_deltas(before), [0.0; 5]);
    }

    #[tokio::test]
    async fn budget_allows_requests_when_disabled_or_window_expired() {
        let _guard = DOGFOOD_BUDGET_TEST_LOCK.lock().await;
        let upstream = MockServer::start().await;
        Mock::given(path("/v1/chat/completions"))
            .respond_with(ResponseTemplate::new(200).set_body_json(json!({
                "usage": {"prompt_tokens": 2, "completion_tokens": 3}
            })))
            .expect(3)
            .mount(&upstream)
            .await;

        let disabled = budget_test_state(&upstream, false, 1);
        assert!(disabled.token_budget.is_none());
        let before = budget_counters();
        for _ in 0..2 {
            let response = call_llm_proxy(&disabled, "/v1/chat/completions").await;
            assert_eq!(response.status(), StatusCode::OK);
        }
        assert_eq!(budget_counter_deltas(before), [0.0; 5]);

        let mut expired = budget_test_state(&upstream, true, 100);
        let expired_tracker =
            std::sync::Arc::new(crate::guardrails::TokenBudgetTracker::new(100, 0));
        expired_tracker.record_usage(KEY, 100);
        expired.token_budget = Some(expired_tracker.clone());
        let response = call_llm_proxy(&expired, "/v1/chat/completions").await;
        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(expired_tracker.usage_pct(KEY), 5.0);
    }

    #[test]
    fn test_extract_json_usage() {
        let body = br#"{"id":"msg_01","type":"message","role":"assistant","content":[{"type":"text","text":"Hello"}],"model":"claude-sonnet-4-20250514","usage":{"input_tokens":10,"output_tokens":25}}"#;
        let usage = extract_json_usage(body).unwrap();
        assert_eq!(usage.input_tokens, 10);
        assert_eq!(usage.output_tokens, 25);
    }

    #[test]
    fn test_extract_json_usage_no_usage() {
        let body = br#"{"error":{"type":"invalid_request_error","message":"bad"}}"#;
        assert!(extract_json_usage(body).is_none());
    }

    #[test]
    fn test_extract_sse_usage() {
        let body = r#"event: message_start
data: {"type":"message_start","message":{"id":"msg_01","type":"message","role":"assistant","content":[],"model":"claude-sonnet-4-20250514","usage":{"input_tokens":42,"output_tokens":0}}}

event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hi"}}

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":15}}

event: message_stop
data: {"type":"message_stop"}

"#;
        let usage = extract_sse_usage(body).unwrap();
        assert_eq!(usage.input_tokens, 42);
        assert_eq!(usage.output_tokens, 15);
    }

    #[test]
    fn test_extract_sse_usage_empty() {
        let body = "event: ping\ndata: {}\n\n";
        assert!(extract_sse_usage(body).is_none());
    }

    #[test]
    fn test_extract_api_key_from_x_api_key() {
        let mut headers = HeaderMap::new();
        headers.insert("x-api-key", HeaderValue::from_static("stoa_sk_test123"));
        let key = extract_api_key(&headers).unwrap();
        assert_eq!(key, "stoa_sk_test123");
    }

    #[test]
    fn test_extract_api_key_from_bearer() {
        let mut headers = HeaderMap::new();
        headers.insert(
            header::AUTHORIZATION,
            HeaderValue::from_static("Bearer stoa_sk_test456"),
        );
        let key = extract_api_key(&headers).unwrap();
        assert_eq!(key, "stoa_sk_test456");
    }

    #[test]
    fn test_extract_api_key_missing() {
        let headers = HeaderMap::new();
        assert!(extract_api_key(&headers).is_none());
    }

    // --- OpenAI-compatible format tests (Mistral, OpenAI, vLLM) ---

    #[test]
    fn test_extract_json_usage_openai_format() {
        let body = br#"{"id":"chatcmpl-abc","object":"chat.completion","model":"mistral-small-latest","choices":[{"index":0,"message":{"role":"assistant","content":"Hello"},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":25,"total_tokens":35}}"#;
        let usage = extract_json_usage(body).unwrap();
        assert_eq!(usage.input_tokens, 10);
        assert_eq!(usage.output_tokens, 25);
    }

    #[test]
    fn test_extract_json_usage_mistral_format() {
        // Mistral uses the exact same format as OpenAI
        let body = br#"{"id":"cmpl-123","object":"chat.completion","model":"mistral-7b","choices":[{"index":0,"message":{"role":"assistant","content":"Test"},"finish_reason":"stop"}],"usage":{"prompt_tokens":8,"completion_tokens":12,"total_tokens":20}}"#;
        let usage = extract_json_usage(body).unwrap();
        assert_eq!(usage.input_tokens, 8);
        assert_eq!(usage.output_tokens, 12);
    }

    #[test]
    fn test_extract_json_usage_tries_both_formats() {
        // Anthropic format should be tried first and succeed
        let anthropic_body = br#"{"usage":{"input_tokens":5,"output_tokens":10}}"#;
        let usage = extract_json_usage(anthropic_body).unwrap();
        assert_eq!(usage.input_tokens, 5);
        assert_eq!(usage.output_tokens, 10);

        // OpenAI format should work as fallback
        let openai_body = br#"{"usage":{"prompt_tokens":7,"completion_tokens":14}}"#;
        let usage = extract_json_usage(openai_body).unwrap();
        assert_eq!(usage.input_tokens, 7);
        assert_eq!(usage.output_tokens, 14);
    }

    #[test]
    fn test_extract_sse_usage_openai_format() {
        let body = "data: {\"id\":\"chatcmpl-1\",\"choices\":[{\"delta\":{\"content\":\"Hi\"}}]}\n\ndata: {\"id\":\"chatcmpl-1\",\"choices\":[],\"usage\":{\"prompt_tokens\":10,\"completion_tokens\":25,\"total_tokens\":35}}\n\ndata: [DONE]\n\n";
        let usage = extract_sse_usage(body).unwrap();
        assert_eq!(usage.input_tokens, 10);
        assert_eq!(usage.output_tokens, 25);
    }

    #[test]
    fn test_extract_sse_usage_openai_no_usage_chunk() {
        // Stream without a usage chunk (some providers don't include it)
        let body = "data: {\"choices\":[{\"delta\":{\"content\":\"Hello\"}}]}\n\ndata: [DONE]\n\n";
        assert!(extract_sse_usage(body).is_none());
    }

    #[test]
    fn test_api_format_from_path() {
        assert_eq!(
            LlmApiFormat::from_path("/v1/messages"),
            LlmApiFormat::Anthropic
        );
        assert_eq!(
            LlmApiFormat::from_path("/v1/messages/count_tokens"),
            LlmApiFormat::Anthropic
        );
        assert_eq!(
            LlmApiFormat::from_path("/v1/chat/completions"),
            LlmApiFormat::OpenAiCompat
        );
        // Unknown paths default to Anthropic
        assert_eq!(
            LlmApiFormat::from_path("/v1/unknown"),
            LlmApiFormat::Anthropic
        );
    }

    // --- Subscription-aware routing tests (CAB-1615) ---

    /// Build a minimal AppState for resolve_upstream tests.
    fn make_test_state(
        router_enabled: bool,
        providers: Vec<crate::llm::ProviderConfig>,
        subscription_mapping: crate::llm::SubscriptionMapping,
    ) -> AppState {
        let config = crate::config::Config {
            llm_proxy_enabled: true,
            llm_proxy_upstream_url: "https://api.anthropic.com".to_string(),
            llm_proxy_mistral_upstream_url: "https://api.mistral.ai".to_string(),
            llm_router: crate::config::LlmRouterConfig {
                enabled: router_enabled,
                providers,
                subscription_mapping,
                ..Default::default()
            },
            ..Default::default()
        };
        AppState::new(config)
    }

    fn make_azure_provider(backend_id: &str, deployment: &str) -> crate::llm::ProviderConfig {
        crate::llm::ProviderConfig {
            provider: crate::llm::LlmProvider::AzureOpenAi,
            backend_id: Some(backend_id.to_string()),
            base_url: "https://test-ns.openai.azure.com".to_string(),
            api_key_env: Some("TEST_AZURE_KEY".to_string()),
            default_model: None,
            max_concurrent: 50,
            max_concurrent_per_subscription: 0,
            enabled: true,
            cost_per_1m_input: 5.0,
            cost_per_1m_output: 15.0,
            cost_per_1m_cache_read: 0.0,
            cost_per_1m_cache_write: 0.0,
            priority: 1,
            deployment: Some(deployment.to_string()),
            api_version: Some("2024-10-21".to_string()),
        }
    }

    fn make_openai_provider(backend_id: &str) -> crate::llm::ProviderConfig {
        crate::llm::ProviderConfig {
            provider: crate::llm::LlmProvider::OpenAi,
            backend_id: Some(backend_id.to_string()),
            base_url: "https://api.openai.com/v1".to_string(),
            api_key_env: Some("TEST_OPENAI_KEY".to_string()),
            default_model: None,
            max_concurrent: 50,
            max_concurrent_per_subscription: 0,
            enabled: true,
            cost_per_1m_input: 5.0,
            cost_per_1m_output: 15.0,
            cost_per_1m_cache_read: 0.0,
            cost_per_1m_cache_write: 0.0,
            priority: 1,
            deployment: None,
            api_version: None,
        }
    }

    #[test]
    fn resolve_upstream_azure_subscription_routing() {
        // Set the Azure API key env var for transform_request
        std::env::set_var("TEST_AZURE_KEY", "test-azure-api-key-12345");

        let provider = make_azure_provider("projet-alpha", "gpt-4o");
        let mapping = crate::llm::SubscriptionMapping::from_pairs(vec![(
            "sub-123".to_string(),
            "projet-alpha".to_string(),
        )]);

        let state = make_test_state(true, vec![provider], mapping);

        let result = resolve_upstream(
            &state,
            LlmApiFormat::OpenAiCompat,
            "sub-123",
            "/v1/chat/completions",
        );

        match result {
            UpstreamResolution::Azure { url, headers, .. } => {
                assert!(
                    url.contains("test-ns.openai.azure.com"),
                    "URL should target Azure: {url}"
                );
                assert!(
                    url.contains("deployments/gpt-4o"),
                    "URL should contain deployment: {url}"
                );
                assert!(
                    url.contains("api-version=2024-10-21"),
                    "URL should have api-version: {url}"
                );
                // Verify api-key header is present
                let has_api_key = headers.iter().any(|(k, _)| k == "api-key");
                assert!(has_api_key, "Should have api-key header");
            }
            other => panic!("Expected Azure resolution, got: {other:?}"),
        }

        std::env::remove_var("TEST_AZURE_KEY");
    }

    #[test]
    fn resolve_upstream_static_fallback_no_mapping() {
        let provider = make_azure_provider("projet-alpha", "gpt-4o");
        // Empty mapping — no subscriptions configured
        let mapping = crate::llm::SubscriptionMapping::new();

        let state = make_test_state(true, vec![provider], mapping);

        let result = resolve_upstream(
            &state,
            LlmApiFormat::OpenAiCompat,
            "sub-unknown",
            "/v1/chat/completions",
        );

        match result {
            UpstreamResolution::Static { url, .. } => {
                // Falls through to static because mapping is empty
                assert!(
                    url.contains("/v1/chat/completions"),
                    "URL should contain path: {url}"
                );
            }
            other => panic!("Expected Static resolution, got: {other:?}"),
        }
    }

    #[test]
    fn resolve_upstream_static_for_anthropic_format() {
        let provider = make_azure_provider("projet-alpha", "gpt-4o");
        let mapping = crate::llm::SubscriptionMapping::from_pairs(vec![(
            "sub-123".to_string(),
            "projet-alpha".to_string(),
        )]);

        let state = make_test_state(true, vec![provider], mapping);

        // Anthropic format should ALWAYS use static routing (Azure is OpenAI-compat only)
        let result = resolve_upstream(&state, LlmApiFormat::Anthropic, "sub-123", "/v1/messages");

        match result {
            UpstreamResolution::Static { url, .. } => {
                assert!(
                    url.contains("api.anthropic.com"),
                    "Anthropic should use static upstream: {url}"
                );
            }
            other => panic!("Expected Static resolution for Anthropic, got: {other:?}"),
        }
    }

    #[test]
    fn resolve_upstream_non_azure_provider_from_router() {
        let provider = make_openai_provider("openai-main");
        let mapping = crate::llm::SubscriptionMapping::from_pairs(vec![(
            "sub-oai".to_string(),
            "openai-main".to_string(),
        )]);

        let state = make_test_state(true, vec![provider], mapping);

        let result = resolve_upstream(
            &state,
            LlmApiFormat::OpenAiCompat,
            "sub-oai",
            "/v1/chat/completions",
        );

        match result {
            UpstreamResolution::Static { url, .. } => {
                assert!(
                    url.contains("api.openai.com"),
                    "Non-Azure provider should use base_url: {url}"
                );
                assert!(
                    url.contains("/v1/chat/completions"),
                    "Should append request path: {url}"
                );
            }
            other => panic!("Expected Static resolution for non-Azure provider, got: {other:?}"),
        }
    }

    #[test]
    fn resolve_upstream_router_disabled() {
        let provider = make_azure_provider("projet-alpha", "gpt-4o");
        let mapping = crate::llm::SubscriptionMapping::from_pairs(vec![(
            "sub-123".to_string(),
            "projet-alpha".to_string(),
        )]);

        // Router disabled — should fall through to static
        let state = make_test_state(false, vec![provider], mapping);

        let result = resolve_upstream(
            &state,
            LlmApiFormat::OpenAiCompat,
            "sub-123",
            "/v1/chat/completions",
        );

        match result {
            UpstreamResolution::Static { url, .. } => {
                // Should NOT hit Azure even though mapping exists, because router is disabled
                assert!(
                    !url.contains("azure"),
                    "Should not route to Azure when disabled: {url}"
                );
            }
            other => panic!("Expected Static when router disabled, got: {other:?}"),
        }
    }

    #[test]
    fn resolve_upstream_azure_missing_api_key() {
        // Do NOT set TEST_AZURE_MISSING env var — it should fail
        std::env::remove_var("TEST_AZURE_MISSING");

        let mut provider = make_azure_provider("projet-beta", "gpt-4o");
        provider.api_key_env = Some("TEST_AZURE_MISSING".to_string());

        let mapping = crate::llm::SubscriptionMapping::from_pairs(vec![(
            "sub-beta".to_string(),
            "projet-beta".to_string(),
        )]);

        let state = make_test_state(true, vec![provider], mapping);

        let result = resolve_upstream(
            &state,
            LlmApiFormat::OpenAiCompat,
            "sub-beta",
            "/v1/chat/completions",
        );

        match result {
            UpstreamResolution::Error(msg) => {
                assert!(
                    msg.contains("Azure OpenAI"),
                    "Error should mention Azure: {msg}"
                );
            }
            other => panic!("Expected Error for missing API key, got: {other:?}"),
        }
    }

    // === Regression: trailing slash in upstream base URL (PR #1256, CAB-1601) ===
    // Mistral upstream was configured as "https://api.mistral.ai/v1" which,
    // combined with request_path "/v1/chat/completions", produced a double
    // path: "https://api.mistral.ai/v1/v1/chat/completions" → 404.
    // The fix: trim_end_matches('/') on the base URL.

    #[test]
    fn regression_trailing_slash_in_static_upstream_url() {
        let config = crate::config::Config {
            llm_proxy_enabled: true,
            llm_proxy_upstream_url: "https://api.anthropic.com/".to_string(),
            llm_proxy_mistral_upstream_url: "https://api.mistral.ai/v1/".to_string(),
            ..Default::default()
        };
        let state = AppState::new(config);

        let result = resolve_upstream(&state, LlmApiFormat::Anthropic, "any-sub", "/v1/messages");

        match result {
            UpstreamResolution::Static { url, .. } => {
                assert!(
                    !url.contains("//v1"),
                    "URL must not have double slash before path: {url}"
                );
                assert_eq!(url, "https://api.anthropic.com/v1/messages");
            }
            other => panic!("Expected Static resolution, got: {other:?}"),
        }
    }

    #[test]
    fn regression_non_azure_provider_trims_trailing_slash() {
        let provider = make_openai_provider("openai-main");
        let mut provider_clone = provider.clone();
        provider_clone.base_url = "https://api.openai.com/".to_string();
        let mapping = crate::llm::SubscriptionMapping::from_pairs(vec![(
            "sub-slash".to_string(),
            "openai-main".to_string(),
        )]);

        let state = make_test_state(true, vec![provider_clone], mapping);

        let result = resolve_upstream(
            &state,
            LlmApiFormat::OpenAiCompat,
            "sub-slash",
            "/v1/chat/completions",
        );

        match result {
            UpstreamResolution::Static { url, .. } => {
                assert!(
                    !url.contains("//v1"),
                    "URL must not have double slash from trailing slash in base_url: {url}"
                );
            }
            other => panic!("Expected Static resolution, got: {other:?}"),
        }
    }
}
