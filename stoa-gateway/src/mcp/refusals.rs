// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

//! Decision records for requests refused before the tool pipeline: failed
//! authentication and exhausted consumer quota.
//!
//! The pipeline records its own decisions and never sees these requests, so each
//! request gets one record at most. A refusal already protects the backend: when its
//! record is over budget or cannot be written, the caller still gets the original
//! 401, 403 or 429 and `stoa_decision_journal_skipped_total` counts the omission.

use std::{io::ErrorKind, time::Duration};

use axum::{
    body::{to_bytes, Body},
    http::{Method, Request},
    response::Response,
};
use serde_json::json;

use super::handlers::{
    verified_tool_auth_context, AuthContext, InvokeMessage, ToolsCallRequest, DECISION_HEADER,
};
use crate::audit::decision_journal::{bounded, DecisionJournal, DecisionRecord};
use crate::audit::AuditDecision;
use crate::auth::middleware::AuthenticatedUser;
use crate::metrics::DECISION_JOURNAL_SKIPPED_TOTAL;
use crate::quota::{self, QuotaError};
use crate::state::AppState;

/// REST routes that execute a tool. Refusals on other REST routes are not tool decisions.
pub(crate) fn is_tool_call(path: &str) -> bool {
    matches!(path, "/mcp/tools/call" | "/mcp/v1/tools/invoke")
}

/// Journal code for an authentication message returned to the caller.
pub(crate) fn auth_reason(message: &str) -> &'static str {
    match message {
        "A tenant claim is required" => "tenant_required",
        "A subject claim is required" => "subject_required",
        "Tenant validation failed" => "tenant_validation_failed",
        "Authentication required" => "authentication_required",
        "JWT authentication is unavailable" => "authentication_unavailable",
        _ => "invalid_token",
    }
}

#[derive(Clone, Copy)]
pub(super) enum InputRefusal {
    Duplicate,
    TypeMismatch,
}

impl InputRefusal {
    pub(super) fn reason(self) -> &'static str {
        match self {
            Self::Duplicate => "duplicate_json_key",
            Self::TypeMismatch => "argument_type_mismatch",
        }
    }
    pub(super) fn response(self) -> Response {
        use axum::response::IntoResponse;
        let mut response = (
            axum::http::StatusCode::BAD_REQUEST,
            axum::Json(json!({"reason":self.reason()})),
        )
            .into_response();
        response.extensions_mut().insert(self);
        response
    }
}

pub(super) async fn mismatch(
    state: &AppState,
    auth: &AuthContext,
    tool: &str,
    arguments: &super::strict::ToolArguments,
) -> Response {
    let refusal = InputRefusal::TypeMismatch;
    target_denial(
        state,
        auth,
        tool,
        arguments,
        refusal.reason(),
        refusal.response(),
    )
    .await
}

pub(super) async fn binding_denied(
    state: &AppState,
    auth: &AuthContext,
    tool: &str,
    arguments: &super::strict::ToolArguments,
) {
    use axum::response::IntoResponse;
    target_denial(
        state,
        auth,
        tool,
        arguments,
        "authorization_details_mismatch",
        axum::http::StatusCode::FORBIDDEN.into_response(),
    )
    .await;
}

/// A2A and fallback targets have their own admissions outside the main
/// handler. Record the canonical target and the effective arguments.
async fn target_denial(
    state: &AppState,
    auth: &AuthContext,
    tool: &str,
    arguments: &super::strict::ToolArguments,
    reason: &'static str,
    response: Response,
) -> Response {
    let call = ToolsCallRequest {
        name: tool.to_owned(),
        arguments: arguments.clone(),
    };
    match budgeted_journal(state, Some(auth), true) {
        Some(journal) => append(journal, reason, Some(auth), Some(call), response).await,
        None => response,
    }
}

pub(super) async fn duplicate(state: &AppState, auth: &AuthContext) -> Response {
    let refusal = InputRefusal::Duplicate;
    let response = refusal.response();
    match budgeted_journal(state, Some(auth), true) {
        Some(journal) => append(journal, refusal.reason(), Some(auth), None, response).await,
        None => response,
    }
}

