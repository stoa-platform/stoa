//! MCP REST Handlers
//!
//! REST-style endpoints for MCP tools (backward compat with non-SSE clients).
//!
//! Integrates all 4 CAB-1105 phases:
//! - Phase 1: JWT auth extraction → real user context flows to native tools
//! - Phase 2: OPA policy evaluation with real scopes/roles
//! - Phase 3: Kafka metering emission after every tool call
//! - Phase 4: Token optimization on responses (via X-Token-Optimization header)

use axum::{
    extract::State,
    http::{HeaderMap, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    Extension, Json,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, HashSet};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tracing::instrument::WithSubscriber;
use tracing::{debug, error, instrument, warn, Instrument};

use crate::auth::claims::Acr;
use crate::auth::sender_constraint::VerifiedSender;
use crate::auth::strong_auth::{filter_admin_scope, validate_privileged_claims};
use crate::cache::SemanticCache;
use crate::config::Config;
use crate::control_plane::{
    tool_permissions::PermissionState, ToolPermissionService, ToolProxyClient,
};
use crate::federation::context::allows_tool_call as federation_allows_tool_call;
use crate::federation::FederationCache;
use crate::guardrails::{GuardrailMetricDecision, GuardrailMetricEvent, GuardrailPolicyStore};
use crate::mcp::strict::ToolArguments;
use crate::mcp::tools::{
    record_tool_result, Tool, ToolContext, ToolDefinition, ToolError, ToolRegistry,
};
use crate::mcp::{elicitation, idempotency, pending_requests::ServerRequestResult, refusals};
use crate::metering::{
    cost::compute_cost, ErrorSnapshot, EventStatus, GatewaySnapshot, MeteringProducerTrait,
    ToolCallEvent,
};
use crate::metrics;
use crate::optimization::{OptimizationLevel, OptimizationSettings, TokenOptimizer};
use crate::policy::source_rights::{self, SourceRightsContext};
use crate::resilience::{CircuitBreaker, FallbackAuthorizer, FallbackCaller};
use crate::state::{AppState, PolicyCallerCtx, UacEnforcer};
use crate::uac::Action;

const MCP_GUARDRAIL_SURFACE: &str = "mcp";

// === Request/Response Types ===

#[derive(Debug, Deserialize)]
pub struct ToolsListRequest {}

#[derive(Debug, Serialize)]
pub struct ToolsListResponse {
    pub tools: Vec<ToolDefinition>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub next_cursor: Option<String>,
}

#[derive(Clone, Default)]
pub struct ToolsCallRequest {
    pub name: String,
    pub arguments: ToolArguments,
}

#[derive(Deserialize)]
pub(super) struct WireCall {
    pub name: String,
    #[serde(default)]
    pub arguments: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ToolsCallResponse {
    pub content: Vec<ToolContent>,
    #[serde(rename = "isError", skip_serializing_if = "Option::is_none")]
    pub is_error: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type")]
pub enum ToolContent {
    #[serde(rename = "text")]
    Text { text: String },
}

// === Authentication Context (Phase 1) ===

/// Identity used by every MCP transport. Only validated claims can populate it.
#[derive(Clone)]
pub(crate) struct AuthContext {
    acr: Option<Acr>,
    auth_time: Option<i64>,
    authorization_details: Option<Value>,
    pub(super) user_id: Option<String>,
    pub(super) user_email: Option<String>,
    pub(super) tenant_id: String,
    pub(super) roles: Vec<String>,
    pub(super) scopes: Vec<String>,
    pub(super) raw_token: Option<String>,
    pub(super) admin_authorization: Result<(), &'static str>,
    pub(super) sub_account_id: Option<String>,
    pub(super) master_account_id: Option<String>,
    pub(super) consumer_id: String,
}

pub(crate) type AuthError = (StatusCode, &'static str);

#[derive(Clone)]
pub(super) struct StepUpRequired(pub HeaderValue);

#[derive(Clone)]
pub(super) struct InvalidToolToken;

impl AuthContext {
    pub(super) fn challenge_only(&self) -> bool {
        matches!(self.acr, Some(Acr::Malformed))
    }

    /// Only disclose assurance requirements for a visible, non-administrative tool.
    /// Use the catalog scope policy here. The execution policy still runs with arguments.
    pub(super) fn challenge_tool(&self, state: &AppState, name: &str) -> Option<Arc<dyn Tool>> {
        let tool = state.tool_registry.get_for_tenant(name, &self.tenant_id)?;
        require_admin_action(self.admin_authorization, tool.required_action()).ok()?;
        if tool.step_up() == (None, None) {
            return None;
        }
        let ctx = self.tool_context(&HeaderMap::new(), String::new());
        check_tool_policy_with(&state.uac_enforcer, tool.as_ref(), &ctx, None, true).ok()?;
        Some(tool)
    }

    /// Match one RFC 9396 entry against the canonical tool and the forwarded arguments.
    /// Omitted arguments are null for REST and A2A, {} for MCP JSON-RPC.
    fn allows_tool_call(&self, tool: &dyn Tool, arguments: &ToolArguments) -> bool {
        let optional = !tool.requires_authorization_details();
        let Some(details) = &self.authorization_details else {
            return optional;
        };
        let Some(entries) = details.as_array() else {
            return false;
        };
        // Validate the entire array before accepting even a matching first entry.
        if entries.iter().any(|e| !e["type"].is_string()) {
            return false;
        }
        let mut calls = entries
            .iter()
            .filter(|e| e["type"] == "mcp_tool_call")
            .peekable();
        if calls.peek().is_none() {
            return optional;
        }
        if !tool.preserves_literals() && arguments.rewritten() {
            return false;
        }
        let Ok(hash) = arguments.digest() else {
            return false;
        };
        calls.any(|e| e["tool"] == tool.name() && e["args_sha256"] == hash)
    }

    fn step_up_challenge(&self, tool: &dyn Tool) -> Option<HeaderValue> {
        const ERROR: &str = r#"Bearer error="insufficient_user_authentication""#;
        let (acr, age) = tool.step_up();
        if acr.is_some_and(|a| !crate::uac::schema::valid_acr(a)) {
            return Some(HeaderValue::from_static(ERROR));
        }
        let fresh = age.is_none_or(|max| {
            let now = chrono::Utc::now().timestamp();
            self.auth_time
                .is_some_and(|t| t <= now && now.abs_diff(t) <= max)
        });
        // Malformed assurance can never reach approval, replay or execution.
        let sufficient = match &self.acr {
            Some(Acr::Malformed) => false,
            Some(Acr::Level(level)) => acr.is_none_or(|required| level == required),
            None => acr.is_none(),
        };
        if fresh && sufficient {
            return None;
        }
        let mut header = ERROR.to_owned();
        if let Some(acr) = acr {
            header.push_str(&format!(r#", acr_values="{acr}""#));
        }
        if let Some(age) = age {
            header.push_str(&format!(r#", max_age="{age}""#));
        }
        Some(HeaderValue::from_str(&header).unwrap_or_else(|_| HeaderValue::from_static(ERROR)))
    }

    pub(super) fn delegation_chain(&self) -> Vec<String> {
        let accounts = self.master_account_id.iter().chain(&self.sub_account_id);
        accounts.cloned().collect()
    }

    pub(super) fn tool_context(&self, headers: &HeaderMap, request_id: String) -> ToolContext {
        ToolContext {
            tenant_id: self.tenant_id.clone(),
            user_id: self.user_id.clone(),
            user_email: self.user_email.clone(),
            request_id,
            roles: self.roles.clone(),
            scopes: self.scopes.clone(),
            raw_token: self.raw_token.clone(),
            admin_authorization: self.admin_authorization,
            sub_account_id: self.sub_account_id.clone(),
            master_account_id: self.master_account_id.clone(),
            consumer_id: self.consumer_id.clone(),
            single_attempt: false,
            from_control_plane: headers
                .get("x-stoa-source")
                .and_then(|value| value.to_str().ok())
                == Some("control-plane"),
            progress_token: None,
            skill_instructions: None,
        }
    }

    async fn check_tool_allowlists(
        &self,
        state: &AppState,
        requested: &str,
        canonical: &str,
    ) -> Result<(), String> {
        if let (true, Some(sub_id)) = (
            state.config.federation_enabled,
            self.sub_account_id.as_deref(),
        ) {
            let Some(master_id) = self.master_account_id.as_deref() else {
                return Err(format!("'{requested}' is not allowed for this sub-account"));
            };
            let allowed_tools = state
                .federation_cache
                .get_allowed_tools(sub_id, &self.tenant_id, master_id)
                .await;
            if !federation_allows_tool_call(allowed_tools.as_ref(), requested, canonical) {
                metrics::record_federation_request(sub_id, master_id, "denied");
                return Err(format!("'{requested}' is not allowed for this sub-account"));
            }
        }
        if !state
            .guardrail_policy_store
            .is_tool_call_allowed(&self.tenant_id, requested, canonical)
        {
            return Err(format!("'{requested}' is not permitted for this tenant"));
        }
        Ok(())
    }
}

pub(crate) fn guardrails_for(
    state: &AppState,
    tenant: &str,
) -> crate::guardrails::GuardrailsConfig {
    let global_guardrails_cfg = crate::guardrails::GuardrailsConfig {
        pii_enabled: state.config.guardrails_pii_enabled,
        pii_redact: state.config.guardrails_pii_redact,
        injection_enabled: state.config.guardrails_injection_enabled,
        content_filter_enabled: state.config.guardrails_content_filter_enabled,
        prompt_guard_enabled: state.config.prompt_guard_enabled,
        prompt_guard_action: state.config.prompt_guard_action,
    };
    state
        .guardrail_policy_store
        .resolve(tenant, &global_guardrails_cfg)
}

/// Authorize A2A using the same identity, CP permissions, allowlists and OPA policy as MCP.
pub(crate) async fn request_tool_context(
    state: &AppState,
    headers: &HeaderMap,
    tool_name: &str,
    arguments: &ToolArguments,
) -> Result<(ToolContext, Arc<dyn Tool>), AuthError> {
    let auth = extract_auth_context(state, headers).await?;
    // Resolve aliases before deciding so the canonical tool is what gets
    // authorized. An unknown name is still checked under the requested name
    // first, so the catalogue is not disclosed to callers without permission.
    let tool = state
        .tool_registry
        .get_for_tenant(tool_name, &auth.tenant_id);
    let canonical_name = tool.as_ref().map_or(tool_name, |tool| tool.name());
    check_tool_permission(state, &auth.tenant_id, tool_name, canonical_name)
        .await
        .map_err(|status| (status, "Tool call rejected"))?;
    let tool = tool.ok_or((StatusCode::NOT_FOUND, "Tool not found"))?;
    auth.check_tool_allowlists(state, tool_name, tool.name())
        .await
        .map_err(|_| (StatusCode::FORBIDDEN, "Tool call rejected"))?;
    let mut ctx = auth.tool_context(headers, request_id(headers));
    // A2A is a client surface; its source header cannot assert a trusted origin.
    ctx.from_control_plane = false;
    require_admin_action(auth.admin_authorization, tool.required_action())
        .map_err(|reason| (StatusCode::UNAUTHORIZED, reason))?;
    check_tool_policy(state, tool.as_ref(), &ctx)
        .map_err(|_| (StatusCode::FORBIDDEN, "Tool call rejected"))?;
    if auth.step_up_challenge(tool.as_ref()).is_some() {
        return Err((StatusCode::UNAUTHORIZED, "insufficient_user_authentication"));
    }
    if arguments.type_mismatch(&tool.input_schema()) {
        tool.check_caller(&ctx)
            .map_err(|_| (StatusCode::FORBIDDEN, "Tool call rejected"))?;
        refusals::mismatch(state, &auth, tool.name(), arguments).await;
        return Err((
            StatusCode::BAD_REQUEST,
            refusals::InputRefusal::TypeMismatch.reason(),
        ));
    }
    if !auth.allows_tool_call(tool.as_ref(), arguments) {
        refusals::binding_denied(state, &auth, tool.name(), arguments).await;
        return Err((StatusCode::FORBIDDEN, "Tool call not authorized"));
    }
    Ok((ctx, tool))
}

/// Shared OPA input: action and ownership come from the registered tool.
pub(crate) fn check_tool_policy(
    state: &AppState,
    tool: &dyn Tool,
    ctx: &ToolContext,
) -> Result<(), String> {
    check_tool_policy_with(&state.uac_enforcer, tool, ctx, None, false)
}

fn check_tool_policy_with(
    enforcer: &UacEnforcer,
    tool: &dyn Tool,
    ctx: &ToolContext,
    source_rights: Option<SourceRightsContext>,
    listing: bool,
) -> Result<(), String> {
    enforcer.check_with_source_rights(
        PolicyCallerCtx {
            resource_tenant_id: tool.tenant_id().map(str::to_string),
            user_id: ctx.user_id.clone(),
            user_email: ctx.user_email.clone(),
            scopes: ctx.scopes.clone(),
            roles: ctx.roles.clone(),
        },
        &ctx.tenant_id,
        tool.name(),
        tool.required_action(),
        source_rights,
        listing,
    )
}

/// Every transport uses the same fail-closed CP permission decision.
///
/// `requested_name` is the name on the wire and `canonical_name` the tool the
/// registry resolved it to; they differ only for deprecated aliases.
pub(crate) async fn check_tool_permission(
    state: &AppState,
    tenant_id: &str,
    requested_name: &str,
    canonical_name: &str,
) -> Result<(), StatusCode> {
    let permissions = state
        .tool_permissions
        .as_ref()
        .ok_or(StatusCode::SERVICE_UNAVAILABLE)?;
    if permissions
        .is_tool_call_allowed(
            tenant_id,
            state.config.mcp_tool_server_id(canonical_name),
            requested_name,
            canonical_name,
        )
        .await
    {
        Ok(())
    } else {
        Err(StatusCode::FORBIDDEN)
    }
}

/// Apply the same signed-policy decision as [`check_tool_permission`] without
/// emitting a `tool_call_denied` audit warning.
pub(crate) async fn check_tool_permission_quiet(
    state: &AppState,
    tenant_id: &str,
    requested_name: &str,
    canonical_name: &str,
) -> Result<(), StatusCode> {
    let permissions = state
        .tool_permissions
        .as_ref()
        .ok_or(StatusCode::SERVICE_UNAVAILABLE)?;
    if permissions
        .check_tool_permission_decision(
            tenant_id,
            state.config.mcp_tool_server_id(canonical_name),
            requested_name,
            canonical_name,
        )
        .await
        .is_none()
    {
        Ok(())
    } else {
        Err(StatusCode::FORBIDDEN)
    }
}

/// List the tools that the caller may call, with the decisions that gate the call.
/// An unavailable decision yields an empty catalog.
pub(super) async fn list_permitted_tools(
    state: &AppState,
    ctx: &ToolContext,
) -> Vec<ToolDefinition> {
    permitted_tools(state, ctx, None).await
}

/// The same catalog, limited to one exact registered name when `name` is set.
pub(super) async fn permitted_tools(
    state: &AppState,
    ctx: &ToolContext,
    name: Option<&str>,
) -> Vec<ToolDefinition> {
    if state.tool_permissions.is_some() && !state.config.has_mcp_tool_server_ids() {
        return Vec::new();
    }
    // Failures to load a decision stay in the logs of the request.
    let dispatch = tracing::dispatcher::get_default(Clone::clone);
    ToolCatalogAuthorization::from_state(state)
        .list(&state.tool_registry, ctx, name, &dispatch)
        .await
        .into_iter()
        .map(|tool| tool.definition())
        .collect()
}

fn require_admin_action(
    admin_authorization: Result<(), &'static str>,
    action: Action,
) -> Result<(), &'static str> {
    match action {
        Action::ManageTenants | Action::ManageUsers | Action::ManageContracts => {
            admin_authorization
        }
        _ => Ok(()),
    }
}

/// Authorization dependencies for the native tool catalog, which lives inside the registry.
pub struct ToolCatalogAuthorization {
    tool_permissions: Option<Arc<ToolPermissionService>>,
    mcp_server_id: Option<String>,
    mcp_tool_server_ids: BTreeMap<String, String>,
    guardrail_policy_store: Arc<GuardrailPolicyStore>,
    uac_enforcer: Arc<UacEnforcer>,
    federation_cache: Arc<FederationCache>,
    federation_enabled: bool,
    standalone_dev: bool,
}

struct CatalogAccess {
    permissions: Option<PermissionState>,
    federation: CatalogFederationAccess,
}

enum CatalogFederationAccess {
    Unrestricted,
    SubAccount(Option<HashSet<String>>),
}

impl CatalogFederationAccess {
    fn allows(&self, requested: &str, canonical: &str) -> bool {
        match self {
            Self::Unrestricted => true,
            Self::SubAccount(allowlist) => {
                federation_allows_tool_call(allowlist.as_ref(), requested, canonical)
            }
        }
    }
}

impl ToolCatalogAuthorization {
    pub fn from_state(state: &AppState) -> Self {
        Self {
            tool_permissions: state.tool_permissions.clone(),
            mcp_server_id: state.config.mcp_server_id.clone(),
            mcp_tool_server_ids: state.config.mcp_tool_server_ids.clone(),
            guardrail_policy_store: state.guardrail_policy_store.clone(),
            uac_enforcer: state.uac_enforcer.clone(),
            federation_cache: state.federation_cache.clone(),
            federation_enabled: state.config.federation_enabled,
            standalone_dev: state.is_standalone_dev(),
        }
    }

    pub(super) async fn list_permitted(
        &self,
        registry: &ToolRegistry,
        ctx: &ToolContext,
    ) -> Vec<Arc<dyn Tool>> {
        self.list(registry, ctx, None, &tracing::Dispatch::none())
            .await
    }

    /// `dispatch` receives the diagnostics of the shared decisions. Per-tool ones stay quiet.
    async fn list(
        &self,
        registry: &ToolRegistry,
        ctx: &ToolContext,
        name: Option<&str>,
        dispatch: &tracing::Dispatch,
    ) -> Vec<Arc<dyn Tool>> {
        let Some(access) = self.load_access(ctx, dispatch).await else {
            return Vec::new();
        };

        tracing::dispatcher::with_default(&tracing::Dispatch::none(), || {
            registry
                .list_tools(Some(&ctx.tenant_id))
                .into_iter()
                .filter(|tool| name.is_none_or(|name| name == tool.name()))
                .filter(|tool| self.is_in_scope(&access, ctx, tool.name(), tool.as_ref()))
                .filter(|tool| self.policy_allows(ctx, tool.as_ref()))
                .collect()
        })
    }

    pub(super) async fn get_permitted(
        &self,
        registry: &ToolRegistry,
        ctx: &ToolContext,
        requested: &str,
    ) -> Option<Arc<dyn Tool>> {
        let quiet = tracing::Dispatch::none();
        let access = self.load_access(ctx, &quiet).await?;

        tracing::dispatcher::with_default(&quiet, || {
            registry
                .get_for_tenant(requested, &ctx.tenant_id)
                .filter(|tool| {
                    self.is_in_scope(&access, ctx, requested, tool.as_ref())
                        && self.policy_allows(ctx, tool.as_ref())
                })
        })
    }

    async fn load_access(
        &self,
        ctx: &ToolContext,
        quiet: &tracing::Dispatch,
    ) -> Option<CatalogAccess> {
        // The execution dependencies can log tool names, identity details or policy output.
        // Catalog filtering uses their decisions without those diagnostics.
        let permissions = match &self.tool_permissions {
            Some(service) => {
                match service
                    .permission_state_for_decision(&ctx.tenant_id)
                    .with_subscriber(quiet.clone())
                    .await
                {
                    state @ PermissionState::Fresh { .. } => Some(state),
                    _ => return None,
                }
            }
            None if self.standalone_dev => None,
            None => return None,
        };

        let federation = match (
            self.federation_enabled,
            ctx.sub_account_id.as_deref(),
            ctx.master_account_id.as_deref(),
        ) {
            (true, Some(sub_id), Some(master_id)) => CatalogFederationAccess::SubAccount(
                self.federation_cache
                    .get_allowed_tools(sub_id, &ctx.tenant_id, master_id)
                    .with_subscriber(quiet.clone())
                    .await,
            ),
            (true, Some(_), None) => return None,
            _ => CatalogFederationAccess::Unrestricted,
        };

        Some(CatalogAccess {
            permissions,
            federation,
        })
    }

    /// Every decision except the policy evaluation, which costs more than the others.
    fn is_in_scope(
        &self,
        access: &CatalogAccess,
        ctx: &ToolContext,
        requested: &str,
        tool: &dyn Tool,
    ) -> bool {
        let canonical = tool.name();
        access.permissions.as_ref().is_none_or(|state| {
            Config::resolve_mcp_tool_server_id(
                self.mcp_server_id.as_deref(),
                &self.mcp_tool_server_ids,
                canonical,
            )
            .is_some_and(|id| state.deny_reason(id, requested, canonical).is_none())
        }) && access.federation.allows(requested, canonical)
            && self.guardrail_policy_store.is_tool_call_allowed(
                &ctx.tenant_id,
                requested,
                canonical,
            )
            && require_admin_action(ctx.admin_authorization, tool.required_action()).is_ok()
            && tool.check_caller(ctx).is_ok()
    }

    /// A listing carries no arguments or evidence. `input.listing` lets a policy keep a
    /// tool visible when its decision needs them.
    fn policy_allows(&self, ctx: &ToolContext, tool: &dyn Tool) -> bool {
        check_tool_policy_with(&self.uac_enforcer, tool, ctx, None, true).is_ok()
    }
}

/// Applies the primary call's per-tool checks to each fallback target.
struct FallbackRequestAuthorizer<'a> {
    mismatch: parking_lot::Mutex<Option<Response>>,
    state: &'a AppState,
    auth: &'a AuthContext,
}

#[async_trait::async_trait]
impl FallbackAuthorizer for FallbackRequestAuthorizer<'_> {
    async fn authorize(
        &self,
        requested: &str,
        tool: &dyn Tool,
        arguments: &ToolArguments,
        ctx: &ToolContext,
    ) -> Result<(), String> {
        // Approval of the primary operation never covers an alternate target.
        if tool.requires_human_approval() {
            return Err("Human approval required".into());
        }
        self.auth
            .check_tool_allowlists(self.state, requested, tool.name())
            .await?;
        check_tool_permission(self.state, &ctx.tenant_id, requested, tool.name())
            .await
            .map_err(|status| format!("'{requested}' tenant permission {}", status.as_u16()))?;
        require_admin_action(self.auth.admin_authorization, tool.required_action())
            .map_err(str::to_string)?;
        check_tool_policy(self.state, tool, ctx)?;
        if self.auth.step_up_challenge(tool).is_some() {
            return Err("Step-up authentication required".into());
        }
        if arguments.type_mismatch(&tool.input_schema()) {
            tool.check_caller(ctx)
                .map_err(|_| "Tool call rejected".to_string())?;
            let response = refusals::mismatch(self.state, self.auth, tool.name(), arguments).await;
            *self.mismatch.lock() = Some(response);
            return Err(refusals::InputRefusal::TypeMismatch.reason().into());
        }
        if !self.auth.allows_tool_call(tool, arguments) {
            refusals::binding_denied(self.state, self.auth, tool.name(), arguments).await;
            return Err("Tool call not authorized".into());
        }
        Ok(())
    }
}

/// Validate the JWT before accepting any client identity or tenant.
/// Client tenant headers are ignored; only the verified identity supplies the tenant.
pub(super) async fn extract_auth_context(
    state: &AppState,
    headers: &HeaderMap,
) -> Result<AuthContext, AuthError> {
    auth_context_from_identity(
        state,
        crate::auth::tenant::request_mcp_identity(state, headers).await,
    )
}

pub(super) fn auth_context_from_identity(
    state: &AppState,
    identity: Result<(crate::auth::claims::Claims, String), crate::auth::middleware::AuthError>,
) -> Result<AuthContext, AuthError> {
    let (claims, token) = identity.map_err(|error| {
        let status = if error.error == "forbidden" {
            StatusCode::FORBIDDEN
        } else {
            StatusCode::UNAUTHORIZED
        };
        let message = match error.message.as_str() {
            "tenant_required" | "A tenant claim is required" => "A tenant claim is required",
            "A subject claim is required" => "A subject claim is required",
            "JWT validation unavailable" => "JWT authentication is unavailable",
            "Authentication required" => "Authentication required",
            _ if error.error == "forbidden" => "Tenant validation failed",
            _ => "Invalid token",
        };
        (status, message)
    })?;
    auth_context_from_claims(state, &claims, &token)
}

async fn tool_auth_context(
    state: &AppState,
    headers: &HeaderMap,
    sender: Option<Extension<VerifiedSender>>,
) -> Result<AuthContext, AuthError> {
    let Some(Extension(sender)) = sender else {
        return extract_auth_context(state, headers).await;
    };
    verified_tool_auth_context(state, sender.into_user())
}

pub(crate) fn verified_tool_auth_context(
    state: &AppState,
    user: crate::auth::middleware::AuthenticatedUser,
) -> Result<AuthContext, AuthError> {
    if user.claims.sub.trim().is_empty() {
        return Err((StatusCode::UNAUTHORIZED, "A subject claim is required"));
    }
    crate::auth::tenant::check_federation_claims(state, &user.claims)
        .map_err(|_| (StatusCode::FORBIDDEN, "Tenant validation failed"))?;
    auth_context_from_claims(state, &user.claims, &user.raw_token)
}

pub(crate) fn can_challenge(
    state: &AppState,
    claims: &crate::auth::claims::Claims,
    name: &str,
) -> bool {
    auth_context_from_claims(state, claims, "")
        .is_ok_and(|auth| auth.challenge_only() && auth.challenge_tool(state, name).is_some())
}

pub(super) fn auth_context_from_claims(
    state: &AppState,
    claims: &crate::auth::claims::Claims,
    token: &str,
) -> Result<AuthContext, AuthError> {
    let tenant = crate::auth::tenant::require_tenant(claims)
        .map_err(|_| (StatusCode::FORBIDDEN, "A tenant claim is required"))?;
    let roles = claims
        .realm_roles()
        .iter()
        .map(|s| s.to_string())
        .collect::<Vec<_>>();
    let mut scopes = claims
        .scopes()
        .iter()
        .map(|s| s.to_string())
        .collect::<Vec<_>>();
    expand_role_scopes(&roles, &mut scopes);
    Ok(AuthContext {
        acr: claims.acr.clone(),
        auth_time: claims.auth_time,
        authorization_details: claims.authorization_details.clone(),
        user_id: Some(claims.sub.clone()),
        user_email: claims.email.clone(),
        tenant_id: tenant.to_string(),
        roles,
        scopes,
        raw_token: state
            .config
            .mcp_forward_user_token
            .then(|| token.to_string())
            .filter(|t| !t.is_empty()),
        admin_authorization: validate_privileged_claims(&state.config, claims),
        sub_account_id: claims.sub_account_id.clone(),
        master_account_id: claims.master_account_id.clone(),
        consumer_id: claims.azp.clone().unwrap_or_else(|| "unknown".to_string()),
    })
}

fn auth_failure((status, message): (StatusCode, impl std::fmt::Display)) -> Response {
    let mut response = (
        status,
        Json(ToolsCallResponse {
            content: vec![ToolContent::Text {
                text: message.to_string(),
            }],
            is_error: Some(true),
        }),
    )
        .into_response();
    if status == StatusCode::UNAUTHORIZED {
        response.headers_mut().insert(
            "WWW-Authenticate",
            HeaderValue::from_static(
                r#"Bearer resource_metadata="/.well-known/oauth-protected-resource""#,
            ),
        );
    }
    response
}

/// Expand STOA roles to OAuth scopes (ADR-012 12-Scope Model)
///
/// Maps Keycloak realm roles to granular STOA scopes:
/// - cpi-admin → non-admin scopes; stoa:admin must be explicitly issued
/// - tenant-admin → read, write, execute
/// - devops → read, write, deploy
/// - viewer → read only
fn expand_role_scopes(roles: &[String], scopes: &mut Vec<String>) {
    filter_admin_scope(roles, scopes);
    for role in roles {
        let extra = match role.as_str() {
            "cpi-admin" => vec![
                "stoa:read",
                "stoa:write",
                "stoa:execute",
                "stoa:deploy",
                "stoa:audit",
            ],
            "tenant-admin" | "tenant_admin" => {
                vec!["stoa:read", "stoa:write", "stoa:execute"]
            }
            "devops" | "dev-ops" => vec!["stoa:read", "stoa:write", "stoa:deploy"],
            "viewer" | "read-only" | "readonly" => vec!["stoa:read"],
            _ => vec![],
        };
        for s in extra {
            let s = s.to_string();
            if !scopes.contains(&s) {
                scopes.push(s);
            }
        }
    }
}

/// Extract token optimization level from request header (Phase 4)
fn extract_optimization_level(headers: &HeaderMap) -> OptimizationLevel {
    headers
        .get("X-Token-Optimization")
        .and_then(|v| v.to_str().ok())
        .map(OptimizationLevel::from_str)
        .unwrap_or(OptimizationLevel::None)
}

// === REST v1 Request/Response Types ===

#[derive(Debug, Deserialize)]
pub struct RestToolInvokeRequest {
    pub tool: String,
    #[serde(default)]
    pub arguments: Value,
}

#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
pub enum InvokeMessage {
    Call(RestToolInvokeRequest),
    Reply {
        jsonrpc: String,
        id: String,
        result: Value,
    },
}

// === Handlers ===

/// GET /mcp/v1/tools — REST-style tool listing (no body required)
///
/// Returns a flat JSON array of tool definitions.
/// Used by demo scripts and simple HTTP clients (non-SSE).
#[instrument(
    name = "mcp.v1.tools.list",
    skip(state, sender, headers),
    fields(
        otel.kind = "server",
        tenant_id = tracing::field::Empty,
        stoa.tenant_id = tracing::field::Empty,
    )
)]
pub async fn mcp_rest_tools_list(
    State(state): State<AppState>,
    sender: Option<Extension<VerifiedSender>>,
    headers: HeaderMap,
) -> impl IntoResponse {
    let auth = match tool_auth_context(&state, &headers, sender).await {
        Ok(auth) => auth,
        Err(error) => return auth_failure(error),
    };
    tracing::Span::current().record("tenant_id", auth.tenant_id.as_str());
    tracing::Span::current().record("stoa.tenant_id", auth.tenant_id.as_str());
    debug!(tenant_id = %auth.tenant_id, "REST v1: listing MCP tools");

    // CAB-1317: stale-while-revalidate — return cached immediately, refresh in background
    // CAB-1558: thundering herd prevention — only one refresh per tenant at a time
    let ttl = Duration::from_secs(state.config.tool_refresh_ttl_secs);
    if let Some(cp) = state.control_plane.clone() {
        if state.tool_registry.is_stale(&auth.tenant_id, ttl)
            && state.tool_registry.try_start_refresh(&auth.tenant_id)
        {
            let registry = state.tool_registry.clone();
            let tenant_id = auth.tenant_id.clone();
            let cb = state.cp_circuit_breaker.clone();
            tokio::spawn(async move {
                debug!(tenant_id = %tenant_id, "Background tool refresh (stale-while-revalidate)");
                if let Err(e) = refresh_tenant_tools(&registry, &cp, cb, &tenant_id).await {
                    warn!(tenant_id = %tenant_id, error = %e, "Background tool refresh failed");
                }
                registry.finish_refresh(&tenant_id);
            });
        }
    }

    let ctx = auth.tool_context(&headers, request_id(&headers));
    let tools = list_permitted_tools(&state, &ctx).await;
    Json(tools).into_response()
}

async fn duplicate_body(
    state: &AppState,
    headers: &HeaderMap,
    sender: Option<Extension<VerifiedSender>>,
) -> Response {
    match tool_auth_context(state, headers, sender).await {
        Ok(auth) => refusals::duplicate(state, &auth).await,
        Err(error) => refusals::auth(state, error.1, None, auth_failure(error)).await,
    }
}

/// POST /mcp/v1/tools/invoke — REST-style tool invocation
///
/// Accepts `{"tool": "name", "arguments": {...}}` and delegates to the
/// same execution pipeline as POST /mcp/tools/call (auth, OPA, metering).
#[instrument(
    name = "mcp.v1.tools.invoke",
    skip(state, sender, headers, request),
    fields(
        otel.kind = "server",
        tenant_id = tracing::field::Empty,
        stoa.tenant_id = tracing::field::Empty,
        tool_name = tracing::field::Empty,
    )
)]
pub async fn mcp_rest_tools_invoke(
    State(state): State<AppState>,
    sender: Option<Extension<VerifiedSender>>,
    headers: HeaderMap,
    request: crate::mcp::strict::JsonBytes,
) -> impl IntoResponse {
    let (request, tree) = match super::strict::rest::<InvokeMessage>(&request.0) {
        Ok(Some(request)) => request,
        Ok(None) => return duplicate_body(&state, &headers, sender).await,
        Err(response) => return *response,
    };
    let request = match request {
        InvokeMessage::Call(request) => request,
        InvokeMessage::Reply {
            jsonrpc,
            id,
            result,
        } => {
            let auth = match tool_auth_context(&state, &headers, sender).await {
                Ok(auth) => auth,
                Err(error) => return auth_failure(error),
            };
            let key = elicitation::correlation(&state, &headers, &auth, &id);
            let result = ServerRequestResult::Success(result);
            let accepted = jsonrpc == "2.0"
                && key.is_some_and(|(id, key)| state.pending_requests.resolve(&id, &key, result));
            if accepted {
                return StatusCode::ACCEPTED.into_response();
            }
            return StatusCode::FORBIDDEN.into_response();
        }
    };
    // Delegate to the existing mcp_tools_call pipeline via internal conversion
    let Some(arguments) = tree.arguments(request.arguments) else {
        return StatusCode::BAD_REQUEST.into_response();
    };
    let call_request = ToolsCallRequest {
        name: request.tool,
        arguments,
    };
    rest_call(state, sender, headers, call_request).await
}

/// POST /mcp/tools/list - List available tools
#[instrument(
    name = "mcp.tools.list",
    skip(state, sender, headers, _request),
    fields(
        otel.kind = "server",
        tenant_id = tracing::field::Empty,
        stoa.tenant_id = tracing::field::Empty,
    )
)]
pub async fn mcp_tools_list(
    State(state): State<AppState>,
    sender: Option<Extension<VerifiedSender>>,
    headers: HeaderMap,
    Json(_request): Json<ToolsListRequest>,
) -> impl IntoResponse {
    let auth = match tool_auth_context(&state, &headers, sender).await {
        Ok(auth) => auth,
        Err(error) => return auth_failure(error),
    };
    tracing::Span::current().record("tenant_id", auth.tenant_id.as_str());
    tracing::Span::current().record("stoa.tenant_id", auth.tenant_id.as_str());

    debug!(tenant_id = %auth.tenant_id, "Listing MCP tools");

    // CAB-1317: stale-while-revalidate — return cached immediately, refresh in background
    // CAB-1558: thundering herd prevention — only one refresh per tenant at a time
    let ttl = Duration::from_secs(state.config.tool_refresh_ttl_secs);
    if let Some(cp) = state.control_plane.clone() {
        if state.tool_registry.is_stale(&auth.tenant_id, ttl)
            && state.tool_registry.try_start_refresh(&auth.tenant_id)
        {
            let registry = state.tool_registry.clone();
            let tenant_id = auth.tenant_id.clone();
            let cb = state.cp_circuit_breaker.clone();
            tokio::spawn(async move {
                debug!(tenant_id = %tenant_id, "Background tool refresh (stale-while-revalidate)");
                if let Err(e) = refresh_tenant_tools(&registry, &cp, cb, &tenant_id).await {
                    warn!(tenant_id = %tenant_id, error = %e, "Background tool refresh failed");
                }
                registry.finish_refresh(&tenant_id);
            });
        }
    }

    let ctx = auth.tool_context(&headers, request_id(&headers));
    let tools = list_permitted_tools(&state, &ctx).await;

    Json(ToolsListResponse {
        tools,
        next_cursor: None,
    })
    .into_response()
}

