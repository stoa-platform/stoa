//! MCP Tool trait and registry
//!
//! Provides the Tool abstraction for MCP tools with proper action requirements.
//! Implements MCP 2025-03-26 spec: Tool annotations, outputSchema, etc.

use async_trait::async_trait;
use parking_lot::RwLock;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashMap;
use std::sync::Arc;

pub mod api_bridge;
pub mod dynamic_tool;
pub mod native_tool;
pub mod proxy_tool;
pub mod stoa_tools;
pub mod validation;

use super::elicitation::HumanApproval;
use crate::metrics::{exposes_tenant, GENERIC_TOOL_UPSTREAM};
use crate::resilience::CircuitBreaker;
use crate::uac::Action;

// ============================================
// MCP 2025-03-26: Tool Annotations
// ============================================

/// Tool annotations for MCP 2025-03-26 spec compliance
///
/// Provides hints to clients about tool behavior for better UX
/// (confirmations, caching, parallel execution).
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ToolAnnotations {
    /// Human-readable title for the tool
    #[serde(skip_serializing_if = "Option::is_none")]
    pub title: Option<String>,

    /// If true, tool only reads data (no side effects)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub read_only_hint: Option<bool>,

    /// If true, tool may perform destructive actions (delete, overwrite)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub destructive_hint: Option<bool>,

    /// If true, calling multiple times with same args = same result
    #[serde(skip_serializing_if = "Option::is_none")]
    pub idempotent_hint: Option<bool>,

    /// If true, tool interacts with external world (not closed system)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub open_world_hint: Option<bool>,
}

impl ToolAnnotations {
    /// Create annotations from a UAC Action
    ///
    /// Auto-derives hints based on action semantics:
    /// - Read/List → readOnlyHint: true, destructiveHint: false, idempotentHint: true
    /// - Create → readOnlyHint: false, destructiveHint: false, idempotentHint: false
    /// - Update → readOnlyHint: false, destructiveHint: false, idempotentHint: true
    /// - Delete → readOnlyHint: false, destructiveHint: true, idempotentHint: false
    pub fn from_action(action: Action) -> Self {
        match action {
            // Read operations
            Action::Read | Action::List | Action::Search => Self {
                read_only_hint: Some(true),
                destructive_hint: Some(false),
                idempotent_hint: Some(true),
                open_world_hint: Some(true), // Reads from external system
                ..Default::default()
            },
            // View operations (also read-only)
            Action::ViewMetrics | Action::ViewLogs | Action::ViewAudit => Self {
                read_only_hint: Some(true),
                destructive_hint: Some(false),
                idempotent_hint: Some(true),
                open_world_hint: Some(true),
                ..Default::default()
            },
            // Create operations
            Action::Create | Action::CreateApi | Action::Subscribe => Self {
                read_only_hint: Some(false),
                destructive_hint: Some(false),
                idempotent_hint: Some(false), // Create is not idempotent
                open_world_hint: Some(true),
                ..Default::default()
            },
            // Update operations
            Action::Update | Action::UpdateApi | Action::ManageSubscription => Self {
                read_only_hint: Some(false),
                destructive_hint: Some(false),
                idempotent_hint: Some(true), // PUT-style updates are idempotent
                open_world_hint: Some(true),
                ..Default::default()
            },
            // Delete operations
            Action::Delete | Action::DeleteApi | Action::Unsubscribe => Self {
                read_only_hint: Some(false),
                destructive_hint: Some(true), // Destructive!
                idempotent_hint: Some(false),
                open_world_hint: Some(true),
                ..Default::default()
            },
            // Publish/Deprecate (state changes, not destructive)
            Action::PublishApi | Action::DeprecateApi => Self {
                read_only_hint: Some(false),
                destructive_hint: Some(false),
                idempotent_hint: Some(true), // Publish is idempotent
                open_world_hint: Some(true),
                ..Default::default()
            },
            // Admin operations
            Action::ManageUsers | Action::ManageTenants | Action::ManageContracts => Self {
                read_only_hint: Some(false),
                destructive_hint: Some(false), // Could be destructive, but not always
                idempotent_hint: Some(false),
                open_world_hint: Some(true),
                ..Default::default()
            },
        }
    }

    /// Create annotations with a title
    pub fn with_title(mut self, title: impl Into<String>) -> Self {
        self.title = Some(title.into());
        self
    }
}

/// JSON Schema for tool parameters
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolSchema {
    #[serde(rename = "type")]
    pub schema_type: String,
    pub properties: HashMap<String, Value>,
    #[serde(skip_serializing_if = "Vec::is_empty", default)]
    pub required: Vec<String>,
}

/// Tool definition exposed via MCP (2025-03-26 spec)
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolDefinition {
    pub name: String,
    pub description: String,
    #[serde(rename = "inputSchema")]
    pub input_schema: ToolSchema,
    /// Optional output schema for structured tool responses (MCP 2025-03-26)
    #[serde(rename = "outputSchema", skip_serializing_if = "Option::is_none")]
    pub output_schema: Option<Value>,
    /// Tool behavior hints for clients (MCP 2025-03-26)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub annotations: Option<ToolAnnotations>,
    /// Owning tenant (None = global tool visible to all tenants)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tenant_id: Option<String>,
}

