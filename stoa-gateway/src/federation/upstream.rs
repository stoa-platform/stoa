//! Upstream MCP Client
//!
//! Connects to upstream MCP servers and proxies tool calls.

// Upstream MCP client for federation (Phase 7)

use async_trait::async_trait;
use reqwest::{Client, Response};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::sync::Arc;
use std::time::Duration;
use tracing::{debug, error, info, warn};

use crate::mcp::tools::{
    tenant_free_upstream, Tool, ToolAnnotations, ToolContext, ToolDefinition, ToolError,
    ToolResult, ToolSchema,
};
use crate::uac::Action;

/// Upper bound on one event stream, equal to the tool response limit of `POST /mcp`.
const MAX_EVENT_STREAM_BYTES: usize = 16 * 1024 * 1024;

/// Configuration for upstream MCP client
#[derive(Debug, Clone)]
pub struct UpstreamMcpConfig {
    /// Upstream MCP server URL
    pub url: String,
    /// Transport type (sse or streamable-http)
    pub transport: TransportType,
    /// Optional auth token
    pub auth_token: Option<String>,
    /// Connection timeout
    pub timeout: Duration,
}

impl Default for UpstreamMcpConfig {
    fn default() -> Self {
        Self {
            url: String::new(),
            transport: TransportType::Sse,
            auth_token: None,
            timeout: Duration::from_secs(30),
        }
    }
}

/// MCP transport type
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TransportType {
    /// Server-Sent Events transport
    Sse,
    /// Streamable HTTP (not yet implemented)
    StreamableHttp,
}

impl TransportType {
    #[allow(clippy::should_implement_trait)]
    pub fn from_str(s: &str) -> Self {
        match s.to_lowercase().as_str() {
            "streamable-http" | "streamable_http" | "http" => TransportType::StreamableHttp,
            _ => TransportType::Sse,
        }
    }
}

/// Upstream MCP server client
pub struct UpstreamMcpClient {
    config: UpstreamMcpConfig,
    client: Client,
    /// Server info from initialize response
    server_info: Option<ServerInfo>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct ServerInfo {
    name: String,
    version: String,
}

impl UpstreamMcpClient {
    /// Create a new upstream MCP client
    pub fn new(config: UpstreamMcpConfig) -> Self {
        let client = Client::builder()
            .timeout(config.timeout)
            .build()
            .expect("Failed to create HTTP client");

        Self {
            config,
            client,
            server_info: None,
        }
    }

    /// Get the upstream URL
    pub fn url(&self) -> &str {
        &self.config.url
    }

    /// Initialize connection to upstream (MCP initialize handshake)
    pub async fn initialize(&mut self) -> Result<(), UpstreamError> {
        info!("Initializing connection to upstream MCP server");

        let request = json!({
            "jsonrpc": "2.0",
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {
                    "name": "stoa-gateway-federation",
                    "version": env!("CARGO_PKG_VERSION")
                }
            },
            "id": 1
        });

        let response = self.send_request(&request, false).await?;

        if let Some(result) = response.get("result") {
            if let Some(server_info) = result.get("serverInfo") {
                self.server_info = Some(ServerInfo {
                    name: server_info
                        .get("name")
                        .and_then(|v| v.as_str())
                        .unwrap_or("unknown")
                        .to_string(),
                    version: server_info
                        .get("version")
                        .and_then(|v| v.as_str())
                        .unwrap_or("unknown")
                        .to_string(),
                });
            }
            info!(
                server = ?self.server_info,
                "Connected to upstream MCP server"
            );
            Ok(())
        } else if let Some(error) = response.get("error") {
            error!(error = ?error, "Upstream initialize failed");
            Err(UpstreamError::InitializeFailed(format!("{:?}", error)))
        } else {
            Err(UpstreamError::InvalidResponse)
        }
    }