/// Record HTTP status on the current OTel span (CAB-1997).
/// Call before returning from any handler with an `#[instrument]` span that
/// declares `http.status_code = tracing::field::Empty`.
fn record_span_status(code: u16) {
    let span = tracing::Span::current();
    span.record("http.status_code", code);
    if code >= 500 {
        span.record("otel.status_code", "ERROR");
        span.record("otel.status_message", &format!("HTTP {code}") as &str);
    } else {
        span.record("otel.status_code", "OK");
    }
}

#[derive(Clone)]
pub(super) struct JournalUnavailable;

pub(super) const DECISION_HEADER: &str = "x-stoa-decision-id";

/// Admission is durable before dispatch. A failed dispatch records a separate denial.
struct ToolDecision<'a> {
    state: &'a AppState,
    auth: &'a AuthContext,
    request: &'a ToolsCallRequest,
    arguments: &'a ToolArguments,
    request_id: &'a str,
    policy_version: Option<u64>,
    approval_gated: bool,
}

#[derive(Serialize)]
struct DecisionMeta {
    decision_id: uuid::Uuid,
}

#[derive(Serialize)]
struct DecisionResponse<T> {
    #[serde(flatten)]
    body: T,
    #[serde(rename = "_meta", skip_serializing_if = "Option::is_none")]
    meta: Option<DecisionMeta>,
}