/// Result of tool execution
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolResult {
    pub content: Vec<ToolContent>,
    #[serde(rename = "isError", skip_serializing_if = "Option::is_none")]
    pub is_error: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type")]
pub enum ToolContent {
    #[serde(rename = "text")]
    Text { text: String },
    #[serde(rename = "image")]
    Image { data: String, mime_type: String },
    #[serde(rename = "resource")]
    Resource { uri: String, text: Option<String> },
}

impl ToolResult {
    pub fn text(text: impl Into<String>) -> Self {
        Self {
            content: vec![ToolContent::Text { text: text.into() }],
            is_error: None,
        }
    }
}

/// Context provided to tool during execution
#[derive(Clone)]
pub struct ToolContext {
    pub tenant_id: String,
    pub user_id: Option<String>,
    pub user_email: Option<String>,
    pub request_id: String,
    pub roles: Vec<String>,
    /// OAuth scopes from JWT (ADR-012 12-Scope Model)
    pub scopes: Vec<String>,
    /// Raw JWT token for forwarding to downstream services (Control Plane)
    pub raw_token: Option<String>,
    /// Result of validating the caller's privileged claims.
    pub admin_authorization: Result<(), &'static str>,
    /// Federation identity from validated claims.
    pub sub_account_id: Option<String>,
    pub master_account_id: Option<String>,
    /// Merged skill instructions from CSS cascade resolution (CAB-1365).
    /// Concatenated instructions from all matching skills, ordered by specificity.
    pub skill_instructions: Option<String>,
    /// Progress token from the client's `_meta.progressToken` (CAB-1345 Phase 3).
    /// When present, the tool can send incremental progress notifications over WebSocket.
    /// SSE connections always have this as `None` since SSE can't push mid-request.
    pub progress_token: Option<Value>,
    /// OAuth client ID (azp claim) used as consumer identifier for metrics (CAB-1782).
    /// Defaults to "unknown" for unauthenticated requests.
    pub consumer_id: String,
    /// A held idempotency reservation forbids resending any tool step.
    pub single_attempt: bool,
    /// True when the request originates from CP-API (X-Stoa-Source: control-plane).
    /// Prevents circular proxy: ProxyTool → CP-API → gateway → ProxyTool (infinite loop).
    pub from_control_plane: bool,
}

impl std::fmt::Debug for ToolContext {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("ToolContext")
            .field("tenant_id", &self.tenant_id)
            .field("user_id", &self.user_id)
            .field("user_email", &self.user_email)
            .field("request_id", &self.request_id)
            .field("roles", &self.roles)
            .field("scopes", &self.scopes)
            .field("raw_token", &self.raw_token.as_ref().map(|_| "[REDACTED]"))
            .field("admin_authorization", &self.admin_authorization)
            .field("sub_account_id", &self.sub_account_id)
            .field("master_account_id", &self.master_account_id)
            .field("skill_instructions", &self.skill_instructions)
            .field("progress_token", &self.progress_token)
            .field("consumer_id", &self.consumer_id)
            .field("single_attempt", &self.single_attempt)
            .field("from_control_plane", &self.from_control_plane)
            .finish()
    }
}

/// Keep the supplied client (including TLS settings), but make a reserved
/// POST body non-cloneable so reqwest cannot replay it on a 307 or 308.
pub(crate) async fn send_tool_post(
    request: reqwest::RequestBuilder,
    single_attempt: bool,
) -> reqwest::Result<reqwest::Response> {
    if !single_attempt {
        return request.send().await;
    }
    let (client, request) = request.build_split();
    let mut request = request?;
    if let Some(body) = request.body_mut().take() {
        *request.body_mut() = Some(reqwest::Body::wrap(body));
    }
    client.execute(request).await
}

/// The Tool trait - implement this for each MCP tool
#[async_trait]
pub trait Tool: Send + Sync {
    /// Tool name (must be unique)
    fn name(&self) -> &str;

    /// Human-readable description
    fn description(&self) -> &str;

    /// JSON Schema for input parameters
    fn input_schema(&self) -> ToolSchema;

    /// Optional JSON Schema for output (MCP 2025-03-26)
    /// Override this to provide structured output schema
    fn output_schema(&self) -> Option<Value> {
        None
    }

    /// Required UAC action to execute this tool. There is no default: a tool that
    /// does not state its action must not pass for a read.
    fn required_action(&self) -> Action;

    /// Owning tenant ID (None = global tool visible to all tenants)
    fn tenant_id(&self) -> Option<&str> {
        None
    }

    /// Aliases share the registered name. Shared tools isolate each caller's failures.
    fn circuit_breaker_key(&self, ctx: &ToolContext) -> String {
        match self.tenant_id() {
            Some(_) => format!("tool:{}", self.name()),
            None => format!("tool:{}:{}", self.name(), ctx.tenant_id),
        }
    }

    /// Prometheus `upstream` label of this tool's circuit. It must not identify a tenant.
    /// Override it when the tool knows more than its public name and visibility.
    fn circuit_breaker_upstream(&self) -> &str {
        tenant_free_upstream(self.name(), self.tenant_id())
    }

    /// Required ACR and maximum authentication age in seconds, independently optional.
    fn step_up(&self) -> (Option<&str>, Option<u64>) {
        (None, None)
    }

    fn requires_authorization_details(&self) -> bool {
        false
    }

    fn requires_human_approval(&self) -> bool {
        false
    }

    /// The checks on the caller that `execute` enforces and that need no arguments.
    /// Catalogs hide a tool that fails them, and the shared result cache is not used.
    fn check_caller(&self, _ctx: &ToolContext) -> Result<(), ToolError> {
        Ok(())
    }

    /// Only tools which carry numeric tokens through dispatch may opt in.
    fn preserves_literals(&self) -> bool {
        false
    }

    async fn execute_exact(
        &self,
        args: &super::strict::ToolArguments,
        ctx: &ToolContext,
        approval: Option<HumanApproval>,
    ) -> Result<ToolResult, ToolError> {
        self.execute_with_approval(args.value().clone(), ctx, approval)
            .await
    }

    async fn execute_with_approval(
        &self,
        args: Value,
        ctx: &ToolContext,
        _approval: Option<HumanApproval>,
    ) -> Result<ToolResult, ToolError> {
        self.execute(args, ctx).await
    }

    /// Execute the tool with given arguments
    async fn execute(&self, args: Value, ctx: &ToolContext) -> Result<ToolResult, ToolError>;

    /// Get tool definition for MCP tools/list (MCP 2025-03-26 compliant)
    fn definition(&self) -> ToolDefinition {
        // Auto-derive annotations from required_action
        let annotations = ToolAnnotations::from_action(self.required_action());

        ToolDefinition {
            name: self.name().to_string(),
            description: self.description().to_string(),
            input_schema: self.input_schema(),
            output_schema: self.output_schema(),
            annotations: Some(annotations),
            tenant_id: self.tenant_id().map(|s| s.to_string()),
        }
    }
}

/// Reduce a tool name to a label that cannot contain the tenant owning the tool.
///
/// `{tenant}:{contract}:{operation}` names keep their operation and `{tenant}_{tool}` names
/// lose their prefix. The generic label is used when the result still contains the owner,
/// and when the owner is unknown, since nothing then proves that the name is tenant-free.
pub(crate) fn tenant_free_upstream<'a>(name: &'a str, owner: Option<&str>) -> &'a str {
    if stoa_tools::is_builtin_tool_name(name) {
        return name;
    }
    let Some(owner) = owner else {
        return GENERIC_TOOL_UPSTREAM;
    };
    let operation = name.rsplit(':').find(|s| !s.is_empty()).unwrap_or(name);
    let operation = operation
        .strip_prefix(owner)
        .and_then(|rest| rest.strip_prefix('_'))
        .unwrap_or(operation);

    if exposes_tenant(operation, owner) {
        GENERIC_TOOL_UPSTREAM
    } else {
        operation
    }
}