    /// Discover tools from upstream MCP server
    pub async fn discover_tools(&self) -> Result<Vec<ToolDefinition>, UpstreamError> {
        debug!("Discovering tools from upstream");

        let request = json!({
            "jsonrpc": "2.0",
            "method": "tools/list",
            "params": {},
            "id": 2
        });

        let response = self.send_request(&request, false).await?;

        if let Some(result) = response.get("result") {
            if let Some(tools) = result.get("tools").and_then(|v| v.as_array()) {
                let definitions: Vec<ToolDefinition> =
                    tools.iter().filter_map(parse_tool_definition).collect();

                info!(count = definitions.len(), "Discovered tools from upstream");

                return Ok(definitions);
            }
        }

        if let Some(error) = response.get("error") {
            warn!(error = ?error, "Upstream tools/list failed");
            return Err(UpstreamError::ToolsListFailed(format!("{:?}", error)));
        }

        Ok(vec![])
    }

    /// Call a tool on the upstream MCP server
    pub async fn call_tool(&self, name: &str, args: Value) -> Result<Value, UpstreamError> {
        self.call_tool_inner(name, args, false).await
    }

    async fn call_tool_inner(
        &self,
        name: &str,
        args: Value,
        single_attempt: bool,
    ) -> Result<Value, UpstreamError> {
        debug!(tool = %name, "Calling tool on upstream");

        let request = json!({
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": name,
                "arguments": args
            },
            "id": 3
        });

        let response = self.send_request(&request, single_attempt).await?;

        if let Some(result) = response.get("result") {
            Ok(result.clone())
        } else if let Some(error) = response.get("error") {
            Err(UpstreamError::ToolCallFailed {
                tool: name.to_string(),
                error: format!("{:?}", error),
            })
        } else {
            Err(UpstreamError::InvalidResponse)
        }
    }

    /// Send a JSON-RPC request to upstream
    async fn send_request(
        &self,
        request: &Value,
        single_attempt: bool,
    ) -> Result<Value, UpstreamError> {
        let url = match self.config.transport {
            TransportType::Sse => format!("{}/sse", self.config.url.trim_end_matches('/')),
            TransportType::StreamableHttp => self.config.url.clone(),
        };

        let mut req = self
            .client
            .post(&url)
            .header("Content-Type", "application/json")
            .header("Accept", "application/json, text/event-stream");

        if let Some(token) = &self.config.auth_token {
            req = req.header("Authorization", format!("Bearer {}", token));
        }

        let response = crate::mcp::tools::send_tool_post(req.json(request), single_attempt)
            .await
            .map_err(|e| UpstreamError::ConnectionFailed(e.without_url().to_string()))?;

        if !response.status().is_success() {
            return Err(UpstreamError::HttpError(response.status().as_u16()));
        }

        if is_event_stream(&response) {
            return read_event_stream(response, &request["id"]).await;
        }

        response
            .json()
            .await
            .map_err(|e| UpstreamError::ParseError(e.without_url().to_string()))
    }
}

fn is_event_stream(response: &Response) -> bool {
    response
        .headers()
        .get(reqwest::header::CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.split(';').next())
        .is_some_and(|media| media.trim().eq_ignore_ascii_case("text/event-stream"))
}

/// Read events until the response to request `id` arrives. The client timeout covers
/// the whole stream, and returning drops the connection without waiting for its end.
async fn read_event_stream(mut response: Response, id: &Value) -> Result<Value, UpstreamError> {
    let mut parser = SseParser::default();
    let mut received = 0;
    loop {
        let chunk = response
            .chunk()
            .await
            .map_err(|e| UpstreamError::ConnectionFailed(e.without_url().to_string()))?;
        // An event that the end of the stream leaves unterminated is discarded.
        let Some(bytes) = chunk else {
            return Err(UpstreamError::ParseError(
                "Event stream ended without a response".into(),
            ));
        };
        received += bytes.len();
        if received > MAX_EVENT_STREAM_BYTES {
            return Err(UpstreamError::ParseError("Event stream too large".into()));
        }
        for data in parser.push(&bytes) {
            match serde_json::from_slice::<Value>(&data) {
                Ok(message) if is_response_to(&message, id) => return Ok(message),
                _ => debug!("Skipping unrelated upstream event"),
            }
        }
    }
}

