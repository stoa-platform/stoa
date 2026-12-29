//! STOA Tool Registration — Native + Dynamic Discovery
//!
//! Phase 1: Native tools call CP API directly (no Python mcp-gateway).
//!
//! Flow:
//!   1. Register native tools
//!   2. Try `GET /v1/mcp/tools` on Control Plane → dynamic registration for unknown tools
//!   3. Try `GET /v1/mcp/generated-tools` → UAC-generated tools (CAB-606)
//!   4. Background task refreshes every 60s from CP (only registers non-native tools)

use std::sync::Arc;
use std::time::Duration;

use super::native_tool::{has_native_implementation, register_native_tools, POC_SECURITY_TOOL};
use super::proxy_tool::ProxyTool;
use super::{ToolRegistry, ToolSchema};
use crate::cache::PromptCache;
use crate::control_plane::{GeneratedToolDef, RemoteToolDef, ToolProxyClient};
use crate::mcp::handlers::ToolCatalogAuthorization;
use crate::mcp::session::SessionManager;
use crate::resilience::{
    retry_with_backoff, CircuitBreaker, CircuitBreakerError, CircuitBreakerRegistry, RetryConfig,
};
use crate::uac::Action;

/// Default refresh interval for tool discovery
const TOOL_REFRESH_INTERVAL: Duration = Duration::from_secs(60);

// The Control Plane can relay older gateway catalogs without identifying the backend.
// Keep these names out of proxy registration until an implementation is explicitly supported.
// Security introspection remains reserved for the PoC router.
const RETIRED_TOOL_NAMES: [&str; 6] = [
    "stoa_platform_info",
    "stoa_metrics",
    "stoa_logs",
    "stoa_alerts",
    "stoa_uac",
    POC_SECURITY_TOOL,
];

/// The whole prefix belongs to platform tools, so future names stay available.
/// The Kafka bridge tools (`kafka/bridge.rs`) are platform tools without that prefix.
pub(super) fn is_reserved_tool_name(name: &str) -> bool {
    name.starts_with("stoa_") || matches!(name, "kafka_publish" | "kafka_subscribe")
}

/// Names fixed in the gateway source, unlike the other names under the reserved prefix.
pub(super) fn is_builtin_tool_name(name: &str) -> bool {
    has_native_implementation(name)
        || matches!(
            name,
            "stoa_create_api" | "kafka_publish" | "kafka_subscribe"
        )
}

/// Convert a remote tool definition into a ProxyTool and register it.
/// Returns whether the definition was accepted.
fn register_remote_tool(
    registry: &ToolRegistry,
    def: &RemoteToolDef,
    cp: &Arc<ToolProxyClient>,
) -> bool {
    if has_native_implementation(&def.name) || RETIRED_TOOL_NAMES.contains(&def.name.as_str()) {
        tracing::debug!(tool = %def.name, "Skipping reserved tool from remote catalog");
        return false;
    }

    let tool_schema = ToolSchema {
        schema_type: def.input_schema.schema_type.clone(),
        properties: def.input_schema.properties.clone(),
        required: def.input_schema.required.clone(),
    };

    // Infer action from tool name
    let action = infer_action(&def.name);

    registry.register_if_absent(Arc::new(ProxyTool::new(
        &def.name,
        &def.description,
        tool_schema,
        action,
        cp.clone(),
    )))
}