impl<T: Serialize> IntoResponse for DecisionResponse<T> {
    fn into_response(self) -> Response {
        let id = self.meta.as_ref().map(|m| m.decision_id);
        let mut response = Json(self).into_response();
        if let Some(id) = id {
            response.headers_mut().insert(
                DECISION_HEADER,
                id.to_string().parse().expect("UUID header"),
            );
        }
        response
    }
}

fn idempotency_refusal(
    (reason, status, message): idempotency::Refusal,
    tenant_id: &str,
    meta: Option<DecisionMeta>,
) -> Response {
    if status == StatusCode::SERVICE_UNAVAILABLE {
        tracing::warn!(tenant_id = %tenant_id, reason, "Refusing keyed MCP tool call");
    }
    let body = ToolsCallResponse {
        content: vec![ToolContent::Text {
            text: message.into(),
        }],
        is_error: Some(true),
    };
    let mut response = (status, DecisionResponse { meta, body }).into_response();
    response
        .extensions_mut()
        .insert(idempotency::Refused(reason));
    response
}

impl ToolDecision<'_> {
    async fn record(&self, reason: Option<&'static str>) -> std::io::Result<Option<DecisionMeta>> {
        use crate::audit::decision_journal::{bounded, DecisionRecord};
        use crate::audit::AuditDecision;

        let decision_id = uuid::Uuid::new_v4();
        let forwarded = self.forward(decision_id, reason).await?;
        let Some(journal) = &self.state.decision_journal else {
            return Ok(forwarded.then_some(DecisionMeta { decision_id }));
        };
        let auth = self.auth;
        journal
            .append(DecisionRecord {
                schema_version: 2,
                decision_id,
                occurred_at: chrono::Utc::now(),
                outcome: if reason.is_some() {
                    AuditDecision::Deny
                } else {
                    AuditDecision::Allow
                },
                reason: reason.map(str::to_owned),
                tenant_id: auth.tenant_id.clone(),
                user: auth.user_id.clone().unwrap_or_default(),
                client: auth.consumer_id.clone(),
                delegation_chain: auth.delegation_chain(),
                tool: bounded(&self.request.name),
                args_sha256: self.arguments.digest()?,
                policy_version: self.policy_version,
            })
            .await?;
        Ok(Some(DecisionMeta { decision_id }))
    }

    /// Queue denials and approval-gated calls for the Control Plane audit log (ADR-070).
    async fn forward(&self, id: uuid::Uuid, reason: Option<&str>) -> std::io::Result<bool> {
        use crate::audit::decision_journal::bounded as clean;
        use crate::audit::{emitter::declare_gap, AuditDecision, AuditEvent};

        let Some(forwarder) = &self.state.audit_forwarder else {
            return Ok(false);
        };
        if reason.is_none() && !self.approval_gated {
            return Ok(false);
        }
        let auth = self.auth;
        let permissions = self.state.tool_permissions.as_ref();
        let Some(tenant_id) = permissions.and_then(|p| p.tenant_uuid(&auth.tenant_id)) else {
            declare_gap("tenant_unverified", &format!("decision {id}"));
            // The call is already denied; an allowed one must not run without its record.
            return match reason {
                Some(_) => Ok(false),
                None => Err(std::io::Error::other("tenant has no verified identity")),
            };
        };
        let event = AuditEvent {
            idempotency_key: id,
            source: "stoa-gateway".into(),
            event_type: "TOOL_CALL_DECISION".into(),
            decision: match reason {
                Some(_) => AuditDecision::Deny,
                None => AuditDecision::Allow,
            },
            reason: reason.unwrap_or("approved").into(),
            tenant_id,
            actor_id: auth.user_id.as_deref().and_then(|user| user.parse().ok()),
            session_id: None,
            resource_type: "mcp_tool".into(),
            resource_id: clean(&self.request.name),
            tool_call_id: id,
            approval_id: None,
            policy_version: self.policy_version.map(|version| version.to_string()),
            correlation_id: self.request_id.parse().unwrap_or(id),
            occurred_at: chrono::Utc::now(),
            details: serde_json::json!({
                "client": clean(&auth.consumer_id),
                "user": auth.user_id.as_deref().map(clean),
                "request_id": clean(self.request_id),
                "approval_gated": self.approval_gated,
            }),
        };
        forwarder.record(event).await?;
        Ok(true)
    }

    async fn deny(
        self,
        reason: &'static str,
        status: StatusCode,
        text: impl Into<String>,
    ) -> std::io::Result<Response> {
        let body = ToolsCallResponse {
            content: vec![ToolContent::Text { text: text.into() }],
            is_error: Some(true),
        };
        Ok((
            status,
            DecisionResponse {
                body,
                meta: self.record(Some(reason)).await?,
            },
        )
            .into_response())
    }
}