/// Tool execution error
#[derive(Debug, thiserror::Error)]
pub enum ToolError {
    #[error("Invalid arguments: {0}")]
    InvalidArguments(String),

    #[error("Execution failed: {0}")]
    ExecutionFailed(String),

    /// Transport failure, timeout or HTTP 5xx. Keep the same masked wire format.
    #[error("Execution failed: {0}")]
    UpstreamUnavailable(String),

    #[error("Permission denied: {0}")]
    PermissionDenied(String),

    #[error("Not found: {0}")]
    NotFound(String),

    #[error("Internal error: {0}")]
    Internal(String),
}

pub(crate) fn record_tool_result(breaker: &CircuitBreaker, result: &Result<ToolResult, ToolError>) {
    match result {
        Ok(_) => breaker.record_success(),
        Err(ToolError::UpstreamUnavailable(_)) => breaker.record_failure(),
        // Client and validation errors provide no evidence of upstream health.
        Err(_) => {}
    }
}

/// The contract belongs to the current registration. Replacing a tool drops
/// the previous contract's claim to its name.
struct RegisteredTool {
    tool: Arc<dyn Tool>,
    contract: Option<String>,
}

/// Tools and aliases share one lock, so a lookup never sees one without the other.
#[derive(Default)]
struct RegistryState {
    tools: HashMap<String, RegisteredTool>,
    /// Old name → new name mapping for migrated tools (CAB-606).
    /// When a client calls a tool by its old name, the alias resolves to the
    /// canonical name and a deprecation warning is logged.
    aliases: HashMap<String, String>,
}

fn registration_error(name: &str, message: &str) -> validation::ValidationErrors {
    validation::ValidationErrors {
        tool_name: name.into(),
        errors: vec![validation::ValidationError {
            field: "name".into(),
            message: message.into(),
        }],
    }
}

impl RegistryState {
    /// Refuse a name held by another owner. The error never names that owner.
    fn check_owner(&self, tool: &dyn Tool) -> Result<(), validation::ValidationErrors> {
        let name = tool.name();
        let owner = tool.tenant_id();
        if owner.is_some_and(|tenant| tenant.trim().is_empty()) {
            return Err(registration_error(name, "invalid tool owner"));
        }
        if owner.is_some() && stoa_tools::is_reserved_tool_name(name) {
            return Err(registration_error(name, "reserved tool name"));
        }
        if (owner.is_some() && self.aliases.contains_key(name))
            || self
                .tools
                .get(name)
                .is_some_and(|entry| entry.tool.tenant_id() != owner)
        {
            return Err(registration_error(name, validation::NAME_COLLISION));
        }
        Ok(())
    }

    fn insert(&mut self, tool: Arc<dyn Tool>, contract: Option<String>) {
        let name = tool.name().to_owned();
        self.tools.insert(name, RegisteredTool { tool, contract });
    }

    fn remove_contract(&mut self, tenant: &str, contract: &str) -> usize {
        let before = self.tools.len();
        self.tools.retain(|_, entry| {
            entry.contract.as_deref() != Some(contract) || entry.tool.tenant_id() != Some(tenant)
        });
        before - self.tools.len()
    }
}

/// Registry of available tools with per-tenant staleness tracking (CAB-1317)
/// and alias support for migration (CAB-606).
pub struct ToolRegistry {
    state: RwLock<RegistryState>,
    /// Tracks when tools were last loaded for each tenant (CAB-1317 Phase 2).
    tenant_loaded_at: RwLock<HashMap<String, std::time::Instant>>,
    /// Guards against thundering herd: tracks which tenants have a background
    /// refresh in flight. Only one refresh per tenant at a time (CAB-1558).
    tenant_refreshing: RwLock<std::collections::HashSet<String>>,
}

impl ToolRegistry {
    pub fn new() -> Self {
        Self {
            state: RwLock::default(),
            tenant_loaded_at: RwLock::new(HashMap::new()),
            tenant_refreshing: RwLock::new(std::collections::HashSet::new()),
        }
    }

    /// Register a tool, rejecting it if validation fails (CAB-1551).
    ///
    /// Invalid tools are logged with a warning and silently dropped.
    /// Use [`try_register`] if you need the validation errors.
    pub fn register(&self, tool: Arc<dyn Tool>) {
        if let Err(e) = self.try_register(tool) {
            tracing::warn!(tool = %e.tool_name, errors = %e, "Rejecting MCP tool");
        }
    }

    /// Register a tool, returning validation errors if the definition is malformed (CAB-1551).
    pub fn try_register(&self, tool: Arc<dyn Tool>) -> Result<(), validation::ValidationErrors> {
        validation::validate_tool(tool.as_ref())?;
        tracing::info!(tool = %tool.name(), action = ?tool.required_action(), "Registering MCP tool");
        let mut state = self.state.write();
        state.check_owner(tool.as_ref())?;
        state.insert(tool, None);
        Ok(())
    }

    /// Register a tool for one tenant without replacing another owner's tool.
    #[cfg(any(feature = "k8s", test))]
    pub(crate) fn register_owned(
        &self,
        tool: Arc<dyn Tool>,
        tenant: &str,
    ) -> Result<(), validation::ValidationErrors> {
        Self::check_tenant(tool.as_ref(), tenant)?;
        self.try_register(tool)
    }

    fn check_tenant(tool: &dyn Tool, tenant: &str) -> Result<(), validation::ValidationErrors> {
        if tool.tenant_id() != Some(tenant) {
            return Err(registration_error(tool.name(), "invalid tool owner"));
        }
        Ok(())
    }

    /// Discovery only fills vacant names, including during concurrent refreshes.
    /// Returns whether the tool was added.
    pub(super) fn register_if_absent(&self, tool: Arc<dyn Tool>) -> bool {
        if let Err(e) = validation::validate_tool(tool.as_ref()) {
            tracing::warn!(tool = %e.tool_name, errors = %e, "Rejecting discovered MCP tool");
            return false;
        }
        let name = tool.name().to_owned();
        let mut state = self.state.write();
        if state.tools.contains_key(&name) || state.aliases.contains_key(&name) {
            return false;
        }
        if let Err(e) = state.check_owner(tool.as_ref()) {
            tracing::warn!(tool = %e.tool_name, errors = %e, "Rejecting discovered MCP tool");
            return false;
        }
        state.insert(tool, None);
        drop(state);
        tracing::info!(tool = %name, "Registered discovered MCP tool");
        true
    }

