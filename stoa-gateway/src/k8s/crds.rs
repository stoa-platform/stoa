//! K8s CRD Definitions
//!
//! Custom Resource Definitions for dynamic tool registration.
//!
//! Requires: `k8s` feature flag (enforced by mod.rs)

use kube::CustomResource;
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use serde_json::Value;

// =============================================================================
// Tool CRD
// =============================================================================

/// An individual tool exposed via MCP
///
/// # Example YAML
///
/// ```yaml
/// apiVersion: gostoa.dev/v1alpha1
/// kind: Tool
/// metadata:
///   name: weather-forecast
///   namespace: tenant-acme
/// spec:
///   displayName: Weather Forecast
///   description: Get weather forecasts for a location
///   endpoint: https://api.weather.example/v1/forecast
///   method: POST
///   inputSchema:
///     type: object
///     properties:
///       location:
///         type: string
///     required: [location]
///   auth: bearer
///   rateLimit: "100/min"
/// ```
#[derive(CustomResource, Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[kube(
    group = "gostoa.dev",
    version = "v1alpha1",
    kind = "Tool",
    namespaced,
    status = "ToolStatus",
    printcolumn = r#"{"name":"Display Name","type":"string","jsonPath":".spec.displayName"}"#,
    printcolumn = r#"{"name":"Endpoint","type":"string","jsonPath":".spec.endpoint"}"#,
    printcolumn = r#"{"name":"Registered","type":"boolean","jsonPath":".status.registered"}"#
)]
#[serde(rename_all = "camelCase")]
pub struct ToolSpec {
    /// Human-readable display name
    pub display_name: String,

    /// Tool description for LLM context
    pub description: String,

    /// HTTP endpoint of the backend service
    pub endpoint: String,

    /// HTTP method (GET, POST, PUT, DELETE)
    pub method: String,

    /// JSON Schema for tool input arguments
    pub input_schema: Value,

    /// Optional JSON Schema for tool output
    #[serde(skip_serializing_if = "Option::is_none")]
    pub output_schema: Option<Value>,

    /// Authentication type: "bearer", "service_account", "none"
    #[serde(default = "default_auth")]
    pub auth: String,

    /// Rate limit expression: "100/min", "1000/hour"
    #[serde(skip_serializing_if = "Option::is_none")]
    pub rate_limit: Option<String>,

    /// MCP tool annotations
    #[serde(skip_serializing_if = "Option::is_none")]
    pub annotations: Option<ToolAnnotationsCrd>,
}

fn default_auth() -> String {
    "none".to_string()
}

/// Tool status (updated by controller)
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema, Default)]
#[serde(rename_all = "camelCase")]
pub struct ToolStatus {
    /// Whether the tool is registered in the gateway
    #[serde(default)]
    pub registered: bool,

    /// Last time the tool was seen/updated
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_seen: Option<String>,

    /// Error message if registration failed
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

/// MCP tool annotations from CRD
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "camelCase")]
pub struct ToolAnnotationsCrd {
    /// If true, tool only reads data
    #[serde(skip_serializing_if = "Option::is_none")]
    pub read_only: Option<bool>,

    /// If true, tool may perform destructive actions
    #[serde(skip_serializing_if = "Option::is_none")]
    pub destructive: Option<bool>,

    /// If true, tool is idempotent
    #[serde(skip_serializing_if = "Option::is_none")]
    pub idempotent: Option<bool>,

    /// If true, tool interacts with external world
    #[serde(skip_serializing_if = "Option::is_none")]
    pub open_world: Option<bool>,
}

// =============================================================================
// ToolSet CRD
// =============================================================================

/// A collection of tools from an upstream MCP server
///
/// # Example YAML
///
/// ```yaml
/// apiVersion: gostoa.dev/v1alpha1
/// kind: ToolSet
/// metadata:
///   name: openai-tools
///   namespace: tenant-acme
/// spec:
///   upstream:
///     url: https://mcp.openai.com
///     transport: sse
///     auth:
///       type: bearer
///       secretRef: openai-api-key
///   tools: []  # Empty = all tools
/// ```
#[derive(CustomResource, Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[kube(
    group = "gostoa.dev",
    version = "v1alpha1",
    kind = "ToolSet",
    namespaced,
    status = "ToolSetStatus",
    printcolumn = r#"{"name":"Upstream","type":"string","jsonPath":".spec.upstream.url"}"#,
    printcolumn = r#"{"name":"Tools","type":"integer","jsonPath":".status.toolCount"}"#,
    printcolumn = r#"{"name":"Connected","type":"boolean","jsonPath":".status.connected"}"#
)]
#[serde(rename_all = "camelCase")]
pub struct ToolSetSpec {
    /// Upstream MCP server configuration
    pub upstream: UpstreamConfig,