/// Helper to add rate limit headers to a response.
fn with_rate_limit_headers(
    mut response: Response,
    rate_result: &crate::rate_limit::RateLimitResult,
) -> Response {
    // Add rate limit headers
    for (key, value) in rate_result.headers() {
        if let Ok(header_value) = HeaderValue::from_str(&value) {
            response.headers_mut().insert(key, header_value);
        }
    }

    response
}

/// POST /mcp/tools/call - Execute a tool
///
/// Full execution pipeline (CAB-1105 Phases 1-4):
/// 1. JWT auth extraction (Phase 1)
/// 2. Rate limit check
/// 3. OPA policy evaluation (Phase 2)
/// 4. Tool execution
/// 5. Metering emission (Phase 3)
/// 6. Token optimization (Phase 4)
pub async fn mcp_tools_call(
    State(state): State<AppState>,
    sender: Option<Extension<VerifiedSender>>,
    headers: HeaderMap,
    request: crate::mcp::strict::JsonBytes,
) -> Response {
    let (request, tree) = match super::strict::rest::<WireCall>(&request.0) {
        Ok(Some(request)) => request,
        Ok(None) => return duplicate_body(&state, &headers, sender).await,
        Err(response) => return *response,
    };
    let Some(arguments) = tree.arguments(request.arguments) else {
        return StatusCode::BAD_REQUEST.into_response();
    };
    rest_call(
        state,
        sender,
        headers,
        ToolsCallRequest {
            name: request.name,
            arguments,
        },
    )
    .await
}

async fn rest_call(
    state: AppState,
    sender: Option<Extension<VerifiedSender>>,
    headers: HeaderMap,
    request: ToolsCallRequest,
) -> Response {
    let auth = match sender
        .map(|Extension(s)| verified_tool_auth_context(&state, s.into_user()))
        .transpose()
    {
        Ok(auth) => auth,
        Err(error) => {
            return refusals::auth(&state, error.1, Some(request), auth_failure(error)).await
        }
    };
    mcp_tools_call_with_auth(state, headers, request, auth).await
}

pub(super) fn request_id(headers: &HeaderMap) -> String {
    headers
        .get("x-request-id")
        .and_then(|value| value.to_str().ok())
        .filter(|value| !value.trim().is_empty())
        .map(str::to_string)
        .unwrap_or_else(|| uuid::Uuid::new_v4().to_string())
}

#[instrument(
    name = "mcp.tools.call",
    skip(state, headers, request, auth),
    fields(
        otel.kind = "server",
        tenant_id = tracing::field::Empty,
        stoa.tenant_id = tracing::field::Empty,
        tool_name = tracing::field::Empty,
        user_id = tracing::field::Empty,
        http.status_code = tracing::field::Empty,
        otel.status_code = tracing::field::Empty,
        otel.status_message = tracing::field::Empty,
        process.rss_bytes = tracing::field::Empty,
        process.fd_count = tracing::field::Empty,
        process.thread_count = tracing::field::Empty,
        upstream.cb_state = tracing::field::Empty,
    )
)]
pub(super) async fn mcp_tools_call_with_auth(
    state: AppState,
    headers: HeaderMap,
    request: ToolsCallRequest,
    auth: Option<AuthContext>,
) -> Response {
    let request_id = request_id(&headers);
    let keyed = headers.contains_key(idempotency::HEADER);
    let mut response = if keyed {
        use futures::future::{select, Either};

        // Drive admission and polling on the HTTP future. select polls the call
        // first, then the synchronous ownership signal in the same poll. There
        // is no yield between observing a reservation and spawning its continuation.
        let (owner, reserved) = futures::channel::oneshot::channel();
        let call = Box::pin(mcp_tools_call_inner(
            state,
            headers,
            request,
            auth,
            request_id.clone(),
            Some(owner),
        ));
        match select(call, reserved).await {
            Either::Left((result, _)) => result,
            Either::Right((Err(_), call)) => call.await,
            Either::Right((Ok(()), call)) => {
                tokio::spawn(call.in_current_span().with_current_subscriber())
                    .await
                    .unwrap_or_else(|_| {
                        Ok(auth_failure((
                            StatusCode::INTERNAL_SERVER_ERROR,
                            "Tool call interrupted",
                        )))
                    })
            }
        }
    } else {
        mcp_tools_call_inner(state, headers, request, auth, request_id.clone(), None).await
    }
    .unwrap_or_else(|err| {
        error!(error = %err, "Failed to persist MCP decision");
        let mut response = auth_failure((
            StatusCode::SERVICE_UNAVAILABLE,
            "Decision journal unavailable",
        ));
        response.extensions_mut().insert(JournalUnavailable);
        response
    });
    if let Ok(value) = HeaderValue::from_str(&request_id) {
        response.headers_mut().insert("x-request-id", value);
    }
    record_span_status(response.status().as_u16());
    response
}