    /// Report why `replace_contract_tools` would refuse these tools.
    pub(crate) fn check_contract_tools(
        &self,
        tools: &[Arc<dyn Tool>],
    ) -> Result<(), validation::ValidationErrors> {
        for tool in tools {
            validation::validate_tool(tool.as_ref())?;
            self.state.read().check_owner(tool.as_ref())?;
        }
        Ok(())
    }

    /// Replace every tool of a contract, or change nothing if one of them is invalid.
    pub(crate) fn replace_contract_tools(
        &self,
        tenant: &str,
        contract: &str,
        tools: Vec<Arc<dyn Tool>>,
    ) -> Result<(), validation::ValidationErrors> {
        for tool in &tools {
            validation::validate_tool(tool.as_ref())?;
            Self::check_tenant(tool.as_ref(), tenant)?;
        }
        let mut state = self.state.write();
        for tool in &tools {
            state.check_owner(tool.as_ref())?;
        }
        // No fallible work after this point. Readers see either complete version.
        state.remove_contract(tenant, contract);
        for tool in tools {
            state.insert(tool, Some(contract.to_owned()));
        }
        Ok(())
    }

    /// Remove the tools a contract still holds and return how many were removed.
    pub(crate) fn remove_contract_tools(&self, tenant: &str, contract: &str) -> usize {
        self.state.write().remove_contract(tenant, contract)
    }

    /// Register an alias from an old tool name to a new canonical name (CAB-606).
    ///
    /// When `get(old_name)` is called, the registry will transparently resolve
    /// to the tool registered under `new_name` and log a deprecation warning.
    pub fn register_alias(&self, old_name: &str, new_name: &str) {
        tracing::info!(
            old_name = %old_name,
            new_name = %new_name,
            "Registering tool alias (migration)"
        );
        self.state
            .write()
            .aliases
            .insert(old_name.to_string(), new_name.to_string());
    }

    /// Get a tool by name, checking aliases if the direct lookup misses (CAB-606).
    pub fn get(&self, name: &str) -> Option<Arc<dyn Tool>> {
        let state = self.state.read();
        if let Some(entry) = state.tools.get(name) {
            return Some(entry.tool.clone());
        }
        let canonical = state.aliases.get(name)?;
        tracing::warn!(
            old_name = %name,
            new_name = %canonical,
            "Tool called by deprecated name — use the new name instead"
        );
        state.tools.get(canonical).map(|entry| entry.tool.clone())
    }

    /// Resolve aliases first, then keep only tools shared by every tenant.
    pub(crate) fn get_global(&self, name: &str) -> Option<Arc<dyn Tool>> {
        self.get(name).filter(|tool| tool.tenant_id().is_none())
    }

    /// Resolve aliases first, then apply the same ownership rule as tools/list.
    pub fn get_for_tenant(&self, name: &str, tenant_id: &str) -> Option<Arc<dyn Tool>> {
        self.get(name)
            .filter(|tool| tool.tenant_id().is_none_or(|owner| owner == tenant_id))
    }

    /// List all tools, optionally filtered by tenant.
    ///
    /// When `tenant_id` is Some, returns:
    /// - Global tools (tenant_id = None in definition)
    /// - Tenant-specific tools whose tenant_id matches
    ///
    /// When `tenant_id` is None, returns all tools.
    pub fn list(&self, tenant_id: Option<&str>) -> Vec<ToolDefinition> {
        // A composed tool reads this registry to build its definition.
        // Release the lock before calling definition().
        self.list_tools(tenant_id)
            .into_iter()
            .map(|tool| tool.definition())
            .collect()
    }

    /// Snapshot the tools visible to a tenant so callers can inspect their execution policies.
    pub(super) fn list_tools(&self, tenant_id: Option<&str>) -> Vec<Arc<dyn Tool>> {
        self.state
            .read()
            .tools
            .values()
            .map(|entry| &entry.tool)
            .filter(|tool| {
                tenant_id.is_none_or(|tenant| tool.tenant_id().is_none_or(|owner| owner == tenant))
            })
            .cloned()
            .collect()
    }

    /// Get tool count
    pub fn count(&self) -> usize {
        self.state.read().tools.len()
    }

    /// Remove a global tool by name. A tenant's tool needs `unregister_owned`.
    pub fn unregister(&self, name: &str) -> bool {
        self.remove_if_owned(name, None)
    }

    /// Remove a tool only if this tenant owns it.
    #[cfg(any(feature = "k8s", test))]
    pub(crate) fn unregister_owned(&self, name: &str, tenant: &str) -> bool {
        self.remove_if_owned(name, Some(tenant))
    }

    fn remove_if_owned(&self, name: &str, owner: Option<&str>) -> bool {
        let mut state = self.state.write();
        let owned = state
            .tools
            .get(name)
            .is_some_and(|entry| entry.tool.tenant_id() == owner);
        if owned {
            state.tools.remove(name);
            tracing::info!(tool = %name, "MCP tool unregistered");
        }
        owned
    }

    /// Check if a tool exists
    pub fn exists(&self, name: &str) -> bool {
        self.state.read().tools.contains_key(name)
    }

    /// Get all tool names
    pub fn names(&self) -> Vec<String> {
        self.state.read().tools.keys().cloned().collect()
    }

    /// Get alias count (CAB-606)
    pub fn alias_count(&self) -> usize {
        self.state.read().aliases.len()
    }

    // === Staleness tracking (CAB-1317 Phase 2) ===

    /// Check if tools for a tenant are stale (older than `max_age`).
    /// Returns true if never loaded or if loaded longer than `max_age` ago.
    pub fn is_stale(&self, tenant_id: &str, max_age: std::time::Duration) -> bool {
        let loaded_at = self.tenant_loaded_at.read();
        match loaded_at.get(tenant_id) {
            None => true,
            Some(instant) => instant.elapsed() > max_age,
        }
    }

    /// Mark tools as freshly loaded for a tenant.
    pub fn mark_loaded(&self, tenant_id: &str) {
        self.tenant_loaded_at
            .write()
            .insert(tenant_id.to_string(), std::time::Instant::now());
    }