/// Register a UAC-generated tool definition as a ProxyTool (CAB-606).
///
/// Generated tools use the naming convention `{contract}:{operation_id}` and
/// come from the Control Plane's `GET /v1/mcp/generated-tools` endpoint.
fn register_generated_tool(
    registry: &ToolRegistry,
    def: &GeneratedToolDef,
    cp: &Arc<ToolProxyClient>,
    tenant_id: &str,
) -> bool {
    if is_reserved_tool_name(&def.tool_name) {
        tracing::debug!(tool = %def.tool_name, "Skipping reserved tool from generated catalog");
        return false;
    }

    // Build input schema from the definition (or default to empty object)
    let tool_schema = match &def.input_schema {
        Some(schema_val) => {
            let properties: std::collections::HashMap<String, serde_json::Value> = schema_val
                .get("properties")
                .and_then(|p| serde_json::from_value(p.clone()).ok())
                .unwrap_or_default();
            let required: Vec<String> = schema_val
                .get("required")
                .and_then(|r| serde_json::from_value(r.clone()).ok())
                .unwrap_or_default();
            ToolSchema {
                schema_type: "object".to_string(),
                properties,
                required,
            }
        }
        None => ToolSchema {
            schema_type: "object".to_string(),
            properties: Default::default(),
            required: vec![],
        },
    };

    let inferred = infer_action(&def.tool_name);
    // Keep the existing audit/admin restriction when classifying the HTTP operation.
    let action = if inferred.is_admin() {
        inferred
    } else {
        super::dynamic_tool::action_for_http_method(def.http_method.as_deref().unwrap_or("POST"))
    };
    let description = def
        .description
        .clone()
        .unwrap_or_else(|| format!("UAC-generated tool: {}", def.tool_name));

    registry.register_if_absent(Arc::new(
        ProxyTool::new(
            &def.tool_name,
            &description,
            tool_schema,
            action,
            cp.clone(),
        )
        .with_tenant(tenant_id),
    ))
}

/// Infer UAC action from tool name convention
fn infer_action(tool_name: &str) -> Action {
    if tool_name.contains("security") || tool_name.contains("audit") {
        Action::ViewAudit
    } else if tool_name.contains("logs") {
        Action::ViewLogs
    } else if tool_name.contains("metrics") {
        Action::ViewMetrics
    } else if tool_name.contains("create") {
        Action::Create
    } else if tool_name.contains("update") {
        Action::Update
    } else if tool_name.contains("delete") {
        Action::Delete
    } else {
        Action::Read
    }
}

// ─── Native + Dynamic Discovery ───────────────────────────────────

/// Register native tools and try to discover additional tools from CP.
///
/// Native tools are always registered and call CP API directly when needed.
/// Additional tools discovered from CP are registered as ProxyTool (fallback).
/// Phase 6: CP discovery is wrapped with circuit breaker + retry for resilience.
/// CAB-606: Also discovers UAC-generated tools from the generated-tools endpoint.
pub async fn discover_and_register(
    registry: Arc<ToolRegistry>,
    cp: &Arc<ToolProxyClient>,
    cb: Arc<CircuitBreaker>,
    catalog_authorization: ToolCatalogAuthorization,
    session_manager: Option<Arc<SessionManager>>,
    circuit_breakers: Option<Arc<CircuitBreakerRegistry>>,
    prompt_cache: Option<Arc<PromptCache>>,
) -> Result<usize, String> {
    // First, register all native tools
    let cp_url = cp.base_url();
    let http_client = cp.http_client().clone();
    register_native_tools(
        &registry,
        http_client,
        cp_url,
        catalog_authorization,
        session_manager,
        circuit_breakers,
        prompt_cache,
    );

    // Then, try to discover additional tools from CP (with circuit breaker + retry)
    let defs_result = discover_with_resilience(cp, &cb).await;

    match defs_result {
        Ok(defs) => {
            let mut proxy_count = 0;
            for def in &defs {
                if register_remote_tool(&registry, def, cp) {
                    proxy_count += 1;
                }
            }
            if proxy_count > 0 {
                tracing::info!(proxy_count, "Additional tools registered via CP proxy");
            }
        }
        Err(e) => {
            tracing::warn!(error = %e, "CP unreachable — using native tools only");
        }
    }

    // Generated tools require a concrete tenant; refreshed on tenant requests.
    Ok(registry.count())
}