async fn mcp_tools_call_inner(
    state: AppState,
    headers: HeaderMap,
    request: ToolsCallRequest,
    auth: Option<AuthContext>,
    request_id: String,
    owner: Option<futures::channel::oneshot::Sender<()>>,
) -> std::io::Result<Response> {
    let start = Instant::now();
    let request_size = serde_json::to_string(&request.arguments)
        .map(|s| s.len() as u64)
        .unwrap_or(0);

    // Phase 1: Extract JWT auth context
    let auth = match auth {
        Some(auth) => auth,
        None => match auth_context_from_identity(
            &state,
            crate::auth::tenant::request_tool_call_identity(&state, &headers, None).await,
        ) {
            Ok(auth) => auth,
            Err(error) => {
                return Ok(
                    refusals::auth(&state, error.1, Some(request), auth_failure(error)).await,
                )
            }
        },
    };
    // Pin the protected tool across policy checks. A removed tool must not trigger a refresh.
    let protected = if auth.challenge_only() {
        let Some(tool) = auth.challenge_tool(&state, &request.name) else {
            let mut response = crate::auth::middleware::invalid_tool_token();
            response.extensions_mut().insert(InvalidToolToken);
            return Ok(refusals::auth(&state, "Invalid token", Some(request), response).await);
        };
        Some(tool)
    } else {
        None
    };
    let mut decision = ToolDecision {
        state: &state,
        auth: &auth,
        request: &request,
        arguments: &request.arguments,
        request_id: &request_id,
        policy_version: None,
        approval_gated: false,
    };
    let t_auth = start.elapsed();
    let deployment_mode = state.config.gateway_mode.to_string();

    // Enrich span with UAC attributes for OTel export (CAB-1374)
    let current_span = tracing::Span::current();
    current_span.record("tenant_id", auth.tenant_id.as_str());
    current_span.record("stoa.tenant_id", auth.tenant_id.as_str());
    current_span.record("tool_name", request.name.as_str());
    if let Some(ref uid) = auth.user_id {
        current_span.record("user_id", uid.as_str());
    }
    // Snapshot process metrics as span attributes (CAB-1997)
    current_span.record("process.rss_bytes", crate::memory::read_rss_bytes());
    current_span.record("process.fd_count", crate::memory::read_fd_count());
    current_span.record("process.thread_count", crate::memory::read_thread_count());

    debug!(
        tenant_id = %auth.tenant_id,
        tool = %request.name,
        request_id = %request_id,
        user = ?auth.user_id,
        scopes = ?auth.scopes,
        "Executing MCP tool"
    );

    // A configured signer trust set that is not loaded denies before any Control Plane request.
    if matches!(&state.tool_permissions, Some(p) if p.trust_set_not_loaded()) {
        record_tool_denial(
            &auth,
            &request.name,
            &request_id,
            StatusCode::FORBIDDEN,
            "permission_denied",
            "trust_set_not_loaded",
        );
        let message = format!("Tool '{}' is not allowed for this tenant", request.name);
        return decision
            .deny("trust_set_not_loaded", StatusCode::FORBIDDEN, message)
            .await;
    }

    // Get tool from registry (CAB-1558: skip sync refresh if cache was ever loaded)
    let visible_to_caller = |tool: &Arc<dyn Tool>| {
        if tool
            .tenant_id()
            .is_some_and(|id| id != auth.tenant_id.as_str())
        {
            warn!(tool = tool.name(), caller = %auth.tenant_id, "Tenant mismatch");
            return false;
        }
        true
    };
    let tool = match protected.or_else(|| {
        state
            .tool_registry
            .get(&request.name)
            .filter(visible_to_caller)
    }) {
        Some(t) => t,
        None => {
            // CAB-1558: Only do sync refresh if tenant was NEVER loaded.
            // If cache exists (even stale), return 404 immediately — background
            // stale-while-revalidate handles refresh without blocking the request.
            // This prevents retry storms under load (3 VUs × 15 iterations = 45
            // blocking HTTP calls to CP that previously caused p95 > 1s).
            let ttl = Duration::from_secs(state.config.tool_refresh_ttl_secs);
            if let Some(cp) = state.control_plane.as_ref().filter(|_| {
                !state.tool_registry.has_been_loaded(&auth.tenant_id)
                    && state.tool_registry.is_stale(&auth.tenant_id, ttl)
            }) {
                debug!(
                    tool = %request.name,
                    tenant_id = %auth.tenant_id,
                    "Tool not found, attempting sync refresh (tenant never loaded)"
                );
                let _ = refresh_tenant_tools(
                    &state.tool_registry,
                    cp,
                    state.cp_circuit_breaker.clone(),
                    &auth.tenant_id,
                )
                .await;
                // Retry lookup after refresh
                if let Some(t) = state
                    .tool_registry
                    .get(&request.name)
                    .filter(visible_to_caller)
                {
                    t
                } else {
                    warn!(tool = %request.name, "Tool not found (after sync refresh)");
                    metrics::record_tool_call(
                        &request.name,
                        &auth.tenant_id,
                        "not_found",
                        0.0,
                        &auth.consumer_id,
                    );
                    emit_metering_event(
                        &state,
                        &auth,
                        &request.name,
                        "Read",
                        EventStatus::NotFound,
                        CallTiming {
                            start,
                            t_gateway_ms: 0,
                        },
                        EventSizes {
                            request: request_size,
                            response: 0,
                        },
                    );
                    return decision
                        .deny(
                            "tool_not_found",
                            StatusCode::NOT_FOUND,
                            format!("Tool '{}' not found", request.name),
                        )
                        .await;
                }
            } else {
                warn!(tool = %request.name, "Tool not found (cache loaded, no sync refresh)");
                metrics::record_tool_call(
                    &request.name,
                    &auth.tenant_id,
                    "not_found",
                    0.0,
                    &auth.consumer_id,
                );
                emit_metering_event(
                    &state,
                    &auth,
                    &request.name,
                    "Read",
                    EventStatus::NotFound,
                    CallTiming {
                        start,
                        t_gateway_ms: 0,
                    },
                    EventSizes {
                        request: request_size,
                        response: 0,
                    },
                );
                return decision
                    .deny(
                        "tool_not_found",
                        StatusCode::NOT_FOUND,
                        format!("Tool '{}' not found", request.name),
                    )
                    .await;
            }
        }
    };

    // CAB-1362: Federation tool allow-list enforcement
    // CAB-1371: Sub-account rate limiting + federation metrics
    let is_federation_request = state.config.federation_enabled
        && auth.sub_account_id.is_some()
        && auth.master_account_id.is_some();

    if is_federation_request {
        let sub_id = auth.sub_account_id.as_ref().expect("checked above");
        let master_id = auth.master_account_id.as_ref().expect("checked above");
        let allowed_tools = state
            .federation_cache
            .get_allowed_tools(sub_id, &auth.tenant_id, master_id)
            .await;
        if !federation_allows_tool_call(allowed_tools.as_ref(), &request.name, tool.name()) {
            warn!(
                tool = %request.name,
                sub_account_id = %sub_id,
                "Federation: tool not in sub-account allow-list"
            );
            metrics::record_federation_request(sub_id, master_id, "denied");
            emit_metering_event(
                &state,
                &auth,
                &request.name,
                &format!("{:?}", tool.required_action()),
                EventStatus::PolicyDenied,
                CallTiming {
                    start,
                    t_gateway_ms: 0,
                },
                EventSizes {
                    request: request_size,
                    response: 0,
                },
            );
            return decision
                .deny(
                    "federation_denied",
                    StatusCode::FORBIDDEN,
                    format!("Tool '{}' not allowed for this sub-account", request.name),
                )
                .await;
        }
    }

    // Check rate limit (CAB-1371: per-sub-account isolation for federation requests)
    let rate_result = if is_federation_request {
        let sub_id = auth.sub_account_id.as_ref().expect("checked above");
        state
            .rate_limiter
            .check_sub_account(&auth.tenant_id, sub_id)
    } else {
        state.rate_limiter.check(&auth.tenant_id)
    };
    if !rate_result.allowed {
        record_mcp_guardrail_metric_event(
            &deployment_mode,
            GuardrailMetricEvent {
                guardrail: "rate_limit",
                decision: GuardrailMetricDecision::Block,
            },
        );
        warn!(tenant_id = %auth.tenant_id, "Rate limit exceeded");
        metrics::record_rate_limit_hit(&auth.tenant_id);
        if is_federation_request {
            let sub_id = auth.sub_account_id.as_ref().expect("checked above");
            let master_id = auth.master_account_id.as_ref().expect("checked above");
            metrics::record_federation_request(sub_id, master_id, "rate_limited");
        }
        emit_metering_event(
            &state,
            &auth,
            &request.name,
            &format!("{:?}", tool.required_action()),
            EventStatus::RateLimited,
            CallTiming {
                start,
                t_gateway_ms: 0,
            },
            EventSizes {
                request: request_size,
                response: 0,
            },
        );
        return decision
            .deny(
                "rate_limited",
                StatusCode::TOO_MANY_REQUESTS,
                "Rate limit exceeded",
            )
            .await
            .map(|response| with_rate_limit_headers(response, &rate_result));
    }
    record_mcp_guardrail_metric_event(
        &deployment_mode,
        GuardrailMetricEvent {
            guardrail: "rate_limit",
            decision: GuardrailMetricDecision::Allow,
        },
    );

    // CAB-1337 Phase 3: Tool allowlist check (per-tenant GuardrailPolicy)
    if !state.guardrail_policy_store.is_tool_call_allowed(
        &auth.tenant_id,
        &request.name,
        tool.name(),
    ) {
        warn!(
            tenant = %auth.tenant_id,
            tool = %request.name,
            "Tool execution blocked by GuardrailPolicy allowlist"
        );
        return decision
            .deny(
                "tool_not_permitted",
                StatusCode::FORBIDDEN,
                format!("Tool '{}' is not permitted for this tenant", request.name),
            )
            .await;
    }

    // Tenant tool permission check (replaces circular CP-API proxy)
    // Fetches permissions from CP-API and caches locally (60s TTL).
    // Fail-closed: only fresh explicit allow entries can execute, on both
    // the requested name and the canonical tool it resolved to.
    let Some(permissions) = &state.tool_permissions else {
        record_tool_denial(
            &auth,
            &request.name,
            &request_id,
            StatusCode::SERVICE_UNAVAILABLE,
            "unavailable",
            "Tenant tool permissions unavailable",
        );
        return decision
            .deny(
                "permissions_unavailable",
                StatusCode::SERVICE_UNAVAILABLE,
                "Tenant tool permissions unavailable",
            )
            .await;
    };
    let (denial, version) = permissions
        .tool_call_decision(
            &auth.tenant_id,
            state.config.mcp_tool_server_id(tool.name()),
            &request.name,
            tool.name(),
        )
        .await;
    decision.policy_version = version;
    if let Some(denial) = denial {
        warn!(
            tenant = %auth.tenant_id,
            tool = %request.name,
            "Tool execution denied by tenant tool permissions"
        );
        metrics::record_tool_call(
            &request.name,
            &auth.tenant_id,
            "permission_denied",
            start.elapsed().as_secs_f64(),
            &auth.consumer_id,
        );
        return decision
            .deny(
                denial.as_str(),
                StatusCode::FORBIDDEN,
                format!("Tool '{}' is not allowed for this tenant", request.name),
            )
            .await;
    }

    // CAB-707: Guardrails check (PII + prompt injection)
    // CAB-1337: Extended with content filtering + per-tenant policy (Phase 3)
    let _guardrails_span = tracing::info_span!("policy.guardrails",
        otel.kind = "internal",
        guardrails.tool = %request.name,
        guardrails.action = tracing::field::Empty,
        guardrails.reason = tracing::field::Empty,
    )
    .entered();
    let guardrails_cfg = guardrails_for(&state, &auth.tenant_id);
    // Track guardrail action for X-Stoa-Guardrail response header
    let mut guardrail_action: Option<&str> = None;
    let (guardrails_outcome, guardrail_metric_events) =
        crate::guardrails::check_request_with_metric_events(
            &guardrails_cfg,
            &request.name,
            request.arguments.value(),
        );
    record_mcp_guardrail_metric_events(&deployment_mode, &guardrail_metric_events);
    let arguments = match guardrails_outcome {
        crate::guardrails::GuardrailsOutcome::Pass => {
            tracing::Span::current().record("guardrails.action", "pass");
            request.arguments.clone()
        }
        crate::guardrails::GuardrailsOutcome::Redacted(redacted) => {
            metrics::record_guardrails_pii("redacted");
            warn!(tool = %request.name, "PII detected and redacted in arguments");
            tracing::Span::current().record("guardrails.action", "pii-redacted");
            guardrail_action = Some("pii-redacted");
            let Some(masked) = request.arguments.redacted(redacted) else {
                drop(_guardrails_span);
                let empty = ToolArguments::default();
                decision.arguments = &empty;
                return decision
                    .deny(
                        "authorization_details_mismatch",
                        StatusCode::FORBIDDEN,
                        "Tool call not authorized",
                    )
                    .await;
            };
            masked
        }
        crate::guardrails::GuardrailsOutcome::Sensitive { rule, category } => {
            metrics::record_guardrails_content_filter("sensitive", category);
            warn!(tool = %request.name, rule = %rule, category = %category, "Content filter: sensitive content detected, request allowed");
            tracing::Span::current().record("guardrails.action", "content-flagged");
            tracing::Span::current()
                .record("guardrails.reason", &format!("{rule}: {category}") as &str);
            guardrail_action = Some("content-flagged");
            request.arguments.clone()
        }
        crate::guardrails::GuardrailsOutcome::Blocked(reason) => {
            if reason.contains("injection") {
                metrics::record_guardrails_injection(&request.name);
            } else if reason.contains("content filter") {
                // Extract category from reason string "Content blocked by content filter [rule: X, category: Y]"
                let category = reason
                    .split("category: ")
                    .nth(1)
                    .and_then(|s| s.strip_suffix(']'))
                    .unwrap_or("unknown");
                metrics::record_guardrails_content_filter("blocked", category);
            } else {
                metrics::record_guardrails_pii("blocked");
            }
            tracing::Span::current().record("guardrails.action", "blocked");
            tracing::Span::current().record("guardrails.reason", reason.as_str());
            record_tool_denial(
                &auth,
                &request.name,
                &request_id,
                StatusCode::BAD_REQUEST,
                "guardrail",
                &reason,
            );
            drop(_guardrails_span);
            let mut resp = decision
                .deny(
                    "guardrail",
                    StatusCode::BAD_REQUEST,
                    format!("Request blocked: {reason}"),
                )
                .await?;
            resp.headers_mut().insert(
                "x-stoa-guardrail",
                axum::http::HeaderValue::from_static("blocked"),
            );
            return Ok(resp);
        }
    };
    decision.arguments = &arguments;
    drop(_guardrails_span);

    // CAB-1337 Phase 2: Token budget pre-execution check
    if let Some(ref tracker) = state.token_budget {
        match tracker.check_budget(&auth.tenant_id) {
            crate::guardrails::BudgetStatus::Exceeded => {
                metrics::record_token_budget_exceeded(&auth.tenant_id);
                let remaining_secs = tracker.window_remaining_secs(&auth.tenant_id);
                warn!(
                    tenant = %auth.tenant_id,
                    tool = %request.name,
                    remaining_secs = remaining_secs,
                    "Token budget exceeded — request rejected"
                );
                return decision
                    .deny(
                        "token_budget_exceeded",
                        StatusCode::TOO_MANY_REQUESTS,
                        format!("Token budget exceeded. Resets in {remaining_secs}s."),
                    )
                    .await;
            }
            crate::guardrails::BudgetStatus::Warning { pct } => {
                warn!(
                    tenant = %auth.tenant_id,
                    pct = pct,
                    "Token budget warning: {}% used", pct
                );
            }
            crate::guardrails::BudgetStatus::OK => {}
        }
        let input_tokens = crate::guardrails::estimate_json(arguments.value());
        tracker.record_usage(&auth.tenant_id, input_tokens);
        metrics::record_token_budget_usage(&auth.tenant_id, "input", input_tokens);
    }

    // CAB-1456: Department budget enforcement
    // Currently tenant_id == department_id (1:1 mapping). When multi-department
    // tenants are supported, resolve department_id from a tenant→dept mapping.
    if let Some(ref budget_cache) = state.budget_cache {
        let dept_id = auth.tenant_id.as_str();
        budget_cache.track_department(dept_id);
        if budget_cache.is_over_budget(dept_id) {
            warn!(
                department_id = %dept_id,
                tool = %request.name,
                "Department budget exceeded"
            );
            metrics::record_tool_call(
                &request.name,
                &auth.tenant_id,
                "budget_exceeded",
                start.elapsed().as_secs_f64(),
                &auth.consumer_id,
            );
            return decision
                .deny(
                    "department_budget_exceeded",
                    StatusCode::TOO_MANY_REQUESTS,
                    "Department budget exceeded. Contact your administrator.",
                )
                .await;
        }
    }

    // Resolve tool-specific skill instructions (CAB-1365)
    let skill_instructions = if state.config.skill_context_enabled {
        let resolved = state.skill_resolver.resolve(
            &auth.tenant_id,
            Some(&request.name),
            auth.user_email.as_deref(),
        );
        if resolved.is_empty() {
            None
        } else {
            let merged: String = resolved
                .iter()
                .filter_map(|s| s.instructions.as_deref())
                .filter(|i| !i.is_empty())
                .collect::<Vec<_>>()
                .join("\n\n");
            if merged.is_empty() {
                None
            } else {
                // Truncate to configured max bytes (CAB-1365 context size limit)
                let max = state.config.skill_context_max_bytes;
                if merged.len() > max {
                    // Stable equivalent of floor_char_boundary(max): scan back for a valid
                    // UTF-8 char boundary at or before `max` bytes.
                    let idx = (0..=max)
                        .rev()
                        .find(|&i| merged.is_char_boundary(i))
                        .unwrap_or(0);
                    let truncated = &merged[..idx];
                    Some(truncated.to_string())
                } else {
                    Some(merged)
                }
            }
        }
    } else {
        None
    };

    // Build tool context with real JWT claims (Phase 1)
    let mut ctx = auth.tool_context(&headers, request_id.clone());
    ctx.skill_instructions = skill_instructions;

    // Phase 2: OPA policy evaluation with real scopes/roles
    let required_action = tool.required_action();
    if let Err(reason) = require_admin_action(auth.admin_authorization, required_action) {
        return Ok((
            StatusCode::UNAUTHORIZED,
            [(
                "WWW-Authenticate",
                "Bearer error=\"insufficient_user_authentication\"",
            )],
            DecisionResponse {
                body: serde_json::json!({"error": reason}),
                meta: decision
                    .record(Some("admin_authorization_required"))
                    .await?,
            },
        )
            .into_response());
    }

    let _opa_span = tracing::info_span!("policy.opa", otel.kind = "internal").entered();
    let t_policy_start = Instant::now();
    let rights = source_rights::context(
        state.source_rights_trust.as_deref(),
        &headers,
        arguments.value(),
    );
    if let Err(e) = check_tool_policy_with(&state.uac_enforcer, tool.as_ref(), &ctx, rights, false)
    {
        let t_gateway = start.elapsed().as_millis() as u64;
        warn!(
            tool = %request.name,
            action = ?required_action,
            tenant = %auth.tenant_id,
            "UAC policy denied: {}",
            e
        );
        emit_metering_event(
            &state,
            &auth,
            &request.name,
            &format!("{:?}", required_action),
            EventStatus::PolicyDenied,
            CallTiming {
                start,
                t_gateway_ms: t_gateway,
            },
            EventSizes {
                request: request_size,
                response: 0,
            },
        );
        drop(_opa_span);
        return decision
            .deny(
                "policy_denied",
                StatusCode::FORBIDDEN,
                format!("Permission denied: {}", e),
            )
            .await;
    }
    let t_policy = t_policy_start.elapsed();
    drop(_opa_span);

    if let Some(challenge) = auth.step_up_challenge(tool.as_ref()) {
        let reason = "insufficient_user_authentication";
        let denied = decision
            .deny("step_up_required", StatusCode::UNAUTHORIZED, reason)
            .await?;
        let marker = Extension(StepUpRequired(challenge.clone()));
        return Ok((marker, [("www-authenticate", challenge)], denied).into_response());
    }

    if arguments.type_mismatch(&tool.input_schema()) {
        if tool.check_caller(&ctx).is_err() {
            return decision
                .deny(
                    "caller_forbidden",
                    StatusCode::FORBIDDEN,
                    "Tool call not authorized",
                )
                .await;
        }
        let refusal = refusals::InputRefusal::TypeMismatch;
        let mut response = decision
            .deny(refusal.reason(), StatusCode::BAD_REQUEST, refusal.reason())
            .await?;
        response.extensions_mut().insert(refusal);
        return Ok(response);
    }

    if !auth.allows_tool_call(tool.as_ref(), &arguments) {
        return decision
            .deny(
                "authorization_details_mismatch",
                StatusCode::FORBIDDEN,
                "Tool call not authorized",
            )
            .await;
    }

    let mut reservation = if headers.contains_key(idempotency::HEADER) {
        if tool.check_caller(&ctx).is_err() {
            return decision
                .deny(
                    "idempotency_caller_forbidden",
                    StatusCode::FORBIDDEN,
                    "Tool call not authorized",
                )
                .await;
        }
        match state
            .idempotency
            .acquire(&headers, &ctx, tool.name(), &arguments)
            .await
        {
            Err(refusal) => {
                let meta = decision.record(Some(refusal.0)).await?;
                return Ok(idempotency_refusal(refusal, &auth.tenant_id, meta));
            }
            Ok(idempotency::Lookup::New(guard)) => {
                if let Some(owner) = owner {
                    let _ = owner.send(());
                }
                Some(guard)
            }
            Ok(idempotency::Lookup::Replay(status, body)) => {
                if tool.check_caller(&ctx).is_err() {
                    return decision
                        .deny(
                            "idempotency_replay_forbidden",
                            StatusCode::FORBIDDEN,
                            "Tool call not authorized",
                        )
                        .await;
                }
                let meta = decision.record(None).await?;
                metrics::record_tool_call(
                    &request.name,
                    &auth.tenant_id,
                    "idempotency_replay",
                    start.elapsed().as_secs_f64(),
                    &auth.consumer_id,
                );
                let body = body.as_ref();
                return Ok((status, DecisionResponse { meta, body }).into_response());
            }
        }
    } else {
        None
    };

    let mut approval = None;
    if tool.requires_human_approval() {
        decision.approval_gated = true;
        approval = elicitation::request_approval(
            &state,
            &headers,
            &auth,
            tool.name(),
            required_action,
            &arguments,
        )
        .await;
        if approval.is_none() {
            return decision
                .deny(
                    "approval_required",
                    StatusCode::FORBIDDEN,
                    "Human approval required",
                )
                .await;
        }
    }

    // Phase 6: Check semantic cache for tools explicitly published as read-only.
    // The tenant shares this cache, but the `stoa_tools` catalog depends on the caller.
    // A caller that the tool refuses must reach its check instead of a cached result.
    let read_only_hint = tool.definition().annotations.and_then(|a| a.read_only_hint);
    let cacheable = reservation.is_none()
        && SemanticCache::is_cacheable(read_only_hint)
        && !required_action.is_write()
        && tool.name() != "stoa_tools"
        && tool.check_caller(&ctx).is_ok();

    if cacheable {
        let cache_result = async {
            state
                .semantic_cache
                .get(&request.name, &auth.tenant_id, &arguments)
                .await
        }
        .instrument(tracing::info_span!(
            "cache.semantic",
            otel.kind = "internal",
            cache.op = "get"
        ))
        .await;
        if let Some(cached) = cache_result {
            let meta = decision.record(None).await?;
            let t_gateway_ms = (t_auth + t_policy).as_millis() as u64;
            metrics::record_tool_call(
                &request.name,
                &auth.tenant_id,
                "cache_hit",
                start.elapsed().as_secs_f64(),
                &auth.consumer_id,
            );
            emit_metering_event(
                &state,
                &auth,
                &request.name,
                &format!("{:?}", required_action),
                EventStatus::Success,
                CallTiming {
                    start,
                    t_gateway_ms,
                },
                EventSizes {
                    request: request_size,
                    response: cached.result.to_string().len() as u64,
                },
            );
            let text = serde_json::to_string_pretty(&cached.result)
                .unwrap_or_else(|_| cached.result.to_string());
            return Ok(DecisionResponse {
                meta,
                body: ToolsCallResponse {
                    content: vec![ToolContent::Text { text }],
                    is_error: None,
                },
            }
            .into_response());
        }
    }

    let tool_cb_key = tool.circuit_breaker_key(&ctx);
    let tool_cb = state
        .circuit_breakers
        .get_or_create_with_metrics_upstream(&tool_cb_key, || tool.circuit_breaker_upstream());
    let cb_allowed = {
        let _cb_span =
            tracing::info_span!("resilience.circuit_breaker", otel.kind = "internal").entered();
        tool_cb.allow_request()
    };
    if !cb_allowed {
        record_tool_denial(
            &auth,
            &request.name,
            &request_id,
            StatusCode::SERVICE_UNAVAILABLE,
            "unavailable",
            &format!(
                "Tool '{}' is temporarily unavailable (circuit breaker open)",
                request.name
            ),
        );
        metrics::record_tool_call(
            &request.name,
            &auth.tenant_id,
            "circuit_open",
            0.0,
            &auth.consumer_id,
        );
        let response = decision
            .deny(
                "circuit_open",
                StatusCode::SERVICE_UNAVAILABLE,
                format!(
                    "Tool '{}' is temporarily unavailable (circuit breaker open)",
                    request.name
                ),
            )
            .await?;
        return Ok(with_rate_limit_headers(response, &rate_result));
    }

    // Record circuit breaker state as span attribute (CAB-1997)
    current_span.record(
        "upstream.cb_state",
        if cb_allowed { "closed" } else { "open" },
    );

    // Admission must be durable before any upstream side effect.
    let meta = decision.record(None).await?;

    // Execute tool (measure backend time separately)
    let t_backend_start = Instant::now();
    if let Some(guard) = &mut reservation {
        ctx.single_attempt = true;
        if let Err(refusal) = guard.dispatch().await {
            // The earlier allow records admission only. Return the denial's ID.
            let meta = decision.record(Some(refusal.0)).await?;
            return Ok(idempotency_refusal(refusal, &auth.tenant_id, meta));
        }
    }
    let execution = tool.execute_exact(&arguments, &ctx, approval);
    let primary_result = match &reservation {
        Some(idempotency::Reservation::Postgres(_)) => {
            idempotency::bounded_postgres_execution(execution).await
        }
        _ => execution.await,
    };

    record_tool_result(&tool_cb, &primary_result);
    // A fallback has its own authorization, which a cache hit on the primary would skip.
    let cacheable = cacheable && primary_result.is_ok();

    // CAB-708: Fallback chain — try alternate providers if primary failed.
    // Each target is authorized like the primary call before it runs.
    let result = if reservation.is_some() {
        primary_result
    } else {
        let authorizer = FallbackRequestAuthorizer {
            state: &state,
            auth: &auth,
            mismatch: Default::default(),
        };
        let result = crate::resilience::execute_or_direct(
            &state.fallback_chain,
            &state.circuit_breakers,
            &state.tool_registry,
            &request.name,
            &arguments,
            &FallbackCaller {
                ctx: &ctx,
                authorizer: &authorizer,
            },
            primary_result,
        )
        .await;
        if result.is_err() {
            if let Some(response) = authorizer.mismatch.into_inner() {
                return Ok(response);
            }
        }
        result
    };

    match result {
        Ok(result) => {
            let duration = start.elapsed();
            let duration_secs = duration.as_secs_f64();
            let t_gateway_ms = (t_auth + t_policy).as_millis() as u64;

            metrics::record_tool_call(
                &request.name,
                &auth.tenant_id,
                "success",
                duration_secs,
                &auth.consumer_id,
            );
            if is_federation_request {
                let sub_id = auth.sub_account_id.as_ref().expect("checked above");
                let master_id = auth.master_account_id.as_ref().expect("checked above");
                metrics::record_federation_request(sub_id, master_id, "success");
            }

            // Build response content
            let content: Vec<ToolContent> = result
                .content
                .into_iter()
                .map(|c| match c {
                    crate::mcp::tools::ToolContent::Text { text } => ToolContent::Text { text },
                    _ => ToolContent::Text {
                        text: "[unsupported content type]".to_string(),
                    },
                })
                .collect();

            // Phase 4: Apply token optimization if requested
            let _opt_span =
                tracing::info_span!("optimization.token", otel.kind = "internal").entered();
            let opt_level = extract_optimization_level(&headers);
            let content = if opt_level != OptimizationLevel::None {
                let optimizer = TokenOptimizer::new(OptimizationSettings {
                    level: opt_level,
                    ..Default::default()
                });
                content
                    .into_iter()
                    .map(|c| match c {
                        ToolContent::Text { text } => {
                            let (optimized, _stats) = optimizer.optimize_string(&text);
                            ToolContent::Text { text: optimized }
                        }
                    })
                    .collect()
            } else {
                content
            };
            drop(_opt_span);

            let response_size = serde_json::to_string(&content)
                .map(|s| s.len() as u64)
                .unwrap_or(0);

            // CAB-1337 Phase 2: Record output tokens post-execution
            if let Some(ref tracker) = state.token_budget {
                let output_tokens = if response_size > 0 {
                    (response_size / 4).max(1)
                } else {
                    0
                };
                tracker.record_usage(&auth.tenant_id, output_tokens);
                metrics::record_token_budget_usage(&auth.tenant_id, "output", output_tokens);
            }

            // Phase 6: Cache successful results of cacheable tools
            if cacheable && result.is_error != Some(true) {
                if let Some(ToolContent::Text { ref text }) = content.first() {
                    if let Ok(json_val) = serde_json::from_str::<Value>(text) {
                        async {
                            state
                                .semantic_cache
                                .put(&request.name, &auth.tenant_id, &arguments, json_val)
                                .await;
                        }
                        .instrument(tracing::info_span!(
                            "cache.semantic",
                            otel.kind = "internal",
                            cache.op = "put"
                        ))
                        .await;
                    }
                }
            }

            // Phase 3: Emit metering event
            {
                let _meter_span =
                    tracing::info_span!("metering.emit", otel.kind = "internal").entered();
                emit_metering_event(
                    &state,
                    &auth,
                    &request.name,
                    &format!("{:?}", required_action),
                    EventStatus::Success,
                    CallTiming {
                        start,
                        t_gateway_ms,
                    },
                    EventSizes {
                        request: request_size,
                        response: response_size,
                    },
                );
            }

            let body = ToolsCallResponse {
                content,
                is_error: result.is_error,
            };
            if let Some(guard) = reservation {
                guard.complete(StatusCode::OK, &body).await;
            }
            let mut resp = DecisionResponse { meta, body }.into_response();
            // CAB-1752: Add guardrail audit header when PII was detected/flagged
            if let Some(action) = guardrail_action {
                if let Ok(val) = axum::http::HeaderValue::from_str(action) {
                    resp.headers_mut().insert("x-stoa-guardrail", val);
                }
            }
            Ok(resp)
        }
        Err(e) => {
            let t_backend = t_backend_start.elapsed();
            let duration = start.elapsed();
            let t_gateway_ms = (t_auth + t_policy).as_millis() as u64;
            let t_backend_ms = t_backend.as_millis() as u64;

            error!(tool = %request.name, error = %e, "Tool execution failed");
            metrics::record_tool_call(
                &request.name,
                &auth.tenant_id,
                "error",
                duration.as_secs_f64(),
                &auth.consumer_id,
            );
            if is_federation_request {
                let sub_id = auth.sub_account_id.as_ref().expect("checked above");
                let master_id = auth.master_account_id.as_ref().expect("checked above");
                metrics::record_federation_request(sub_id, master_id, "error");
            }

            // Phase 3: Emit error metering event + error snapshot
            emit_metering_event(
                &state,
                &auth,
                &request.name,
                &format!("{:?}", required_action),
                EventStatus::Error,
                CallTiming {
                    start,
                    t_gateway_ms,
                },
                EventSizes {
                    request: request_size,
                    response: 0,
                },
            );
            emit_error_snapshot(
                &state,
                &auth,
                &request.name,
                &format!("{:?}", required_action),
                &e.to_string(),
                500,
                ErrorTiming {
                    start,
                    t_gateway_ms,
                    t_backend_ms,
                },
            );

            let status = StatusCode::INTERNAL_SERVER_ERROR;
            let body = ToolsCallResponse {
                content: vec![ToolContent::Text {
                    text: e.to_string(),
                }],
                is_error: Some(true),
            };
            // ExecutionFailed can follow an ambiguous send, so even dynamic tool
            // 4xx responses conservatively leave the outcome uncertain.
            let definite = matches!(
                e,
                ToolError::InvalidArguments(_)
                    | ToolError::PermissionDenied(_)
                    | ToolError::NotFound(_)
            );
            if let Some(guard) = reservation.filter(|_| definite) {
                guard.complete(status, &body).await;
            }
            let response = (status, DecisionResponse { meta, body }).into_response();
            Ok(with_rate_limit_headers(response, &rate_result))
        }
    }
}

