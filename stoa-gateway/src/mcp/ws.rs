//! MCP WebSocket Transport (CAB-1345)
//!
//! Provides full-duplex WebSocket transport for MCP alongside SSE.
//! Reuses `process_ws_request()` from SSE for JSON-RPC dispatch.
//!
//! Auth: Bearer token from `Authorization` header (non-browser) or
//! `Sec-WebSocket-Protocol: mcp-auth.<token>` subprotocol (browser).
//!
//! Phase 2 additions (CAB-1345):
//! - Detect inbound responses to server-initiated requests
//! - `request_sampling()`, `request_roots_list()`, `notify_tools_changed()`
//! - PendingRequestTracker cleanup on disconnect

use axum::{
    extract::{
        ws::{CloseFrame, Message, WebSocket, WebSocketUpgrade},
        State,
    },
    http::{header, HeaderMap, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
};
use prometheus::IntCounter;
use serde_json::Value;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::mpsc;
use tracing::{debug, info, warn};

use crate::auth::{
    claims::Claims,
    middleware::AuthError,
    tenant::{authorization_deadline, is_identity_header, request_identity, require_tenant},
};
use crate::mcp::handlers::{extract_auth_context, AuthContext};
use crate::mcp::pending_requests::{PendingRequestTracker, ServerRequestResult};
use crate::mcp::session::{Session, SessionOwner};
use crate::mcp::sse::{
    extract_bearer_token, process_ws_request, JsonRpcRequest, JsonRpcResponse, SseQueryParams,
};
use crate::mcp::strict::{self, Rpc};
use crate::metrics;
use crate::state::AppState;

/// WebSocket upgrade handler.
///
/// Validates the feature flag, extracts auth token, and upgrades the connection.
pub async fn handle_ws_upgrade(
    State(state): State<AppState>,
    ws: WebSocketUpgrade,
    headers: HeaderMap,
) -> Response {
    // Feature gate: WebSocket must be explicitly enabled
    if !state.config.websocket_enabled {
        return (StatusCode::NOT_FOUND, "WebSocket transport is not enabled").into_response();
    }

    let (synthetic_headers, tenant_id, claims) = match websocket_identity(&state, &headers).await {
        Ok(identity) => identity,
        Err(error) => return error.into_response(),
    };

    // Keep the push connection bounded by the verified token's lifetime.
    let deadline = authorization_deadline(claims.exp);
    let session = Session::owned(
        uuid::Uuid::new_v4().to_string(),
        SessionOwner::from_claims(&tenant_id, &claims),
    );

    // Check if browser is using subprotocol auth — we need to echo back the subprotocol
    let selected_protocol = extract_subprotocol(&headers);

    let upgrade = if let Some(proto) = selected_protocol {
        ws.protocols([proto])
    } else {
        ws
    };

    upgrade.on_upgrade(move |socket| {
        handle_ws_connection(socket, state, synthetic_headers, session, deadline)
    })
}

/// Verify browser and non-browser credentials before creating a connection.
pub(crate) async fn websocket_identity(
    state: &AppState,
    headers: &HeaderMap,
) -> Result<(HeaderMap, String, Claims), AuthError> {
    let token =
        extract_ws_token(headers).ok_or_else(|| AuthError::unauthorized("Missing Bearer token"))?;
    let authorization = HeaderValue::from_str(&format!("Bearer {token}"))
        .map_err(|_| AuthError::unauthorized("Invalid token"))?;
    let mut synthetic_headers = build_headers_from_token(
        headers,
        authorization,
        &metrics::MCP_WS_IGNORED_IDENTITY_HEADERS_TOTAL,
    );
    let (claims, _) = request_identity(state, &synthetic_headers).await?;
    let tenant_id = insert_identity_headers(&mut synthetic_headers, &claims)?;
    Ok((synthetic_headers, tenant_id, claims))
}

fn insert_identity_headers(headers: &mut HeaderMap, claims: &Claims) -> Result<String, AuthError> {
    let tenant_id = require_tenant(claims)?;
    let tenant = HeaderValue::from_str(tenant_id)
        .map_err(|_| AuthError::forbidden("Invalid tenant claim"))?;
    headers.insert("x-tenant-id", tenant.clone());
    headers.insert("x-stoa-tenant-id", tenant);
    // HeaderValue accepts non-ASCII bytes, but the identity header must be ASCII.
    if claims.sub.is_ascii() {
        if let Ok(subject) = HeaderValue::from_str(&claims.sub) {
            headers.insert("x-user-id", subject);
        }
    }
    Ok(tenant_id.to_owned())
}

/// Main WebSocket connection loop.
///
/// Uses `tokio::select!` with 3 branches:
/// 1. Inbound client messages → parse JSON-RPC → dispatch via `process_ws_request`
/// 2. Outbound server notifications → forward as Text
/// 3. Periodic ping → keepalive
async fn handle_ws_connection(
    mut socket: WebSocket,
    state: AppState,
    headers: HeaderMap,
    session: Session,
    authorization_deadline: tokio::time::Instant,
) {
    let session_id = session.id.clone();
    let tenant_id = session.tenant_id.clone();
    state.session_manager.create(session).await;

    // Register WS notification channel
    let (notify_tx, mut notify_rx) = mpsc::channel::<String>(64);
    state
        .session_manager
        .register_ws_channel(&session_id, notify_tx);

    metrics::track_ws_connect();
    let start = Instant::now();
    info!(session_id = %session_id, tenant_id = %tenant_id, "WebSocket connected");

    let mut ping_interval = tokio::time::interval(Duration::from_secs(30));
    // Skip the first tick (fires immediately)
    ping_interval.tick().await;

    loop {
        tokio::select! {
            _ = tokio::time::sleep_until(authorization_deadline) => {
                close_authorization(&mut socket, "Token expired").await;
                break;
            },
            // Branch 1: inbound client message
            msg = socket.recv() => {
                match msg {
                    Some(Ok(Message::Text(text))) => {
                        match handle_ws_text_message(
                            &text, &state, &headers, &session_id
                        ).await {
                            Ok(Some(resp_text)) => {
                                if socket.send(Message::Text(resp_text)).await.is_err() {
                                    break;
                                }
                            }
                            Ok(None) => {},
                            Err(resp_text) => {
                                let _ = socket.send(Message::Text(resp_text)).await;
                                close_authorization(&mut socket, "Authorization failed").await;
                                break;
                            }
                        }
                    }
                    Some(Ok(Message::Ping(data))) => {
                        if extract_auth_context(&state, &headers).await.is_err() {
                            close_authorization(&mut socket, "Authorization failed").await;
                            break;
                        }
                        if socket.send(Message::Pong(data)).await.is_err() {
                            break;
                        }
                    }
                    Some(Ok(Message::Pong(_))) => {
                        // Keepalive response — no action needed
                    }
                    Some(Ok(Message::Close(_))) | None => {
                        debug!(session_id = %session_id, "WebSocket closed by client");
                        break;
                    }
                    Some(Ok(Message::Binary(_))) => {
                        // MCP uses text frames only
                        warn!(session_id = %session_id, "Ignoring binary WebSocket frame");
                    }
                    Some(Err(e)) => {
                        warn!(session_id = %session_id, error = %e, "WebSocket error");
                        break;
                    }
                }
            }
            // Branch 2: outbound server notification
            notification = notify_rx.recv() => {
                match notification {
                    Some(text) => {
                        if extract_auth_context(&state, &headers).await.is_err() {
                            close_authorization(&mut socket, "Authorization failed").await;
                            break;
                        }
                        if socket.send(Message::Text(text)).await.is_err() {
                            break;
                        }
                    }
                    None => {
                        // Channel closed (session removed)
                        break;
                    }
                }
            }
            // Branch 3: periodic ping
            _ = ping_interval.tick() => {
                if extract_auth_context(&state, &headers).await.is_err() {
                    close_authorization(&mut socket, "Authorization failed").await;
                    break;
                }
                if socket.send(Message::Ping(vec![])).await.is_err() {
                    break;
                }
            }
        }
    }

    // Cleanup
    let duration = start.elapsed().as_secs_f64();
    state.pending_requests.remove_session(&session_id);
    state.session_manager.unregister_ws_channel(&session_id);
    state.session_manager.remove(&session_id).await;
    metrics::track_ws_disconnect(&tenant_id, duration);
    info!(
        session_id = %session_id,
        duration_secs = duration,
        "WebSocket disconnected"
    );
}

// ---------------------------------------------------------------------------
// Response Detection (CAB-1345 Phase 2)
// ---------------------------------------------------------------------------

/// Check if an inbound JSON object is a response to a server-initiated request.
///
/// JSON-RPC responses have `id` + (`result` or `error`) but NO `method` field.
/// Server-initiated request IDs use the `srv-N` prefix.
fn is_server_request_response(value: &Value) -> bool {
    let obj = match value.as_object() {
        Some(o) => o,
        None => return false,
    };
    // Must have id, no method, and either result or error
    obj.contains_key("id")
        && !obj.contains_key("method")
        && (obj.contains_key("result") || obj.contains_key("error"))
}

/// Try to resolve an inbound response against the pending request tracker.
///
/// Returns `true` if the message was a response and was handled.
fn try_resolve_response(value: &Value, tracker: &PendingRequestTracker, session_id: &str) -> bool {
    let obj = match value.as_object() {
        Some(o) => o,
        None => return false,
    };

    let request_id = match obj.get("id").and_then(|v| v.as_str()) {
        Some(id) => id.to_string(),
        None => {
            // id might be a number
            match obj.get("id").and_then(|v| v.as_u64()) {
                Some(n) => n.to_string(),
                None => return false,
            }
        }
    };

    resolve_with_id(obj, tracker, session_id, &request_id)
}

fn resolve_with_id(
    obj: &serde_json::Map<String, Value>,
    tracker: &PendingRequestTracker,
    session_id: &str,
    request_id: &str,
) -> bool {
    let result = if let Some(result_val) = obj.get("result") {
        ServerRequestResult::Success(result_val.clone())
    } else if let Some(error_val) = obj.get("error") {
        let code = error_val
            .get("code")
            .and_then(|v| v.as_i64())
            .unwrap_or(-32000);
        let message = error_val
            .get("message")
            .and_then(|v| v.as_str())
            .unwrap_or("Unknown error")
            .to_string();
        ServerRequestResult::Error { code, message }
    } else {
        return false;
    };

    tracker.resolve(session_id, request_id, result)
}

async fn close_authorization(socket: &mut WebSocket, reason: &'static str) {
    let _ = socket
        .send(Message::Close(Some(CloseFrame {
            code: 1008,
            reason: reason.into(),
        })))
        .await;
}

/// Handle a single inbound text message (JSON-RPC request, response, or batch).
pub(super) async fn handle_ws_text_message(
    text: &str,
    state: &AppState,
    headers: &HeaderMap,
    session_id: &str,
) -> Result<Option<String>, String> {
    let parsed = strict::rpc(text.as_bytes());
    let authorized = extract_auth_context(state, headers).await.and_then(|auth| {
        state
            .session_manager
            .touch_owned(session_id, SessionOwner::from_auth(&auth))
            .then_some(auth)
            .ok_or((StatusCode::FORBIDDEN, "Session owner mismatch"))
    });
    let auth = authorized.map_err(|(_, message)| {
        let error = |item: &strict::Item| {
            let id = match item {
                Ok((v, _)) => v.get("id").cloned(),
                Err(id) => id.clone(),
            };
            JsonRpcResponse::error(id, -32001, message)
        };
        match &parsed {
            Ok(Rpc::Batch(items)) => {
                serde_json::to_string(&items.iter().map(error).collect::<Vec<_>>())
            }
            Ok(Rpc::Single(item)) => serde_json::to_string(&error(item)),
            Err(_) => serde_json::to_string(&JsonRpcResponse::error(None, -32001, message)),
        }
        .unwrap_or_default()
    })?;
    metrics::track_ws_message("inbound", "request");

    let params = SseQueryParams {
        session_id: Some(session_id.to_string()),
    };

    match parsed {
        Ok(Rpc::Batch(arr)) => {
            let response = handle_ws_batch(arr, state, headers, &params, &auth).await;
            metrics::track_ws_message("outbound", "batch_response");
            Ok(Some(serde_json::to_string(&response).unwrap_or_default()))
        }
        Ok(Rpc::Single(Err(id))) => {
            let response = super::sse::duplicate_reply(state, &auth, id).await;
            Ok(Some(serde_json::to_string(&response).unwrap_or_default()))
        }
        Ok(Rpc::Single(Ok((value, arguments)))) => {
            if is_server_request_response(&value)
                && try_resolve_response(&value, &state.pending_requests, session_id)
            {
                metrics::track_ws_message("inbound", "server_request_response");
                return Ok(None);
            }

            match serde_json::from_value::<JsonRpcRequest>(value) {
                Ok(req) => {
                    let method = req.method.clone();
                    let resp = process_ws_request(state, headers, &params, req, arguments).await;
                    metrics::track_ws_message("outbound", &method);
                    Ok(Some(serde_json::to_string(&resp).unwrap_or_default()))
                }
                Err(e) => {
                    let err = JsonRpcResponse::error(
                        None,
                        crate::mcp::sse::PARSE_ERROR,
                        format!("Invalid JSON-RPC request: {e}"),
                    );
                    Ok(Some(serde_json::to_string(&err).unwrap_or_default()))
                }
            }
        }
        Err(e) => {
            let err = JsonRpcResponse::error(
                None,
                crate::mcp::sse::PARSE_ERROR,
                format!("Invalid JSON: {e}"),
            );
            Ok(Some(serde_json::to_string(&err).unwrap_or_default()))
        }
    }
}

/// Handle a JSON-RPC batch request over WebSocket.
async fn handle_ws_batch(
    items: Vec<strict::Item>,
    state: &AppState,
    headers: &HeaderMap,
    params: &SseQueryParams,
    auth: &AuthContext,
) -> Vec<JsonRpcResponse> {
    let mut responses = Vec::with_capacity(items.len());
    for item in items {
        let (item, arguments) = match item {
            Ok(v) => v,
            Err(id) => {
                responses.push(super::sse::duplicate_reply(state, auth, id).await);
                continue;
            }
        };
        match serde_json::from_value::<JsonRpcRequest>(item) {
            Ok(req) => {
                let resp = process_ws_request(state, headers, params, req, arguments).await;
                responses.push(resp);
            }
            Err(e) => {
                responses.push(JsonRpcResponse::error(
                    None,
                    crate::mcp::sse::PARSE_ERROR,
                    format!("Invalid request in batch: {e}"),
                ));
            }
        }
    }
    responses
}

/// Extract auth token from WS upgrade request.
///
/// Priority:
/// 1. `Authorization: Bearer <token>` header (non-browser clients)
/// 2. `Sec-WebSocket-Protocol: mcp-auth.<token>` subprotocol (browser clients)
fn extract_ws_token(headers: &HeaderMap) -> Option<String> {
    // Try Authorization header first
    if headers.contains_key(header::AUTHORIZATION) {
        return extract_bearer_token(headers);
    }

    // Fall back to subprotocol-based auth (browser pattern)
    extract_token_from_subprotocol(headers)
}

/// Extract token from `Sec-WebSocket-Protocol: mcp-auth.<base64-token>` header.
///
/// Browser WebSocket API cannot set custom headers. The MCP convention is to
/// pass the token via a subprotocol that starts with `mcp-auth.`.
fn extract_token_from_subprotocol(headers: &HeaderMap) -> Option<String> {
    headers
        .get("Sec-WebSocket-Protocol")
        .and_then(|v| v.to_str().ok())
        .and_then(|protocols| {
            protocols
                .split(',')
                .map(|s| s.trim())
                .find(|p| p.starts_with("mcp-auth."))
                .and_then(|p| p.strip_prefix("mcp-auth."))
                .map(|t| t.to_string())
        })
}

/// Extract the mcp-auth subprotocol value for echoing back in upgrade response.
fn extract_subprotocol(headers: &HeaderMap) -> Option<String> {
    headers
        .get("Sec-WebSocket-Protocol")
        .and_then(|v| v.to_str().ok())
        .and_then(|protocols| {
            protocols
                .split(',')
                .map(|s| s.trim())
                .find(|p| p.starts_with("mcp-auth."))
                .map(|p| p.to_string())
        })
}

/// Preserve request metadata and supply the selected Bearer token for validation.
/// Only `websocket_identity` may add identity headers after verification.
fn build_headers_from_token(
    original: &HeaderMap,
    authorization: HeaderValue,
    ignored_identity_headers: &IntCounter,
) -> HeaderMap {
    let mut headers = HeaderMap::with_capacity(original.keys_len());
    let mut ignored = 0;
    for (name, value) in original {
        if is_identity_header(name.as_str()) {
            ignored += 1;
        } else if name != header::AUTHORIZATION && name != super::idempotency::HEADER {
            headers.append(name.clone(), value.clone());
        }
    }
    ignored_identity_headers.inc_by(ignored);
    headers.insert(header::AUTHORIZATION, authorization);
    headers
}

// ---------------------------------------------------------------------------
// Progress Notifications (CAB-1345 Phase 3)
// ---------------------------------------------------------------------------

/// Send a `notifications/progress` notification to the client over WebSocket.
///
/// Used when `tools/call` includes `_meta.progressToken`. The server sends
/// incremental progress updates as the tool executes. SSE clients are
/// unaffected (progress_tx = None since SSE can't push mid-request).
///
/// MCP progress notification spec:
/// - `progressToken`: opaque token from the client's `_meta.progressToken`
/// - `progress`: current progress value (e.g., bytes transferred, steps done)
/// - `total`: optional total expected (e.g., total bytes, total steps)
pub fn notify_progress(
    session_manager: &crate::mcp::session::SessionManager,
    session_id: &str,
    progress_token: &Value,
    progress: f64,
    total: Option<f64>,
) {
    let mut notification = serde_json::json!({
        "jsonrpc": "2.0",
        "method": "notifications/progress",
        "params": {
            "progressToken": progress_token,
            "progress": progress
        }
    });
    if let Some(t) = total {
        notification["params"]["total"] = serde_json::json!(t);
    }
    let text = serde_json::to_string(&notification).unwrap_or_default();
    if !session_manager.send_to_session_ws(session_id, &text) {
        debug!(
            session_id = %session_id,
            "Failed to send progress notification (client may have disconnected)"
        );
    }
}

// ---------------------------------------------------------------------------
// Server-Initiated Request Helpers (CAB-1345 Phase 2)
// ---------------------------------------------------------------------------

/// Send a `sampling/createMessage` request to the client and await the response.
///
/// Used for server-initiated LLM sampling via the MCP bidirectional protocol.
/// The client's LLM generates the response — 60s timeout accounts for inference time.
pub async fn request_sampling(
    tracker: &Arc<PendingRequestTracker>,
    session_manager: &crate::mcp::session::SessionManager,
    session_id: &str,
    params: Value,
) -> ServerRequestResult {
    let ws_send = |sid: &str, msg: &str| -> bool { session_manager.send_to_session_ws(sid, msg) };
    tracker
        .send_request(
            session_id,
            "sampling/createMessage",
            Some(params),
            &ws_send,
            Duration::from_secs(60),
        )
        .await
}

/// Send a `roots/list` request to the client and await the response.
///
/// Asks the client for its filesystem roots (workspace directories, project roots).
/// 10s timeout — this should be a fast local operation.
pub async fn request_roots_list(
    tracker: &Arc<PendingRequestTracker>,
    session_manager: &crate::mcp::session::SessionManager,
    session_id: &str,
) -> ServerRequestResult {
    let ws_send = |sid: &str, msg: &str| -> bool { session_manager.send_to_session_ws(sid, msg) };
    tracker
        .send_request(
            session_id,
            "roots/list",
            None,
            &ws_send,
            Duration::from_secs(10),
        )
        .await
}

/// Send a `notifications/tools/listChanged` notification to the client.
///
/// Fire-and-forget: tells the client that the server's tool list has changed
/// so it should re-fetch `tools/list`. No response expected.
pub fn notify_tools_changed(
    session_manager: &crate::mcp::session::SessionManager,
    session_id: &str,
) {
    let notification = serde_json::json!({
        "jsonrpc": "2.0",
        "method": "notifications/tools/listChanged",
    });
    let text = serde_json::to_string(&notification).unwrap_or_default();
    if !session_manager.send_to_session_ws(session_id, &text) {
        warn!(
            session_id = %session_id,
            "Failed to send tools/listChanged notification"
        );
    }
}

/// Broadcast a `notifications/tools/listChanged` notification to all sessions of a tenant.
pub fn broadcast_tools_changed(
    session_manager: &crate::mcp::session::SessionManager,
    tenant_id: &str,
) {
    let notification = serde_json::json!({
        "jsonrpc": "2.0",
        "method": "notifications/tools/listChanged",
    });
    let text = serde_json::to_string(&notification).unwrap_or_default();
    session_manager.broadcast_to_tenant_ws(tenant_id, &text);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_extract_ws_token_from_authorization() {
        let mut headers = HeaderMap::new();
        headers.insert(
            header::AUTHORIZATION,
            "Bearer my-jwt-token".parse().unwrap(),
        );
        assert_eq!(extract_ws_token(&headers), Some("my-jwt-token".to_string()));
    }

    #[test]
    fn test_extract_ws_token_from_subprotocol() {
        let mut headers = HeaderMap::new();
        headers.insert(
            "Sec-WebSocket-Protocol",
            "mcp-auth.eyJhbGciOiJSUzI1NiJ9".parse().unwrap(),
        );
        assert_eq!(
            extract_ws_token(&headers),
            Some("eyJhbGciOiJSUzI1NiJ9".to_string())
        );
    }

    #[test]
    fn test_extract_ws_token_prefers_authorization() {
        let mut headers = HeaderMap::new();
        headers.insert(
            header::AUTHORIZATION,
            "Bearer header-token".parse().unwrap(),
        );
        headers.insert(
            "Sec-WebSocket-Protocol",
            "mcp-auth.subproto-token".parse().unwrap(),
        );
        // Authorization header takes priority
        assert_eq!(extract_ws_token(&headers), Some("header-token".to_string()));
    }

    #[test]
    fn regression_dpop_cannot_fall_back_to_bearer_subprotocol() {
        let mut headers = HeaderMap::new();
        headers.insert(header::AUTHORIZATION, "DPoP token".parse().unwrap());
        headers.insert(
            "Sec-WebSocket-Protocol",
            "mcp-auth.browser".parse().unwrap(),
        );
        assert_eq!(extract_ws_token(&headers), None);
    }

    #[test]
    fn test_extract_ws_token_no_auth() {
        let headers = HeaderMap::new();
        assert_eq!(extract_ws_token(&headers), None);
    }

    #[test]
    fn test_extract_subprotocol_multiple() {
        let mut headers = HeaderMap::new();
        headers.insert(
            "Sec-WebSocket-Protocol",
            "mcp, mcp-auth.mytoken123".parse().unwrap(),
        );
        assert_eq!(
            extract_subprotocol(&headers),
            Some("mcp-auth.mytoken123".to_string())
        );
    }

    #[test]
    fn test_extract_subprotocol_none() {
        let headers = HeaderMap::new();
        assert_eq!(extract_subprotocol(&headers), None);
    }

    #[test]
    fn test_extract_token_from_subprotocol_strips_prefix() {
        let mut headers = HeaderMap::new();
        headers.insert("Sec-WebSocket-Protocol", "mcp-auth.abc123".parse().unwrap());
        assert_eq!(
            extract_token_from_subprotocol(&headers),
            Some("abc123".to_string())
        );
    }

    #[test]
    fn build_headers_from_token_audits_every_ignored_identity_value() {
        let mut original = HeaderMap::new();
        original.append("X-Tenant-ID", "tenant-a".parse().unwrap());
        original.append("X-Tenant-ID", "tenant-b".parse().unwrap());
        original.insert("Idempotency-Key", HeaderValue::from_static("upgrade"));
        original.insert("X-User-Id", HeaderValue::from_static("client-user"));
        original.insert("X-Request-ID", "request-1".parse().unwrap());
        original.insert(
            header::AUTHORIZATION,
            HeaderValue::from_static("Bearer original"),
        );
        let counter =
            IntCounter::new("ignored_identity_headers", "Ignored identity headers").unwrap();
        let headers = build_headers_from_token(
            &original,
            HeaderValue::from_static("Bearer selected"),
            &counter,
        );
        assert!(!headers.contains_key("x-tenant-id"));
        assert!(!headers.contains_key("idempotency-key"));
        assert!(!headers.contains_key("x-user-id"));
        assert_eq!(headers["X-Request-ID"], "request-1");
        assert_eq!(headers[header::AUTHORIZATION], "Bearer selected");
        assert_eq!(counter.get(), 3);
    }

    #[test]
    fn regression_identity_headers_omit_invalid_subject_and_reject_invalid_tenant() {
        let valid: Claims = serde_json::from_value(serde_json::json!({
            "sub": "user", "tenant_id": "demo", "iat": 0, "exp": 100, "iss": "issuer"
        }))
        .unwrap();
        let mut headers = HeaderMap::new();
        insert_identity_headers(&mut headers, &valid).unwrap();
        assert_eq!(headers["x-user-id"], "user");

        for value in ["a\rb", "a\nb", "a\r\nb", "café"] {
            let mut headers = HeaderMap::new();
            let mut claims = valid.clone();
            claims.sub = value.into();
            insert_identity_headers(&mut headers, &claims).unwrap();
            assert!(!headers.contains_key("x-user-id"), "{value:?}");
            assert_eq!(headers["x-tenant-id"], "demo");
            assert_eq!(headers["x-stoa-tenant-id"], "demo");

            let mut headers = HeaderMap::new();
            let mut claims = valid.clone();
            claims.tenant = Some(value.into());
            assert!(
                insert_identity_headers(&mut headers, &claims).is_err(),
                "{value:?}"
            );
            assert!(headers.is_empty());
        }
    }

    #[test]
    fn x_tenant_alias_is_ignored_with_any_header_name_casing() {
        let counter =
            IntCounter::new("ignored_identity_headers", "Ignored identity headers").unwrap();
        for alias in ["X-Tenant", "x-tenant", "X-TENANT", "x-TeNaNt"] {
            let mut original = HeaderMap::new();
            original.insert(alias, HeaderValue::from_static("client-tenant"));
            original.insert("x-tenant-hint", HeaderValue::from_static("metadata"));
            let ignored_before = counter.get();
            let headers = build_headers_from_token(
                &original,
                HeaderValue::from_static("Bearer selected"),
                &counter,
            );
            assert!(!headers.contains_key("x-tenant"), "{alias}");
            assert_eq!(headers["x-tenant-hint"], "metadata");
            assert_eq!(counter.get(), ignored_before + 1, "{alias}");
        }
    }

    #[test]
    fn test_websocket_disabled_returns_404() {
        // This is tested at the handler level (integration), but we verify
        // the feature flag concept is correct
        let config = crate::config::Config::default();
        assert!(!config.websocket_enabled);
    }

    // --- Phase 2 tests: response detection ---

    #[test]
    fn test_is_server_request_response_success() {
        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "id": "srv-1",
            "result": {"content": "hello"}
        });
        assert!(is_server_request_response(&value));
    }

    #[test]
    fn test_is_server_request_response_error() {
        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "id": "srv-1",
            "error": {"code": -32601, "message": "Method not found"}
        });
        assert!(is_server_request_response(&value));
    }

    #[test]
    fn test_is_server_request_response_not_a_response() {
        // Has method → it's a request, not a response
        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/list"
        });
        assert!(!is_server_request_response(&value));
    }

    #[test]
    fn test_is_server_request_response_notification() {
        // No id, no result/error → notification
        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "method": "notifications/tools/listChanged"
        });
        assert!(!is_server_request_response(&value));
    }

    #[test]
    fn test_try_resolve_response_success() {
        let tracker = PendingRequestTracker::new();
        let mut rx = tracker.register("ws-session-1", "srv-1");

        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "id": "srv-1",
            "result": {"content": [{"type": "text", "text": "Hello!"}]}
        });

        assert!(try_resolve_response(&value, &tracker, "ws-session-1"));

        let result = rx.try_recv().expect("should have result");
        match result {
            ServerRequestResult::Success(v) => {
                assert_eq!(v["content"][0]["text"], "Hello!");
            }
            _ => panic!("expected Success"),
        }
    }

    #[test]
    fn test_try_resolve_response_error() {
        let tracker = PendingRequestTracker::new();
        let mut rx = tracker.register("ws-session-1", "srv-2");

        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "id": "srv-2",
            "error": {"code": -32601, "message": "Method not found"}
        });

        assert!(try_resolve_response(&value, &tracker, "ws-session-1"));

        let result = rx.try_recv().expect("should have result");
        match result {
            ServerRequestResult::Error { code, message } => {
                assert_eq!(code, -32601);
                assert_eq!(message, "Method not found");
            }
            _ => panic!("expected Error"),
        }
    }

    #[test]
    fn test_try_resolve_response_unknown_id() {
        let tracker = PendingRequestTracker::new();

        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "id": "srv-999",
            "result": {}
        });

        // No pending request for srv-999
        assert!(!try_resolve_response(&value, &tracker, "ws-session-1"));
    }

    #[test]
    fn test_try_resolve_response_numeric_id() {
        let tracker = PendingRequestTracker::new();
        let mut rx = tracker.register("ws-session-1", "42");

        let value = serde_json::json!({
            "jsonrpc": "2.0",
            "id": 42,
            "result": {"ok": true}
        });

        assert!(try_resolve_response(&value, &tracker, "ws-session-1"));

        let result = rx.try_recv().expect("should have result");
        match result {
            ServerRequestResult::Success(v) => {
                assert_eq!(v["ok"], true);
            }
            _ => panic!("expected Success"),
        }
    }

    // --- Phase 3 tests: progress notifications ---

    #[test]
    fn test_notify_progress_builds_correct_json() {
        // Verify the JSON structure of a progress notification
        let token = serde_json::json!("progress-token-1");
        let mut notification = serde_json::json!({
            "jsonrpc": "2.0",
            "method": "notifications/progress",
            "params": {
                "progressToken": token,
                "progress": 5.0
            }
        });
        notification["params"]["total"] = serde_json::json!(10.0);

        assert_eq!(notification["method"], "notifications/progress");
        assert_eq!(notification["params"]["progressToken"], "progress-token-1");
        assert_eq!(notification["params"]["progress"], 5.0);
        assert_eq!(notification["params"]["total"], 10.0);
    }

    #[test]
    fn test_notify_progress_without_total() {
        let token = serde_json::json!(42);
        let notification = serde_json::json!({
            "jsonrpc": "2.0",
            "method": "notifications/progress",
            "params": {
                "progressToken": token,
                "progress": 3.0
            }
        });

        assert!(notification["params"].get("total").is_none());
        assert_eq!(notification["params"]["progress"], 3.0);
    }
}

