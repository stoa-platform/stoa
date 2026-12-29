//! UAC contract administration and startup restoration.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::io;
use std::sync::Arc;

use async_trait::async_trait;
use axum::{
    extract::{Path, State},
    http::{
        header::{ETAG, IF_MATCH, IF_NONE_MATCH},
        HeaderMap, HeaderName, StatusCode,
    },
    response::{AppendHeaders, IntoResponse, Response},
    Json,
};
use serde::Deserialize;
use serde_json::Value;
use tracing::warn;

use crate::mcp::tools::validation::ValidationErrors;
use crate::state::AppState;
use crate::uac::binders::{mcp::McpBinder, rest::RestBinder, BindingOutput, ProtocolBinder};
use crate::uac::registry::ContractRegistry;
use crate::uac::UacContractSpec;

/// Local abstraction over the REST + MCP binders so the handler logic
/// can be tested with injected failures.
#[async_trait]
pub(crate) trait ContractBinders: Send + Sync {
    /// Report a tool that `bind_mcp` would refuse, without binding anything.
    fn check_mcp(&self, _contract: &UacContractSpec) -> Result<(), ValidationErrors> {
        Ok(())
    }
    async fn bind_rest(&self, contract: &UacContractSpec) -> Result<usize, String>;
    async fn bind_mcp(&self, contract: &UacContractSpec) -> Result<usize, String>;
    async fn unbind_rest(&self, key: &str) -> Result<usize, String>;
    async fn unbind_mcp(&self, key: &str) -> Result<usize, String>;
}

/// Production impl backed by the real binders.
pub(crate) struct RealBinders {
    rest: RestBinder,
    mcp: McpBinder,
}

impl RealBinders {
    pub(crate) fn from_state(state: &AppState) -> Self {
        Self {
            rest: RestBinder::with_policies(
                state.route_registry.clone(),
                state.policy_registry.clone(),
            ),
            mcp: McpBinder::new(state.tool_registry.clone())
                .with_credential_store(state.credential_store.clone())
                .with_outbound_policy(state.outbound_policy.clone()),
        }
    }
}

#[async_trait]
impl ContractBinders for RealBinders {
    fn check_mcp(&self, contract: &UacContractSpec) -> Result<(), ValidationErrors> {
        self.mcp.check(contract)
    }
    async fn bind_rest(&self, contract: &UacContractSpec) -> Result<usize, String> {
        match self.rest.bind(contract).await? {
            BindingOutput::Routes(r) => Ok(r.len()),
            BindingOutput::Tools(_) => Err("REST binder returned Tools output".into()),
        }
    }
    async fn bind_mcp(&self, contract: &UacContractSpec) -> Result<usize, String> {
        match self.mcp.bind(contract).await? {
            BindingOutput::Tools(t) => Ok(t.len()),
            BindingOutput::Routes(_) => Err("MCP binder returned Routes output".into()),
        }
    }
    async fn unbind_rest(&self, key: &str) -> Result<usize, String> {
        self.rest.unbind(key).await
    }
    async fn unbind_mcp(&self, key: &str) -> Result<usize, String> {
        self.mcp.unbind(key).await
    }
}

/// Whether `header` lists the `current` entity tag. `*` stands for any served contract.
fn lists_etag(headers: &HeaderMap, header: HeaderName, current: Option<&str>) -> bool {
    let Some(current) = current else {
        return false;
    };
    // Only If-None-Match accepts weak tags.
    let weak = header == IF_NONE_MATCH;
    let values = headers.get_all(header).into_iter();
    values
        .flat_map(|value| value.as_bytes().split(|byte| *byte == b','))
        .map(|tag| match tag.trim_ascii() {
            tag if weak => tag.strip_prefix(b"W/").unwrap_or(tag),
            tag => tag,
        })
        .any(|tag| tag == b"*" || tag == current.as_bytes())
}