// === Phase 3: Metering Emission ===

struct CallTiming {
    start: Instant,
    t_gateway_ms: u64,
}

struct EventSizes {
    request: u64,
    response: u64,
}

struct ErrorTiming {
    start: Instant,
    t_gateway_ms: u64,
    t_backend_ms: u64,
}

/// Emit a metering event (non-blocking, fire-and-forget)
fn emit_metering_event(
    state: &AppState,
    auth: &AuthContext,
    tool_name: &str,
    action: &str,
    status: EventStatus,
    timing: CallTiming,
    sizes: EventSizes,
) {
    if let Some(ref producer) = state.metering_producer {
        let latency_ms = timing.start.elapsed().as_millis() as u64;
        let t_backend_ms = latency_ms.saturating_sub(timing.t_gateway_ms);

        let event = ToolCallEvent::new(
            auth.tenant_id.clone(),
            tool_name.to_string(),
            action.to_string(),
        )
        .with_user(auth.user_id.clone(), auth.user_email.clone())
        .with_consumer(&auth.consumer_id)
        .with_timing(latency_ms, timing.t_gateway_ms, t_backend_ms)
        .with_status(status)
        .with_sizes(sizes.request, sizes.response)
        .with_auth(auth.scopes.clone(), auth.roles.clone())
        .with_federation(
            auth.sub_account_id.as_deref(),
            auth.master_account_id.as_deref(),
        );

        // CAB-1456: Billing enrichment — informational cost estimate
        // Rough BPE approximation: ~4 bytes/token for English text.
        // Advisory only — CP API computes authoritative billing amounts.
        let token_count = (sizes.request + sizes.response) / 4;
        let tool_tier = "standard";
        let cost_microcents = compute_cost(
            token_count,
            timing.start.elapsed().as_millis() as u64,
            tool_tier,
        );
        let event = event.with_billing(
            Some(auth.tenant_id.as_str()),
            token_count,
            tool_tier,
            cost_microcents,
        );

        producer.send_metering_event(event);
    }
}