/// Discover tools from CP with circuit breaker + retry.
///
/// The circuit breaker fast-fails when CP is known to be down.
/// Retry handles transient network issues with exponential backoff.
async fn discover_with_resilience(
    cp: &Arc<ToolProxyClient>,
    cb: &Arc<CircuitBreaker>,
) -> Result<Vec<RemoteToolDef>, String> {
    let retry_config = RetryConfig {
        max_attempts: 2,
        initial_delay: Duration::from_millis(500),
        ..RetryConfig::default()
    };

    let cp_ref = cp.clone();
    let cb_ref = cb.clone();

    retry_with_backoff(&retry_config, "cp-discover-tools", || {
        let cp_inner = cp_ref.clone();
        let cb_inner = cb_ref.clone();
        async move {
            match cb_inner.call(cp_inner.discover_tools()).await {
                Ok(defs) => Ok(defs),
                Err(CircuitBreakerError::CircuitOpen) => {
                    Err("Circuit breaker open — CP API unavailable".to_string())
                }
                Err(CircuitBreakerError::OperationFailed(e)) => Err(e),
            }
        }
    })
    .await
}

/// Start a background task that periodically refreshes tools from CP.
/// Only registers tools that don't have native implementations.
/// Phase 6: Uses circuit breaker + retry for resilient discovery.
pub fn start_tool_refresh_task(
    registry: Arc<ToolRegistry>,
    cp: Arc<ToolProxyClient>,
    cb: Arc<CircuitBreaker>,
) {
    tokio::spawn(async move {
        loop {
            tokio::time::sleep(TOOL_REFRESH_INTERVAL).await;

            match discover_with_resilience(&cp, &cb).await {
                Ok(defs) => {
                    let mut new_count = 0;
                    for def in &defs {
                        if register_remote_tool(&registry, def, &cp) {
                            new_count += 1;
                        }
                    }
                    if new_count > 0 {
                        tracing::info!(new_count, "New proxy tools discovered from CP");
                    }
                }
                Err(e) => {
                    tracing::debug!(error = %e, "Tool refresh from CP failed (keeping existing tools)");
                }
            }

            // Generated tools are refreshed only with a verified tenant context.
        }
    });
}

// ─── Per-Tenant Refresh (CAB-1317 Phase 2) ────────────────────────

/// Refresh tools for a specific tenant by re-discovering from CP.
///
/// Only registers NEW tools that don't already have native implementations.
/// Marks the tenant as freshly loaded in the registry (staleness tracking).
/// Called by handlers.rs stale-while-revalidate logic.
/// CAB-606: Also discovers tenant-scoped generated tools.
pub async fn refresh_tools_for_tenant(
    registry: &Arc<ToolRegistry>,
    cp: &Arc<ToolProxyClient>,
    cb: Arc<CircuitBreaker>,
    tenant_id: &str,
) -> Result<usize, String> {
    // CAB-1558: Always mark tenant as loaded, even on discovery failure.
    // Without this, a failed refresh leaves the tenant "never loaded" —
    // every subsequent request retriggers a synchronous HTTP call to the
    // control plane, creating a retry storm that tanks p95 latency.
    // The TTL-based refresh (default 300s) will reattempt later.
    let start = std::time::Instant::now();
    let defs = match discover_with_resilience(cp, &cb).await {
        Ok(d) => {
            crate::metrics::record_tool_discovery(
                tenant_id,
                "success",
                start.elapsed().as_secs_f64(),
            );
            d
        }
        Err(e) => {
            crate::metrics::record_tool_discovery(
                tenant_id,
                "failure",
                start.elapsed().as_secs_f64(),
            );
            registry.mark_loaded(tenant_id);
            tracing::warn!(
                tenant_id = %tenant_id,
                error = %e,
                "Tool discovery failed — marked loaded to prevent retry storm (CAB-1558)"
            );
            return Err(e);
        }
    };
    let mut new_count = 0;
    for def in &defs {
        if register_remote_tool(registry, def, cp) {
            new_count += 1;
        }
    }

    // CAB-606: Generated tools also use the Control Plane invocation proxy.
    match cp.discover_generated_tools(tenant_id).await {
        Ok(gen_tools) => {
            for def in &gen_tools {
                if register_generated_tool(registry, def, cp, tenant_id) {
                    new_count += 1;
                }
            }
        }
        Err(e) => {
            tracing::debug!(
                tenant_id = %tenant_id,
                error = %e,
                "Generated tools discovery failed for tenant (CAB-606)"
            );
        }
    }

    registry.mark_loaded(tenant_id);
    if new_count > 0 {
        tracing::info!(new_count, tenant_id = %tenant_id, "Tenant tool refresh: new tools registered");
    }
    Ok(new_count)
}