/// Refuse a write whose preconditions (RFC 9110, section 13) do not hold for `current`, the
/// entity tag of the served contract. Callers hold the `bindings` lock until they have written.
fn refuse_stale_write(
    headers: &HeaderMap,
    current: Option<&str>,
    required: bool,
) -> Option<Response> {
    if required && !headers.contains_key(IF_MATCH) {
        // On a served contract only the create-only wildcard keeps its 412.
        // Quarantined entries have no ETag and still accept If-None-Match.
        let missing = if current.is_some() {
            !headers
                .get_all(IF_NONE_MATCH)
                .iter()
                .any(|v| v.as_bytes().trim_ascii() == b"*")
        } else {
            !headers.contains_key(IF_NONE_MATCH)
        };
        if missing {
            let message = if current.is_some() {
                "Supply If-Match before replacing or deleting a served contract"
            } else {
                "Supply If-Match or If-None-Match before changing a quarantined contract"
            };
            let body = serde_json::json!({"status":"error","message":message});
            return Some((StatusCode::PRECONDITION_REQUIRED, Json(body)).into_response());
        }
    }
    let changed = headers.contains_key(IF_MATCH) && !lists_etag(headers, IF_MATCH, current);
    if !changed && !lists_etag(headers, IF_NONE_MATCH, current) {
        return None;
    }
    let message = "If-Match or If-None-Match does not hold. Read the contract again before writing";
    let body = serde_json::json!({"status": "error", "message": message});
    Some((StatusCode::PRECONDITION_FAILED, Json(body)).into_response())
}

/// POST /admin/contracts — register or update a UAC contract.
pub async fn upsert_contract(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(contract): Json<UacContractSpec>,
) -> Response {
    // Complete an active mutation even if the client drops the request.
    tokio::spawn(async move {
        let binders = RealBinders::from_state(&state);
        perform_upsert(
            state.contract_registry,
            &binders,
            state.config.llm_enabled,
            state.config.contract_require_precondition,
            &headers,
            contract,
        )
        .await
    })
    .await
    .unwrap_or_else(|_| StatusCode::INTERNAL_SERVER_ERROR.into_response())
}

fn validate_contract(contract: &mut UacContractSpec) -> Result<(), Vec<String>> {
    // Normalize endpoint shorthand: merge `method` into `methods` if provided.
    for ep in &mut contract.endpoints {
        if let Some(method) = ep.method.take() {
            if ep.methods.is_empty() {
                ep.methods.push(method);
            }
        }
    }

    // Validate the contract.
    let errors = contract.validate();
    if !errors.is_empty() {
        return Err(errors);
    }

    contract.refresh_policies();
    Ok(())
}

fn expand_contract(contract: &mut UacContractSpec, llm_enabled: bool) -> usize {
    let Some(llm_config) = &contract.llm_config else {
        return 0;
    };
    if !llm_enabled {
        warn!("Contract has llm_config but STOA_LLM_ENABLED=false, skipping LLM expansion");
        return 0;
    }
    let synthetic = llm_config.expand_endpoints();
    let count = synthetic.len();
    contract.endpoints.extend(synthetic);
    count
}

/// The contract to bind, and its declarative form if they differ.
type Restorable = (UacContractSpec, Option<UacContractSpec>);

fn prepare_restore(stored: &Value, binders: &RealBinders, llm: bool) -> Result<Restorable, String> {
    let mut declarative = UacContractSpec::deserialize(stored).map_err(|e| e.to_string())?;
    validate_contract(&mut declarative).map_err(|errors| errors.join("; "))?;
    let mut contract = declarative.clone();
    let expanded = expand_contract(&mut contract, llm) > 0;
    binders.check_mcp(&contract).map_err(|e| e.to_string())?;
    Ok((contract, expanded.then_some(declarative)))
}