/// Whether this is a well-formed JSON-RPC response: version 2.0 and either a result or an
/// error object. A server request can reuse the same id, but it carries a method.
fn is_response_to(message: &Value, id: &Value) -> bool {
    let outcome = match (message.get("result"), message.get("error")) {
        (Some(_), None) => true,
        (None, Some(error)) => error["code"].is_i64() && error["message"].is_string(),
        _ => false,
    };
    outcome
        && message["jsonrpc"] == "2.0"
        && message.get("id") == Some(id)
        && message.get("method").is_none()
}

/// Incremental `text/event-stream` parser. It keeps only the `data` field: JSON-RPC
/// messages identify themselves, whatever the event name.
#[derive(Default)]
struct SseParser {
    line: Vec<u8>,
    data: Vec<u8>,
    after_cr: bool,
    started: bool,
}

impl SseParser {
    /// Return the data of each event that these bytes complete.
    fn push(&mut self, bytes: &[u8]) -> Vec<Vec<u8>> {
        let mut events = Vec::new();
        for &byte in bytes {
            let after_cr = std::mem::replace(&mut self.after_cr, byte == b'\r');
            match byte {
                b'\n' if after_cr => {} // Second half of a CRLF.
                b'\n' | b'\r' => events.extend(self.end_line()),
                _ => self.line.push(byte),
            }
        }
        events
    }

    fn end_line(&mut self) -> Option<Vec<u8>> {
        let mut line = std::mem::take(&mut self.line);
        // Only the start of the stream can carry a byte order mark.
        if !std::mem::replace(&mut self.started, true) && line.starts_with(b"\xef\xbb\xbf") {
            line.drain(..3);
        }
        if line.is_empty() {
            return Some(std::mem::take(&mut self.data)).filter(|data| !data.is_empty());
        }
        // Comments start with a colon, so their field name is empty.
        let mut parts = line.splitn(2, |byte| *byte == b':');
        if parts.next() == Some(b"data".as_slice()) {
            let value = parts.next().unwrap_or_default();
            self.data
                .extend_from_slice(value.strip_prefix(b" ").unwrap_or(value));
            self.data.push(b'\n');
        }
        None
    }
}

/// Parse a tool definition from JSON
fn parse_tool_definition(json: &Value) -> Option<ToolDefinition> {
    let name = json.get("name")?.as_str()?.to_string();
    let description = json
        .get("description")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();

    let input_schema = json.get("inputSchema").cloned().unwrap_or(json!({}));

    Some(ToolDefinition {
        name,
        description,
        input_schema: ToolSchema {
            schema_type: input_schema
                .get("type")
                .and_then(|v| v.as_str())
                .unwrap_or("object")
                .to_string(),
            properties: input_schema
                .get("properties")
                .and_then(|v| v.as_object())
                .map(|m| m.iter().map(|(k, v)| (k.clone(), v.clone())).collect())
                .unwrap_or_default(),
            required: input_schema
                .get("required")
                .and_then(|v| v.as_array())
                .map(|arr| {
                    arr.iter()
                        .filter_map(|v| v.as_str().map(String::from))
                        .collect()
                })
                .unwrap_or_default(),
        },
        output_schema: json.get("outputSchema").cloned(),
        annotations: json.get("annotations").map(|a| ToolAnnotations {
            title: a.get("title").and_then(|v| v.as_str()).map(String::from),
            read_only_hint: a.get("readOnlyHint").and_then(|v| v.as_bool()),
            destructive_hint: a.get("destructiveHint").and_then(|v| v.as_bool()),
            idempotent_hint: a.get("idempotentHint").and_then(|v| v.as_bool()),
            open_world_hint: a.get("openWorldHint").and_then(|v| v.as_bool()),
        }),
        tenant_id: None, // Tenant isolation is enforced by FederatedTool
    })
}