// ─── Legacy Fallback (kept for compatibility) ─────────────────────

/// Register the static STOA proxy catalog (legacy fallback).
///
/// Used when `STOA_NATIVE_TOOLS_ENABLED=false` to proxy calls through the Control Plane.
pub fn register_static_tools(registry: &ToolRegistry, cp: Arc<ToolProxyClient>) {
    use serde_json::json;

    /// Helper to build a ToolSchema from JSON properties
    fn schema(props: serde_json::Value, required: Vec<&str>) -> ToolSchema {
        ToolSchema {
            schema_type: "object".into(),
            properties: serde_json::from_value(props).unwrap_or_default(),
            required: required.iter().map(|s| s.to_string()).collect(),
        }
    }

    // stoa_platform_health
    registry.register(Arc::new(ProxyTool::new(
        "stoa_platform_health",
        "Health check all platform components (Gateway, Keycloak, Database, Kafka)",
        schema(
            json!({
                "components": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Specific components to check"
                }
            }),
            vec![],
        ),
        Action::Read,
        cp.clone(),
    )));

    // stoa_tools
    registry.register(Arc::new(ProxyTool::new(
        "stoa_tools",
        "Tool discovery: list, schema, search",
        schema(
            json!({
                "action": {"type": "string", "enum": ["list", "schema", "search"]},
                "tool_name": {"type": "string"},
                "query": {"type": "string"}
            }),
            vec!["action"],
        ),
        Action::Read,
        cp.clone(),
    )));

    // stoa_tenants
    registry.register(Arc::new(ProxyTool::new(
        "stoa_tenants",
        "List accessible tenants (admin only)",
        schema(
            json!({
                "include_inactive": {"type": "boolean", "default": false}
            }),
            vec![],
        ),
        Action::Read,
        cp.clone(),
    )));

    // stoa_catalog
    registry.register(Arc::new(ProxyTool::new(
        "stoa_catalog",
        "API catalog: list, get, search, versions, categories",
        schema(
            json!({
                "action": {"type": "string", "enum": ["list", "get", "search", "versions", "categories"]},
                "api_id": {"type": "string"},
                "query": {"type": "string"},
                "status": {"type": "string", "enum": ["active", "deprecated", "draft"]},
                "category": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "page": {"type": "integer", "default": 1},
                "page_size": {"type": "integer", "default": 20}
            }),
            vec!["action"],
        ),
        Action::Read,
        cp.clone(),
    )));

    // stoa_api_spec
    registry.register(Arc::new(ProxyTool::new(
        "stoa_api_spec",
        "API specification: openapi, docs, endpoints",
        schema(
            json!({
                "action": {"type": "string", "enum": ["openapi", "docs", "endpoints"]},
                "api_id": {"type": "string"},
                "format": {"type": "string", "enum": ["json", "yaml"], "default": "json"},
                "version": {"type": "string"},
                "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]}
            }),
            vec!["action", "api_id"],
        ),
        Action::Read,
        cp.clone(),
    )));

    // stoa_subscription
    registry.register(Arc::new(ProxyTool::new(
        "stoa_subscription",
        "Subscriptions: list, get, create, cancel, credentials, rotate_key",
        schema(
            json!({
                "action": {"type": "string", "enum": ["list", "get", "create", "cancel", "credentials", "rotate_key"]},
                "subscription_id": {"type": "string"},
                "api_id": {"type": "string"},
                "plan": {"type": "string"},
                "status": {"type": "string", "enum": ["active", "pending", "suspended", "cancelled"]},
                "reason": {"type": "string"},
                "grace_period_hours": {"type": "integer", "default": 24}
            }),
            vec!["action"],
        ),
        Action::Read,
        cp.clone(),
    )));

    tracing::info!(
        tool_count = registry.count(),
        "Static STOA tools registered (LEGACY: proxy mode)"
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::control_plane::tool_proxy::{RemoteToolDef, RemoteToolSchema};
    use crate::mcp::tools::ToolRegistry;
    use std::sync::Arc;

    // ─── infer_action ──────────────────────────────────────────

    #[test]
    fn infer_action_security() {
        assert_eq!(infer_action("stoa_security"), Action::ViewAudit);
        assert_eq!(infer_action("audit_log"), Action::ViewAudit);
    }

    #[test]
    fn infer_action_logs() {
        assert_eq!(infer_action("stoa_logs"), Action::ViewLogs);
    }

    #[test]
    fn infer_action_metrics() {
        assert_eq!(infer_action("stoa_metrics"), Action::ViewMetrics);
    }

    #[test]
    fn infer_action_create() {
        assert_eq!(infer_action("create_api"), Action::Create);
    }

    #[test]
    fn infer_action_update() {
        assert_eq!(infer_action("update_policy"), Action::Update);
    }

    #[test]
    fn infer_action_delete() {
        assert_eq!(infer_action("delete_subscription"), Action::Delete);
    }

    #[test]
    fn infer_action_default_read() {
        assert_eq!(infer_action("stoa_catalog"), Action::Read);
        assert_eq!(infer_action("unknown_tool"), Action::Read);
    }

    // ─── register_remote_tool ──────────────────────────────────

    #[test]
    fn regression_rejects_retired_remote_names_with_changed_descriptions() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(ToolProxyClient::new("http://localhost:8000", None));
        for (name, description) in [
            (
                "stoa_platform_info",
                "Get STOA platform version, status, and available features",
            ),
            ("stoa_metrics", "API metrics: usage, latency, errors, quota"),
            ("stoa_logs", "API logs: search, recent"),
            ("stoa_alerts", "Alerts: list, acknowledge"),
            ("stoa_uac", "UAC contracts: list, get, validate, sla"),
            (
                "stoa_security",
                "Security: audit_log, check_permissions, list_policies",
            ),
        ] {
            for description in [description.to_string(), format!("{description} ")] {
                let mut def = make_remote_def(name);
                def.description = description;
                assert!(!register_remote_tool(&registry, &def, &cp), "{name}");
            }
            assert!(registry.get(name).is_none(), "{name}");
        }
    }

    #[tokio::test]
    async fn regression_cp_discovery_keeps_retired_tools_out_of_both_catalogs() {
        use crate::config::{Config, Environment};
        use crate::state::AppState;
        use wiremock::matchers::{method, path, query_param};
        use wiremock::{Mock, MockServer, ResponseTemplate};

        let cp_server = MockServer::start().await;
        let retired = [
            "stoa_platform_info",
            "stoa_metrics",
            "stoa_logs",
            "stoa_alerts",
            "stoa_uac",
            "stoa_security",
        ];
        let remote_tools: Vec<_> = retired
            .into_iter()
            .chain(["custom_weather_api"])
            .map(make_remote_def)
            .collect();
        let generated_tools: Vec<_> = retired
            .into_iter()
            .chain(["contract:read"])
            .map(make_generated_def)
            .collect();

        Mock::given(method("GET"))
            .and(path("/v1/mcp/tools"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "tools": remote_tools,
            })))
            .expect(3)
            .mount(&cp_server)
            .await;
        Mock::given(method("GET"))
            .and(path("/v1/mcp/generated-tools"))
            .and(query_param("tenant_id", "tenant-a"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "tenant_id": "tenant-a",
                "total": generated_tools.len(),
                "tools": generated_tools,
            })))
            .expect(2)
            .mount(&cp_server)
            .await;

        let cp = Arc::new(ToolProxyClient::new(&cp_server.uri(), None));
        for native_tools_enabled in [true, false] {
            let state = AppState::new(Config {
                environment: Environment::Dev,
                environment_explicit: true,
                native_tools_enabled,
                ..Config::default()
            });
            let registry = &state.tool_registry;
            let cb = &state.cp_circuit_breaker;
            let assert_retired_absent = || {
                let tools = registry.list(Some("tenant-a"));
                for name in retired {
                    assert!(
                        !tools.iter().any(|tool| tool.name == name),
                        "{name}, native_tools_enabled={native_tools_enabled}",
                    );
                    assert!(registry.get_for_tenant(name, "tenant-a").is_none());
                }
            };
            if native_tools_enabled {
                discover_and_register(
                    registry.clone(),
                    &cp,
                    cb.clone(),
                    ToolCatalogAuthorization::from_state(&state),
                    None,
                    None,
                    None,
                )
                .await
                .unwrap();
                assert!(registry.get("custom_weather_api").is_some());
            } else {
                register_static_tools(registry, cp.clone());
            }
            assert_retired_absent();

            let new_count = refresh_tools_for_tenant(registry, &cp, cb.clone(), "tenant-a")
                .await
                .unwrap();
            assert_eq!(new_count, if native_tools_enabled { 1 } else { 2 });
            assert!(registry.get("custom_weather_api").is_some());
            assert!(registry
                .get_for_tenant("contract:read", "tenant-a")
                .is_some());
            assert_retired_absent();
        }
    }

    #[tokio::test]
    async fn regression_refresh_counts_only_accepted_tools() {
        use wiremock::matchers::path;
        use wiremock::{Mock, MockServer, ResponseTemplate};

        let server = MockServer::start().await;
        let cp = Arc::new(ToolProxyClient::new(&server.uri(), None));
        let registry = Arc::new(ToolRegistry::new());
        assert!(register_generated_tool(
            &registry,
            &make_generated_def("foreign"),
            &cp,
            "tenant-a"
        ));
        let original = registry.get("foreign").unwrap();
        let generated = [
            "foreign",
            "stoa_create_api",
            "stoa_tools",
            "invalid name",
            "own",
            "own",
        ]
        .map(make_generated_def);
        for (route, response) in [
            (
                "/v1/mcp/tools",
                serde_json::json!({"tools": [make_remote_def("foreign"), make_remote_def("invalid name")]}),
            ),
            (
                "/v1/mcp/generated-tools",
                serde_json::json!({
                    "tenant_id": "tenant-b", "total": generated.len(), "tools": generated
                }),
            ),
        ] {
            Mock::given(path(route))
                .respond_with(ResponseTemplate::new(200).set_body_json(response))
                .mount(&server)
                .await;
        }
        let cb = CircuitBreaker::new("discovery", Default::default());
        for expected in [1, 0] {
            assert_eq!(
                refresh_tools_for_tenant(&registry, &cp, cb.clone(), "tenant-b")
                    .await
                    .unwrap(),
                expected
            );
            assert!(registry.has_been_loaded("tenant-b"));
            assert!(Arc::ptr_eq(&original, &registry.get("foreign").unwrap()));
            assert_eq!(registry.get("own").unwrap().tenant_id(), Some("tenant-b"));
            assert_eq!(registry.count(), 2);
        }
    }

    fn make_remote_def(name: &str) -> RemoteToolDef {
        RemoteToolDef {
            name: name.to_string(),
            description: format!("Remote {}", name),
            input_schema: RemoteToolSchema {
                schema_type: "object".to_string(),
                properties: Default::default(),
                required: vec![],
            },
        }
    }

    #[test]
    fn register_remote_tool_skips_native() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "http://localhost:8000",
            None,
        ));
        let def = make_remote_def("stoa_catalog"); // native tool
        register_remote_tool(&registry, &def, &cp);
        assert_eq!(registry.count(), 0); // should NOT register
    }

    #[test]
    fn register_remote_tool_registers_non_native() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "http://localhost:8000",
            None,
        ));
        let def = make_remote_def("custom_weather_api");
        register_remote_tool(&registry, &def, &cp);
        assert_eq!(registry.count(), 1);
        assert!(registry.get("custom_weather_api").is_some());
    }

    #[test]
    fn register_remote_tool_copies_schema() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "http://localhost:8000",
            None,
        ));
        let mut def = make_remote_def("my_tool");
        def.input_schema.required = vec!["action".to_string()];
        register_remote_tool(&registry, &def, &cp);

        let tool = registry.get("my_tool").unwrap();
        let schema = tool.input_schema();
        assert_eq!(schema.required, vec!["action".to_string()]);
    }

    // ─── register_generated_tool (CAB-606) ─────────────────────

    fn make_generated_def(name: &str) -> GeneratedToolDef {
        GeneratedToolDef {
            tool_name: name.to_string(),
            description: Some(format!("Generated: {}", name)),
            input_schema: Some(serde_json::json!({
                "type": "object",
                "properties": {
                    "id": {"type": "string"}
                },
                "required": ["id"]
            })),
            output_schema: None,
            backend_url: Some("https://api.example.com".to_string()),
            http_method: Some("POST".to_string()),
            path_pattern: Some("/v1/invoices".to_string()),
            version: "1.0.0".to_string(),
            enabled: true,
        }
    }

    #[test]
    fn register_generated_tool_creates_proxy() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "http://localhost:8000",
            None,
        ));
        let def = make_generated_def("billing:create_invoice");
        register_generated_tool(&registry, &def, &cp, "tenant-a");

        assert_eq!(registry.count(), 1);
        let tool = registry.get("billing:create_invoice").unwrap();
        assert_eq!(tool.name(), "billing:create_invoice");
        assert_eq!(tool.required_action(), Action::Create); // HTTP POST
    }

    #[test]
    fn generated_tool_action_from_http_method() {
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "https://cp.example",
            None,
        ));
        for (method, action) in [
            ("GET", Action::Read),
            ("POST", Action::Create),
            ("DELETE", Action::Delete),
            ("PATCH", Action::Update),
        ] {
            let registry = ToolRegistry::new();
            let mut def = make_generated_def("catalog:get_something");
            def.http_method = Some(method.to_string());
            register_generated_tool(&registry, &def, &cp, "tenant-a");
            assert_eq!(
                registry.get(&def.tool_name).unwrap().required_action(),
                action
            );
        }
        let registry = ToolRegistry::new();
        let mut audit = make_generated_def("catalog:audit_export");
        audit.http_method = Some("GET".to_string());
        register_generated_tool(&registry, &audit, &cp, "tenant-a");
        assert_eq!(
            registry.get(&audit.tool_name).unwrap().required_action(),
            Action::ViewAudit
        );
    }

    #[test]
    fn register_generated_tool_with_no_schema() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "http://localhost:8000",
            None,
        ));
        let def = GeneratedToolDef {
            tool_name: "simple_tool".to_string(),
            description: None,
            input_schema: None,
            output_schema: None,
            backend_url: None,
            http_method: None,
            path_pattern: None,
            version: "1.0.0".to_string(),
            enabled: true,
        };
        register_generated_tool(&registry, &def, &cp, "tenant-a");

        assert_eq!(registry.count(), 1);
        let tool = registry.get("simple_tool").unwrap();
        let schema = tool.input_schema();
        assert!(schema.properties.is_empty());
        assert!(schema.required.is_empty());
    }

    #[test]
    fn register_generated_tool_preserves_schema() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "http://localhost:8000",
            None,
        ));
        let def = make_generated_def("billing:create_invoice");
        register_generated_tool(&registry, &def, &cp, "tenant-a");

        let tool = registry.get("billing:create_invoice").unwrap();
        let schema = tool.input_schema();
        assert!(schema.properties.contains_key("id"));
        assert_eq!(schema.required, vec!["id".to_string()]);
    }

    #[test]
    fn regression_generated_tool_is_visible_only_to_discovery_owner() {
        let registry = ToolRegistry::new();
        let cp = Arc::new(crate::control_plane::ToolProxyClient::new(
            "invalid-url",
            None,
        ));
        register_generated_tool(
            &registry,
            &make_generated_def("contract:read"),
            &cp,
            "tenant-a",
        );
        registry.register_alias("legacy_read", "contract:read");
        assert_eq!(registry.list(Some("tenant-a")).len(), 1);
        assert!(registry.list(Some("tenant-b")).is_empty());
        assert!(registry
            .get_for_tenant("contract:read", "tenant-b")
            .is_none());
        assert!(registry.get_for_tenant("legacy_read", "tenant-b").is_none());
        assert!(registry.get_for_tenant("legacy_read", "tenant-a").is_some());
    }
}