/// Restore pushed contracts and rebuild their bindings before serving requests.
/// A contract that cannot be served is set aside but stays in the snapshot. So is every
/// tenant's claim to a shared tool name, because the snapshot has no order of arrival.
pub async fn restore_contracts(state: &AppState) -> io::Result<()> {
    let registry = &state.contract_registry;
    let _mutation = registry.bindings.write().await;
    let binders = RealBinders::from_state(state);
    let quarantine = |key: String, stored: Value, reason: &str, error: &str| {
        tracing::error!(contract = %key, reason, error, "Stored contract quarantined");
        crate::metrics::CONTRACT_QUARANTINE_TOTAL
            .with_label_values(&[reason])
            .inc();
        registry.quarantined.write().insert(key, stored);
    };

    let mut keys = HashSet::new();
    let mut pending = Vec::new();
    let mut claims: HashMap<String, BTreeSet<String>> = HashMap::new();
    let entries = registry.read_entries().await?;
    for (index, stored) in entries.into_iter().enumerate() {
        let key = match (stored["tenant_id"].as_str(), stored["name"].as_str()) {
            (Some(tenant), Some(name)) => format!("{tenant}:{name}"),
            _ => format!("#{index}"),
        };
        if !keys.insert(key.clone()) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "duplicate contract in snapshot",
            ));
        }
        match prepare_restore(&stored, &binders, state.config.llm_enabled) {
            Ok((contract, declarative)) => {
                let tools = McpBinder::generate_tool_definitions(&contract);
                for tool in &tools {
                    let tenants = claims.entry(tool.name.clone()).or_default();
                    tenants.insert(contract.tenant_id.clone());
                }
                pending.push((key, stored, contract, declarative, tools));
            }
            Err(error) => quarantine(key, stored, "invalid", &error),
        }
    }

    claims.retain(|_, tenants| tenants.len() > 1);
    for (tool, tenants) in &claims {
        tracing::error!(audit = true, severity = "CRITICAL", %tool, tenant_ids = ?tenants,
            "Tenants claim the same MCP tool name; their contracts are quarantined");
    }
    for (key, stored, contract, declarative, tools) in pending {
        if tools.iter().any(|tool| claims.contains_key(&tool.name)) {
            quarantine(key, stored, "collision", "tool name collision");
            continue;
        }
        let mut bound = binders.bind_rest(&contract).await;
        if bound.is_ok() {
            bound = binders.bind_mcp(&contract).await;
        }
        if let Err(error) = bound {
            binders.unbind_rest(&key).await.map_err(io::Error::other)?;
            quarantine(key, stored, "invalid", &error);
        } else {
            registry.upsert_bound(contract, declarative);
        }
    }
    Ok(())
}