/// Upstream client errors
#[derive(Debug, thiserror::Error)]
pub enum UpstreamError {
    #[error("Connection failed: {0}")]
    ConnectionFailed(String),

    #[error("HTTP error: {0}")]
    HttpError(u16),

    #[error("Parse error: {0}")]
    ParseError(String),

    #[error("Initialize failed: {0}")]
    InitializeFailed(String),

    #[error("tools/list failed: {0}")]
    ToolsListFailed(String),

    #[error("Tool call failed: {tool}: {error}")]
    ToolCallFailed { tool: String, error: String },

    #[error("Invalid response from upstream")]
    InvalidResponse,
}

// =============================================================================
// Federated Tool
// =============================================================================

/// A tool that proxies calls to an upstream MCP server
pub struct FederatedTool {
    /// Tool name (may include prefix)
    name: String,
    /// Original tool definition from upstream
    definition: ToolDefinition,
    /// Upstream client
    upstream: Arc<UpstreamMcpClient>,
    /// Original tool name on upstream (without prefix)
    upstream_name: String,
    /// Tenant ID this tool belongs to
    tenant_id: String,
}

impl FederatedTool {
    /// Create a new federated tool
    pub fn new(
        name: String,
        definition: ToolDefinition,
        upstream: Arc<UpstreamMcpClient>,
        upstream_name: String,
        tenant_id: String,
    ) -> Self {
        Self {
            name,
            definition,
            upstream,
            upstream_name,
            tenant_id,
        }
    }
}

#[async_trait]
impl Tool for FederatedTool {
    fn tenant_id(&self) -> Option<&str> {
        Some(&self.tenant_id)
    }
    fn name(&self) -> &str {
        &self.name
    }

    fn circuit_breaker_upstream(&self) -> &str {
        // The registered name is `{prefix}{tenant}_{tool}`, with a free-form prefix.
        tenant_free_upstream(&self.upstream_name, Some(&self.tenant_id))
    }

    fn description(&self) -> &str {
        &self.definition.description
    }

    fn input_schema(&self) -> ToolSchema {
        self.definition.input_schema.clone()
    }

    /// Apply the defaults of the MCP specification: `readOnlyHint` is false and
    /// `destructiveHint` is true when absent. Only an explicit read-only tool is a read.
    /// An additive tool (`destructiveHint: false`) still changes data, so it is a write.
    fn required_action(&self) -> Action {
        let hints = self.definition.annotations.as_ref();
        let read_only = hints.and_then(|hints| hints.read_only_hint);
        let destructive = hints.and_then(|hints| hints.destructive_hint);
        match (read_only, destructive) {
            // Contradictory hints keep the stricter one.
            (_, Some(true)) => Action::Delete,
            (Some(true), _) => Action::Read,
            (_, Some(false)) => Action::Create,
            (_, None) => Action::Delete,
        }
    }

    /// Publish the hints that the upstream declared, never hints derived from the action.
    /// `outputSchema` is left out because only the text of a result is relayed.
    fn definition(&self) -> ToolDefinition {
        ToolDefinition {
            name: self.name.clone(),
            output_schema: None,
            tenant_id: Some(self.tenant_id.clone()),
            ..self.definition.clone()
        }
    }