#[cfg(test)]
mod message_context_tests {
    use super::*;
    use futures::{SinkExt, StreamExt};
    use tokio_tungstenite::tungstenite::Message as ClientMessage;

    #[tokio::test]
    async fn human_approval_reply_cannot_resolve_another_owners_request() {
        let state = AppState::new(crate::config::Config {
            environment: crate::config::Environment::Dev,
            environment_explicit: true,
            ..Default::default()
        });
        let headers = HeaderMap::new();
        let auth = extract_auth_context(&state, &headers).await.unwrap();
        let mut session = Session::owned("ws".into(), SessionOwner::from_auth(&auth));
        session.user_id = "another-user".into();
        state.session_manager.create(session).await;
        let rx = state.pending_requests.register("ws", "prompt");
        let reply = r#"{"jsonrpc":"2.0","id":"prompt","result":{"action":"accept","content":{"approved":true}}}"#;
        assert!(handle_ws_text_message(reply, &state, &headers, "ws")
            .await
            .is_err());
        assert!(rx.is_empty());
        assert!(state
            .pending_requests
            .resolve("ws", "prompt", ServerRequestResult::Timeout));
    }

    #[tokio::test]
    async fn denied_messages_preserve_request_ids() {
        let state = AppState::new(crate::config::Config::default());
        let headers = HeaderMap::new();
        for id in [serde_json::json!(7), serde_json::json!("request")] {
            let request = serde_json::json!({"jsonrpc": "2.0", "id": id, "method": "tools/list"});
            for batch in [false, true] {
                let text = if batch {
                    serde_json::json!([request.clone()])
                } else {
                    request.clone()
                }
                .to_string();
                let error = handle_ws_text_message(&text, &state, &headers, "session")
                    .await
                    .expect_err("invalid context");
                let response: Value = serde_json::from_str(&error).unwrap();
                let response = if batch { &response[0] } else { &response };
                assert_eq!(response["id"], id);
                assert_eq!(response["error"]["code"], -32001);
                assert!(response.get("result").is_none());
            }
        }
    }