pub(crate) async fn perform_upsert(
    registry: Arc<ContractRegistry>,
    binders: &dyn ContractBinders,
    llm_enabled: bool,
    strict: bool,
    headers: &HeaderMap,
    mut contract: UacContractSpec,
) -> Response {
    if let Err(errors) = validate_contract(&mut contract) {
        return (
            StatusCode::BAD_REQUEST,
            Json(serde_json::json!({"status": "error", "errors": errors})),
        )
            .into_response();
    }
    let declarative = contract.clone();
    let llm_capabilities = expand_contract(&mut contract, llm_enabled);
    let key = contract.canonical_key();
    let _mutation = registry.bindings.write().await;
    let current = registry.etag(&key);
    let replacing = current.is_some() || registry.quarantined.read().contains_key(&key);
    if let Some(refusal) = refuse_stale_write(headers, current.as_deref(), strict && replacing) {
        return refusal;
    }
    let previous = registry.get(&key);
    if let Err(error) = binders.check_mcp(&contract) {
        let mut status = StatusCode::BAD_REQUEST;
        if error.is_collision() {
            status = StatusCode::CONFLICT;
        }
        let body = serde_json::json!({"status": "error", "errors": [error.to_string()]});
        return (status, Json(body)).into_response();
    }

    // ── bind-first ────────────────────────────────────────────
    let routes_count = match binders.bind_rest(&contract).await {
        Ok(n) => n,
        Err(e) => {
            warn!(error = %e, contract = %key, "REST bind failed; contract NOT persisted");
            // Restore the previous contract's bindings if this was an update.
            // On a create, there's nothing to restore — the REST registry
            // is still whatever state bind_rest left it in (today: no
            // mutation before the Err return; defensively: restore_to_nothing
            // via best-effort unbind).
            if let Some(ref old) = previous {
                restore_previous_bindings(binders, old, &key).await;
            } else if let Err(rb) = binders.unbind_rest(&key).await {
                warn!(error = %rb, contract = %key, "REST bind cleanup after failure also failed");
            }
            return binder_failure_response(&key, "REST", &e);
        }
    };

    let tools_count = match binders.bind_mcp(&contract).await {
        Ok(n) => n,
        Err(e) => {
            warn!(error = %e, contract = %key, "MCP bind failed; rolling back bindings");
            if let Some(ref old) = previous {
                // Update case: restore the previous contract's REST + MCP
                // bindings so the registry stays consistent with the artefact
                // stores. Best-effort — failures are logged, response is 500.
                restore_previous_bindings(binders, old, &key).await;
            } else {
                // Create case: unbind the REST routes we just registered.
                if let Err(rb) = binders.unbind_rest(&key).await {
                    warn!(error = %rb, contract = %key, "REST rollback unbind also failed");
                }
            }
            return binder_failure_response(&key, "MCP", &e);
        }
    };

    if let Err(error) = registry
        .persist_change(&key, Some(declarative.clone()))
        .await
    {
        if let Some(ref old) = previous {
            restore_previous_bindings(binders, old, &key).await;
        } else {
            if let Err(error) = binders.unbind_rest(&key).await {
                warn!(%error, contract = %key, "REST rollback failed");
            }
            if let Err(error) = binders.unbind_mcp(&key).await {
                warn!(%error, contract = %key, "MCP rollback failed");
            }
        }
        return storage_failure_response(&error);
    }

    let response_key = contract.key.clone().unwrap_or_else(|| key.clone());
    let existed = registry
        .upsert_bound(contract, (llm_capabilities > 0).then_some(declarative))
        .is_some();
    let status = if existed {
        StatusCode::OK
    } else {
        StatusCode::CREATED
    };
    (
        status,
        AppendHeaders(registry.etag(&key).map(|etag| (ETAG, etag))),
        Json(serde_json::json!({
            "key": response_key,
            "status": "ok",
            "routes_generated": routes_count,
            "tools_generated": tools_count,
            "llm_capabilities": llm_capabilities,
        })),
    )
        .into_response()
}

/// GET /admin/contracts — list all UAC contracts.
pub async fn list_contracts(State(state): State<AppState>) -> Json<Vec<UacContractSpec>> {
    Json(state.contract_registry.list())
}

/// GET /admin/contracts/:key — get a single UAC contract by key.
pub async fn get_contract(
    State(state): State<AppState>,
    Path(key): Path<String>,
) -> impl IntoResponse {
    match state.contract_registry.get_with_etag(&key) {
        Some((contract, etag)) => ([(ETAG, etag)], Json(contract)).into_response(),
        None => StatusCode::NOT_FOUND.into_response(),
    }
}

/// DELETE /admin/contracts/:key — remove a UAC contract.
///
/// Cascade-unbinds REST routes and MCP tools **before** removing the
/// contract from the registry. If either unbind fails, the registry is
/// left untouched and the caller receives a `500` — prevents orphaned
/// routes/tools persisting after the contract disappears.
pub async fn delete_contract(
    State(state): State<AppState>,
    Path(key): Path<String>,
    headers: HeaderMap,
) -> Response {
    tokio::spawn(async move {
        let binders = RealBinders::from_state(&state);
        perform_delete(
            state.contract_registry,
            &binders,
            state.config.contract_require_precondition,
            &headers,
            key,
        )
        .await
    })
    .await
    .unwrap_or_else(|_| StatusCode::INTERNAL_SERVER_ERROR.into_response())
}