    async fn execute(&self, args: Value, ctx: &ToolContext) -> Result<ToolResult, ToolError> {
        // Tenant isolation check
        if ctx.tenant_id != self.tenant_id {
            let name = &self.name;
            warn!(tool = %name, caller = %ctx.tenant_id, "Tenant mismatch");
            return Err(ToolError::NotFound(format!("Tool '{name}' not found")));
        }

        debug!(tool = %self.name, "Executing federated tool");

        // Call upstream MCP server
        match self
            .upstream
            .call_tool_inner(&self.upstream_name, args, ctx.single_attempt)
            .await
        {
            Ok(result) => {
                // Use the first text block, or the raw result as JSON
                let text = result["content"][0]["text"].as_str().map(str::to_owned);
                let mut output =
                    ToolResult::text(text.unwrap_or_else(|| {
                        serde_json::to_string_pretty(&result).unwrap_or_default()
                    }));
                // A tool error is a completed call: callers see it, the circuit does not.
                output.is_error = (result["isError"] == true).then_some(true);
                Ok(output)
            }
            Err(e) => Err(ToolError::ExecutionFailed(e.to_string())),
        }
    }
}

#[cfg(test)]
pub(crate) fn federated(name: &str, url: String) -> FederatedTool {
    federated_with(name, url, json!({"readOnlyHint": true}))
}

