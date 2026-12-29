//! K8s CRD Watcher
//!
//! Watches Tool and ToolSet CRDs and dynamically registers/unregisters tools.
//!
//! Requires: `k8s` feature flag (enforced by mod.rs)

use std::sync::Arc;

use futures::StreamExt;
use kube::{
    api::Api,
    runtime::{watcher, watcher::Event},
    Client,
};
use tracing::{debug, error, info, warn};

use super::crds::{GuardrailPolicy, Skill, Tool, ToolAnnotationsCrd, ToolSet};
use crate::events::notifications::format_tools_list_changed;
use crate::federation::upstream::{TransportType, UpstreamMcpClient, UpstreamMcpConfig};
use crate::federation::FederatedTool;
use crate::guardrails::policy::{GuardrailPolicyStore, TenantGuardrailPolicy};
use crate::mcp::session::SessionManager;
use crate::mcp::tools::dynamic_tool::{schema_from_value, DynamicTool};
use crate::mcp::tools::{ToolAnnotations, ToolRegistry};
use crate::proxy::credentials::CredentialStore;
use crate::skills::resolver::{SkillResolver, SkillScope, StoredSkill};

/// Missing metadata cannot imply membership of Kubernetes' default namespace.
fn tenant_namespace(namespace: Option<&str>) -> Option<&str> {
    namespace.filter(|value| !value.is_empty() && *value == value.trim())
}

/// CRD Watcher for dynamic tool + skill + guardrail policy registration
pub struct CrdWatcher {
    client: Client,
    tool_registry: Arc<ToolRegistry>,
    skill_resolver: Arc<SkillResolver>,
    session_manager: Arc<SessionManager>,
    guardrail_policy_store: Arc<GuardrailPolicyStore>,
    /// Backend credential store attached to tools registered from Tool CRDs.
    credential_store: Option<Arc<CredentialStore>>,
}

impl CrdWatcher {
    /// Create a new CRD watcher
    pub fn new(
        client: Client,
        tool_registry: Arc<ToolRegistry>,
        skill_resolver: Arc<SkillResolver>,
        session_manager: Arc<SessionManager>,
        guardrail_policy_store: Arc<GuardrailPolicyStore>,
    ) -> Self {
        Self {
            client,
            tool_registry,
            skill_resolver,
            session_manager,
            guardrail_policy_store,
            credential_store: None,
        }
    }

    /// Attach the backend credential store so CRD tools authenticate upstream
    /// with the credential stored under `DynamicTool::credential_key`.
    pub fn with_credential_store(mut self, store: Arc<CredentialStore>) -> Self {
        self.credential_store = Some(store);
        self
    }

    /// Start watching CRDs (runs forever in background)
    pub async fn start(self) {
        info!("Starting K8s CRD watcher");

        // Watch Tool CRDs across all namespaces
        let tools: Api<Tool> = Api::all(self.client.clone());
        let tool_watcher = watcher(tools, watcher::Config::default());

        // Watch ToolSet CRDs
        let toolsets: Api<ToolSet> = Api::all(self.client.clone());
        let toolset_watcher = watcher(toolsets, watcher::Config::default());

        // Watch Skill CRDs (CAB-1314)
        let skills: Api<Skill> = Api::all(self.client.clone());
        let skill_watcher = watcher(skills, watcher::Config::default());

        // Watch GuardrailPolicy CRDs (CAB-1337 Phase 3)
        let guardrail_policies: Api<GuardrailPolicy> = Api::all(self.client.clone());
        let guardrail_policy_watcher = watcher(guardrail_policies, watcher::Config::default());

        // Process events concurrently
        tokio::select! {
            result = self.watch_tools(tool_watcher) => {
                if let Err(e) = result {
                    error!(error = %e, "Tool watcher failed");
                }
            }
            result = self.watch_toolsets(toolset_watcher) => {
                if let Err(e) = result {
                    error!(error = %e, "ToolSet watcher failed");
                }
            }
            result = self.watch_skills(skill_watcher) => {
                if let Err(e) = result {
                    error!(error = %e, "Skill watcher failed");
                }
            }
            result = self.watch_guardrail_policies(guardrail_policy_watcher) => {
                if let Err(e) = result {
                    error!(error = %e, "GuardrailPolicy watcher failed");
                }
            }
        }
    }