/// Transactional delete — extracted for testing.
pub(crate) async fn perform_delete(
    registry: Arc<ContractRegistry>,
    binders: &dyn ContractBinders,
    strict: bool,
    headers: &HeaderMap,
    key: String,
) -> Response {
    let _mutation = registry.bindings.write().await;
    // Snapshot the contract up-front: if `unbind_mcp` fails after
    // `unbind_rest` succeeded, we need the contract spec in hand to
    // restore REST bindings (GW-1 P1-2 partial-state extension).
    let old_contract = match registry.get(&key) {
        Some(c) => c,
        None if registry.quarantined.read().contains_key(&key) => {
            // Nothing is served, so there is no entity tag to match.
            if let Some(refusal) = refuse_stale_write(headers, None, strict) {
                return refusal;
            }
            if let Err(error) = registry.persist_change(&key, None).await {
                return storage_failure_response(&error);
            }
            registry.quarantined.write().remove(&key);
            return Json(serde_json::json!({"status": "deleted"})).into_response();
        }
        None => return (StatusCode::NOT_FOUND, "Contract not found").into_response(),
    };
    if let Some(refusal) = refuse_stale_write(headers, registry.etag(&key).as_deref(), strict) {
        return refusal;
    }

    // ── unbind-first ──────────────────────────────────────────
    let routes_removed = match binders.unbind_rest(&key).await {
        Ok(n) => n,
        Err(e) => {
            warn!(error = %e, contract = %key, "REST unbind failed; contract NOT removed");
            return binder_failure_response(&key, "REST", &e);
        }
    };

    let tools_removed = match binders.unbind_mcp(&key).await {
        Ok(n) => n,
        Err(e) => {
            warn!(
                error = %e,
                contract = %key,
                "MCP unbind failed; restoring REST routes and leaving contract in registry"
            );
            // Best-effort restore of the REST routes we just removed so
            // the registry+REST view stays consistent. MCP state is
            // indeterminate (the unbind failure means we can't predict
            // what's there) — the caller sees 500 and can retry.
            if let Err(rb) = binders.bind_rest(&old_contract).await {
                warn!(error = %rb, contract = %key, "REST rollback bind(old) also failed");
            }
            return binder_failure_response(&key, "MCP", &e);
        }
    };

    if let Err(error) = registry.persist_change(&key, None).await {
        restore_previous_bindings(binders, &old_contract, &key).await;
        return storage_failure_response(&error);
    }

    registry.remove(&key);
    (
        StatusCode::OK,
        Json(serde_json::json!({
            "status": "deleted",
            "routes_removed": routes_removed,
            "tools_removed": tools_removed,
        })),
    )
        .into_response()
}

fn storage_failure_response(error: &io::Error) -> Response {
    warn!(%error, "Could not save contract snapshot");
    (
        StatusCode::INTERNAL_SERVER_ERROR,
        Json(serde_json::json!({"status": "error", "message": "Could not save contract snapshot"})),
    )
        .into_response()
}

/// Best-effort rollback that reinstalls the previous contract's REST
/// routes and MCP tools. Used when an upsert's binder step fails on a
/// contract that already existed. Each sub-step is independent and
/// failures are only logged — the caller still returns 500 to the
/// client, so partial restore is surfaced via server-side traces
/// rather than a divergent response shape.
async fn restore_previous_bindings(
    binders: &dyn ContractBinders,
    old: &UacContractSpec,
    key: &str,
) {
    if let Err(e) = binders.bind_rest(old).await {
        warn!(error = %e, contract = %key, "REST rollback bind(old) failed");
    }
    if let Err(e) = binders.bind_mcp(old).await {
        warn!(error = %e, contract = %key, "MCP rollback bind(old) failed");
    }
}

fn binder_failure_response(key: &str, which: &str, _err: &str) -> Response {
    // Client message is deliberately generic; full error is already in
    // `tracing::warn!` server-side (see callers).
    (
        StatusCode::INTERNAL_SERVER_ERROR,
        Json(serde_json::json!({
            "status": "error",
            "message": format!("{} binder failed", which),
            "key": key,
        })),
    )
        .into_response()
}

#[cfg(test)]
mod tests;