/// `annotations` are the ones that the upstream declares, null for none.
#[cfg(test)]
pub(crate) fn federated_with(name: &str, url: String, annotations: Value) -> FederatedTool {
    let base = UpstreamMcpConfig::default();
    let client = Arc::new(UpstreamMcpClient::new(UpstreamMcpConfig { url, ..base }));
    let mut def = json!({"name": "get", "description": "Test"});
    if !annotations.is_null() {
        def["annotations"] = annotations;
    }
    let def = parse_tool_definition(&def).unwrap();
    FederatedTool::new(name.into(), def, client, "get".into(), "tenant-a".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::control_plane::tool_proxy::tests::LogBuffer;
    use crate::mcp::tools::dynamic_tool::tests::ctx_for_tenant;
    use wiremock::{matchers::body_partial_json, Mock, MockServer, ResponseTemplate};

    const URL_MARKER: &str = "upstream-url-marker";

    fn upstream(base: &str) -> UpstreamMcpClient {
        UpstreamMcpClient::new(UpstreamMcpConfig {
            url: format!("{base}/{URL_MARKER}"),
            ..Default::default()
        })
    }

    #[tokio::test]
    async fn regression_upstream_traces_preserve_operations_without_urls() {
        let server = MockServer::start().await;
        for (method, result) in [
            ("initialize", json!({})),
            ("tools/list", json!({"tools": [{"name": "get"}]})),
            ("tools/call", json!({"content": [{"text": "ok"}]})),
        ] {
            Mock::given(body_partial_json(json!({"method": method})))
                .respond_with(ResponseTemplate::new(200).set_body_json(json!({"result": result})))
                .mount(&server)
                .await;
        }

        // A parallel test may register the same callsites without a subscriber.
        let _quiet = tracing::Dispatch::new(tracing::subscriber::NoSubscriber::new());
        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_env_filter("stoa_gateway::federation::upstream=debug")
            .with_ansi(false)
            .with_target(false)
            .without_time()
            .with_writer(logs.clone())
            .finish();
        let _guard = tracing::subscriber::set_default(subscriber);
        let mut client = upstream(&server.uri());
        client.initialize().await.unwrap();
        let mut tools = client.discover_tools().await.unwrap();
        assert_eq!(tools.len(), 1);
        let definition = tools.pop().unwrap();
        let upstream_name = definition.name.clone();
        let tool = FederatedTool::new(
            "remote_get".into(),
            definition,
            Arc::new(client),
            upstream_name,
            "tenant-a".into(),
        );
        let result = tool
            .execute(json!({}), &ctx_for_tenant("tenant-a"))
            .await
            .unwrap();
        assert_eq!(json!(result)["content"][0]["text"], "ok");

        let captured = String::from_utf8(logs.0.lock().clone()).unwrap();
        for expected in [
            "INFO Initializing connection to upstream MCP server",
            "DEBUG Discovering tools from upstream",
            "INFO Discovered tools from upstream count=1",
            "DEBUG Executing federated tool tool=remote_get",
            "DEBUG Calling tool on upstream tool=get",
        ] {
            assert!(
                captured.contains(expected),
                "Missing {expected} in {captured}"
            );
        }
        assert!(!captured.contains(URL_MARKER));
    }

    #[tokio::test]
    async fn regression_upstream_errors_preserve_variants_without_urls() {
        let server = MockServer::start().await;
        Mock::given(body_partial_json(json!({"method": "tools/list"})))
            .respond_with(ResponseTemplate::new(200).set_body_string("invalid json"))
            .mount(&server)
            .await;
        Mock::given(body_partial_json(json!({"method": "tools/call"})))
            .respond_with(ResponseTemplate::new(503))
            .mount(&server)
            .await;

        let connection = upstream("unsupported://example.test")
            .initialize()
            .await
            .unwrap_err();
        assert!(matches!(connection, UpstreamError::ConnectionFailed(_)));
        let client = upstream(&server.uri());
        let parse = client.discover_tools().await.unwrap_err();
        assert!(matches!(parse, UpstreamError::ParseError(_)));
        let status = client.call_tool("get", json!({})).await.unwrap_err();
        assert!(matches!(status, UpstreamError::HttpError(503)));
        for error in [connection, parse, status] {
            assert!(!error.to_string().contains(URL_MARKER));
            assert!(!format!("{error:?}").contains(URL_MARKER));
        }
    }

    #[tokio::test]
    async fn regression_federated_tool_of_other_tenant_is_indistinguishable_from_unknown_tool() {
        let server = MockServer::start().await;
        let tool = federated("remote", server.uri());
        assert_eq!(tool.definition().tenant_id.as_deref(), Some("tenant-a"));
        let mock = Mock::given(body_partial_json(json!({"params":{"name":"get"}})));
        let ok = ResponseTemplate::new(200).set_body_json(json!({"result":{}}));
        mock.respond_with(ok).mount(&server).await;
        crate::mcp::tools::dynamic_tool::tests::check_private(&tool, &server).await;
    }

    #[test]
    fn test_transport_type_from_str() {
        assert_eq!(TransportType::from_str("sse"), TransportType::Sse);
        assert_eq!(TransportType::from_str("SSE"), TransportType::Sse);
        assert_eq!(
            TransportType::from_str("streamable-http"),
            TransportType::StreamableHttp
        );
        assert_eq!(TransportType::from_str("unknown"), TransportType::Sse);
    }

    #[test]
    fn test_upstream_config_default() {
        let config = UpstreamMcpConfig::default();
        assert!(config.url.is_empty());
        assert_eq!(config.transport, TransportType::Sse);
        assert!(config.auth_token.is_none());
    }

    #[test]
    fn test_parse_tool_definition() {
        let json = json!({
            "name": "test_tool",
            "description": "A test tool",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "arg1": {"type": "string"}
                },
                "required": ["arg1"]
            }
        });

        let def = parse_tool_definition(&json).unwrap();
        assert_eq!(def.name, "test_tool");
        assert_eq!(def.description, "A test tool");
        assert_eq!(def.input_schema.required.len(), 1);
    }

    #[test]
    fn test_parse_tool_definition_minimal() {
        let json = json!({
            "name": "minimal"
        });

        let def = parse_tool_definition(&json).unwrap();
        assert_eq!(def.name, "minimal");
        assert!(def.description.is_empty());
    }

    #[test]
    fn test_upstream_error_display() {
        let err = UpstreamError::ConnectionFailed("timeout".to_string());
        assert!(err.to_string().contains("Connection failed"));

        let err = UpstreamError::ToolCallFailed {
            tool: "test".to_string(),
            error: "oops".to_string(),
        };
        assert!(err.to_string().contains("test"));
    }

    #[test]
    fn test_parse_annotations_from_upstream() {
        let json = json!({
            "name": "delete_file",
            "description": "Deletes a file permanently",
            "inputSchema": {"type": "object"},
            "annotations": {
                "title": "Delete File",
                "readOnlyHint": false,
                "destructiveHint": true,
                "idempotentHint": false,
                "openWorldHint": true
            }
        });

        let def = parse_tool_definition(&json).unwrap();
        let ann = def.annotations.unwrap();
        assert_eq!(ann.title, Some("Delete File".to_string()));
        assert_eq!(ann.read_only_hint, Some(false));
        assert_eq!(ann.destructive_hint, Some(true));
        assert_eq!(ann.idempotent_hint, Some(false));
        assert_eq!(ann.open_world_hint, Some(true));
    }

    #[test]
    fn test_parse_annotations_missing() {
        let json = json!({
            "name": "simple_tool",
            "description": "No annotations",
            "inputSchema": {"type": "object"}
        });

        let def = parse_tool_definition(&json).unwrap();
        assert!(def.annotations.is_none());
    }

    #[test]
    fn regression_upstream_hints_follow_the_specification_defaults() {
        for (hints, action) in [
            (Value::Null, Action::Delete),
            (json!({}), Action::Delete),
            (json!({"title": "Get"}), Action::Delete),
            (json!({"readOnlyHint": false}), Action::Delete),
            (json!({"readOnlyHint": "true"}), Action::Delete),
            (json!({"destructiveHint": true}), Action::Delete),
            (
                json!({"readOnlyHint": true, "destructiveHint": true}),
                Action::Delete,
            ),
            (json!({"destructiveHint": false}), Action::Create),
            (
                json!({"readOnlyHint": false, "destructiveHint": false}),
                Action::Create,
            ),
            (json!({"readOnlyHint": true}), Action::Read),
            (
                json!({"readOnlyHint": true, "destructiveHint": false}),
                Action::Read,
            ),
        ] {
            let tool = federated_with("remote", String::new(), hints.clone());
            assert_eq!(tool.required_action(), action, "{hints}");
            // The gateway publishes what the upstream declared and adds nothing.
            let published = json!(tool.definition());
            let read_only = hints["readOnlyHint"].as_bool();
            assert_eq!(
                published["annotations"]["readOnlyHint"].as_bool(),
                read_only
            );
            assert_eq!(published.get("annotations").is_none(), hints.is_null());
            assert_eq!(published["name"], "remote");
            assert_eq!(published["tenant_id"], "tenant-a");
        }
    }

    /// Serve `body(request)` as an event stream that stays open after its last byte.
    async fn event_server(body: fn(&Value) -> String) -> String {
        use axum::{body::Body, http::HeaderMap, response::IntoResponse, routing::post, Json};
        use futures::StreamExt;

        let handler = move |headers: HeaderMap, Json(request): Json<Value>| async move {
            assert_eq!(headers["accept"], "application/json, text/event-stream");
            // Small chunks split lines, line endings and characters.
            let body = body(&request).into_bytes();
            let chunks: Vec<_> = body.chunks(5).map(<[u8]>::to_vec).collect();
            let open = futures::stream::pending::<Vec<u8>>();
            let stream = futures::stream::iter(chunks).chain(open);
            let body = Body::from_stream(stream.map(Ok::<_, std::convert::Infallible>));
            ([("content-type", "Text/Event-Stream; charset=utf-8")], body).into_response()
        };
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        let app = axum::Router::new().route("/mcp", post(handler));
        tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        format!("http://{address}/mcp")
    }

    fn event(message: Value) -> String {
        format!("data: {message}\n\n")
    }

    fn streaming_client(url: String, timeout: Duration) -> UpstreamMcpClient {
        UpstreamMcpClient::new(UpstreamMcpConfig {
            url,
            transport: TransportType::StreamableHttp,
            timeout,
            ..Default::default()
        })
    }

    #[tokio::test]
    async fn regression_event_streams_answer_every_upstream_request() {
        let url = event_server(|request| {
            let id = &request["id"];
            let result = match request["method"].as_str().unwrap() {
                "initialize" => r#"{"serverInfo": {"name": "é", "version": "1"}}"#,
                "tools/list" => r#"{"tools": [{"name": "get"}]}"#,
                _ => r#"{"content": [{"type": "text", "text": "ok"}]}"#,
            };
            [
                ": keep-alive\r\nretry: 10\r\nid: 0\r\ndata:\r\n\r\n".to_string(),
                "event: other\rdata: not json\r\r".to_string(),
                event(json!({"jsonrpc": "2.0", "method": "notifications/progress"})),
                event(json!({"jsonrpc": "2.0", "id": id, "method": "ping", "result": 0})),
                event(json!({"jsonrpc": "2.0", "id": 99, "result": {"tools": []}})),
                format!(
                    "event: message\r\ndata: {{\"jsonrpc\": \"2.0\", \"id\": {id},\r\n: note\r\n"
                ),
                format!("data:\"result\": {result}}}\r\n\r\n"),
            ]
            .concat()
        })
        .await;
        // The stream never closes, so reading to its end would hit this timeout.
        let mut client = streaming_client(url, Duration::from_secs(20));
        client.initialize().await.unwrap();
        assert_eq!(client.server_info.as_ref().unwrap().name, "é");
        let tools = client.discover_tools().await.unwrap();
        assert_eq!(tools.len(), 1);
        let result = client.call_tool("get", json!({})).await.unwrap();
        assert_eq!(result["content"][0]["text"], "ok");
    }

    #[tokio::test]
    async fn regression_event_streams_skip_malformed_responses() {
        let url = event_server(|request| {
            let id = &request["id"];
            let error = json!({"code": -32000, "message": "refused"});
            let malformed = [
                json!({"id": id, "result": {}}),
                json!({"jsonrpc": "1.0", "id": id, "result": {}}),
                json!({"jsonrpc": "2.0", "id": id}),
                json!({"jsonrpc": "2.0", "id": id, "result": {}, "error": error}),
                json!({"jsonrpc": "2.0", "id": id, "error": null}),
                json!({"jsonrpc": "2.0", "id": id, "error": {"code": "-1", "message": "no"}}),
                json!({"jsonrpc": "2.0", "id": id, "error": {"code": -1}}),
            ];
            let mut body = "\u{feff}: byte order mark\n\n".to_string();
            body.extend(malformed.map(event));
            body + &event(json!({"jsonrpc": "2.0", "id": id, "error": error}))
        })
        .await;
        let client = streaming_client(url, Duration::from_secs(20));
        let error = client.call_tool("get", json!({})).await.unwrap_err();
        assert!(error.to_string().contains("refused"), "{error}");
    }

    #[tokio::test]
    async fn regression_event_streams_keep_time_and_size_limits() {
        let url = event_server(|_| ": waiting\n\n".into()).await;
        let client = streaming_client(url, Duration::from_millis(200));
        let silent = client.discover_tools().await.unwrap_err();
        assert!(matches!(silent, UpstreamError::ConnectionFailed(_)));

        let server = MockServer::start().await;
        let client = streaming_client(server.uri(), Duration::from_secs(60));
        for (body, expected) in [
            (
                event(json!({"jsonrpc": "2.0", "id": 99, "result": {}})),
                "ended",
            ),
            // The response is complete, but no blank line terminates its event.
            (
                "data: {\"jsonrpc\": \"2.0\", \"id\": 2, \"result\": {\"tools\": []}}\n"
                    .to_string(),
                "ended",
            ),
            (
                format!("data: {}", "x".repeat(MAX_EVENT_STREAM_BYTES)),
                "large",
            ),
        ] {
            server.reset().await;
            let events = ResponseTemplate::new(200).set_body_raw(body, "text/event-stream");
            Mock::given(wiremock::matchers::any())
                .respond_with(events)
                .mount(&server)
                .await;
            let error = client.discover_tools().await.unwrap_err();
            assert!(matches!(&error, UpstreamError::ParseError(e) if e.contains(expected)));
        }
    }
}
