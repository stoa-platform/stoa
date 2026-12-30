//! K8s CRD Watcher
//!
//! Watches Tool and ToolSet CRDs and dynamically registers/unregisters tools.
//!
//! Requires: `k8s` feature flag (enforced by mod.rs)

use std::collections::{HashMap, HashSet};
use std::sync::Arc;
use std::time::Duration;

use futures::StreamExt;
use kube::{
    api::Api,
    runtime::{watcher, watcher::Event},
    Client,
};
use parking_lot::Mutex;
use tokio::sync::Semaphore;
use tokio::task::AbortHandle;
use tracing::{debug, error, info, warn};

use super::crds::{
    GuardrailPolicy, Skill, Tool, ToolAnnotationsCrd, ToolSet, ToolSetSpec, UpstreamAuth,
    UpstreamConfig,
};
use crate::events::notifications::format_tools_list_changed;
use crate::federation::upstream::{
    TransportType, UpstreamError, UpstreamMcpClient, UpstreamMcpConfig,
};
use crate::federation::FederatedTool;
use crate::guardrails::policy::{GuardrailPolicyStore, TenantGuardrailPolicy};
use crate::mcp::session::SessionManager;
use crate::mcp::tools::dynamic_tool::{schema_from_value, DynamicTool};
use crate::mcp::tools::{ToolAnnotations, ToolDefinition, ToolRegistry};
use crate::proxy::credentials::CredentialStore;
use crate::resilience::{retry_with_backoff_if, RetryConfig};
use crate::skills::resolver::{SkillResolver, SkillScope, StoredSkill};

/// Missing metadata cannot imply membership of Kubernetes' default namespace.
fn tenant_namespace(namespace: Option<&str>) -> Option<&str> {
    namespace.filter(|value| !value.is_empty() && *value == value.trim())
}

/// Namespace and name of a ToolSet object.
type ToolSetKey = (String, String);

/// Sync state of one ToolSet object.
struct ToolSetSync {
    /// Only the sync started for this revision may register tools.
    revision: u64,
    task: AbortHandle,
}

/// Holding the lock makes "still current?" and the registry change one step.
#[derive(Default)]
struct ToolSetSyncs {
    last_revision: u64,
    by_key: HashMap<ToolSetKey, ToolSetSync>,
}

/// ToolSet connection attempts running at the same time; the others wait their turn.
const MAX_TOOLSET_ATTEMPTS: usize = 16;

/// Longest one attempt may hold its slot, whatever the timeout of the ToolSet is.
const TOOLSET_ATTEMPT_LIMIT: Duration = Duration::from_secs(120);

/// Why an attempt to sync a ToolSet failed. Kept while waiting to retry, so texts
/// are shortened with `brief`.
#[derive(Debug, thiserror::Error)]
enum ToolSetError {
    #[error("auth secret unavailable: {0}")]
    Secret(String),
    #[error("attempt took more than {} seconds", TOOLSET_ATTEMPT_LIMIT.as_secs())]
    TimedOut,
    #[error("HTTP error: {0}")]
    Http(u16),
    #[error("{0}")]
    Upstream(String),
}

impl From<UpstreamError> for ToolSetError {
    fn from(error: UpstreamError) -> Self {
        match error {
            UpstreamError::HttpError(status) => Self::Http(status),
            error => Self::Upstream(brief(&error.to_string())),
        }
    }
}

/// Characters kept from an error text, which may quote a whole upstream answer.
const MAX_ERROR_CHARS: usize = 256;

/// Copy of the start of `text`; the copy does not keep the original allocation.
fn brief(text: &str) -> String {
    text.chars().take(MAX_ERROR_CHARS).collect()
}

/// Backoff between attempts to reach a ToolSet upstream: 1 s doubling to 60 s,
/// until it answers or the ToolSet changes.
fn toolset_retry() -> RetryConfig {
    RetryConfig {
        max_attempts: u32::MAX,
        initial_delay: Duration::from_secs(1),
        max_delay: Duration::from_secs(60),
        ..RetryConfig::default()
    }
}