    /// Check if tools have ever been loaded for a tenant (CAB-1558).
    /// Returns true if cache exists (even if stale), false if never loaded.
    pub fn has_been_loaded(&self, tenant_id: &str) -> bool {
        self.tenant_loaded_at.read().contains_key(tenant_id)
    }

    /// Attempt to start a background refresh for a tenant (CAB-1558).
    /// Returns true if this caller "won" (no refresh in flight), false if
    /// another task is already refreshing. Prevents thundering herd when
    /// multiple VUs hit /tools/list concurrently on a stale cache.
    pub fn try_start_refresh(&self, tenant_id: &str) -> bool {
        self.tenant_refreshing.write().insert(tenant_id.to_string())
    }

    /// Mark a tenant refresh as complete, allowing future refreshes.
    pub fn finish_refresh(&self, tenant_id: &str) {
        self.tenant_refreshing.write().remove(tenant_id);
    }

    /// Get the age of the tool cache for a tenant (None if never loaded).
    pub fn tenant_cache_age(&self, tenant_id: &str) -> Option<std::time::Duration> {
        self.tenant_loaded_at
            .read()
            .get(tenant_id)
            .map(|instant| instant.elapsed())
    }
}

impl Default for ToolRegistry {
    fn default() -> Self {
        Self::new()
    }
}

// ============================================
// Example tool implementation
// ============================================

/// STOA Create API Tool — creates APIs in the Control Plane catalog via REST.
pub struct StoaCreateApiTool {
    client: reqwest::Client,
    cp_base_url: String,
}

impl StoaCreateApiTool {
    pub fn new(client: reqwest::Client, cp_base_url: String) -> Self {
        Self {
            client,
            cp_base_url: cp_base_url.trim_end_matches('/').to_string(),
        }
    }
}

#[async_trait]
impl Tool for StoaCreateApiTool {
    fn name(&self) -> &str {
        "stoa_create_api"
    }

    fn description(&self) -> &str {
        "Create a new API in the STOA catalog with OpenAPI specification"
    }

    fn input_schema(&self) -> ToolSchema {
        let mut properties = HashMap::new();
        properties.insert(
            "name".to_string(),
            serde_json::json!({
                "type": "string",
                "description": "API name (e.g., billing-api)"
            }),
        );
        properties.insert(
            "version".to_string(),
            serde_json::json!({
                "type": "string",
                "description": "API version (e.g., v1)"
            }),
        );
        properties.insert(
            "openapi_spec".to_string(),
            serde_json::json!({
                "type": "string",
                "description": "OpenAPI 3.x specification as JSON or YAML string"
            }),
        );

        ToolSchema {
            schema_type: "object".to_string(),
            properties,
            required: vec![
                "name".to_string(),
                "version".to_string(),
                "openapi_spec".to_string(),
            ],
        }
    }

    /// This tool requires CreateApi action
    fn required_action(&self) -> Action {
        Action::CreateApi
    }