    /// List of tool names to expose (empty = all tools)
    #[serde(default)]
    pub tools: Vec<String>,

    /// Prefix to add to tool names (to avoid collisions)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub prefix: Option<String>,
}

/// Upstream MCP server configuration
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "camelCase")]
pub struct UpstreamConfig {
    /// MCP server URL
    pub url: String,

    /// Transport type: "sse" or "streamable-http"
    #[serde(default = "default_transport")]
    pub transport: String,

    /// Authentication configuration
    #[serde(skip_serializing_if = "Option::is_none")]
    pub auth: Option<UpstreamAuth>,

    /// Connection timeout in seconds
    #[serde(skip_serializing_if = "Option::is_none")]
    pub timeout_seconds: Option<u32>,
}

fn default_transport() -> String {
    "sse".to_string()
}

/// Upstream authentication configuration
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "camelCase")]
pub struct UpstreamAuth {
    /// Auth type: "bearer" or "header"
    #[serde(rename = "type")]
    pub auth_type: String,

    /// K8s Secret reference containing the credential
    pub secret_ref: String,

    /// Key within the K8s Secret data map (default: "token")
    #[serde(
        default = "default_secret_key",
        skip_serializing_if = "Option::is_none"
    )]
    pub secret_key: Option<String>,

    /// Header name (for "header" type)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub header_name: Option<String>,
}

fn default_secret_key() -> Option<String> {
    Some("token".to_string())
}

/// ToolSet status
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema, Default)]
#[serde(rename_all = "camelCase")]
pub struct ToolSetStatus {
    /// Whether connected to upstream
    #[serde(default)]
    pub connected: bool,

    /// Number of tools discovered
    #[serde(default)]
    pub tool_count: u32,

    /// List of discovered tool names
    #[serde(default)]
    pub discovered_tools: Vec<String>,

    /// Last successful sync timestamp
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_sync: Option<String>,

    /// Error message if connection failed
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

// =============================================================================
// Skill CRD (CAB-1314)
// =============================================================================

/// CSS cascade context injection for AI agents
///
/// # Example YAML
///
/// ```yaml
/// apiVersion: gostoa.dev/v1alpha1
/// kind: Skill
/// metadata:
///   name: python-style
///   namespace: tenant-acme
/// spec:
///   name: Python Style Guide
///   scope: tenant
///   priority: 50
///   instructions: "Always use type hints and follow PEP 8."
///   enabled: true
/// ```
#[derive(CustomResource, Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[kube(
    group = "gostoa.dev",
    version = "v1alpha1",
    kind = "Skill",
    namespaced,
    status = "SkillStatus",
    printcolumn = r#"{"name":"Scope","type":"string","jsonPath":".spec.scope"}"#,
    printcolumn = r#"{"name":"Priority","type":"integer","jsonPath":".spec.priority"}"#,
    printcolumn = r#"{"name":"Enabled","type":"boolean","jsonPath":".spec.enabled"}"#,
    printcolumn = r#"{"name":"Registered","type":"boolean","jsonPath":".status.registered"}"#
)]
#[serde(rename_all = "camelCase")]
pub struct SkillSpec {
    /// Human-readable skill name
    pub name: String,

    /// Skill description for context
    #[serde(skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,

    /// CSS-like specificity scope: global, tenant, tool, user
    pub scope: String,

    /// Priority within same scope (0-100, higher wins)
    #[serde(default = "default_skill_priority")]
    pub priority: i32,

    /// System prompt instructions injected into agent context
    #[serde(skip_serializing_if = "Option::is_none")]
    pub instructions: Option<String>,

    /// Tool name this skill applies to (scope=tool)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tool_ref: Option<String>,

    /// User ID this skill applies to (scope=user)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub user_ref: Option<String>,

    /// Whether this skill is active
    #[serde(default = "default_skill_enabled")]
    pub enabled: bool,
}

fn default_skill_priority() -> i32 {
    50
}

fn default_skill_enabled() -> bool {
    true
}

/// Skill status (updated by controller)
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema, Default)]
#[serde(rename_all = "camelCase")]
pub struct SkillStatus {
    /// Whether the skill is registered in the resolver
    #[serde(default)]
    pub registered: bool,

    /// Last time the skill was seen/updated
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_seen: Option<String>,

