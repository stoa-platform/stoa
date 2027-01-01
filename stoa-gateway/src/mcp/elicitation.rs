//! MCP Elicitation Support (MCP 2025-03-26)
//!
//! Server-initiated prompts for user input during tool execution.
//! Enables tools to request additional information from users when needed.
//!
//! # Protocol Flow
//!
//! 1. Server sends `elicitation/create` with message and schema
//! 2. Client shows prompt to user
//! 3. User responds (accept with data) or declines
//! 4. Client posts its JSON-RPC result to the advertised response URI
//! 5. Tool execution continues with user's input
//!
//! # Example
//!
//! ```json
//! // Server → Client
//! {
//!   "jsonrpc": "2.0",
//!   "method": "elicitation/create",
//!   "params": {
//!     "message": "Which environment should we deploy to?",
//!     "requestedSchema": {
//!       "type": "object",
//!       "properties": {
//!         "environment": {
//!           "type": "string",
//!           "enum": ["dev", "staging", "prod"]
//!         }
//!       },
//!       "required": ["environment"]
//!     }
//!   },
//!   "id": "elicit-1"
//! }
//!
//! // Client → Server
//! {
//!   "jsonrpc": "2.0",
//!   "result": {
//!     "action": "accept",
//!     "content": { "environment": "staging" }
//!   },
//!   "id": "elicit-1"
//! }
//! ```

use super::handlers::AuthContext;
use super::pending_requests::{PendingRequestTracker, ServerRequestResult};
use super::session::SessionOwner;
use crate::state::AppState;
use crate::uac::Action;
use axum::http::HeaderMap;
use base64::prelude::{Engine, BASE64_URL_SAFE_NO_PAD};
use serde::{Deserialize, Serialize};
use serde_json::json;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::time::Duration;
use uuid::Uuid;

/// Elicitation request sent from server to client
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ElicitationRequest {
    /// Unique ID for this elicitation request
    pub id: String,

    /// Human-readable message explaining what input is needed
    pub message: String,

    /// JSON Schema describing the expected response structure
    pub requested_schema: Value,

    /// Optional title for the prompt dialog
    #[serde(skip_serializing_if = "Option::is_none")]
    pub title: Option<String>,

    /// Optional hint about urgency/importance
    #[serde(skip_serializing_if = "Option::is_none")]
    pub priority: Option<ElicitationPriority>,
}

impl ElicitationRequest {
    /// Create a new elicitation request
    pub fn new(message: impl Into<String>, schema: Value) -> Self {
        Self {
            id: Uuid::new_v4().to_string(),
            message: message.into(),
            requested_schema: schema,
            title: None,
            priority: None,
        }
    }

    /// Add a title to the request
    pub fn with_title(mut self, title: impl Into<String>) -> Self {
        self.title = Some(title.into());
        self
    }

    /// Set priority
    pub fn with_priority(mut self, priority: ElicitationPriority) -> Self {
        self.priority = Some(priority);
        self
    }
}

/// Priority hint for elicitation requests
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ElicitationPriority {
    /// Low priority - can be deferred
    Low,
    /// Normal priority (default)
    #[default]
    Normal,
    /// High priority - needs attention soon
    High,
    /// Critical - blocking operation
    Critical,
}

/// User's response to an elicitation request
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ElicitationResponse {
    /// The action taken by the user
    pub action: ElicitationAction,

    /// Response content (present when action is Accept)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content: Option<Value>,

    /// Optional reason for declining
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

impl ElicitationResponse {
    /// Create an accept response with content
    pub fn accept(content: Value) -> Self {
        Self {
            action: ElicitationAction::Accept,
            content: Some(content),
            reason: None,
        }
    }

    /// Create a decline response
    pub fn decline(reason: Option<String>) -> Self {
        Self {
            action: ElicitationAction::Decline,
            content: None,
            reason,
        }
    }
}

/// Action taken by user on elicitation
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ElicitationAction {
    /// User accepted and provided data
    Accept,
    /// User declined the request
    Decline,
    Cancel,
}

/// Pending elicitation stored in session
#[derive(Debug, Clone)]
pub struct PendingElicitation {
    /// The original request
    pub request: ElicitationRequest,
    /// Timestamp when created
    pub created_at: chrono::DateTime<chrono::Utc>,
}

impl PendingElicitation {
    /// Create a new pending elicitation
    pub fn new(request: ElicitationRequest) -> Self {
        Self {
            request,
            created_at: chrono::Utc::now(),
        }
    }
}

/// A single-use capability. Only an affirmative reply to a live prompt can create it.
pub struct HumanApproval(());

// Bind HTTP replies to the initiating principal without logging claims in tracker keys.
pub(super) fn correlation(
    state: &AppState,
    headers: &HeaderMap,
    auth: &AuthContext,
    nonce: &str,
) -> Option<(String, String)> {
    let id = headers.get("mcp-session-id")?.to_str().ok()?;
    // A missing authorized party maps to the metering fallback, not an identity.
    if auth.consumer_id.trim().is_empty()
        || auth.consumer_id == "unknown"
        || !state
            .session_manager
            .touch_owned(id, SessionOwner::from_auth(auth))
    {
        return None;
    }
    let identity = json!([auth.tenant_id, auth.user_id, auth.consumer_id, nonce]);
    let key = BASE64_URL_SAFE_NO_PAD.encode(Sha256::digest(identity.to_string()));
    Some((id.to_owned(), key))
}

// Drop also runs when the HTTP call is cancelled while waiting for the user.
struct Pending<'a>(&'a PendingRequestTracker, &'a str, &'a str);