/// Emit an error snapshot (non-blocking, fire-and-forget)
fn emit_error_snapshot(
    state: &AppState,
    auth: &AuthContext,
    tool_name: &str,
    action: &str,
    error_message: &str,
    response_status: u16,
    timing: ErrorTiming,
) {
    if let Some(ref producer) = state.metering_producer {
        let latency_ms = timing.start.elapsed().as_millis() as u64;

        let event = ToolCallEvent::new(
            auth.tenant_id.clone(),
            tool_name.to_string(),
            action.to_string(),
        )
        .with_user(auth.user_id.clone(), auth.user_email.clone())
        .with_consumer(&auth.consumer_id)
        .with_timing(latency_ms, timing.t_gateway_ms, timing.t_backend_ms)
        .with_status(EventStatus::Error);

        let snapshot = ErrorSnapshot::from_event(
            event,
            "ToolExecutionError".to_string(),
            error_message.to_string(),
            response_status,
        )
        .with_request("/mcp/tools/call".to_string(), "POST".to_string())
        .with_gateway_state(GatewaySnapshot {
            active_sessions: state.session_manager.count() as u64,
            uptime_secs: state.start_time.elapsed().as_secs(),
            rate_limit_buckets: 0,
            memory_rss_bytes: None,
        });

        producer.send_error_snapshot(snapshot);
    }
}