    /// Error message if registration failed
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

// =============================================================================
// GuardrailPolicy CRD (CAB-1337 Phase 3)
// =============================================================================

/// Tenant-scoped guardrail policy configuration.
///
/// Overrides the global guardrails config on a per-tenant basis.
/// Namespace = tenant_id (same convention as Tool/ToolSet).
///
/// # Example YAML
///
/// ```yaml
/// apiVersion: gostoa.dev/v1alpha1
/// kind: GuardrailPolicy
/// metadata:
///   name: acme-guardrails
///   namespace: tenant-acme
/// spec:
///   piiEnabled: true
///   piiRedact: true
///   injectionEnabled: true
///   contentFilterEnabled: true
///   tokenBudgetLimit: 100000
///   allowedTools:
///     - catalog
///     - search
/// ```
#[derive(CustomResource, Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[kube(
    group = "gostoa.dev",
    version = "v1alpha1",
    kind = "GuardrailPolicy",
    namespaced,
    status = "GuardrailPolicyStatus",
    printcolumn = r#"{"name":"PII","type":"boolean","jsonPath":".spec.piiEnabled"}"#,
    printcolumn = r#"{"name":"Injection","type":"boolean","jsonPath":".spec.injectionEnabled"}"#,
    printcolumn = r#"{"name":"TokenLimit","type":"integer","jsonPath":".spec.tokenBudgetLimit"}"#,
    printcolumn = r#"{"name":"Active","type":"boolean","jsonPath":".status.active"}"#
)]
#[serde(rename_all = "camelCase")]
pub struct GuardrailPolicySpec {
    /// Enable PII scanning for this tenant (None = inherit global)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pii_enabled: Option<bool>,

    /// PII redact mode: true = redact and continue, false = reject request (None = inherit)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pii_redact: Option<bool>,

    /// Enable prompt injection scanning for this tenant (None = inherit global)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub injection_enabled: Option<bool>,

    /// Enable content filtering for this tenant (None = inherit global)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content_filter_enabled: Option<bool>,

    /// Per-tenant token budget limit in tokens/window (0 = inherit global default)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub token_budget_limit: Option<u64>,

    /// Additional regex patterns blocked for this tenant (on top of global rules)
    #[serde(default)]
    pub extra_blocked_patterns: Vec<String>,

    /// Restrict tool execution to this list (None = all tools allowed)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub allowed_tools: Option<Vec<String>>,
}

/// GuardrailPolicy status (updated by watcher)
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema, Default)]
#[serde(rename_all = "camelCase")]
pub struct GuardrailPolicyStatus {
    /// Whether this policy is active in the gateway
    #[serde(default)]
    pub active: bool,

    /// Timestamp when the policy was last applied
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_applied: Option<String>,

    /// Error message if policy application failed
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

// =============================================================================
// Tests
// =============================================================================

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn test_tool_spec_serialization() {
        let spec = ToolSpec {
            display_name: "Weather API".to_string(),
            description: "Get weather forecasts".to_string(),
            endpoint: "https://api.example.com/weather".to_string(),
            method: "POST".to_string(),
            input_schema: json!({
                "type": "object",
                "properties": {
                    "location": {"type": "string"}
                }
            }),
            output_schema: None,
            auth: "bearer".to_string(),
            rate_limit: Some("100/min".to_string()),
            annotations: Some(ToolAnnotationsCrd {
                read_only: Some(true),
                destructive: Some(false),
                idempotent: Some(true),
                open_world: Some(true),
            }),
        };

        let json = serde_json::to_value(&spec).unwrap();
        assert_eq!(json["displayName"], "Weather API");
        assert_eq!(json["annotations"]["readOnly"], true);
    }

    #[test]
    fn test_toolset_spec_serialization() {
        let spec = ToolSetSpec {
            upstream: UpstreamConfig {
                url: "https://mcp.example.com".to_string(),
                transport: "sse".to_string(),
                auth: Some(UpstreamAuth {
                    auth_type: "bearer".to_string(),
                    secret_ref: "api-token".to_string(),
                    secret_key: None,
                    header_name: None,
                }),
                timeout_seconds: Some(30),
            },
            tools: vec!["tool1".to_string()],
            prefix: Some("ext_".to_string()),
        };

        let json = serde_json::to_value(&spec).unwrap();
        assert_eq!(json["upstream"]["url"], "https://mcp.example.com");
        assert_eq!(json["prefix"], "ext_");
    }

    #[test]
    fn test_tool_status_default() {
        let status = ToolStatus::default();
        assert!(!status.registered);
        assert!(status.last_seen.is_none());
    }