impl Drop for Pending<'_> {
    fn drop(&mut self) {
        self.0.resolve(self.1, self.2, ServerRequestResult::Timeout);
    }
}

fn approval_message(tool: &str, action: Action, arguments: &impl Serialize) -> String {
    // Limit serialization itself so large inputs never become large prompts.
    let mut buffer = [0; 320];
    let mut output = std::io::Cursor::new(&mut buffer[..]);
    let truncated = serde_json::to_writer(&mut output, arguments).is_err();
    let len = output.position() as usize;
    let summary = String::from_utf8_lossy(&buffer[..len]);
    let suffix = if truncated { "…" } else { "" };
    let tool = &tool[..tool.floor_char_boundary(96)];
    let mut message = format!("Approve {tool} (UAC {action}) with arguments {summary}{suffix}?");
    message.retain(|c| !c.is_control() && !matches!(c, '\u{2028}' | '\u{2029}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}'));
    message
}

pub(super) async fn request_approval(
    state: &AppState,
    headers: &HeaderMap,
    auth: &AuthContext,
    tool: &str,
    action: Action,
    arguments: &super::strict::ToolArguments,
) -> Option<HumanApproval> {
    let schema = json!({
        "type":"object", "properties":{"approved":{"type":"boolean"}}, "required":["approved"]
    });
    let prompt = ElicitationRequest::new(approval_message(tool, action, arguments), schema);
    let (id, key) = correlation(state, headers, auth, &prompt.id)?;
    let tracker = &state.pending_requests;
    let rx = tracker.register(&id, &key);
    let _pending = Pending(tracker, &id, &key);
    let sessions = &state.session_manager;
    let mut message = json!({"jsonrpc":"2.0", "id":key, "method":"elicitation/create",
        "params":{"message":prompt.message, "requestedSchema":prompt.requested_schema}});
    // WebSocket replies resolve directly on the same connection. For SSE, only
    // the authenticated reply handler can reconstruct the tracker key.
    if !sessions.send_to_session_ws(&id, &message.to_string()) {
        message["id"] = Value::String(prompt.id);
        message["params"]["_meta"] = json!({"stoa/responseUri":"/mcp/v1/tools/invoke"});
        if !sessions.send_to_session(&id, "message", &message.to_string()) {
            return None;
        }
    }
    let reply = tokio::time::timeout(Duration::from_secs(60), rx).await;
    let Ok(Ok(ServerRequestResult::Success(result))) = reply else {
        return None;
    };
    let response: ElicitationResponse = serde_json::from_value(result).ok()?;
    (response.action == ElicitationAction::Accept
        && response.content == Some(json!({"approved":true})))
    .then_some(HumanApproval(()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn human_approval_message_is_bounded_and_single_line() {
        let args = json!({"target": "orders\n\r\u{1b}\u{2028}\u{202e}", "value": "é".repeat(4096) + "hidden-tail"});
        let message = approval_message("remove\n\torders", Action::Delete, &args);
        assert!(message.starts_with("Approve removeorders (UAC Delete) with arguments "));
        assert!(message.contains(r#""target":"orders"#));
        assert!(!message.chars().any(char::is_control));
        assert!(!message.contains(['\u{2028}', '\u{202e}']));
        assert!(!message.contains("hidden-tail"));
        assert!(message.ends_with("…?"));
        assert!(approval_message(&"é".repeat(999), Action::ManageContracts, &args).len() <= 512);
    }

    #[test]
    fn test_elicitation_request_serialization() {
        let request = ElicitationRequest::new(
            "Which environment?",
            json!({
                "type": "object",
                "properties": {
                    "env": { "type": "string", "enum": ["dev", "staging", "prod"] }
                },
                "required": ["env"]
            }),
        )
        .with_title("Deploy Confirmation");

        let json = serde_json::to_value(&request).unwrap();
        assert_eq!(json["message"], "Which environment?");
        assert_eq!(json["title"], "Deploy Confirmation");
        assert!(json["requestedSchema"].is_object());
    }

    #[test]
    fn test_elicitation_response_accept() {
        let response = ElicitationResponse::accept(json!({ "env": "staging" }));

        let json = serde_json::to_value(&response).unwrap();
        assert_eq!(json["action"], "accept");
        assert_eq!(json["content"]["env"], "staging");
    }

    #[test]
    fn test_elicitation_response_decline() {
        let response = ElicitationResponse::decline(Some("User cancelled".into()));

        let json = serde_json::to_value(&response).unwrap();
        assert_eq!(json["action"], "decline");
        assert_eq!(json["reason"], "User cancelled");
        assert!(json.get("content").is_none());
    }

    #[test]
    fn test_elicitation_action_serialization() {
        assert_eq!(
            serde_json::to_string(&ElicitationAction::Accept).unwrap(),
            "\"accept\""
        );
        assert_eq!(
            serde_json::to_string(&ElicitationAction::Decline).unwrap(),
            "\"decline\""
        );
    }

    #[test]
    fn test_elicitation_priority() {
        let request = ElicitationRequest::new("Confirm?", json!({}))
            .with_priority(ElicitationPriority::Critical);

        let json = serde_json::to_value(&request).unwrap();
        assert_eq!(json["priority"], "critical");
    }
}
