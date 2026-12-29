//! Upstream MCP Client
//!
//! Connects to upstream MCP servers and proxies tool calls.

// Upstream MCP client for federation (Phase 7)

use async_trait::async_trait;
use reqwest::Client;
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

        let response = self.send_request(&request).await?;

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

        let response = self.send_request(&request).await?;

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

        let response = self.send_request(&request).await?;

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
    async fn send_request(&self, request: &Value) -> Result<Value, UpstreamError> {
        let url = match self.config.transport {
            TransportType::Sse => format!("{}/sse", self.config.url.trim_end_matches('/')),
            TransportType::StreamableHttp => self.config.url.clone(),
        };

        let mut req = self
            .client
            .post(&url)
            .header("Content-Type", "application/json");

        if let Some(token) = &self.config.auth_token {
            req = req.header("Authorization", format!("Bearer {}", token));
        }

        let response = req
            .json(request)
            .send()
            .await
            .map_err(|e| UpstreamError::ConnectionFailed(e.without_url().to_string()))?;

        if !response.status().is_success() {
            return Err(UpstreamError::HttpError(response.status().as_u16()));
        }

        response
            .json()
            .await
            .map_err(|e| UpstreamError::ParseError(e.without_url().to_string()))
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

    fn required_action(&self) -> Action {
        match &self.definition.annotations {
            Some(ann) if ann.destructive_hint == Some(true) => Action::Delete,
            Some(ann) if ann.read_only_hint == Some(true) => Action::Read,
            _ => Action::Read, // Safe default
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
        match self.upstream.call_tool(&self.upstream_name, args).await {
            Ok(result) => {
                // Extract content from MCP response
                if let Some(content) = result.get("content") {
                    if let Some(arr) = content.as_array() {
                        if let Some(first) = arr.first() {
                            if let Some(text) = first.get("text").and_then(|v| v.as_str()) {
                                return Ok(ToolResult::text(text));
                            }
                        }
                    }
                }
                // Fallback: return raw result as JSON
                Ok(ToolResult::text(
                    serde_json::to_string_pretty(&result).unwrap_or_default(),
                ))
            }
            Err(e) => Err(ToolError::ExecutionFailed(e.to_string())),
        }
    }
}

#[cfg(test)]
pub(crate) fn federated(name: &str, url: String) -> FederatedTool {
    let base = UpstreamMcpConfig::default();
    let client = Arc::new(UpstreamMcpClient::new(UpstreamMcpConfig { url, ..base }));
    let def = parse_tool_definition(&json!({"name":"get","description":"Read"})).unwrap();
    FederatedTool::new(name.into(), def, client, "get".into(), "tenant-a".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::control_plane::tool_proxy::tests::LogBuffer;
    use crate::mcp::tools::dynamic_tool::tests::ctx_for_tenant;
    use std::collections::HashMap;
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
    fn test_federated_action_destructive() {
        let config = UpstreamMcpConfig::default();
        let client = Arc::new(UpstreamMcpClient::new(config));
        let def = ToolDefinition {
            name: "delete_tool".to_string(),
            description: "Deletes stuff".to_string(),
            input_schema: ToolSchema {
                schema_type: "object".to_string(),
                properties: HashMap::new(),
                required: vec![],
            },
            output_schema: None,
            annotations: Some(ToolAnnotations {
                title: None,
                read_only_hint: Some(false),
                destructive_hint: Some(true),
                idempotent_hint: None,
                open_world_hint: None,
            }),
            tenant_id: None,
        };

        let tool = FederatedTool::new(
            "test_delete".to_string(),
            def,
            client.clone(),
            "delete_tool".to_string(),
            "tenant-a".to_string(),
        );

        assert_eq!(tool.required_action(), Action::Delete);
    }

    #[test]
    fn test_federated_action_read_only() {
        let config = UpstreamMcpConfig::default();
        let client = Arc::new(UpstreamMcpClient::new(config));
        let def = ToolDefinition {
            name: "read_tool".to_string(),
            description: "Reads data".to_string(),
            input_schema: ToolSchema {
                schema_type: "object".to_string(),
                properties: HashMap::new(),
                required: vec![],
            },
            output_schema: None,
            annotations: Some(ToolAnnotations {
                title: None,
                read_only_hint: Some(true),
                destructive_hint: Some(false),
                idempotent_hint: None,
                open_world_hint: None,
            }),
            tenant_id: None,
        };

        let tool = FederatedTool::new(
            "test_read".to_string(),
            def,
            client,
            "read_tool".to_string(),
            "tenant-a".to_string(),
        );

        assert_eq!(tool.required_action(), Action::Read);
    }

    #[test]
    fn test_federated_action_default() {
        let config = UpstreamMcpConfig::default();
        let client = Arc::new(UpstreamMcpClient::new(config));
        let def = ToolDefinition {
            name: "unknown_tool".to_string(),
            description: "No annotations".to_string(),
            input_schema: ToolSchema {
                schema_type: "object".to_string(),
                properties: HashMap::new(),
                required: vec![],
            },
            output_schema: None,
            annotations: None,
            tenant_id: None,
        };

        let tool = FederatedTool::new(
            "test_unknown".to_string(),
            def,
            client,
            "unknown_tool".to_string(),
            "tenant-a".to_string(),
        );

        // No annotations → defaults to Read
        assert_eq!(tool.required_action(), Action::Read);
    }
}