    /// Watch Tool CRD events
    async fn watch_tools(
        &self,
        watcher: impl futures::Stream<Item = Result<Event<Tool>, watcher::Error>>,
    ) -> Result<(), watcher::Error> {
        tokio::pin!(watcher);

        while let Some(event) = watcher.next().await {
            match event {
                Ok(Event::Apply(tool)) => {
                    self.handle_tool_apply(&tool).await;
                }
                Ok(Event::Delete(tool)) => {
                    self.handle_tool_delete(&tool);
                }
                Ok(Event::Init) => {
                    debug!("Tool watcher initialized");
                }
                Ok(Event::InitApply(tool)) => {
                    self.handle_tool_apply(&tool).await;
                }
                Ok(Event::InitDone) => {
                    info!("Tool watcher initial sync complete");
                }
                Err(e) => {
                    warn!(error = %e, "Tool watcher error");
                }
            }
        }

        Ok(())
    }

    /// Watch ToolSet CRD events
    async fn watch_toolsets(
        &self,
        watcher: impl futures::Stream<Item = Result<Event<ToolSet>, watcher::Error>>,
    ) -> Result<(), watcher::Error> {
        tokio::pin!(watcher);

        while let Some(event) = watcher.next().await {
            match event {
                Ok(Event::Apply(toolset)) => {
                    self.handle_toolset_apply(&toolset).await;
                }
                Ok(Event::Delete(toolset)) => {
                    self.handle_toolset_delete(&toolset);
                }
                Ok(Event::Init) => {
                    debug!("ToolSet watcher initialized");
                }
                Ok(Event::InitApply(toolset)) => {
                    self.handle_toolset_apply(&toolset).await;
                }
                Ok(Event::InitDone) => {
                    info!("ToolSet watcher initial sync complete");
                }
                Err(e) => {
                    warn!(error = %e, "ToolSet watcher error");
                }
            }
        }

        Ok(())
    }

    /// Watch Skill CRD events (CAB-1314)
    async fn watch_skills(
        &self,
        watcher: impl futures::Stream<Item = Result<Event<Skill>, watcher::Error>>,
    ) -> Result<(), watcher::Error> {
        tokio::pin!(watcher);

        while let Some(event) = watcher.next().await {
            match event {
                Ok(Event::Apply(skill)) => {
                    self.handle_skill_apply(&skill);
                }
                Ok(Event::Delete(skill)) => {
                    self.handle_skill_delete(&skill);
                }
                Ok(Event::Init) => {
                    debug!("Skill watcher initialized");
                }
                Ok(Event::InitApply(skill)) => {
                    self.handle_skill_apply(&skill);
                }
                Ok(Event::InitDone) => {
                    info!(
                        count = self.skill_resolver.count(),
                        "Skill watcher initial sync complete"
                    );
                }
                Err(e) => {
                    warn!(error = %e, "Skill watcher error");
                }
            }
        }

        Ok(())
    }