    #[test]
    fn test_toolset_status_default() {
        let status = ToolSetStatus::default();
        assert!(!status.connected);
        assert_eq!(status.tool_count, 0);
    }

    #[test]
    fn test_skill_spec_serialization() {
        let spec = SkillSpec {
            name: "Python Style".to_string(),
            description: Some("PEP 8 conventions".to_string()),
            scope: "tenant".to_string(),
            priority: 80,
            instructions: Some("Use type hints.".to_string()),
            tool_ref: None,
            user_ref: None,
            enabled: true,
        };

        let json = serde_json::to_value(&spec).unwrap();
        assert_eq!(json["name"], "Python Style");
        assert_eq!(json["scope"], "tenant");
        assert_eq!(json["priority"], 80);
        assert_eq!(json["enabled"], true);
    }

    #[test]
    fn test_skill_status_default() {
        let status = SkillStatus::default();
        assert!(!status.registered);
        assert!(status.last_seen.is_none());
    }

    #[test]
    fn test_skill_spec_defaults() {
        let json_str = r#"{"name":"test","scope":"global"}"#;
        let spec: SkillSpec = serde_json::from_str(json_str).unwrap();
        assert_eq!(spec.priority, 50);
        assert!(spec.enabled);
        assert!(spec.description.is_none());
    }

    #[test]
    fn test_guardrail_policy_spec_serialization() {
        let spec = GuardrailPolicySpec {
            pii_enabled: Some(true),
            pii_redact: Some(false),
            injection_enabled: Some(true),
            content_filter_enabled: Some(true),
            token_budget_limit: Some(100_000),
            extra_blocked_patterns: vec!["confidential".to_string()],
            allowed_tools: Some(vec!["catalog".to_string(), "search".to_string()]),
        };

        let json = serde_json::to_value(&spec).unwrap();
        assert_eq!(json["piiEnabled"], true);
        assert_eq!(json["piiRedact"], false);
        assert_eq!(json["tokenBudgetLimit"], 100_000u64);
        assert_eq!(json["allowedTools"].as_array().unwrap().len(), 2);
        assert_eq!(json["extraBlockedPatterns"][0], "confidential");
    }

    #[test]
    fn test_guardrail_policy_spec_minimal() {
        let json_str = r#"{}"#;
        let spec: GuardrailPolicySpec = serde_json::from_str(json_str).unwrap();
        assert!(spec.pii_enabled.is_none());
        assert!(spec.injection_enabled.is_none());
        assert!(spec.allowed_tools.is_none());
        assert!(spec.extra_blocked_patterns.is_empty());
    }

    /// The chart CRD must accept exactly what the watcher deserializes.
    #[test]
    fn regression_chart_guardrail_policy_crd_matches_watched_type() {
        use kube::CustomResourceExt;

        /// Keep what decides validity: names, types, items and bounds.
        fn shape(schema: &Value) -> Value {
            let mut kept = json!({"type": schema["type"], "minimum": schema["minimum"].as_f64()});
            if schema["items"].is_object() {
                kept["items"] = shape(&schema["items"]);
            }
            for (name, property) in schema["properties"].as_object().into_iter().flatten() {
                kept["properties"][name] = shape(property);
            }
            kept
        }

        let path = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../charts/stoa-platform/crds/guardrailpolicies.gostoa.dev.yaml"
        );
        let chart: Value = serde_yaml::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
        let watched = serde_json::to_value(GuardrailPolicy::crd()).unwrap();
        for field in ["/metadata/name", "/spec/group", "/spec/scope"] {
            assert_eq!(chart.pointer(field), watched.pointer(field), "{field}");
        }
        for field in ["kind", "plural", "singular"] {
            assert_eq!(
                chart["spec"]["names"][field],
                watched["spec"]["names"][field]
            );
        }
        let versions = [&chart, &watched].map(|crd| &crd["spec"]["versions"][0]);
        for field in [
            "name",
            "served",
            "storage",
            "subresources",
            "additionalPrinterColumns",
        ] {
            assert_eq!(versions[0][field], versions[1][field], "{field}");
        }
        let [chart, watched] = versions.map(|version| &version["schema"]["openAPIV3Schema"]);
        assert_eq!(shape(chart), shape(watched));
        assert_eq!(chart["required"], watched["required"]);
    }

    #[test]
    fn test_guardrail_policy_status_default() {
        let status = GuardrailPolicyStatus::default();
        assert!(!status.active);
        assert!(status.last_applied.is_none());
        assert!(status.error.is_none());
    }
}