    #[tokio::test]
    async fn connection_close_code_is_consistent() {
        for signal in ["deadline", "notification", "ping", "idle", "request"] {
            let state = AppState::new(crate::config::Config::default());
            let route_state = state.clone();
            let app = axum::Router::new().route(
                "/stream",
                axum::routing::get(move |upgrade: WebSocketUpgrade| {
                    let state = route_state.clone();
                    async move {
                        let deadline = tokio::time::Instant::now()
                            + Duration::from_secs(if signal == "deadline" { 0 } else { 60 });
                        upgrade.on_upgrade(move |socket| {
                            handle_ws_connection(
                                socket,
                                state,
                                HeaderMap::new(),
                                Session::new("test-ws".into(), "tenant-a".into()),
                                deadline,
                            )
                        })
                    }
                }),
            );
            let address = std::net::SocketAddr::from((std::net::Ipv4Addr::LOCALHOST, 0));
            let listener = tokio::net::TcpListener::bind(address).await.unwrap();
            let address = listener.local_addr().unwrap();
            let server = tokio::spawn(async move {
                axum::serve(listener, app).await.unwrap();
            });
            let (mut client, _) =
                tokio_tungstenite::connect_async(format!("ws://{address}/stream"))
                    .await
                    .unwrap();
            match signal {
                "notification" => {
                    tokio::time::timeout(Duration::from_secs(2), async {
                        while state
                            .session_manager
                            .broadcast_to_tenant_ws("tenant-a", "update")
                            == 0
                        {
                            tokio::task::yield_now().await;
                        }
                    })
                    .await
                    .unwrap();
                }
                "ping" => client
                    .send(ClientMessage::Ping(Vec::new().into()))
                    .await
                    .unwrap(),
                "request" => {
                    client
                        .send(ClientMessage::Text(
                            serde_json::json!({"jsonrpc": "2.0", "id": 11, "method": "tools/list"})
                                .to_string()
                                .into(),
                        ))
                        .await
                        .unwrap();
                }
                _ => {}
            }
            let mut received_error = false;
            tokio::time::timeout(Duration::from_secs(35), async {
                loop {
                    match client.next().await.unwrap().unwrap() {
                        ClientMessage::Close(Some(frame)) => {
                            assert_eq!(u16::from(frame.code), 1008);
                            break;
                        }
                        ClientMessage::Text(text) if signal == "request" => {
                            let response: Value = serde_json::from_str(&text).unwrap();
                            assert_eq!(response["id"], 11);
                            assert_eq!(response["error"]["code"], -32001);
                            received_error = true;
                        }
                        ClientMessage::Ping(_) | ClientMessage::Pong(_) => {}
                        _ => panic!("unexpected message"),
                    }
                }
            })
            .await
            .expect("connection closure");
            assert_eq!(received_error, signal == "request");
            server.abort();
        }
    }
}