/// A refused batch has a reliable tool only for one unambiguous call.
pub(super) fn rpc_tool_call(batch: &[super::strict::Item]) -> Option<ToolsCallRequest> {
    let mut calls = batch.iter().filter_map(|item| {
        let Ok((request, arguments)) = item else {
            return Some(ToolsCallRequest::default());
        };
        let params = (request["method"] == "tools/call").then(|| &request["params"])?;
        Some(ToolsCallRequest {
            name: params["name"].as_str().unwrap_or_default().to_owned(),
            arguments: arguments.clone(),
        })
    });
    let first = calls.next()?;
    Some(if calls.next().is_some() {
        ToolsCallRequest::default()
    } else {
        first
    })
}

/// Read the tool call from a refused REST request, with the types of the route handlers
/// so that the record names the tool they would run. Only budgeted refusals get here, and
/// the size and time limits keep an unauthenticated caller from holding the connection.
async fn rest_tool_call(path: &str, body: Body) -> Option<ToolsCallRequest> {
    let read = tokio::time::timeout(Duration::from_secs(1), to_bytes(body, 64 * 1024));
    let body = read.await.ok()?.ok()?;
    parse_rest_call(path, &body)
}

pub(crate) fn parse_rest_call(path: &str, body: &[u8]) -> Option<ToolsCallRequest> {
    if path == "/mcp/tools/call" {
        let (call, tree) = super::strict::rest::<super::handlers::WireCall>(body).ok()??;
        return Some(ToolsCallRequest {
            name: call.name,
            arguments: tree.arguments(call.arguments)?,
        });
    }
    match super::strict::rest(body).ok()?? {
        (InvokeMessage::Call(call), tree) => Some(ToolsCallRequest {
            name: call.tool,
            arguments: tree.arguments(call.arguments)?,
        }),
        (InvokeMessage::Reply { .. }, _) => None,
    }
}

/// Verified callers have their own budget. Refused logins share one for tool calls and
/// one for everything else, so routine handshake challenges cannot displace tool calls.
fn budgeted_journal<'a>(
    state: &'a AppState,
    caller: Option<&AuthContext>,
    tool_call: bool,
) -> Option<&'a std::sync::Arc<DecisionJournal>> {
    let journal = state.decision_journal.as_ref()?;
    let key = match caller {
        Some(auth) => format!("user {} {:?}", auth.tenant_id, auth.user_id),
        None if tool_call => "anonymous tool call".into(),
        None => "anonymous".into(),
    };
    let admitted = journal.admit_refusal(&key);
    if !admitted {
        DECISION_JOURNAL_SKIPPED_TOTAL
            .with_label_values(&["budget"])
            .inc();
    }
    admitted.then_some(journal)
}

/// Write one denial and return its identifier in the response header. `caller` must be
/// authenticated: identity from a refused token stays out of the record.
async fn append(
    journal: &std::sync::Arc<DecisionJournal>,
    reason: &str,
    caller: Option<&AuthContext>,
    call: Option<ToolsCallRequest>,
    mut response: Response,
) -> Response {
    let decision_id = uuid::Uuid::new_v4();
    let (tool, arguments) = call.map_or_else(Default::default, |c| (c.name, c.arguments));
    let written = async {
        let record = DecisionRecord {
            schema_version: 2,
            decision_id,
            occurred_at: chrono::Utc::now(),
            outcome: AuditDecision::Deny,
            reason: Some(reason.to_owned()),
            tenant_id: caller.map_or_else(String::new, |a| a.tenant_id.clone()),
            user: caller.and_then(|a| a.user_id.clone()).unwrap_or_default(),
            client: caller.map_or_else(String::new, |a| a.consumer_id.clone()),
            delegation_chain: caller.map_or_else(Vec::new, AuthContext::delegation_chain),
            tool: bounded(&tool),
            args_sha256: arguments.digest()?,
            policy_version: None,
        };
        journal.append_refusal(record).await
    };
    match written.await {
        Ok(()) => {
            let id = decision_id.to_string().parse().expect("UUID header");
            response.headers_mut().insert(DECISION_HEADER, id);
        }
        Err(error) => {
            tracing::error!(%error, reason, "Failed to persist MCP refusal");
            let skipped = match error.kind() {
                ErrorKind::QuotaExceeded | ErrorKind::StorageFull => "capacity",
                _ => "write_failed",
            };
            DECISION_JOURNAL_SKIPPED_TOTAL
                .with_label_values(&[skipped])
                .inc();
        }
    }
    response
}