// === Helpers ===

fn record_tool_denial(
    auth: &AuthContext,
    tool: &str,
    request_id: &str,
    status: StatusCode,
    category: &str,
    reason: &str,
) {
    warn!(
        tool,
        request_id,
        status = status.as_u16(),
        category,
        reason,
        "Tool call rejected"
    );
    warn!(
        audit = true,
        action = "tool_call",
        outcome = "failure",
        tenant_id = %auth.tenant_id,
        tool,
        request_id,
        status = status.as_u16(),
        category,
        reason,
        "Request denied"
    );
}

fn record_mcp_guardrail_metric_event(deployment_mode: &str, event: GuardrailMetricEvent) {
    metrics::record_guardrail_evaluation(deployment_mode, MCP_GUARDRAIL_SURFACE, event.guardrail);
    metrics::record_guardrail_decision(
        deployment_mode,
        MCP_GUARDRAIL_SURFACE,
        event.guardrail,
        event.decision.as_str(),
    );
}

fn record_mcp_guardrail_metric_events(deployment_mode: &str, events: &[GuardrailMetricEvent]) {
    for event in events {
        record_mcp_guardrail_metric_event(deployment_mode, *event);
    }
}

/// Refresh tools for a tenant via CP discovery (CAB-1317 Phase 2).
///
/// Delegates to `stoa_tools::refresh_tools_for_tenant` which discovers
/// tools from the Control Plane and registers any new ones.
async fn refresh_tenant_tools(
    registry: &Arc<ToolRegistry>,
    cp: &Arc<ToolProxyClient>,
    cb: Arc<CircuitBreaker>,
    tenant_id: &str,
) -> Result<usize, String> {
    crate::mcp::tools::stoa_tools::refresh_tools_for_tenant(registry, cp, cb, tenant_id).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::HeaderValue;

    #[test]
    fn federation_catalog_requires_an_allowlist_entry() {
        let access = CatalogFederationAccess::SubAccount(Some(HashSet::from(["allowed".into()])));
        assert!(access.allows("allowed", "allowed"));
        assert!(!access.allows("allowed", "unlisted"));
        assert!(!access.allows("unlisted", "allowed"));

        // The current cache returns an empty set on fetch errors. An absent
        // decision must also deny if the cache ever returns one.
        assert!(!CatalogFederationAccess::SubAccount(None).allows("allowed", "allowed"));
    }

    fn verified_tenant(tenant: Option<&str>) -> Result<String, StatusCode> {
        crate::telemetry::validated_tenant(tenant).ok_or(StatusCode::FORBIDDEN)
    }

    // === expand_role_scopes ===

    #[test]
    fn test_expand_cpi_admin_does_not_mint_admin_scope() {
        let roles = vec!["cpi-admin".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert_eq!(scopes.len(), 5);
        assert!(!scopes.contains(&"stoa:admin".to_string()));
        assert!(scopes.contains(&"stoa:read".to_string()));
        assert!(scopes.contains(&"stoa:write".to_string()));
        assert!(scopes.contains(&"stoa:execute".to_string()));
        assert!(scopes.contains(&"stoa:deploy".to_string()));
        assert!(scopes.contains(&"stoa:audit".to_string()));
    }

    #[test]
    fn test_expand_cpi_admin_underscore_variant() {
        let roles = vec!["cpi_admin".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert!(scopes.is_empty());
    }

    #[test]
    fn test_expand_admin_role() {
        let roles = vec!["admin".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert!(scopes.is_empty());
    }

    #[test]
    fn test_expand_tenant_admin() {
        let roles = vec!["tenant-admin".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert_eq!(scopes.len(), 3);
        assert!(scopes.contains(&"stoa:read".to_string()));
        assert!(scopes.contains(&"stoa:write".to_string()));
        assert!(scopes.contains(&"stoa:execute".to_string()));
    }

    #[test]
    fn test_expand_tenant_admin_underscore() {
        let roles = vec!["tenant_admin".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert_eq!(scopes.len(), 3);
    }

    #[test]
    fn test_expand_devops() {
        let roles = vec!["devops".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert_eq!(scopes.len(), 3);
        assert!(scopes.contains(&"stoa:read".to_string()));
        assert!(scopes.contains(&"stoa:write".to_string()));
        assert!(scopes.contains(&"stoa:deploy".to_string()));
    }

    #[test]
    fn test_expand_dev_ops_hyphen() {
        let roles = vec!["dev-ops".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert_eq!(scopes.len(), 3);
        assert!(scopes.contains(&"stoa:deploy".to_string()));
    }

    #[test]
    fn test_expand_viewer() {
        let roles = vec!["viewer".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert_eq!(scopes.len(), 1);
        assert!(scopes.contains(&"stoa:read".to_string()));
    }

    #[test]
    fn test_expand_readonly_variants() {
        for role in &["read-only", "readonly"] {
            let roles = vec![role.to_string()];
            let mut scopes = vec![];
            expand_role_scopes(&roles, &mut scopes);
            assert_eq!(scopes.len(), 1, "Failed for role: {}", role);
            assert!(scopes.contains(&"stoa:read".to_string()));
        }
    }

    #[test]
    fn test_expand_unknown_role_adds_nothing() {
        let roles = vec!["unknown-role".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert!(scopes.is_empty());
    }

    #[test]
    fn test_expand_no_duplicates() {
        let roles = vec!["cpi-admin".to_string()];
        let mut scopes = vec!["stoa:read".to_string(), "stoa:admin".to_string()];
        expand_role_scopes(&roles, &mut scopes);
        // Should still have 6 unique scopes, not 8
        assert_eq!(scopes.len(), 6);
    }

    #[test]
    fn test_expand_multiple_roles_combined() {
        let roles = vec!["viewer".to_string(), "devops".to_string()];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        // viewer: read, devops: read+write+deploy → 3 unique
        assert_eq!(scopes.len(), 3);
        assert!(scopes.contains(&"stoa:read".to_string()));
        assert!(scopes.contains(&"stoa:write".to_string()));
        assert!(scopes.contains(&"stoa:deploy".to_string()));
    }

    #[test]
    fn test_expand_empty_roles() {
        let roles: Vec<String> = vec![];
        let mut scopes = vec![];
        expand_role_scopes(&roles, &mut scopes);
        assert!(scopes.is_empty());
    }

    #[tokio::test]
    async fn test_unverified_tenant_header_does_not_assign_tenant() {
        let state = AppState::new(crate::config::Config::default());
        let mut headers = HeaderMap::new();
        headers.insert("X-Tenant-ID", "acme".parse().unwrap());
        assert!(extract_auth_context(&state, &headers).await.is_err());
    }

    #[test]
    fn tenant_requires_verified_claim() {
        assert_eq!(verified_tenant(None), Err(StatusCode::FORBIDDEN));
        assert_eq!(verified_tenant(Some("")), Err(StatusCode::FORBIDDEN));
        assert_eq!(
            verified_tenant(Some("platform")),
            Err(StatusCode::FORBIDDEN)
        );
        assert_eq!(verified_tenant(Some("a\"}")), Err(StatusCode::FORBIDDEN));
        assert_eq!(
            verified_tenant(Some("tenant-a")),
            Ok("tenant-a".to_string())
        );
    }

    // === extract_optimization_level ===

    #[test]
    fn test_optimization_level_none_when_missing() {
        let headers = HeaderMap::new();
        assert_eq!(
            extract_optimization_level(&headers),
            OptimizationLevel::None
        );
    }

    #[test]
    fn test_optimization_level_moderate() {
        let mut headers = HeaderMap::new();
        headers.insert("X-Token-Optimization", HeaderValue::from_static("moderate"));
        assert_eq!(
            extract_optimization_level(&headers),
            OptimizationLevel::Moderate
        );
    }

    #[test]
    fn test_optimization_level_aggressive() {
        let mut headers = HeaderMap::new();
        headers.insert(
            "X-Token-Optimization",
            HeaderValue::from_static("aggressive"),
        );
        assert_eq!(
            extract_optimization_level(&headers),
            OptimizationLevel::Aggressive
        );
    }

    #[test]
    fn test_optimization_level_unknown_defaults_to_none() {
        let mut headers = HeaderMap::new();
        headers.insert("X-Token-Optimization", HeaderValue::from_static("turbo"));
        assert_eq!(
            extract_optimization_level(&headers),
            OptimizationLevel::None
        );
    }

    #[test]
    fn regression_generic_admin_alias_does_not_grant_platform_scopes() {
        for role in ["admin", "cpi_admin", "tenant-other"] {
            let mut scopes = vec![];
            expand_role_scopes(&[role.into()], &mut scopes);
            assert!(!scopes.iter().any(|scope| scope == "stoa:admin"));
        }
        let mut scopes = vec![];
        expand_role_scopes(&["cpi-admin".into()], &mut scopes);
        assert!(!scopes.iter().any(|scope| scope == "stoa:admin"));
    }
}