/// Whether the same request may succeed later without a ToolSet update.
/// 401 can be cured by the referenced Secret, which every attempt reads again;
/// proxies answer 403 or 404 while the upstream is being deployed.
fn is_retryable(error: &ToolSetError, has_auth: bool) -> bool {
    let ToolSetError::Http(status) = error else {
        return true;
    };
    match status {
        401 => has_auth,
        403 | 404 | 408 | 421 | 425 | 429 => true,
        status => !(400..500).contains(status),
    }
}

/// The error never contains the URL, which may carry credentials.
fn check_upstream_url(url: &str) -> Result<(), String> {
    let url = reqwest::Url::parse(url).map_err(|error| error.to_string())?;
    match url.scheme() {
        "http" | "https" => Ok(()),
        _ => Err("scheme must be http or https".into()),
    }
}

/// Name and key of the Secret holding the credential.
fn secret_ref(auth: &UpstreamAuth) -> (&str, &str) {
    let key = auth.secret_key.as_deref().unwrap_or("token");
    (&auth.secret_ref, key)
}

/// Whether a Secret with this name and key can exist: Kubernetes only accepts a DNS
/// subdomain as name, and letters, digits, `-`, `_` and `.` in keys.
fn check_secret_ref(name: &str, key: &str) -> Result<(), String> {
    let alphanumeric = |c: u8| c.is_ascii_lowercase() || c.is_ascii_digit();
    let valid_label = |label: &str| {
        let bytes = label.as_bytes();
        bytes.first().is_some_and(|c| alphanumeric(*c))
            && bytes.last().is_some_and(|c| alphanumeric(*c))
            && bytes.iter().all(|c| alphanumeric(*c) || *c == b'-')
    };
    if name.len() > 253 || !name.split('.').all(valid_label) {
        return Err("auth.secretRef is not a valid Secret name".into());
    }
    let valid_key_char = |c: u8| c.is_ascii_alphanumeric() || b"-_.".contains(&c);
    if key.is_empty() || !key.bytes().all(valid_key_char) {
        return Err("auth.secretKey is not a valid Secret key".into());
    }
    Ok(())
}

/// Find the mistakes that only a ToolSet update can fix.
fn check_upstream(upstream: &UpstreamConfig) -> Result<(), String> {
    check_upstream_url(&upstream.url)?;
    if upstream.timeout_seconds == Some(0) {
        return Err("timeoutSeconds must be at least 1".into());
    }
    upstream.auth.as_ref().map_or(Ok(()), |auth| {
        let (name, key) = secret_ref(auth);
        check_secret_ref(name, key)
    })
}

/// None when the object has no usable namespace.
fn toolset_key(toolset: &ToolSet) -> Option<ToolSetKey> {
    let namespace = tenant_namespace(toolset.metadata.namespace.as_deref())?;
    let name = toolset.metadata.name.as_deref().unwrap_or("unknown");
    Some((namespace.to_string(), name.to_string()))
}

/// CRD Watcher for dynamic tool + skill + guardrail policy registration
#[derive(Clone)]
pub struct CrdWatcher {
    client: Client,
    tool_registry: Arc<ToolRegistry>,
    skill_resolver: Arc<SkillResolver>,
    session_manager: Arc<SessionManager>,
    guardrail_policy_store: Arc<GuardrailPolicyStore>,
    /// Backend credential store attached to tools registered from Tool CRDs.
    credential_store: Option<Arc<CredentialStore>>,
    toolset_retry: RetryConfig,
    toolset_syncs: Arc<Mutex<ToolSetSyncs>>,
    toolset_slots: Arc<Semaphore>,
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
            toolset_retry: toolset_retry(),
            toolset_syncs: Arc::default(),
            toolset_slots: Arc::new(Semaphore::new(MAX_TOOLSET_ATTEMPTS)),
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
        // Objects deleted while the watch was down are only missing from the next list.
        let mut listed = HashSet::new();