/// Record an authentication refusal. `call` is `None` when the request is not a tool
/// call, and has an empty name when the tool is unknown.
pub(crate) async fn auth(
    state: &AppState,
    message: &str,
    call: Option<ToolsCallRequest>,
    response: Response,
) -> Response {
    match budgeted_journal(state, None, call.is_some()) {
        Some(journal) => append(journal, auth_reason(message), None, call, response).await,
        None => response,
    }
}

/// Record a client certificate refused before the transport saw the request. The body is
/// gone with the request, so the tool is unknown.
pub(crate) async fn certificate(
    state: &AppState,
    method: &Method,
    path: &str,
    response: Response,
) -> Response {
    if method != Method::POST {
        return response;
    }
    let call = is_tool_call(path).then(ToolsCallRequest::default);
    if call.is_none() && !matches!(path, "/mcp" | "/mcp/sse") {
        return response;
    }
    match budgeted_journal(state, None, call.is_some()) {
        Some(journal) => append(journal, "client_certificate_refused", None, call, response).await,
        None => response,
    }
}

/// Record a refusal made by a REST middleware, before the body was read.
pub(crate) async fn http(
    state: &AppState,
    reason: &str,
    user: Option<&AuthenticatedUser>,
    request: Request<Body>,
    response: Response,
) -> Response {
    if !is_tool_call(request.uri().path()) {
        return response;
    }
    // The handler has not run yet. Without its checks, an unaccepted delegation would
    // look verified, so such a caller stays unnamed.
    let caller = user.and_then(|u| verified_tool_auth_context(state, u.clone()).ok());
    match budgeted_journal(state, caller.as_ref(), true) {
        Some(journal) => {
            let (parts, body) = request.into_parts();
            let call = rest_tool_call(parts.uri.path(), body).await;
            append(journal, reason, caller.as_ref(), call, response).await
        }
        None => response,
    }
}

fn quota_response(
    state: &AppState,
    consumer_id: &str,
    error: &QuotaError,
) -> (&'static str, Response) {
    let mut response = quota::quota_error_response(error);
    let reason = match error {
        QuotaError::RateLimit { .. } => {
            let info = state.consumer_rate_limiter.get_rate_limit_info(consumer_id);
            quota::add_rate_limit_headers(&mut response, &info);
            "quota_rate_exceeded"
        }
        QuotaError::DailyQuota { .. } => "quota_daily_exceeded",
        QuotaError::MonthlyQuota { .. } => "quota_monthly_exceeded",
    };
    (reason, response)
}

/// Refuse a REST request over its consumer quota.
pub(crate) async fn quota_http(
    state: &AppState,
    consumer_id: &str,
    error: &QuotaError,
    request: Request<Body>,
) -> Response {
    let (reason, response) = quota_response(state, consumer_id, error);
    let user = request.extensions().get::<AuthenticatedUser>().cloned();
    http(state, reason, user.as_ref(), request, response).await
}

/// Charge one JSON-RPC `tools/call` to the authenticated caller, with the key and
/// counters of the REST middleware. Returns the refusal when the quota is exhausted.
///
/// Only `tools/call` is charged. Handshake, notifications and catalogue methods are
/// answered by the gateway itself, and clients send them without being asked to.
/// Batch entries and WebSocket messages all come through here one by one.
pub(super) async fn charge_rpc_call(
    state: &AppState,
    auth: &AuthContext,
    call: &ToolsCallRequest,
) -> Option<Response> {
    if !state.config.quota_enforcement_enabled {
        return None;
    }
    let consumer_id = auth.user_id.as_deref()?;
    let error = quota::admit_request(state, consumer_id).err()?;
    let (reason, response) = quota_response(state, consumer_id, &error);
    Some(match budgeted_journal(state, Some(auth), true) {
        Some(journal) => append(journal, reason, Some(auth), Some(call.clone()), response).await,
        None => response,
    })
}