    async fn execute(&self, args: Value, ctx: &ToolContext) -> Result<ToolResult, ToolError> {
        let name = args
            .get("name")
            .and_then(|v| v.as_str())
            .ok_or_else(|| ToolError::InvalidArguments("Missing 'name' field".into()))?;

        let version = args
            .get("version")
            .and_then(|v| v.as_str())
            .ok_or_else(|| ToolError::InvalidArguments("Missing 'version' field".into()))?;

        let openapi_spec = args
            .get("openapi_spec")
            .and_then(|v| v.as_str())
            .ok_or_else(|| ToolError::InvalidArguments("Missing 'openapi_spec' field".into()))?;

        let url = format!("{}/v1/tenants/{}/apis", self.cp_base_url, ctx.tenant_id);

        let payload = serde_json::json!({
            "name": name,
            "version": version,
            "openapi_spec": openapi_spec,
        });

        let mut req = self.client.post(&url).json(&payload);
        if let Some(token) = &ctx.raw_token {
            req = req.header("Authorization", format!("Bearer {}", token));
        }

        let resp = send_tool_post(req, ctx.single_attempt)
            .await
            .map_err(|_| ToolError::ExecutionFailed("CP API request failed".into()))?;

        let status = resp.status();
        if status.is_success() {
            let body: Value = resp.json().await.unwrap_or_else(
                |_| serde_json::json!({"status": "created", "name": name, "version": version}),
            );
            Ok(ToolResult::text(
                serde_json::to_string_pretty(&body)
                    .unwrap_or_else(|_| format!("API '{}' v{} created", name, version)),
            ))
        } else {
            Err(ToolError::ExecutionFailed(format!(
                "CP API returned {status}"
            )))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use wiremock::matchers::{body_json, method, path};
    use wiremock::{Mock, MockBuilder, MockServer, Request, ResponseTemplate};

    fn registry_tool(name: &str, owner: Option<&str>) -> Arc<dyn Tool> {
        let tool = dynamic_tool::DynamicTool::new(
            name,
            "Test tool",
            "http://localhost",
            "GET",
            dynamic_tool::schema_from_value(&json!({})),
            owner.unwrap_or("catalog"),
        );
        Arc::new(if owner.is_some() {
            tool
        } else {
            tool.into_public()
        })
    }

    #[test]
    fn registry_enforces_owner_matrix() {
        let owners = [None, Some("tenant-a"), Some("tenant-b")];
        for existing in owners {
            for incoming in owners {
                let registry = ToolRegistry::new();
                let original = registry_tool("lookup", existing);
                registry.try_register(original.clone()).unwrap();
                let allowed = existing == incoming;
                let check = |next: &Arc<dyn Tool>| {
                    let expected = if allowed { next } else { &original };
                    assert!(Arc::ptr_eq(&registry.get("lookup").unwrap(), expected));
                };
                let next = registry_tool("lookup", incoming);
                registry.register(next.clone());
                check(&next);
                let next = registry_tool("lookup", incoming);
                assert_eq!(registry.try_register(next.clone()).is_ok(), allowed);
                check(&next);
                if let Some(owner) = incoming {
                    let next = registry_tool("lookup", incoming);
                    assert_eq!(
                        registry.register_owned(next.clone(), owner).is_ok(),
                        allowed
                    );
                    check(&next);
                }
                assert_eq!(registry.unregister("lookup"), existing.is_none());
            }
        }
        let registry = ToolRegistry::new();
        assert!(registry
            .register_owned(registry_tool("valid", Some("tenant-a")), "tenant-b")
            .is_err());
        assert!(registry
            .register_owned(registry_tool("valid", None), "tenant-b")
            .is_err());
        assert!(registry
            .try_register(registry_tool("bad name", None))
            .is_err());
        assert_eq!(registry.count(), 0);
    }

    #[test]
    fn tenant_registration_cannot_mask_alias() {
        let registry = ToolRegistry::new();
        registry.register(registry_tool("private", Some("tenant-a")));
        registry.register(registry_tool("public", None));
        for target in ["private", "public", "missing"] {
            let alias = format!("old_{target}");
            registry.register_alias(&alias, target);
            for tenant in ["tenant-a", "tenant-b"] {
                assert!(registry
                    .try_register(registry_tool(&alias, Some(tenant)))
                    .is_err());
                let visible = target == "public" || (target == "private" && tenant == "tenant-a");
                for name in [alias.as_str(), target] {
                    assert_eq!(registry.get_for_tenant(name, tenant).is_some(), visible);
                }
            }
        }
    }

    /// Building the definition writes to the registry, so a held lock would deadlock.
    struct RegistryBackedTool(Arc<ToolRegistry>);

    #[async_trait]
    impl Tool for RegistryBackedTool {
        fn name(&self) -> &str {
            "registry_backed"
        }
        fn description(&self) -> &str {
            "Test tool"
        }
        fn input_schema(&self) -> ToolSchema {
            dynamic_tool::schema_from_value(&json!({}))
        }
        fn required_action(&self) -> Action {
            self.0.register_alias("old_name", self.name());
            Action::Read
        }
        async fn execute(&self, _: Value, _: &ToolContext) -> Result<ToolResult, ToolError> {
            Ok(ToolResult::text("ok"))
        }
    }

    #[test]
    fn regression_list_releases_the_lock_before_building_definitions() {
        let registry = Arc::new(ToolRegistry::new());
        registry.register(Arc::new(RegistryBackedTool(registry.clone())));
        let (tx, rx) = std::sync::mpsc::channel();
        let reader = registry.clone();
        std::thread::spawn(move || tx.send(reader.list(Some("tenant-a")).len()));
        let listed = rx.recv_timeout(std::time::Duration::from_secs(5));
        assert_eq!(listed.expect("list() deadlocked"), 1);
        assert!(registry.get("old_name").is_some());
    }

    fn create_api_args() -> Value {
        json!({"name": "billing", "version": "v1", "openapi_spec": "{}"})
    }

    fn create_api_post() -> MockBuilder {
        Mock::given(method("POST"))
            .and(path("/url-marker/v1/tenants/acme/apis"))
            .and(body_json(create_api_args()))
    }

    async fn execute_create_api(mock: Mock) -> Result<ToolResult, ToolError> {
        let server = MockServer::start().await;
        mock.expect(1).mount(&server).await;
        let tool = StoaCreateApiTool::new(
            reqwest::Client::new(),
            format!("{}/url-marker", server.uri()),
        );
        tool.execute(create_api_args(), &test_context()).await
    }

    async fn assert_create_api_failure(mock: Mock, expected: &str) {
        let result = execute_create_api(mock).await;
        let breaker = CircuitBreaker::new("create-api", Default::default());
        record_tool_result(&breaker, &result);
        let stats = breaker.stats();
        assert_eq!((stats.success_count, stats.failure_count), (0, 0));

        let Err(ToolError::ExecutionFailed(message)) = result else {
            panic!("Expected ExecutionFailed, got {result:?}");
        };
        assert_eq!(message, expected);
        assert!(!message.contains("body-marker"));
        assert!(!message.contains("url-marker"));
    }

    #[tokio::test]
    async fn regression_create_api_http_failures_keep_only_status() {
        for (status, expected) in [
            (403, "CP API returned 403 Forbidden"),
            (503, "CP API returned 503 Service Unavailable"),
        ] {
            let response = ResponseTemplate::new(status).set_body_string("body-marker");
            assert_create_api_failure(create_api_post().respond_with(response), expected).await;
        }
    }

    #[tokio::test]
    async fn regression_create_api_transport_failure_omits_url() {
        let mock = create_api_post().respond_with_err(|_: &Request| {
            std::io::Error::from(std::io::ErrorKind::ConnectionReset)
        });
        assert_create_api_failure(mock, "CP API request failed").await;
    }

    #[tokio::test]
    async fn test_create_api_success_and_fallback() {
        let created = json!({"id": "api-1", "name": "billing"});
        for (response, expected) in [
            (ResponseTemplate::new(201).set_body_json(&created), created),
            (
                ResponseTemplate::new(204),
                json!({"status": "created", "name": "billing", "version": "v1"}),
            ),
        ] {
            let result = execute_create_api(create_api_post().respond_with(response))
                .await
                .unwrap();
            assert_eq!(result.is_error, None);
            let [ToolContent::Text { text }] = result.content.as_slice() else {
                panic!("Expected a single text result");
            };
            assert_eq!(text, &serde_json::to_string_pretty(&expected).unwrap());
        }
    }

    #[test]
    fn test_tool_registry() {
        let registry = ToolRegistry::new();
        assert_eq!(registry.count(), 0);

        let tool = Arc::new(StoaCreateApiTool::new(
            reqwest::Client::new(),
            "http://localhost:8000".to_string(),
        ));

        registry.register(tool);
        assert_eq!(registry.count(), 1);

        let retrieved = registry.get("stoa_create_api");
        assert!(retrieved.is_some());
        assert_eq!(retrieved.unwrap().required_action(), Action::CreateApi);
    }

    #[test]
    fn test_tool_definition() {
        let tool =
            StoaCreateApiTool::new(reqwest::Client::new(), "http://localhost:8000".to_string());

        let def = tool.definition();
        assert_eq!(def.name, "stoa_create_api");
        assert!(!def.description.is_empty());
        assert_eq!(def.input_schema.required.len(), 3);
    }

    #[test]
    fn test_required_action_override() {
        let tool =
            StoaCreateApiTool::new(reqwest::Client::new(), "http://localhost:8000".to_string());

        // Should override default Read action
        assert_eq!(tool.required_action(), Action::CreateApi);
    }

    // === MCP 2025-03-26 Annotations Tests ===

    #[test]
    fn test_annotations_from_read_action() {
        let annotations = ToolAnnotations::from_action(Action::Read);
        assert_eq!(annotations.read_only_hint, Some(true));
        assert_eq!(annotations.destructive_hint, Some(false));
        assert_eq!(annotations.idempotent_hint, Some(true));
    }

    #[test]
    fn test_annotations_from_delete_action() {
        let annotations = ToolAnnotations::from_action(Action::Delete);
        assert_eq!(annotations.read_only_hint, Some(false));
        assert_eq!(annotations.destructive_hint, Some(true)); // Destructive!
        assert_eq!(annotations.idempotent_hint, Some(false));
    }

    #[test]
    fn test_annotations_from_create_action() {
        let annotations = ToolAnnotations::from_action(Action::Create);
        assert_eq!(annotations.read_only_hint, Some(false));
        assert_eq!(annotations.destructive_hint, Some(false));
        assert_eq!(annotations.idempotent_hint, Some(false)); // Create not idempotent
    }

    #[test]
    fn test_annotations_from_update_action() {
        let annotations = ToolAnnotations::from_action(Action::Update);
        assert_eq!(annotations.read_only_hint, Some(false));
        assert_eq!(annotations.destructive_hint, Some(false));
        assert_eq!(annotations.idempotent_hint, Some(true)); // Update is idempotent
    }

    #[test]
    fn test_tool_definition_includes_annotations() {
        let tool =
            StoaCreateApiTool::new(reqwest::Client::new(), "http://localhost:8000".to_string());
        let def = tool.definition();

        // CreateApi → not read-only, not destructive
        let annotations = def.annotations.expect("annotations should be present");
        assert_eq!(annotations.read_only_hint, Some(false));
        assert_eq!(annotations.destructive_hint, Some(false));
        assert_eq!(annotations.idempotent_hint, Some(false)); // Create is not idempotent
    }

    #[test]
    fn test_annotations_serialization() {
        let annotations = ToolAnnotations::from_action(Action::Read).with_title("Read Data");

        let json = serde_json::to_value(&annotations).unwrap();
        assert_eq!(json["title"], "Read Data");
        assert_eq!(json["readOnlyHint"], true);
        assert_eq!(json["destructiveHint"], false);
    }

    #[test]
    fn test_tool_definition_serialization_with_annotations() {
        let tool =
            StoaCreateApiTool::new(reqwest::Client::new(), "http://localhost:8000".to_string());
        let def = tool.definition();

        let json = serde_json::to_value(&def).unwrap();
        assert!(json.get("annotations").is_some());
        assert_eq!(json["annotations"]["readOnlyHint"], false);
    }

    // === Phase 7: Unregister Tests ===

    #[test]
    fn test_tool_registry_unregister() {
        let registry = ToolRegistry::new();

        let tool = Arc::new(StoaCreateApiTool::new(
            reqwest::Client::new(),
            "http://localhost:8000".to_string(),
        ));

        registry.register(tool);
        assert_eq!(registry.count(), 1);
        assert!(registry.exists("stoa_create_api"));

        // Unregister
        let removed = registry.unregister("stoa_create_api");
        assert!(removed);
        assert_eq!(registry.count(), 0);
        assert!(!registry.exists("stoa_create_api"));

        // tools/list should not show it
        let tools = registry.list(None);
        assert!(tools.is_empty());
    }

    #[test]
    fn test_tool_registry_unregister_nonexistent() {
        let registry = ToolRegistry::new();

        // Unregister non-existent tool
        let removed = registry.unregister("nonexistent_tool");
        assert!(!removed);
    }

    #[test]
    fn test_tool_registry_names() {
        let registry = ToolRegistry::new();

        let tool = Arc::new(StoaCreateApiTool::new(
            reqwest::Client::new(),
            "http://localhost:8000".to_string(),
        ));

        registry.register(tool);

        let names = registry.names();
        assert_eq!(names.len(), 1);
        assert!(names.contains(&"stoa_create_api".to_string()));
    }

    // === Tenant Filtering Tests (CAB-1250) ===

    #[test]
    fn test_list_no_filter_returns_all() {
        let registry = ToolRegistry::new();
        let tool = Arc::new(StoaCreateApiTool::new(
            reqwest::Client::new(),
            "http://localhost:8000".to_string(),
        ));
        registry.register(tool);
        // No tenant filter → returns all
        let tools = registry.list(None);
        assert_eq!(tools.len(), 1);
    }

    #[test]
    fn test_list_global_tool_visible_to_all_tenants() {
        let registry = ToolRegistry::new();
        // StoaCreateApiTool has no tenant_id override → global tool (tenant_id = None)
        let tool = Arc::new(StoaCreateApiTool::new(
            reqwest::Client::new(),
            "http://localhost:8000".to_string(),
        ));
        registry.register(tool);

        // Any tenant should see global tools
        let tools = registry.list(Some("acme"));
        assert_eq!(tools.len(), 1);
        let tools = registry.list(Some("other-tenant"));
        assert_eq!(tools.len(), 1);
    }

    #[test]
    fn test_tool_definition_tenant_id_none_by_default() {
        let tool =
            StoaCreateApiTool::new(reqwest::Client::new(), "http://localhost:8000".to_string());
        let def = tool.definition();
        assert!(def.tenant_id.is_none());
    }

    // === Staleness Tracking Tests (CAB-1317 Phase 2) ===

    #[test]
    fn test_is_stale_when_never_loaded() {
        let registry = ToolRegistry::new();
        // Never loaded → always stale
        assert!(registry.is_stale("acme", std::time::Duration::from_secs(300)));
    }

    #[test]
    fn test_is_stale_after_mark_loaded() {
        let registry = ToolRegistry::new();
        registry.mark_loaded("acme");
        // Just loaded → not stale with 5-min TTL
        assert!(!registry.is_stale("acme", std::time::Duration::from_secs(300)));
    }

    #[test]
    fn test_is_stale_with_zero_ttl() {
        let registry = ToolRegistry::new();
        registry.mark_loaded("acme");
        // Zero TTL → always stale (edge case)
        assert!(registry.is_stale("acme", std::time::Duration::from_secs(0)));
    }

    #[test]
    fn test_is_stale_different_tenants_independent() {
        let registry = ToolRegistry::new();
        registry.mark_loaded("acme");
        // acme loaded, other-tenant never loaded
        assert!(!registry.is_stale("acme", std::time::Duration::from_secs(300)));
        assert!(registry.is_stale("other-tenant", std::time::Duration::from_secs(300)));
    }

    #[test]
    fn test_mark_loaded_updates_timestamp() {
        let registry = ToolRegistry::new();
        registry.mark_loaded("acme");
        // Sleep to ensure measurable time difference between marks
        std::thread::sleep(std::time::Duration::from_millis(10));
        let age1 = registry.tenant_cache_age("acme").expect("should exist");
        registry.mark_loaded("acme");
        let age2 = registry.tenant_cache_age("acme").expect("should exist");
        // age2 is time since the SECOND mark_loaded, so it should be smaller
        assert!(age2 <= age1, "age2={age2:?} should be <= age1={age1:?}");
    }

    #[test]
    fn test_tenant_cache_age_none_when_never_loaded() {
        let registry = ToolRegistry::new();
        assert!(registry.tenant_cache_age("ghost").is_none());
    }

    #[test]
    fn test_has_been_loaded() {
        let registry = ToolRegistry::new();
        // Never loaded → false
        assert!(!registry.has_been_loaded("acme"));
        // After mark_loaded → true
        registry.mark_loaded("acme");
        assert!(registry.has_been_loaded("acme"));
        // Different tenant → still false
        assert!(!registry.has_been_loaded("other-tenant"));
    }

    // === Thundering Herd Prevention Tests (CAB-1558) ===

    #[test]
    fn test_try_start_refresh_returns_true_first_time() {
        let registry = ToolRegistry::new();
        // First call wins
        assert!(registry.try_start_refresh("acme"));
    }

    #[test]
    fn test_try_start_refresh_returns_false_when_in_flight() {
        let registry = ToolRegistry::new();
        // First call wins
        assert!(registry.try_start_refresh("acme"));
        // Second call for same tenant is blocked
        assert!(!registry.try_start_refresh("acme"));
    }

    #[test]
    fn test_try_start_refresh_different_tenants_independent() {
        let registry = ToolRegistry::new();
        // Different tenants can refresh simultaneously
        assert!(registry.try_start_refresh("acme"));
        assert!(registry.try_start_refresh("other-tenant"));
    }

    #[test]
    fn test_finish_refresh_allows_next_refresh() {
        let registry = ToolRegistry::new();
        assert!(registry.try_start_refresh("acme"));
        assert!(!registry.try_start_refresh("acme"));
        // After finish, next refresh is allowed
        registry.finish_refresh("acme");
        assert!(registry.try_start_refresh("acme"));
    }

    // === Regression: mark_loaded prevents retry storm on failure (PR #1228, CAB-1558) ===
    // Before the fix, a failed discovery left the tenant in "never loaded" state.
    // Every subsequent tool-not-found request re-triggered synchronous HTTP calls
    // to the control plane, causing a retry storm under arena benchmarks.
    // The fix: call mark_loaded() in both success and error paths.

    #[test]
    fn regression_mark_loaded_prevents_retry_storm_on_failure() {
        let registry = ToolRegistry::new();
        // Tenant never loaded → is_stale returns true
        assert!(registry.is_stale("failing-tenant", std::time::Duration::from_secs(300)));

        // Simulate the error path: discovery fails, but we still mark_loaded
        // (this is what refresh_tools_for_tenant does after PR #1228)
        registry.mark_loaded("failing-tenant");

        // After mark_loaded, is_stale must return false (no retry storm)
        assert!(
            !registry.is_stale("failing-tenant", std::time::Duration::from_secs(300)),
            "Tenant must be marked as loaded even after discovery failure to prevent retry storm"
        );
    }

    #[test]
    fn regression_has_been_loaded_true_after_error_path() {
        let registry = ToolRegistry::new();
        assert!(!registry.has_been_loaded("error-tenant"));

        // The error path in refresh_tools_for_tenant calls mark_loaded
        registry.mark_loaded("error-tenant");

        assert!(
            registry.has_been_loaded("error-tenant"),
            "has_been_loaded must return true after error-path mark_loaded (CAB-1558)"
        );
    }

    // === Alias Tests (CAB-606) ===

    #[test]
    fn test_register_alias_resolves() {
        let registry = ToolRegistry::new();
        let tool = Arc::new(StoaCreateApiTool::new(
            reqwest::Client::new(),
            "http://localhost:8000".to_string(),
        ));
        registry.register(tool);

        // Register alias: old_name → stoa_create_api
        registry.register_alias("create_api_legacy", "stoa_create_api");

        // Direct name works
        assert!(registry.get("stoa_create_api").is_some());
        // Alias resolves to same tool
        let aliased = registry.get("create_api_legacy");
        assert!(aliased.is_some());
        assert_eq!(aliased.unwrap().name(), "stoa_create_api");
    }

    #[test]
    fn test_alias_returns_none_when_target_missing() {
        let registry = ToolRegistry::new();
        registry.register_alias("old_tool", "nonexistent_tool");

        // Alias points to a tool that doesn't exist
        assert!(registry.get("old_tool").is_none());
    }

    #[test]
    fn test_alias_count() {
        let registry = ToolRegistry::new();
        assert_eq!(registry.alias_count(), 0);
        registry.register_alias("a", "b");
        registry.register_alias("c", "d");
        assert_eq!(registry.alias_count(), 2);
    }

    #[test]
    fn test_get_without_alias_returns_none() {
        let registry = ToolRegistry::new();
        // No tool, no alias → None
        assert!(registry.get("ghost_tool").is_none());
    }

    fn test_context() -> ToolContext {
        ToolContext {
            tenant_id: "acme".to_string(),
            user_id: Some("agent-1".to_string()),
            user_email: None,
            request_id: "req-1".to_string(),
            roles: vec!["reader".to_string()],
            scopes: vec![],
            raw_token: None,
            admin_authorization: Err("Admin action not permitted"),
            sub_account_id: None,
            master_account_id: None,
            skill_instructions: None,
            progress_token: None,
            consumer_id: "agent-1".to_string(),
            single_attempt: false,
            from_control_plane: false,
        }
    }

    #[test]
    fn test_tool_context_debug_redacts_raw_token() {
        let secret = "eyJhbGciOiJSUzI1NiJ9.super-secret-payload.signature";
        let ctx = ToolContext {
            raw_token: Some(secret.to_string()),
            ..test_context()
        };
        let rendered = format!("{ctx:?}");
        assert!(rendered.contains("[REDACTED]"));
        assert!(!rendered.contains(secret));
    }
}