        while let Some(event) = watcher.next().await {
            match event {
                Ok(Event::Apply(toolset)) => {
                    self.handle_toolset_apply(&toolset);
                }
                Ok(Event::Delete(toolset)) => {
                    self.handle_toolset_delete(&toolset);
                }
                Ok(Event::Init) => {
                    listed.clear();
                    debug!("ToolSet watcher initialized");
                }
                Ok(Event::InitApply(toolset)) => {
                    listed.extend(toolset_key(&toolset));
                    self.handle_toolset_apply(&toolset);
                }
                Ok(Event::InitDone) => {
                    self.cancel_unlisted_toolsets(&listed);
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

    /// Handle ToolSet CRD apply — sync it in the background, so an absent or slow
    /// upstream delays no other object. Replaces any sync still running for it.
    fn handle_toolset_apply(&self, toolset: &ToolSet) {
        let Some(key) = toolset_key(toolset) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };

        info!(
            toolset = %key.1,
            tenant = %key.0,
            upstream = %toolset.spec.upstream.url,
            "Processing ToolSet CRD"
        );

        let mut syncs = self.toolset_syncs.lock();
        syncs.last_revision += 1;
        let revision = syncs.last_revision;
        let sync = self
            .clone()
            .sync_toolset(key.clone(), revision, toolset.spec.clone());
        let task = tokio::spawn(sync).abort_handle();
        // Tools registered by the previous revision keep serving meanwhile.
        let previous = syncs.by_key.insert(key, ToolSetSync { revision, task });
        if let Some(previous) = previous {
            previous.task.abort();
        }
    }

    /// Connect to the upstream, retrying transient failures, then register its tools.
    async fn sync_toolset(self, key: ToolSetKey, revision: u64, spec: ToolSetSpec) {
        let (namespace, name) = &key;
        if let Err(reason) = check_upstream(&spec.upstream) {
            error!(
                toolset = %name,
                tenant = %namespace,
                %reason,
                "Invalid ToolSet upstream; not retried until the ToolSet is updated"
            );
            return;
        }
        let has_auth = spec.upstream.auth.is_some();
        let result = retry_with_backoff_if(
            &self.toolset_retry,
            &format!("ToolSet {namespace}/{name}"),
            || self.discover_upstream(namespace, &spec),
            |error| is_retryable(error, has_auth),
        )
        .await;
        match result {
            Ok((upstream, tools)) => {
                self.register_toolset(&key, revision, &spec, Arc::new(upstream), &tools)
            }
            Err(error) => error!(
                toolset = %name,
                tenant = %namespace,
                %error,
                "ToolSet upstream rejected the request; not retried until the ToolSet is updated"
            ),
        }
    }

    /// One attempt: read the token, connect to the upstream MCP server, list its tools.
    /// Attempts share a fixed number of slots, which are free while waiting to retry.
    async fn discover_upstream(
        &self,
        namespace: &str,
        spec: &ToolSetSpec,
    ) -> Result<(UpstreamMcpClient, Vec<ToolDefinition>), ToolSetError> {
        let attempt = async {
            // Never connect without the configured credential: an upstream that also
            // accepts anonymous requests may answer them with another tool list.
            let auth_token = match &spec.upstream.auth {
                Some(auth) => {
                    let (name, key) = secret_ref(auth);
                    let token = self.read_secret(namespace, name, key).await;
                    Some(token.map_err(|error| ToolSetError::Secret(brief(&error)))?)
                }
                None => None,
            };

            let mut client = UpstreamMcpClient::new(UpstreamMcpConfig {
                url: spec.upstream.url.clone(),
                transport: TransportType::from_str(&spec.upstream.transport),
                auth_token,
                timeout: Duration::from_secs(spec.upstream.timeout_seconds.unwrap_or(30) as u64),
            });
            client.initialize().await?;
            let tools = client.discover_tools().await?;
            Ok((client, tools))
        };
        let _slot = self
            .toolset_slots
            .acquire()
            .await
            .expect("the semaphore is never closed");
        tokio::time::timeout(TOOLSET_ATTEMPT_LIMIT, attempt)
            .await
            .map_err(|_| ToolSetError::TimedOut)?
    }

    /// Register the tools of a ToolSet, unless it was updated or deleted since `revision`.
    fn register_toolset(
        &self,
        key: &ToolSetKey,
        revision: u64,
        spec: &ToolSetSpec,
        upstream: Arc<UpstreamMcpClient>,
        tools: &[ToolDefinition],
    ) {
        let (namespace, name) = key;
        let prefix = spec.prefix.as_deref().unwrap_or("");
        let filter = &spec.tools;
        let syncs = self.toolset_syncs.lock();
        if syncs.by_key.get(key).map(|sync| sync.revision) != Some(revision) {
            debug!(toolset = %name, tenant = %namespace, "Discarding superseded ToolSet sync");
            return;
        }
        let mut registered = 0;

        for tool_def in tools {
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
        drop(syncs);

        info!(
            toolset = %name,
            tenant = %namespace,
            registered,
            total_discovered = tools.len(),
            "ToolSet tools registered from upstream"
        );
        if registered > 0 {
            self.notify_toolset_change(namespace, name);
        }
    }

    /// Notify connected SSE clients that the tools of a ToolSet changed
    fn notify_toolset_change(&self, namespace: &str, name: &str) {
        let notification = format_tools_list_changed();
        let sent = self
            .session_manager
            .broadcast_to_tenant(namespace, "message", &notification);
        if sent > 0 {
            debug!(
                toolset = %name,
                tenant = %namespace,
                sessions_notified = sent,
                "Sent tools/list_changed notification (ToolSet changed)"
            );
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
            .filter(|bytes| !bytes.0.is_empty())
            .ok_or_else(|| format!("Secret {}/{} has no '{}' value", namespace, name, key))?;

        String::from_utf8(bytes.0.clone()).map_err(|e| {
            format!(
                "Secret {}/{} key '{}' is not valid UTF-8: {}",
                namespace, name, key, e
            )
        })
    }

    /// Stop the sync of the ToolSets that a completed list no longer contains
    fn cancel_unlisted_toolsets(&self, listed: &HashSet<ToolSetKey>) {
        self.toolset_syncs.lock().by_key.retain(|key, sync| {
            let keep = listed.contains(key);
            if !keep {
                sync.task.abort();
            }
            keep
        });
    }

    /// Handle ToolSet CRD delete — stop its sync, unregister all tools with matching prefix
    fn handle_toolset_delete(&self, toolset: &ToolSet) {
        let Some(key) = toolset_key(toolset) else {
            warn!("Ignoring tenant-scoped CRD without namespace");
            return;
        };
        let (namespace, name) = &key;
        if let Some(sync) = self.toolset_syncs.lock().by_key.remove(&key) {
            sync.task.abort();
        }

        // Unregister tools that match the prefix+namespace pattern
        let prefix = toolset.spec.prefix.as_deref().unwrap_or("");
        let tool_prefix = format!("{}{}_", prefix, namespace);
        let names = self.tool_registry.names();
        let removed = names
            .iter()
            .filter(|tool| tool.starts_with(&tool_prefix))
            .filter(|tool| self.tool_registry.unregister_owned(tool, namespace))
            .count();

        info!(
            toolset = %name,
            tenant = %namespace,
            removed,
            "ToolSet tools removed (CRD deleted)"
        );
        if removed > 0 {
            self.notify_toolset_change(namespace, name);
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

    type KubeResponse = std::io::Result<axum::http::Response<kube::client::Body>>;

    fn tool_watcher() -> CrdWatcher {
        watcher_with(|_| {
            std::future::ready(Err(std::io::Error::other("unexpected Kubernetes request")))
        })
    }

    /// Watcher whose Kubernetes API is `answer`, which receives the request path.
    fn watcher_with<F>(answer: impl Fn(String) -> F + Send + 'static) -> CrdWatcher
    where
        F: std::future::Future<Output = KubeResponse> + Send + 'static,
    {
        let service = tower::service_fn(move |request: axum::http::Request<kube::client::Body>| {
            answer(request.uri().path().to_string())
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
        let mut crd = toolset(&server.uri(), "ext_");
        crd.spec.tools = vec!["global".into(), "foreign".into()];
        watcher.handle_toolset_apply(&crd);
        finished(&toolset_task(&watcher)).await;
        watcher.handle_toolset_delete(&crd);
        assert!(events.is_empty());
        crd.spec.tools.clear();
        watcher.handle_toolset_apply(&crd);
        finished(&toolset_task(&watcher)).await;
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

    fn toolset(url: &str, prefix: &str) -> ToolSet {
        let spec = serde_json::json!({
            "upstream": {"url": url, "transport": "streamable-http"}, "prefix": prefix
        });
        let mut crd = ToolSet::new("remote", serde_json::from_value(spec).unwrap());
        crd.metadata.namespace = Some("tenant-b".into());
        crd
    }

    /// Watcher whose ToolSet retries wait one millisecond.
    fn retrying_watcher() -> CrdWatcher {
        retrying(tool_watcher())
    }

    fn retrying(mut watcher: CrdWatcher) -> CrdWatcher {
        watcher.toolset_retry.initial_delay = Duration::from_millis(1);
        watcher.toolset_retry.max_delay = Duration::from_millis(1);
        watcher
    }

    /// Upstream answering `failures` requests with `status`, then listing one tool.
    async fn flaky_upstream(status: u16, failures: u64) -> wiremock::MockServer {
        use wiremock::{matchers::method, Mock, MockServer, ResponseTemplate};
        let server = MockServer::start().await;
        if failures > 0 {
            Mock::given(method("POST"))
                .respond_with(ResponseTemplate::new(status))
                .up_to_n_times(failures)
                .mount(&server)
                .await;
        }
        let body =
            serde_json::json!({"result": {"tools": [{"name": "own", "description": "Own"}]}});
        Mock::given(method("POST"))
            .respond_with(ResponseTemplate::new(200).set_body_json(body))
            .mount(&server)
            .await;
        server
    }

    /// Background task of the ToolSet built by `toolset`.
    fn toolset_task(watcher: &CrdWatcher) -> AbortHandle {
        let key = ("tenant-b".to_string(), "remote".to_string());
        watcher.toolset_syncs.lock().by_key[&key].task.clone()
    }

    async fn wait_until(condition: impl Fn() -> bool) {
        let poll = async {
            while !condition() {
                tokio::time::sleep(Duration::from_millis(2)).await;
            }
        };
        tokio::time::timeout(Duration::from_secs(20), poll)
            .await
            .expect("condition reached");
    }

    async fn finished(task: &AbortHandle) {
        wait_until(|| task.is_finished()).await;
    }

    async fn requests(server: &wiremock::MockServer) -> usize {
        server.received_requests().await.unwrap().len()
    }

    #[tokio::test]
    async fn regression_toolset_retries_until_upstream_answers() {
        let retry = tool_watcher().toolset_retry;
        assert_eq!(retry.max_attempts, u32::MAX);
        assert!(retry.delay_for_attempt(1) >= Duration::from_secs(1));
        assert!(retry.delay_for_attempt(3) >= Duration::from_secs(4));
        assert_eq!(retry.delay_for_attempt(500), Duration::from_secs(60));

        let watcher = retrying_watcher();
        let server = flaky_upstream(503, 5).await;
        watcher.handle_toolset_apply(&toolset(&server.uri(), "ext_"));
        finished(&toolset_task(&watcher)).await;
        assert_eq!(watcher.tool_registry.names(), ["ext_tenant-b_own"]);
        // Five failures, then one initialize and one tools/list: a single retry loop.
        assert_eq!(requests(&server).await, 7);
    }

    #[tokio::test]
    async fn regression_pending_toolset_does_not_delay_others() {
        let watcher = retrying_watcher();
        let absent = flaky_upstream(503, u64::MAX).await;
        let ready = flaky_upstream(503, 0).await;
        let pending = toolset(&absent.uri(), "ext_");
        let mut other = toolset(&ready.uri(), "ext_");
        other.metadata.name = Some("other".into());
        let events = [
            Event::Init,
            Event::InitApply(pending),
            Event::InitApply(other),
            Event::InitDone,
        ];
        watcher
            .watch_toolsets(futures::stream::iter(events.map(Ok)))
            .await
            .unwrap();
        wait_until(|| watcher.tool_registry.count() == 1).await;
        assert!(!toolset_task(&watcher).is_finished());
    }

    #[tokio::test]
    async fn regression_stale_toolset_retry_never_registers_tools() {
        let watcher = retrying_watcher();
        let registry = &watcher.tool_registry;
        let absent = flaky_upstream(503, u64::MAX).await;
        let ready = flaky_upstream(503, 0).await;
        let pending = toolset(&absent.uri(), "old_");
        let key = toolset_key(&pending).unwrap();

        // An update replaces the pending retry instead of adding a second loop.
        watcher.handle_toolset_apply(&pending);
        let replaced = toolset_task(&watcher);
        let current = toolset(&ready.uri(), "new_");
        watcher.handle_toolset_apply(&current);
        finished(&replaced).await;
        finished(&toolset_task(&watcher)).await;
        assert_eq!(registry.names(), ["new_tenant-b_own"]);
        assert_eq!(watcher.toolset_syncs.lock().by_key.len(), 1);

        // A sync that had already listed its tools is refused at registration.
        let tools = [registry.get("new_tenant-b_own").unwrap().definition()];
        let finish = |revision| {
            let config = UpstreamMcpConfig::default();
            let upstream = Arc::new(UpstreamMcpClient::new(config));
            watcher.register_toolset(&key, revision, &pending.spec, upstream, &tools);
        };
        finish(1);
        assert_eq!(registry.names(), ["new_tenant-b_own"]);

        // Registered tools keep serving while a new revision is pending.
        let unreachable = toolset(&absent.uri(), "new_");
        watcher.handle_toolset_apply(&unreachable);
        let deleted = toolset_task(&watcher);
        assert_eq!(registry.names(), ["new_tenant-b_own"]);
        watcher.handle_toolset_delete(&unreachable);
        finished(&deleted).await;
        finish(3);
        assert_eq!(registry.count(), 0);

        // A deletion missed while the watch was down shows up in the next list.
        watcher.handle_toolset_apply(&pending);
        let missed = toolset_task(&watcher);
        watcher
            .watch_toolsets(futures::stream::iter([
                Ok(Event::Init),
                Ok(Event::InitDone),
            ]))
            .await
            .unwrap();
        finished(&missed).await;
        assert!(watcher.toolset_syncs.lock().by_key.is_empty());
    }

    #[tokio::test]
    async fn regression_permanent_toolset_errors_are_not_retried() {
        let watcher = retrying_watcher();
        let server = flaky_upstream(400, 1).await;
        for (url, attempts) in [
            (server.uri(), 1),
            ("not a url".into(), 1),
            ("ftp://upstream.test".into(), 1),
        ] {
            watcher.handle_toolset_apply(&toolset(&url, "ext_"));
            finished(&toolset_task(&watcher)).await;
            assert_eq!(requests(&server).await, attempts);
            assert_eq!(watcher.tool_registry.count(), 0);
        }
        for (status, has_auth, expected) in [
            (401, false, false),
            (401, true, true),
            (404, false, true),
            (405, true, false),
            (502, false, true),
        ] {
            let error = UpstreamError::HttpError(status).into();
            assert_eq!(is_retryable(&error, has_auth), expected, "{status}");
        }
        let absent = UpstreamError::ConnectionFailed("refused".into()).into();
        assert!(is_retryable(&absent, false));
    }

    #[tokio::test]
    async fn regression_invalid_toolset_settings_are_not_retried() {
        let watcher = retrying_watcher();
        let server = flaky_upstream(503, 0).await;
        let mut crd = toolset(&server.uri(), "ext_");
        for (name, key) in [
            ("", "token"),
            ("Upstream", "token"),
            ("upstream token", "token"),
            ("tokens/upstream", "token"),
            ("upstream..token", "token"),
            ("upstream-token", ""),
        ] {
            let mut auth = auth(name);
            auth.secret_key = Some(key.into());
            crd.spec.upstream.auth = Some(auth);
            watcher.handle_toolset_apply(&crd);
            finished(&toolset_task(&watcher)).await;
        }
        crd.spec.upstream.auth = None;
        crd.spec.upstream.timeout_seconds = Some(0);
        watcher.handle_toolset_apply(&crd);
        finished(&toolset_task(&watcher)).await;
        assert_eq!(requests(&server).await, 0);
        assert_eq!(check_secret_ref("upstream-token.v1", "API_key.txt"), Ok(()));
    }

    #[tokio::test]
    async fn regression_toolset_errors_kept_between_attempts_are_bounded() {
        use serde_json::json;
        use wiremock::{matchers::body_partial_json, Mock, MockServer, ResponseTemplate};

        let text = "é".repeat(100_000);
        let refused = json!({"error": {"code": -32000, "message": text}});
        let forbidden = json!({
            "kind": "Status", "apiVersion": "v1", "metadata": {}, "status": "Failure",
            "message": text, "reason": "Forbidden", "code": 403
        });
        let watcher = watcher_with(move |_| {
            let body = forbidden.to_string().into_bytes().into();
            let response = axum::http::Response::builder().status(403).body(body);
            std::future::ready(Ok(response.unwrap()))
        });
        let answer = |rpc: &str, body: &serde_json::Value| {
            Mock::given(body_partial_json(json!({ "method": rpc })))
                .respond_with(ResponseTemplate::new(200).set_body_json(body))
        };
        let initialize = MockServer::start().await;
        answer("initialize", &refused).mount(&initialize).await;
        let list = MockServer::start().await;
        answer("initialize", &json!({"result": {}}))
            .mount(&list)
            .await;
        answer("tools/list", &refused).mount(&list).await;

        let mut secret = toolset(&initialize.uri(), "ext_");
        secret.spec.upstream.auth = Some(auth("upstream-token"));
        for (crd, start) in [
            (toolset(&initialize.uri(), "ext_"), "Initialize failed"),
            (toolset(&list.uri(), "ext_"), "tools/list failed"),
            (secret, "Failed to get secret"),
        ] {
            let result = watcher.discover_upstream("tenant-b", &crd.spec).await;
            let Err(ToolSetError::Upstream(kept) | ToolSetError::Secret(kept)) = result else {
                panic!("{start}: expected an error with a text");
            };
            assert!(kept.starts_with(start), "{kept}");
            assert_eq!(kept.chars().count(), MAX_ERROR_CHARS);
            // The original allocation is not kept either.
            assert!(kept.capacity() <= MAX_ERROR_CHARS * 8);
        }
    }

    #[tokio::test]
    async fn regression_toolset_never_connects_without_its_configured_secret() {
        use std::sync::atomic::{AtomicUsize, Ordering};

        // Reading is refused, then the token is missing, then empty, then usable.
        let reads = Arc::new(AtomicUsize::new(0));
        let counter = reads.clone();
        let watcher = retrying(watcher_with(move |_| {
            let (status, body) = match counter.fetch_add(1, Ordering::SeqCst) {
                0 => (
                    403,
                    serde_json::json!({
                        "kind": "Status", "apiVersion": "v1", "metadata": {},
                        "status": "Failure", "reason": "Forbidden", "code": 403
                    }),
                ),
                1 => (200, serde_json::json!({"metadata": {}})),
                2 => (200, serde_json::json!({"data": {"token": ""}})),
                _ => (200, serde_json::json!({"data": {"token": "Zml4dHVyZQ=="}})),
            };
            let response = axum::http::Response::builder()
                .status(status)
                .body(body.to_string().into_bytes().into())
                .unwrap();
            std::future::ready(Ok(response))
        }));
        // This upstream would also answer anonymous requests.
        let server = flaky_upstream(503, 0).await;
        let mut crd = toolset(&server.uri(), "ext_");
        crd.spec.upstream.auth = Some(auth("upstream-token"));
        watcher.handle_toolset_apply(&crd);
        finished(&toolset_task(&watcher)).await;

        assert_eq!(watcher.tool_registry.names(), ["ext_tenant-b_own"]);
        assert_eq!(reads.load(Ordering::SeqCst), 4);
        let received = server.received_requests().await.unwrap();
        assert_eq!(received.len(), 2);
        for request in received {
            assert_eq!(request.headers["authorization"], "Bearer fixture");
        }
    }

    #[tokio::test]
    async fn regression_toolset_update_never_removes_working_tools() {
        use wiremock::{matchers::method, Mock, MockServer, ResponseTemplate};

        let watcher = retrying_watcher();
        let ready = flaky_upstream(503, 0).await;
        let mut first = toolset(&ready.uri(), "ext_");
        watcher.handle_toolset_apply(&first);
        finished(&toolset_task(&watcher)).await;

        // Another ToolSet then registers the same tool name.
        let mut second = first.clone();
        second.metadata.name = Some("other".into());
        let own = || watcher.tool_registry.get("ext_tenant-b_own").unwrap();
        let replaced = own();
        watcher.handle_toolset_apply(&second);
        wait_until(|| !Arc::ptr_eq(&replaced, &own())).await;
        let current = own();

        // Neither a narrower filter nor an answer without a tool list removes it.
        first.spec.tools = vec!["unknown".into()];
        watcher.handle_toolset_apply(&first);
        finished(&toolset_task(&watcher)).await;
        assert!(Arc::ptr_eq(&current, &own()));

        let malformed = MockServer::start().await;
        Mock::given(method("POST"))
            .respond_with(
                ResponseTemplate::new(200).set_body_json(serde_json::json!({"result": {}})),
            )
            .mount(&malformed)
            .await;
        watcher.handle_toolset_apply(&toolset(&malformed.uri(), "ext_"));
        finished(&toolset_task(&watcher)).await;
        assert!(Arc::ptr_eq(&current, &own()));
    }

    #[tokio::test]
    async fn regression_toolset_connection_attempts_are_bounded() {
        use std::sync::atomic::{AtomicUsize, Ordering};

        // Upstream that holds every request until the gate opens.
        let running = Arc::new(AtomicUsize::new(0));
        let peak = Arc::new(AtomicUsize::new(0));
        let gate = Arc::new(Semaphore::new(0));
        let state = (running.clone(), peak.clone(), gate.clone());
        let handler = move || {
            let (running, peak, gate) = state.clone();
            async move {
                peak.fetch_max(running.fetch_add(1, Ordering::SeqCst) + 1, Ordering::SeqCst);
                let _open = gate.acquire().await.unwrap();
                running.fetch_sub(1, Ordering::SeqCst);
                let tool = serde_json::json!({"name": "own", "description": "Own"});
                axum::Json(serde_json::json!({"result": {"tools": [tool]}}))
            }
        };
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}/", listener.local_addr().unwrap());
        let app = axum::Router::new().route("/", axum::routing::post(handler));
        tokio::spawn(async move { axum::serve(listener, app).await });

        let watcher = retrying_watcher();
        let total = MAX_TOOLSET_ATTEMPTS * 2 + 1;
        for index in 0..total {
            let mut crd = toolset(&url, &format!("ext{index}_"));
            crd.metadata.name = Some(format!("remote-{index}"));
            watcher.handle_toolset_apply(&crd);
        }
        wait_until(|| running.load(Ordering::SeqCst) >= MAX_TOOLSET_ATTEMPTS).await;
        // Leave extra attempts time to show up.
        tokio::time::sleep(Duration::from_millis(50)).await;
        gate.add_permits(1);
        wait_until(|| watcher.tool_registry.count() == total).await;
        assert_eq!(peak.load(Ordering::SeqCst), MAX_TOOLSET_ATTEMPTS);
    }

    #[tokio::test(start_paused = true)]
    async fn regression_hanging_toolset_attempts_release_their_slot() {
        // No network I/O here, so the paused clock advances by itself.
        let paths = Arc::new(Mutex::new(HashSet::new()));
        let seen = paths.clone();
        let watcher = retrying(watcher_with(move |path| {
            seen.lock().insert(path);
            std::future::pending::<KubeResponse>()
        }));
        for index in 0..=MAX_TOOLSET_ATTEMPTS {
            let mut crd = toolset("http://upstream.test", "ext_");
            crd.metadata.name = Some(format!("remote-{index}"));
            crd.spec.upstream.auth = Some(auth(&format!("token-{index}")));
            watcher.handle_toolset_apply(&crd);
        }
        tokio::time::sleep(TOOLSET_ATTEMPT_LIMIT / 2).await;
        assert_eq!(paths.lock().len(), MAX_TOOLSET_ATTEMPTS);
        tokio::time::sleep(TOOLSET_ATTEMPT_LIMIT).await;
        assert_eq!(paths.lock().len(), MAX_TOOLSET_ATTEMPTS + 1);
    }

    fn auth(secret: &str) -> UpstreamAuth {
        let auth = serde_json::json!({"type": "bearer", "secretRef": secret});
        serde_json::from_value(auth).unwrap()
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