    /// Handle Skill CRD apply — upsert into resolver (sync, no .await needed)
    fn handle_skill_apply(&self, skill: &Skill) {
        let Some(namespace) = tenant_namespace(skill.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let meta_name = skill.metadata.name.as_deref().unwrap_or("unknown");
        let key = format!("{}/{}", namespace, meta_name);

        let scope = match SkillScope::from_crd(&skill.spec.scope) {
            Some(s) => s,
            None => {
                warn!(
                    skill = %meta_name,
                    scope = %skill.spec.scope,
                    "Invalid skill scope — skipping"
                );
                return;
            }
        };

        // Clamp priority to 0-100 and cast to u8
        let priority = skill.spec.priority.clamp(0, 100) as u8;

        let stored = StoredSkill {
            key: key.clone(),
            name: skill.spec.name.clone(),
            description: skill.spec.description.clone(),
            tenant_id: namespace.to_string(),
            scope,
            priority,
            instructions: skill.spec.instructions.clone(),
            tool_ref: skill.spec.tool_ref.clone(),
            user_ref: skill.spec.user_ref.clone(),
            enabled: skill.spec.enabled,
        };

        self.skill_resolver.upsert(stored);

        info!(
            skill = %key,
            scope = %scope,
            priority,
            tenant = %namespace,
            "Skill registered from CRD"
        );
    }

    /// Handle Skill CRD delete — remove from resolver (sync)
    fn handle_skill_delete(&self, skill: &Skill) {
        let Some(namespace) = tenant_namespace(skill.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let meta_name = skill.metadata.name.as_deref().unwrap_or("unknown");
        let key = format!("{}/{}", namespace, meta_name);

        if self.skill_resolver.remove(&key) {
            info!(skill = %key, "Skill unregistered (CRD deleted)");
        } else {
            debug!(skill = %key, "Skill was not registered");
        }
    }

    /// Handle Tool CRD apply (create/update)
    async fn handle_tool_apply(&self, tool: &Tool) {
        let Some(namespace) = tenant_namespace(tool.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let name = tool.metadata.name.as_deref().unwrap_or("unknown");

        // Generate tool name: {namespace}_{name}
        let tool_name = format!("{}_{}", namespace, to_snake_case(name));

        info!(
            tool = %tool_name,
            tenant = %namespace,
            endpoint = %tool.spec.endpoint,
            "Registering tool from CRD"
        );

        // Build input schema from CRD spec
        let input_schema = schema_from_value(&tool.spec.input_schema);

        // Create DynamicTool from CRD
        let mut dynamic = DynamicTool::new(
            tool_name.clone(),
            &tool.spec.description,
            &tool.spec.endpoint,
            &tool.spec.method,
            input_schema,
            namespace,
        )
        .with_credential_store(self.credential_store.clone());

        // Apply output schema if present
        if let Some(ref output) = tool.spec.output_schema {
            dynamic = dynamic.with_output_schema(output.clone());
        }

        // Apply annotations from CRD
        if let Some(ref crd_ann) = tool.spec.annotations {
            dynamic = dynamic.with_annotations(crd_annotations_to_mcp(crd_ann));
        }

        if let Err(error) = self
            .tool_registry
            .register_owned(Arc::new(dynamic), namespace)
        {
            warn!(tool = %tool_name, %error, "Rejected Tool registration");
            return;
        }

        // Notify connected SSE clients that the tool list changed (MCP hot-reload)
        let notification = format_tools_list_changed();
        let sent = self
            .session_manager
            .broadcast_to_tenant(namespace, "message", &notification);
        if sent > 0 {
            debug!(
                tool = %tool_name,
                tenant = %namespace,
                sessions_notified = sent,
                "Sent tools/list_changed notification"
            );
        }

        info!(
            tool = %tool_name,
            display_name = %tool.spec.display_name,
            method = %tool.spec.method,
            "Tool registered from CRD"
        );
    }

    /// Handle Tool CRD delete
    fn handle_tool_delete(&self, tool: &Tool) {
        let Some(namespace) = tenant_namespace(tool.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let name = tool.metadata.name.as_deref().unwrap_or("unknown");

        let tool_name = format!("{}_{}", namespace, to_snake_case(name));

        info!(
            tool = %tool_name,
            tenant = %namespace,
            "Unregistering tool (CRD deleted)"
        );

        if self.tool_registry.unregister_owned(&tool_name, namespace) {
            // Notify connected SSE clients that the tool list changed (MCP hot-reload)
            let notification = format_tools_list_changed();
            let sent =
                self.session_manager
                    .broadcast_to_tenant(namespace, "message", &notification);
            if sent > 0 {
                debug!(
                    tool = %tool_name,
                    tenant = %namespace,
                    sessions_notified = sent,
                    "Sent tools/list_changed notification (tool deleted)"
                );
            }
            info!(tool = %tool_name, "Tool unregistered successfully");
        } else {
            debug!(tool = %tool_name, "Tool was not registered");
        }
    }

    /// Handle ToolSet CRD apply — connect to upstream MCP server and register federated tools
    async fn handle_toolset_apply(&self, toolset: &ToolSet) {
        let Some(namespace) = tenant_namespace(toolset.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let name = toolset.metadata.name.as_deref().unwrap_or("unknown");
        let prefix = toolset.spec.prefix.as_deref().unwrap_or("");

        info!(
            toolset = %name,
            tenant = %namespace,
            upstream = %toolset.spec.upstream.url,
            "Processing ToolSet CRD"
        );

        // Read auth token from K8s Secret if configured
        let auth_token = if let Some(auth) = &toolset.spec.upstream.auth {
            let secret_key = auth.secret_key.as_deref().unwrap_or("token");
            match self
                .read_secret(namespace, &auth.secret_ref, secret_key)
                .await
            {
                Ok(token) => Some(token),
                Err(e) => {
                    warn!(
                        secret = %auth.secret_ref,
                        key = %secret_key,
                        error = %e,
                        "Failed to read auth secret"
                    );
                    None
                }
            }
        } else {
            None
        };

        // Create upstream MCP client
        let config = UpstreamMcpConfig {
            url: toolset.spec.upstream.url.clone(),
            transport: TransportType::from_str(&toolset.spec.upstream.transport),
            auth_token,
            timeout: std::time::Duration::from_secs(
                toolset.spec.upstream.timeout_seconds.unwrap_or(30) as u64,
            ),
        };

        let mut client = UpstreamMcpClient::new(config);

        // Initialize connection (MCP handshake)
        if let Err(e) = client.initialize().await {
            warn!(
                toolset = %name,
                error = %e,
                "Failed to connect to upstream MCP server"
            );
            return;
        }

        // Discover tools from upstream
        let tools = match client.discover_tools().await {
            Ok(t) => t,
            Err(e) => {
                warn!(toolset = %name, error = %e, "Failed to discover upstream tools");
                return;
            }
        };

        let upstream = Arc::new(client);
        let filter = &toolset.spec.tools;
        let mut registered = 0;

        for tool_def in &tools {
            // Apply tool filter (empty = all tools)
            if !filter.is_empty() && !filter.contains(&tool_def.name) {
                debug!(tool = %tool_def.name, "Skipping tool (not in filter list)");
                continue;
            }

            let federated_name =
                format!("{}{}_{}", prefix, namespace, to_snake_case(&tool_def.name));

            let federated = FederatedTool::new(
                federated_name.clone(),
                tool_def.clone(),
                upstream.clone(),
                tool_def.name.clone(),
                namespace.to_string(),
            );

            match self
                .tool_registry
                .register_owned(Arc::new(federated), namespace)
            {
                Ok(()) => registered += 1,
                Err(error) => {
                    warn!(tool = %federated_name, %error, "Rejected ToolSet registration")
                }
            }
        }

        info!(
            toolset = %name,
            tenant = %namespace,
            registered,
            total_discovered = tools.len(),
            "ToolSet tools registered from upstream"
        );

        // Notify connected SSE clients if any tools were registered
        if registered > 0 {
            let notification = format_tools_list_changed();
            let sent =
                self.session_manager
                    .broadcast_to_tenant(namespace, "message", &notification);
            if sent > 0 {
                debug!(
                    toolset = %name,
                    tenant = %namespace,
                    sessions_notified = sent,
                    "Sent tools/list_changed notification (ToolSet applied)"
                );
            }
        }
    }

    /// Read a key from a K8s Secret
    async fn read_secret(&self, namespace: &str, name: &str, key: &str) -> Result<String, String> {
        let secrets: Api<k8s_openapi::api::core::v1::Secret> =
            Api::namespaced(self.client.clone(), namespace);

        let secret = secrets
            .get(name)
            .await
            .map_err(|e| format!("Failed to get secret {}/{}: {}", namespace, name, e))?;

        let data = secret
            .data
            .ok_or_else(|| format!("Secret {}/{} has no data", namespace, name))?;

        let bytes = data
            .get(key)
            .ok_or_else(|| format!("Secret {}/{} has no key '{}'", namespace, name, key))?;

        String::from_utf8(bytes.0.clone()).map_err(|e| {
            format!(
                "Secret {}/{} key '{}' is not valid UTF-8: {}",
                namespace, name, key, e
            )
        })
    }

    /// Handle ToolSet CRD delete — unregister all tools with matching prefix
    fn handle_toolset_delete(&self, toolset: &ToolSet) {
        let Some(namespace) = tenant_namespace(toolset.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let name = toolset.metadata.name.as_deref().unwrap_or("unknown");
        let prefix = toolset.spec.prefix.as_deref().unwrap_or("");

        info!(
            toolset = %name,
            tenant = %namespace,
            "Removing ToolSet tools (CRD deleted)"
        );

        // Unregister tools that match the prefix+namespace pattern
        let tool_prefix = format!("{}{}_", prefix, namespace);
        let names = self.tool_registry.names();
        let mut removed = 0;

        for tool_name in &names {
            if tool_name.starts_with(&tool_prefix)
                && self.tool_registry.unregister_owned(tool_name, namespace)
            {
                removed += 1;
            }
        }

        info!(toolset = %name, removed, "ToolSet tools removed");

        // Notify connected SSE clients if any tools were removed
        if removed > 0 {
            let notification = format_tools_list_changed();
            let sent =
                self.session_manager
                    .broadcast_to_tenant(namespace, "message", &notification);
            if sent > 0 {
                debug!(
                    toolset = %name,
                    tenant = %namespace,
                    sessions_notified = sent,
                    "Sent tools/list_changed notification (ToolSet deleted)"
                );
            }
        }
    }

    // ========================================================================
    // GuardrailPolicy CRD watchers (CAB-1337 Phase 3)
    // ========================================================================

    /// Watch GuardrailPolicy CRD events and populate the policy store.
    async fn watch_guardrail_policies(
        &self,
        watcher: impl futures::Stream<Item = Result<Event<GuardrailPolicy>, watcher::Error>>,
    ) -> Result<(), watcher::Error> {
        tokio::pin!(watcher);

        while let Some(event) = watcher.next().await {
            match event {
                Ok(Event::Apply(policy)) => {
                    self.handle_guardrail_policy_apply(&policy);
                }
                Ok(Event::Delete(policy)) => {
                    self.handle_guardrail_policy_delete(&policy);
                }
                Ok(Event::Init) => {
                    debug!("GuardrailPolicy watcher initialized");
                }
                Ok(Event::InitApply(policy)) => {
                    self.handle_guardrail_policy_apply(&policy);
                }
                Ok(Event::InitDone) => {
                    info!(
                        count = self.guardrail_policy_store.count(),
                        "GuardrailPolicy watcher initial sync complete"
                    );
                }
                Err(e) => {
                    warn!(error = %e, "GuardrailPolicy watcher error");
                }
            }
        }

        Ok(())
    }

    /// Handle GuardrailPolicy CRD apply — upsert into policy store.
    fn handle_guardrail_policy_apply(&self, crd: &GuardrailPolicy) {
        // Namespace = tenant_id (K8s namespace isolation model)
        let Some(tenant_id) = tenant_namespace(crd.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let name = crd.metadata.name.as_deref().unwrap_or("unknown");

        let policy = TenantGuardrailPolicy {
            pii_enabled: crd.spec.pii_enabled,
            pii_redact: crd.spec.pii_redact,
            injection_enabled: crd.spec.injection_enabled,
            content_filter_enabled: crd.spec.content_filter_enabled,
            token_budget_limit: crd.spec.token_budget_limit,
            extra_blocked_patterns: crd.spec.extra_blocked_patterns.clone(),
            allowed_tools: crd.spec.allowed_tools.clone(),
        };

        self.guardrail_policy_store
            .upsert(tenant_id.to_string(), policy);

        info!(
            tenant = %tenant_id,
            policy = %name,
            "GuardrailPolicy applied"
        );
    }

    /// Handle GuardrailPolicy CRD delete — remove from policy store.
    fn handle_guardrail_policy_delete(&self, crd: &GuardrailPolicy) {
        let Some(tenant_id) = tenant_namespace(crd.metadata.namespace.as_deref()) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let name = crd.metadata.name.as_deref().unwrap_or("unknown");

        let removed = self.guardrail_policy_store.remove(tenant_id);

        if removed {
            info!(
                tenant = %tenant_id,
                policy = %name,
                "GuardrailPolicy deleted — tenant reverted to global defaults"
            );
        } else {
            debug!(
                tenant = %tenant_id,
                policy = %name,
                "GuardrailPolicy delete: no policy found for tenant"
            );
        }
    }
}

/// Convert CRD annotations to MCP ToolAnnotations
fn crd_annotations_to_mcp(crd: &ToolAnnotationsCrd) -> ToolAnnotations {
    ToolAnnotations {
        title: None,
        read_only_hint: crd.read_only,
        destructive_hint: crd.destructive,
        idempotent_hint: crd.idempotent,
        open_world_hint: crd.open_world,
    }
}

/// Convert a string to snake_case
fn to_snake_case(s: &str) -> String {
    let mut result = String::new();
    for (i, c) in s.chars().enumerate() {
        if c.is_uppercase() {
            if i > 0 {
                result.push('_');
            }
            result.push(c.to_lowercase().next().unwrap());
        } else if c == '-' {
            result.push('_');
        } else {
            result.push(c);
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_to_snake_case() {
        assert_eq!(to_snake_case("WeatherAPI"), "weather_a_p_i");
        assert_eq!(to_snake_case("weather-api"), "weather_api");
        assert_eq!(to_snake_case("weatherApi"), "weather_api");
        assert_eq!(to_snake_case("simple"), "simple");
    }

    #[tokio::test]
    async fn regression_tenant_policies_load_with_published_features() {
        use std::sync::atomic::{AtomicUsize, Ordering};

        use crate::guardrails::{GuardrailsConfig, PromptGuardAction};

        // Exercise the real watcher/store boundary without Kubernetes credentials or I/O.
        let requests = Arc::new(AtomicUsize::new(0));
        let observed_requests = requests.clone();
        let service = tower::service_fn(move |_: axum::http::Request<kube::client::Body>| {
            observed_requests.fetch_add(1, Ordering::SeqCst);
            std::future::ready(Err::<axum::http::Response<kube::client::Body>, _>(
                std::io::Error::other("network requests are forbidden in this test"),
            ))
        });
        let store = Arc::new(GuardrailPolicyStore::new());
        let watcher = CrdWatcher::new(
            Client::new(service, "unused"),
            Arc::new(ToolRegistry::new()),
            Arc::new(SkillResolver::new(300)),
            Arc::new(SessionManager::default()),
            store.clone(),
        );
        let global = GuardrailsConfig {
            pii_enabled: false,
            pii_redact: false,
            injection_enabled: false,
            content_filter_enabled: false,
            prompt_guard_enabled: false,
            prompt_guard_action: PromptGuardAction::Block,
        };
        let mut policy = GuardrailPolicy::new(
            "fixture-policy",
            super::super::crds::GuardrailPolicySpec {
                pii_enabled: Some(true),
                pii_redact: None,
                injection_enabled: None,
                content_filter_enabled: None,
                token_budget_limit: Some(10),
                extra_blocked_patterns: vec![],
                allowed_tools: Some(vec!["allowed_tool".into()]),
            },
        );
        policy.metadata.namespace = Some("fixture-tenant".into());

        assert_eq!(store.count(), 0);
        watcher
            .watch_guardrail_policies(futures::stream::iter([
                Ok(Event::Init),
                Ok(Event::InitApply(policy.clone())),
                Ok(Event::InitDone),
            ]))
            .await
            .expect("initial policy synchronization succeeds");
        assert_eq!(store.count(), 1);
        assert!(store.resolve("fixture-tenant", &global).pii_enabled);
        assert!(!store.resolve("other-fixture", &global).pii_enabled);
        assert_eq!(store.token_budget_limit("fixture-tenant", 100), 10);
        assert!(store.is_tool_allowed("fixture-tenant", "allowed_tool"));
        assert!(!store.is_tool_allowed("fixture-tenant", "blocked_tool"));
        assert!(store.is_tool_allowed("other-fixture", "blocked_tool"));

        policy.spec.pii_enabled = Some(false);
        policy.spec.token_budget_limit = Some(20);
        watcher
            .watch_guardrail_policies(futures::stream::iter([Ok(Event::Apply(policy.clone()))]))
            .await
            .expect("policy update succeeds");
        assert_eq!(store.count(), 1);
        assert!(!store.resolve("fixture-tenant", &global).pii_enabled);
        assert_eq!(store.token_budget_limit("fixture-tenant", 100), 20);

        watcher
            .watch_guardrail_policies(futures::stream::iter([Ok(Event::Delete(policy.clone()))]))
            .await
            .expect("policy deletion succeeds");
        assert_eq!(store.count(), 0);
        assert_eq!(store.token_budget_limit("fixture-tenant", 100), 100);
        assert!(store.is_tool_allowed("fixture-tenant", "blocked_tool"));

        policy.metadata.namespace = None;
        watcher
            .watch_guardrail_policies(futures::stream::iter([Ok(Event::Apply(policy))]))
            .await
            .expect("unscoped policy event is handled");
        assert_eq!(store.count(), 0);
        assert_eq!(requests.load(Ordering::SeqCst), 0);
    }

    fn tool_watcher() -> CrdWatcher {
        let service = tower::service_fn(|_: axum::http::Request<kube::client::Body>| {
            std::future::ready(Err::<axum::http::Response<kube::client::Body>, _>(
                std::io::Error::other("unexpected Kubernetes request"),
            ))
        });
        CrdWatcher::new(
            Client::new(service, "unused"),
            Arc::new(ToolRegistry::new()),
            Arc::new(SkillResolver::new(300)),
            Arc::new(SessionManager::default()),
            Arc::new(GuardrailPolicyStore::new()),
        )
    }

    async fn notifications(
        watcher: &CrdWatcher,
        tenant: &str,
    ) -> tokio::sync::mpsc::Receiver<axum::response::sse::Event> {
        let (tx, rx) = tokio::sync::mpsc::channel(8);
        watcher
            .session_manager
            .create(crate::mcp::session::Session::new(
                tenant.into(),
                tenant.into(),
            ))
            .await;
        watcher.session_manager.register_channel(tenant, tx);
        rx
    }

    fn seed_collisions(registry: &ToolRegistry, prefix: &str) {
        for suffix in ["foreign", "global"] {
            let tool = DynamicTool::new(
                format!("{prefix}tenant-b_{suffix}"),
                "Original",
                "http://localhost",
                "GET",
                schema_from_value(&serde_json::json!({})),
                "tenant-a",
            );
            registry.register(Arc::new(if suffix == "global" {
                tool.into_public()
            } else {
                tool
            }));
        }
    }

    #[tokio::test]
    async fn regression_watcher_tool_mutations_respect_namespace() {
        let watcher = tool_watcher();
        let other = notifications(&watcher, "tenant-a").await;
        let mut events = notifications(&watcher, "tenant-b").await;
        let registry = &watcher.tool_registry;
        seed_collisions(registry, "");
        let resource = |name| {
            let spec = serde_json::json!({
                "displayName": "Orders", "description": "Orders", "method": "GET",
                "endpoint": "http://localhost", "inputSchema": {}
            });
            let mut crd = Tool::new(name, serde_json::from_value(spec).unwrap());
            crd.metadata.namespace = Some("tenant-b".into());
            crd
        };
        for name in ["global", "foreign"] {
            let crd = resource(name);
            watcher.handle_tool_apply(&crd).await;
            watcher.handle_tool_delete(&crd);
            assert_eq!(
                registry
                    .get(&format!("tenant-b_{name}"))
                    .unwrap()
                    .description(),
                "Original"
            );
        }
        assert!(events.is_empty());
        let mut crd = resource("orders");
        watcher.handle_tool_apply(&crd).await;
        crd.spec.description = "Updated".into();
        watcher.handle_tool_apply(&crd).await;
        let tool = registry.get("tenant-b_orders").unwrap();
        assert_eq!(tool.description(), "Updated");
        assert_eq!(tool.circuit_breaker_upstream(), "orders");
        watcher.handle_tool_delete(&crd);
        watcher.handle_tool_delete(&crd);
        assert_eq!(registry.count(), 2);
        for _ in 0..3 {
            let _ = events.try_recv().unwrap();
        }
        assert!(events.is_empty() && other.is_empty());
    }

    #[tokio::test]
    async fn regression_watcher_toolset_mutations_respect_namespace() {
        use serde_json::json;
        use wiremock::{matchers::method, Mock, MockServer, ResponseTemplate};

        let watcher = tool_watcher();
        let other = notifications(&watcher, "tenant-a").await;
        let events = notifications(&watcher, "tenant-b").await;
        let registry = &watcher.tool_registry;
        seed_collisions(registry, "ext_");
        let server = MockServer::start().await;
        let tools = ["global", "foreign", "own"]
            .map(|name| json!({"name": name, "description": "Upstream"}));
        Mock::given(method("POST"))
            .respond_with(
                ResponseTemplate::new(200).set_body_json(json!({"result":{"tools":tools}})),
            )
            .expect(4)
            .mount(&server)
            .await;
        let spec = json!({
            "upstream": {"url": server.uri(), "transport":"streamable-http"},
            "prefix":"ext_", "tools":["global", "foreign"]
        });
        let mut crd = ToolSet::new("remote", serde_json::from_value(spec).unwrap());
        crd.metadata.namespace = Some("tenant-b".into());
        watcher.handle_toolset_apply(&crd).await;
        watcher.handle_toolset_delete(&crd);
        assert!(events.is_empty());
        crd.spec.tools.clear();
        watcher.handle_toolset_apply(&crd).await;
        let tool = registry.get("ext_tenant-b_own").unwrap();
        assert_eq!(tool.tenant_id(), Some("tenant-b"));
        assert_eq!(tool.circuit_breaker_upstream(), "own");
        assert_eq!(events.len(), 1);
        watcher.handle_toolset_delete(&crd);
        watcher.handle_toolset_delete(&crd);
        assert_eq!(events.len(), 2);
        assert!(other.is_empty());
        assert_eq!(registry.count(), 2);
        for name in ["ext_tenant-b_foreign", "ext_tenant-b_global"] {
            assert_eq!(registry.get(name).unwrap().description(), "Original");
        }
    }

    #[tokio::test]
    async fn crd_tools_authenticate_upstream_with_backend_credentials() {
        use crate::mcp::tools::dynamic_tool::tests::{
            api_key_for, api_key_store, api_keys_received, orders_upstream,
        };

        // The credential key carries the CRD namespace as tenant.
        let key = "mcp-tool:t1:t1_orders";
        let upstream = orders_upstream().await;
        let service = tower::service_fn(|_: axum::http::Request<kube::client::Body>| {
            std::future::ready(Err::<axum::http::Response<kube::client::Body>, _>(
                std::io::Error::other("network requests are forbidden in this test"),
            ))
        });
        let registry = Arc::new(ToolRegistry::new());
        let watcher = CrdWatcher::new(
            Client::new(service, "unused"),
            registry.clone(),
            Arc::new(SkillResolver::new(300)),
            Arc::new(SessionManager::default()),
            Arc::new(GuardrailPolicyStore::new()),
        )
        .with_credential_store(api_key_store(&[key], &upstream.uri()));
        let spec = serde_json::json!({
            "displayName": "Orders", "description": "Orders", "method": "GET",
            "endpoint": format!("{}/orders", upstream.uri()), "inputSchema": {}
        });
        let mut crd = Tool::new("orders", serde_json::from_value(spec).unwrap());
        crd.metadata.namespace = Some("t1".into());
        watcher.handle_tool_apply(&crd).await;

        let tool = registry.get("t1_orders").unwrap();
        let keys = api_keys_received(tool.as_ref(), "t1", &upstream).await;
        assert_eq!(keys, [api_key_for(key)]);
    }
}

#[cfg(test)]
mod tenant_namespace_tests {
    use super::tenant_namespace;

    #[test]
    fn regression_namespace_never_defaults_for_any_watcher() {
        for missing in [None, Some(""), Some(" "), Some(" tenant-a")] {
            assert_eq!(tenant_namespace(missing), None);
        }
        assert_eq!(tenant_namespace(Some("tenant-a")), Some("tenant-a"));
        // An explicitly named real tenant remains valid, including "default".
        assert_eq!(tenant_namespace(Some("default")), Some("default"));
    }
}
