//! Tenant Tool Permission Service
//!
//! Fetches and caches signed tenant tool policies from the Control Plane API.
//! Eliminates the circular proxy pattern where gateway → CP-API → gateway
//! was adding ~200-300ms of unnecessary latency per tool call.
//!
//! Only an explicit allow in a complete fresh policy permits a tool call.
//! Readiness requires a fresh policy for every configured boot tenant (ADR-070).

use super::policy_artifact::{PolicyArtifactError, PolicyArtifactVerifier, VerifiedPolicyArtifact};
use super::policy_trust::PolicyTrustStore;
use super::ToolProxyClient;
use chrono::{DateTime, Utc};
use moka::sync::Cache;
use parking_lot::Mutex;
use prometheus::{proto::MetricFamily, IntCounterVec};
use reqwest::Client;
use serde::Deserialize;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, RwLock, Weak};
use std::time::{Duration, Instant};
use tokio::task::JoinSet;
use tracing::warn;

/// Hard cap on the permission cache TTL and the readiness window (ADR-070 §4, A4).
pub const MAX_POLICY_AGE: Duration = Duration::from_secs(3600);
/// Retry interval while any boot tenant lacks a fresh policy.
const BOOT_RETRY_INTERVAL: Duration = Duration::from_secs(5);
/// Maximum fraction removed from the refresh and retry delays.
const MAX_JITTER_DIVISOR: u32 = 5;
const POLICY_REFRESH_JITTER: f64 = 1.0 / MAX_JITTER_DIVISOR as f64;
/// Minimum time between policy warnings for the same cause.
const POLICY_WARN_INTERVAL: Duration = Duration::from_secs(60);
/// Renew early enough for a bounded clock offset and the HTTP retry.
const POLICY_REFRESH_MARGIN: Duration = Duration::from_secs(30);
/// Same compact-JWS limit as the Control Plane signer.
const MAX_POLICY_BYTES: usize = 1024 * 1024;
const MAX_TRACKED_TENANTS: usize = 10_000;

/// Shorten `base` by up to 20%. A sample of 0 keeps the full delay and 1
/// applies the full clamped fraction, rounded down to whole nanoseconds.
/// A NaN input leaves the delay unchanged.
/// If a deadline applies, the caller should cap the result at the time remaining.
fn jittered(base: Duration, fraction: f64, sample: f64) -> Duration {
    let reduction = fraction.clamp(0.0, POLICY_REFRESH_JITTER) * sample.clamp(0.0, 1.0);
    let base_nanos = base.as_nanos();
    // The integer cap preserves the 20% bound even for large durations.
    let max_reduction_nanos = base_nanos / u128::from(MAX_JITTER_DIVISOR);
    let reduction_nanos = ((base_nanos as f64 * reduction) as u128).min(max_reduction_nanos);
    base - Duration::from_nanos_u128(reduction_nanos)
}

/// A single tool permission entry from CP-API.
#[derive(Debug, Clone, Deserialize)]
struct PermissionItem {
    mcp_server: String,
    tool: String,
    allowed: bool,
}

#[derive(Debug, Clone)]
pub struct PermissionRules {
    version: u64,
    overrides: HashMap<String, HashMap<String, bool>>,
}

impl PermissionRules {
    fn allows(&self, server_id: &str, requested: &str, canonical: &str) -> bool {
        self.overrides.get(server_id).is_some_and(|tools| {
            tools.get(requested) == Some(&true) && tools.get(canonical) == Some(&true)
        })
    }
}

// Keep the preinitialized metric labels in sync with the enum.
macro_rules! define_permission_deny_reasons {
    ($($(#[$attr:meta])* $variant:ident => $label:literal),+ $(,)?) => {
        #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
        pub enum PermissionDenyReason {
            $($(#[$attr])* $variant),+
        }

        impl PermissionDenyReason {
            pub(crate) const ALL: &[Self] = &[$(Self::$variant),+];

            pub fn as_str(self) -> &'static str {
                match self {
                    $(Self::$variant => $label),+
                }
            }
        }
    };
}

define_permission_deny_reasons! {
    ServerIdNotConfigured => "server_id_not_configured",
    PermissionAbsent => "permission_absent",
    PermissionCacheExpired => "permission_cache_expired",
    CpUnreachable => "cp_unreachable",
    CpUnauthorized => "cp_unauthorized",
    /// The pinned signer trust set is missing or was refused.
    TrustSetNotLoaded => "trust_set_not_loaded",
    /// The signed policy is malformed, unverifiable or expired.
    PolicyArtifactInvalid => "policy_artifact_invalid",
}

pub enum PermissionState {
    Fresh {
        rules: PermissionRules,
        fetched_at: Instant,
    },
    Stale {
        rules: PermissionRules,
        expired_at: Instant,
    },
    Unavailable {
        reason: PermissionDenyReason,
    },
}

impl PermissionState {
    /// Decide a call requested as `requested` that resolved to `canonical`.
    /// Both names need an explicit allow; a deny on either wins.
    pub(crate) fn deny_reason(
        &self,
        server_id: &str,
        requested: &str,
        canonical: &str,
    ) -> Option<PermissionDenyReason> {
        match self {
            Self::Fresh { rules, .. } if rules.allows(server_id, requested, canonical) => None,
            Self::Fresh { .. } => Some(PermissionDenyReason::PermissionAbsent),
            Self::Stale { .. } => Some(PermissionDenyReason::PermissionCacheExpired),
            Self::Unavailable { reason } => Some(*reason),
        }
    }
}

#[derive(Debug, Clone)]
struct CachedPermissions {
    policy: Arc<LoadedPolicy>,
    rules: PermissionRules,
    expires_at: Instant,
}

#[derive(Debug)]
struct LoadedPolicy {
    tenant_id: String,
    artifact: String,
    fetched_at: Instant,
}

#[derive(Default)]
struct PolicyReadiness {
    /// Keep the last complete load beyond cache eviction, only for boot tenants.
    boot: HashMap<String, Option<Arc<LoadedPolicy>>>,
    /// Services without a boot list retain the last successful load.
    last: Option<Arc<LoadedPolicy>>,
}

#[derive(Clone, Copy)]
struct PolicyIdentity {
    tenant_uuid: uuid::Uuid,
    version: u64,
}

impl PolicyIdentity {
    fn permits(self, next: Self) -> bool {
        self.tenant_uuid == next.tenant_uuid && next.version >= self.version
    }
}

#[derive(PartialEq, Eq, Hash)]
enum PolicyWarningCause {
    LoadFailure(PermissionDenyReason),
    ArtifactRefused(PolicyArtifactError),
}

struct PolicyWarningWindow {
    next_warning: Instant,
    suppressed_failures: u64,
}

/// Service that checks tenant tool permissions by fetching from CP-API
/// and caching locally with a configurable TTL.
#[derive(Clone)]
pub struct ToolPermissionService {
    client: Client,
    base_url: String,
    auth: Option<Arc<ToolProxyClient>>,
    trust: Option<Arc<PolicyTrustStore>>,
    verifier: PolicyArtifactVerifier,
    cache_ttl: Duration,
    cache: Arc<Cache<String, CachedPermissions>>,
    last_failure: Arc<RwLock<Option<PermissionDenyReason>>>,
    readiness: Arc<Mutex<PolicyReadiness>>,
    refresh_supervisors: Arc<Mutex<JoinSet<()>>>,
    refresh_failures: IntCounterVec,
    warning_windows: Arc<Mutex<HashMap<PolicyWarningCause, PolicyWarningWindow>>>,
    /// Process-lifetime floors survive cache expiry, but not a gateway restart.
    accepted_policies: Arc<RwLock<HashMap<String, PolicyIdentity>>>,
    max_policy_age: Duration,
    /// Optional local directory holding signed `<tenant_id>.jws` artifacts for
    /// autonomous mode without a Control Plane HTTP endpoint.
    local_artifacts_dir: Option<PathBuf>,
}

fn normalize_base_url(base_url: &str) -> &str {
    base_url.trim().trim_end_matches('/')
}

impl ToolPermissionService {
    /// Create a new service.
    ///
    /// - `client`: shared HTTP client with connection pooling
    /// - `base_url`: Control Plane API base URL (e.g., `http://control-plane-api:8000`)
    /// - `cache_ttl`: per-tenant cache lifetime (default: 60s), capped at [`MAX_POLICY_AGE`]
    pub fn new(client: Client, base_url: &str, cache_ttl: Duration) -> Self {
        if cache_ttl > MAX_POLICY_AGE {
            warn!(ttl_secs = cache_ttl.as_secs(), "Policy cache TTL capped");
        }
        Self {
            client,
            base_url: normalize_base_url(base_url).to_string(),
            auth: None,
            trust: None,
            verifier: PolicyArtifactVerifier::new("stoa-control-plane", "stoa-gateway"),
            cache_ttl: cache_ttl.min(MAX_POLICY_AGE),
            cache: Arc::new(Cache::builder().max_capacity(10_000).build()),
            last_failure: Arc::new(RwLock::new(None)),
            readiness: Arc::default(),
            refresh_supervisors: Arc::default(),
            refresh_failures: crate::metrics::new_tool_policy_refresh_failures(),
            warning_windows: Arc::new(Mutex::new(HashMap::new())),
            accepted_policies: Arc::new(RwLock::new(HashMap::new())),
            max_policy_age: MAX_POLICY_AGE,
            local_artifacts_dir: None,
        }
    }

    /// Read signed `<tenant_id>.jws` policy artifacts from a local directory instead
    /// of fetching them over HTTP from a Control Plane. Uses the exact same EdDSA
    /// verification, pinned trust store, expiry checks, and version floor.
    pub fn with_local_artifacts_dir(mut self, dir: impl Into<PathBuf>) -> Self {
        self.local_artifacts_dir = Some(dir.into());
        self
    }

    /// Authenticate with the gateway service account.
    pub fn with_auth(mut self, auth: Arc<ToolProxyClient>) -> Self {
        self.auth = Some(auth);
        self
    }

    /// Require the configured issuer and audience on every signed policy.
    pub fn with_policy_identity(mut self, issuer: &str, audience: &str) -> Self {
        self.verifier = PolicyArtifactVerifier::new(issuer, audience);
        self
    }

    /// While the pinned signer trust set is not loaded, every call is denied
    /// without contacting the Control Plane.
    pub fn with_trust_store(mut self, trust: Option<Arc<PolicyTrustStore>>) -> Self {
        self.trust = trust;
        self
    }

    /// An absent, unreadable or refused signer trust set denies every call.
    pub fn trust_set_not_loaded(&self) -> bool {
        self.trust.as_ref().and_then(|t| t.current()).is_none()
    }

    /// Stable identity of `tenant_id`, from the last signed policy accepted for it.
    pub(crate) fn tenant_uuid(&self, tenant_id: &str) -> Option<uuid::Uuid> {
        let accepted = self.accepted_policies.read().ok()?;
        accepted.get(tenant_id).map(|policy| policy.tenant_uuid)
    }

    /// Check if a tool is allowed for a tenant.
    ///
    /// Requires an explicit allow in a complete fresh policy.
    /// Missing permissions and stale or unavailable policy deny.
    pub async fn is_tool_allowed(
        &self,
        tenant_id: &str,
        server_id: Option<&str>,
        tool_name: &str,
    ) -> bool {
        self.is_tool_call_allowed(tenant_id, server_id, tool_name, tool_name)
            .await
    }

    /// Evaluate whether `requested_name` / `canonical_name` is explicitly allowed by a
    /// complete fresh tenant policy without emitting a `tool_call_denied` audit warning.
    ///
    /// Returns `None` when allowed or `Some(reason)` when denied (fail-closed).
    pub async fn check_tool_permission_decision(
        &self,
        tenant_id: &str,
        server_id: Option<&str>,
        requested_name: &str,
        canonical_name: &str,
    ) -> Option<PermissionDenyReason> {
        self.evaluate_call(tenant_id, server_id, requested_name, canonical_name)
            .await
            .0
    }

    async fn evaluate_call(
        &self,
        tenant_id: &str,
        server_id: Option<&str>,
        requested: &str,
        canonical: &str,
    ) -> (Option<PermissionDenyReason>, Option<u64>) {
        let Some(server_id) = server_id.map(str::trim).filter(|id| !id.is_empty()) else {
            return (Some(PermissionDenyReason::ServerIdNotConfigured), None);
        };
        let state = self.permission_state_for_decision(tenant_id).await;
        let version = match &state {
            PermissionState::Fresh { rules, .. } | PermissionState::Stale { rules, .. } => {
                Some(rules.version)
            }
            PermissionState::Unavailable { .. } => None,
        };
        (state.deny_reason(server_id, requested, canonical), version)
    }

    /// Load the verified tenant state once for one or more quiet decisions.
    pub(crate) async fn permission_state_for_decision(&self, tenant_id: &str) -> PermissionState {
        // A blank tenant is not an identity. Deny before any cache or Control Plane read.
        if tenant_id.trim().is_empty() {
            return PermissionState::Unavailable {
                reason: PermissionDenyReason::PermissionAbsent,
            };
        }
        if self.trust_set_not_loaded() {
            return PermissionState::Unavailable {
                reason: PermissionDenyReason::TrustSetNotLoaded,
            };
        }
        let state = self.get_permission_state(tenant_id).await;
        self.record_state(&state);
        state
    }

    /// Check a call requested as `requested_name` that the tool registry
    /// resolved to `canonical_name` (they differ only for deprecated aliases).
    ///
    /// The canonical tool is the one that executes, so it needs its own
    /// explicit allow; the requested name keeps its allow requirement so an
    /// alias can never widen access. A deny on either name wins.
    pub async fn is_tool_call_allowed(
        &self,
        tenant_id: &str,
        server_id: Option<&str>,
        requested_name: &str,
        canonical_name: &str,
    ) -> bool {
        self.tool_call_decision(tenant_id, server_id, requested_name, canonical_name)
            .await
            .0
            .is_none()
    }

    /// Keep the version tied to the exact rules evaluated, even during refresh.
    pub(crate) async fn tool_call_decision(
        &self,
        tenant_id: &str,
        server_id: Option<&str>,
        requested_name: &str,
        canonical_name: &str,
    ) -> (Option<PermissionDenyReason>, Option<u64>) {
        let decision = self
            .evaluate_call(tenant_id, server_id, requested_name, canonical_name)
            .await;
        if let Some(reason) = decision.0 {
            warn!(
                audit_event = "tool_call_denied",
                tenant_id = %tenant_id,
                mcp_server_id = ?server_id,
                tool_name = %canonical_name,
                requested_name = %requested_name,
                reason = %reason.as_str(),
                "Tool permission fail-closed deny"
            );
        }
        decision
    }

    pub fn readiness_failure_reason(&self) -> Option<&'static str> {
        if self.trust_set_not_loaded() {
            return Some(PermissionDenyReason::TrustSetNotLoaded.as_str());
        }
        self.last_failure
            .read()
            .ok()
            .and_then(|reason| reason.map(PermissionDenyReason::as_str))
    }

    /// Register the full boot list before the first fetch or probe. Preserve
    /// load times across worker restarts and for policies already cached.
    fn register_boot_tenants(&self, tenants: &[String]) {
        if tenants.is_empty() {
            return;
        }
        let mut readiness = self.readiness.lock();
        for tenant in tenants {
            if !readiness.boot.contains_key(tenant) {
                let policy = self.cache.get(tenant).map(|cached| cached.policy);
                readiness.boot.insert(tenant.clone(), policy);
            }
        }
        readiness.last = None;
    }

    /// Every boot tenant needs a complete load within the hard cap (ADR-070 §4)
    /// that still verifies against the current trust set and wall clock.
    pub fn policy_readiness_failure(&self) -> Option<&'static str> {
        self.policy_readiness_failure_for(&[])
    }

    pub(crate) fn policy_readiness_failure_for(&self, tenants: &[String]) -> Option<&'static str> {
        // A probe may run before the background refresher starts.
        self.register_boot_tenants(tenants);
        if self.trust_set_not_loaded() {
            return Some(PermissionDenyReason::TrustSetNotLoaded.as_str());
        }
        // Snapshot before signature verification so probes never block updates.
        let policies = {
            let readiness = self.readiness.lock();
            if readiness.boot.is_empty() {
                readiness.last.clone().map(|policy| vec![policy])
            } else {
                readiness.boot.values().cloned().collect::<Option<Vec<_>>>()
            }
        };
        let Some(policies) = policies else {
            return Some("policy_not_loaded");
        };
        if policies.iter().any(|policy| {
            policy.fetched_at.elapsed() > self.max_policy_age
                || self
                    .verify_artifact(&policy.tenant_id, &policy.artifact)
                    .is_err()
        }) {
            return Some("policy_stale");
        }
        None
    }

    pub(crate) fn collect_policy_metrics(&self, tenants: &[String]) -> Vec<MetricFamily> {
        // Readiness can change between loads as policy artifacts age or trust changes.
        crate::metrics::collect_tool_policy_metrics(
            self.policy_readiness_failure_for(tenants),
            &self.refresh_failures,
        )
    }

    /// Load a tenant's policy now; only a complete fresh policy counts as loaded.
    pub async fn load_policy(&self, tenant_id: &str) -> Result<(), PermissionDenyReason> {
        let state = self.get_permission_state(tenant_id).await;
        self.record_state(&state);
        match state {
            PermissionState::Fresh { .. } => Ok(()),
            PermissionState::Stale { .. } => Err(PermissionDenyReason::PermissionCacheExpired),
            PermissionState::Unavailable { reason } => Err(reason),
        }
    }

    /// Load the given tenants' policies at startup (always a fresh fetch, ADR-070
    /// A7) and keep them refreshed, recovering once the Control Plane is back.
    pub fn spawn_policy_refresher(self: &Arc<Self>, tenants: Vec<String>) {
        self.register_boot_tenants(&tenants);
        let tenants: Arc<[String]> = tenants.into();
        self.supervise_policy_refresher(move |service| {
            let tenants = Arc::clone(&tenants);
            async move {
                while let Some(service) = service.upgrade() {
                    let next_refresh = service.refresh_policies(&tenants, rand::random()).await;
                    drop(service);
                    tokio::time::sleep_until(next_refresh.into()).await;
                }
            }
        });
    }

    fn supervise_policy_refresher<F>(
        self: &Arc<Self>,
        start: impl Fn(Weak<Self>) -> F + Send + 'static,
    ) where
        F: std::future::Future<Output = ()> + Send + 'static,
    {
        // Dropping the service aborts its supervisors, which in turn abort their workers.
        let service = Arc::downgrade(self);
        self.refresh_supervisors.lock().spawn(async move {
            let mut worker = JoinSet::new();
            loop {
                worker.spawn(start(service.clone()));
                let result = worker.join_next().await;
                if service.strong_count() == 0 {
                    break;
                }
                warn!(?result, "Policy refresher exited, scheduling restart");
                tokio::time::sleep(BOOT_RETRY_INTERVAL).await;
            }
        });
    }

    async fn refresh_policies(&self, tenants: &[String], sample: f64) -> Instant {
        self.register_boot_tenants(tenants);
        let refresh_delay = jittered(self.cache_ttl, POLICY_REFRESH_JITTER, sample);
        let retry_delay = jittered(BOOT_RETRY_INTERVAL, POLICY_REFRESH_JITTER, sample);
        let mut next_refresh = Instant::now() + refresh_delay;
        for tenant_id in tenants {
            if self.load_policy(tenant_id).await.is_err() {
                next_refresh = next_refresh.min(Instant::now() + retry_delay);
            }
            if let Some(cached) = self.cache.get(tenant_id) {
                // Keep the cache expiry as a hard deadline.
                next_refresh = next_refresh.min(cached.expires_at);
            }
        }
        if self.policy_readiness_failure().is_some() {
            next_refresh = next_refresh.min(Instant::now() + retry_delay);
        }
        next_refresh
    }

    /// Get (or fetch) the explicit permission state for a tenant.
    ///
    /// An expired cache entry does **not** deny on its own: while the
    /// Control Plane is reachable the entry is refetched so legitimate
    /// calls keep flowing across the TTL boundary. Only a *failed* refetch
    /// over expired data yields `Stale` (deny); a failed refetch with no
    /// prior data yields `Unavailable` (deny).
    async fn get_permission_state(&self, tenant_id: &str) -> PermissionState {
        if self.trust_set_not_loaded() {
            let reason = PermissionDenyReason::TrustSetNotLoaded;
            self.record_policy_load_failure(tenant_id, reason);
            return PermissionState::Unavailable { reason };
        }
        let cache_key = tenant_id.to_string();

        // Prior allow set carried from an expired entry, so a failed
        // refetch can still surface `Stale` instead of losing the data.
        let mut expired_entry: Option<(PermissionRules, Instant)> = None;

        if let Some(cached) = self.cache.get(&cache_key) {
            // Reverify against the current trust set and wall clock: neither a
            // removed signer nor signed expiry may be bypassed by a cache hit.
            if Instant::now() < cached.expires_at
                && self
                    .verify_artifact(tenant_id, &cached.policy.artifact)
                    .is_ok()
            {
                return PermissionState::Fresh {
                    rules: cached.rules,
                    fetched_at: cached.policy.fetched_at,
                };
            }
            // Expired: drop the entry and attempt a refetch before deciding.
            self.cache.invalidate(&cache_key);
            expired_entry = Some((cached.rules, cached.expires_at));
        }

        match self.fetch_permissions(tenant_id).await {
            Ok(cached) => {
                let rules = cached.rules.clone();
                let policy = Arc::clone(&cached.policy);
                let fetched_at = policy.fetched_at;
                self.cache.insert(cache_key, cached);
                let mut readiness = self.readiness.lock();
                if readiness.boot.is_empty() {
                    readiness.last = Some(policy);
                } else if let Some(slot) = readiness.boot.get_mut(tenant_id) {
                    *slot = Some(policy);
                }
                PermissionState::Fresh { rules, fetched_at }
            }
            Err(reason) => {
                self.record_policy_load_failure(tenant_id, reason);
                // A failed refetch over an expired entry still denies, but
                // as `Stale` (prior data exists) — distinct from a cold
                // `Unavailable`. Neither advances the last successful load.
                match expired_entry {
                    Some((rules, expired_at)) => PermissionState::Stale { rules, expired_at },
                    None => PermissionState::Unavailable { reason },
                }
            }
        }
    }

    fn record_policy_load_failure(&self, tenant_id: &str, reason: PermissionDenyReason) {
        self.refresh_failures
            .with_label_values(&[reason.as_str()])
            .inc();

        if let Some(suppressed_failures) =
            self.take_suppressed_failures(PolicyWarningCause::LoadFailure(reason))
        {
            warn!(tenant_id = %tenant_id, reason = %reason.as_str(), suppressed_failures, "Tool policy load or refresh failed");
        }
    }

    /// Count a suppressed warning, or return the count to report when a warning is due.
    fn take_suppressed_failures(&self, cause: PolicyWarningCause) -> Option<u64> {
        let mut warnings = self.warning_windows.lock();
        let now = Instant::now();
        let window = warnings.entry(cause).or_insert(PolicyWarningWindow {
            next_warning: now,
            suppressed_failures: 0,
        });
        if now < window.next_warning {
            window.suppressed_failures = window.suppressed_failures.saturating_add(1);
            return None;
        }
        window.next_warning = now + POLICY_WARN_INTERVAL;
        Some(std::mem::take(&mut window.suppressed_failures))
    }

    fn record_state(&self, state: &PermissionState) {
        let failure = match state {
            PermissionState::Fresh { .. } => None,
            PermissionState::Stale { .. } => Some(PermissionDenyReason::PermissionCacheExpired),
            PermissionState::Unavailable { reason } => Some(*reason),
        };
        if let Ok(mut last_failure) = self.last_failure.write() {
            *last_failure = failure;
        }
    }

    fn verify_artifact(
        &self,
        tenant_id: &str,
        artifact: &str,
    ) -> Result<VerifiedPolicyArtifact, PermissionDenyReason> {
        let trust = self
            .trust
            .as_ref()
            .and_then(|t| t.current())
            .ok_or(PermissionDenyReason::TrustSetNotLoaded)?;
        let verified = self
            .verifier
            .verify(&trust, tenant_id, artifact)
            .map_err(|reason| {
                // Readiness scrapes can repeatedly verify the same refused artifact.
                if let Some(suppressed_failures) =
                    self.take_suppressed_failures(PolicyWarningCause::ArtifactRefused(reason))
                {
                    warn!(tenant_id = %tenant_id, reason = %reason, suppressed_failures, "Signed tool policy refused");
                }
                PermissionDenyReason::PolicyArtifactInvalid
            })?;
        let identity = Self::policy_identity(&verified)?;
        let accepted = self
            .accepted_policies
            .read()
            .map_err(|_| PermissionDenyReason::PolicyArtifactInvalid)?;
        if accepted
            .get(tenant_id)
            .is_some_and(|previous| !previous.permits(identity))
        {
            return Err(PermissionDenyReason::PolicyArtifactInvalid);
        }
        Ok(verified)
    }

    fn policy_identity(
        verified: &VerifiedPolicyArtifact,
    ) -> Result<PolicyIdentity, PermissionDenyReason> {
        let invalid = PermissionDenyReason::PolicyArtifactInvalid;
        let version = verified
            .claims
            .get("version")
            .and_then(serde_json::Value::as_u64)
            .filter(|version| *version > 0)
            .ok_or(invalid)?;
        let issued_at = verified
            .claims
            .get("issued_at")
            .and_then(serde_json::Value::as_str)
            .and_then(|raw| DateTime::parse_from_rfc3339(raw).ok())
            .map(|at| at.with_timezone(&Utc))
            .ok_or(invalid)?;
        let validity = (verified.expires_at - issued_at)
            .to_std()
            .map_err(|_| invalid)?;
        if validity.is_zero()
            || validity > MAX_POLICY_AGE
            || issued_at
                > Utc::now() + chrono::Duration::seconds(POLICY_REFRESH_MARGIN.as_secs() as i64)
        {
            return Err(invalid);
        }
        Ok(PolicyIdentity {
            tenant_uuid: verified.tenant_uuid,
            version,
        })
    }

    fn accept_policy(
        &self,
        verified: &VerifiedPolicyArtifact,
    ) -> Result<u64, PermissionDenyReason> {
        let identity = Self::policy_identity(verified)?;
        let mut accepted = self
            .accepted_policies
            .write()
            .map_err(|_| PermissionDenyReason::PolicyArtifactInvalid)?;
        if let Some(previous) = accepted.get(&verified.tenant_id) {
            if !previous.permits(identity) {
                return Err(PermissionDenyReason::PolicyArtifactInvalid);
            }
        } else if accepted.len() >= MAX_TRACKED_TENANTS {
            return Err(PermissionDenyReason::PolicyArtifactInvalid);
        }
        accepted.insert(verified.tenant_id.clone(), identity);
        Ok(identity.version)
    }

    async fn read_policy_body(
        mut response: reqwest::Response,
    ) -> Result<String, PermissionDenyReason> {
        if response
            .content_length()
            .is_some_and(|length| length > MAX_POLICY_BYTES as u64)
        {
            return Err(PermissionDenyReason::PolicyArtifactInvalid);
        }
        let mut body = Vec::new();
        while let Some(chunk) = response
            .chunk()
            .await
            .map_err(|_| PermissionDenyReason::CpUnreachable)?
        {
            if chunk.len() > MAX_POLICY_BYTES - body.len() {
                return Err(PermissionDenyReason::PolicyArtifactInvalid);
            }
            body.extend_from_slice(&chunk);
        }
        String::from_utf8(body).map_err(|_| PermissionDenyReason::PolicyArtifactInvalid)
    }

    /// Fetch only the complete signed artifact. Never consult the unsigned list.
    async fn fetch_permissions(
        &self,
        tenant_id: &str,
    ) -> Result<CachedPermissions, PermissionDenyReason> {
        if let Some(ref dir) = self.local_artifacts_dir {
            return self.read_local_artifact(dir, tenant_id).await;
        }
        // Only a signing-key (private_key_jwt) service identity reads permissions.
        let auth = self
            .auth
            .as_ref()
            .filter(|auth| auth.uses_private_key_jwt())
            .ok_or(PermissionDenyReason::CpUnauthorized)?;
        let url = format!(
            "{}/v1/tenants/{}/tool-permissions/artifact",
            self.base_url, tenant_id
        );
        let mut token = auth
            .get_token()
            .await
            .map_err(|_| PermissionDenyReason::CpUnauthorized)?;
        let mut refreshed = false;
        let mut reissue = false;
        loop {
            let response = self
                .client
                .get(&url)
                .query(&[("reissue", reissue)])
                .bearer_auth(&token)
                .timeout(Duration::from_secs(5))
                .send()
                .await
                .map_err(|_| PermissionDenyReason::CpUnreachable)?;
            if response.status() == reqwest::StatusCode::UNAUTHORIZED && !refreshed {
                auth.invalidate_token(&token);
                token = auth
                    .get_token()
                    .await
                    .map_err(|_| PermissionDenyReason::CpUnauthorized)?;
                refreshed = true;
                continue;
            }
            match response.status().as_u16() {
                401 | 403 => return Err(PermissionDenyReason::CpUnauthorized),
                404 => return Err(PermissionDenyReason::PermissionAbsent),
                _ if !response.status().is_success() => {
                    return Err(PermissionDenyReason::CpUnreachable)
                }
                _ => {}
            }
            let artifact = Self::read_policy_body(response).await?;
            let verified = self.verify_artifact(tenant_id, &artifact)?;
            let remaining = (verified.expires_at - Utc::now())
                .to_std()
                .map_err(|_| PermissionDenyReason::PolicyArtifactInvalid)?;
            if remaining <= POLICY_REFRESH_MARGIN && !reissue {
                reissue = true;
                continue;
            }
            return self.parse_and_accept_artifact(artifact, verified);
        }
    }

    async fn read_local_artifact(
        &self,
        dir: &std::path::Path,
        tenant_id: &str,
    ) -> Result<CachedPermissions, PermissionDenyReason> {
        if crate::telemetry::validated_tenant(Some(tenant_id)).is_none()
            || tenant_id.contains('/')
            || tenant_id.contains('\\')
            || tenant_id.contains("..")
        {
            return Err(PermissionDenyReason::PermissionAbsent);
        }
        let path = dir.join(format!("{tenant_id}.jws"));
        let bytes = tokio::fs::read(&path)
            .await
            .map_err(|_| PermissionDenyReason::PermissionAbsent)?;
        if bytes.len() > MAX_POLICY_BYTES {
            return Err(PermissionDenyReason::PolicyArtifactInvalid);
        }
        let artifact = String::from_utf8(bytes)
            .map_err(|_| PermissionDenyReason::PolicyArtifactInvalid)?
            .trim()
            .to_string();
        let verified = self.verify_artifact(tenant_id, &artifact)?;
        self.parse_and_accept_artifact(artifact, verified)
    }

    fn parse_and_accept_artifact(
        &self,
        artifact: String,
        verified: VerifiedPolicyArtifact,
    ) -> Result<CachedPermissions, PermissionDenyReason> {
        let items: Vec<PermissionItem> = serde_json::from_value(
            verified
                .claims
                .get("permissions")
                .cloned()
                .unwrap_or_default(),
        )
        .map_err(|_| PermissionDenyReason::PolicyArtifactInvalid)?;
        if items.len() > 5000 {
            return Err(PermissionDenyReason::PolicyArtifactInvalid);
        }
        let mut overrides: HashMap<_, HashMap<_, _>> = HashMap::new();
        for item in items {
            if item.mcp_server.trim().is_empty() || item.tool.trim().is_empty() {
                return Err(PermissionDenyReason::PolicyArtifactInvalid);
            }
            let tools = overrides.entry(item.mcp_server).or_default();
            if tools.insert(item.tool, item.allowed).is_some() {
                return Err(PermissionDenyReason::PolicyArtifactInvalid);
            }
        }
        let remaining = (verified.expires_at - Utc::now())
            .to_std()
            .map_err(|_| PermissionDenyReason::PolicyArtifactInvalid)?;
        if remaining.is_zero() {
            return Err(PermissionDenyReason::PolicyArtifactInvalid);
        }
        // Publish the floor only after the entire permission set is valid.
        let version = self.accept_policy(&verified)?;
        let refresh_after = if remaining > POLICY_REFRESH_MARGIN {
            remaining - POLICY_REFRESH_MARGIN
        } else {
            remaining.min(BOOT_RETRY_INTERVAL)
        };
        let fetched_at = Instant::now();
        Ok(CachedPermissions {
            policy: Arc::new(LoadedPolicy {
                tenant_id: verified.tenant_id,
                artifact,
                fetched_at,
            }),
            rules: PermissionRules { version, overrides },
            expires_at: fetched_at + self.cache_ttl.min(refresh_after),
        })
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use crate::auth::jwt::tests::policy;
    use wiremock::matchers::{method, path, path_regex};
    use wiremock::{Mock, MockServer, ResponseTemplate};

    const S1: Option<&str> = Some("s1");
    const SRV1: Option<&str> = Some("srv1");
    const ACCEPTED_POLICY: PolicyIdentity = PolicyIdentity {
        tenant_uuid: uuid::Uuid::from_u128(1),
        version: 2,
    };

    #[test]
    fn permission_deny_reason_labels_are_stable() {
        use PermissionDenyReason::*;

        let cases = [
            (ServerIdNotConfigured, "server_id_not_configured"),
            (PermissionAbsent, "permission_absent"),
            (PermissionCacheExpired, "permission_cache_expired"),
            (CpUnreachable, "cp_unreachable"),
            (CpUnauthorized, "cp_unauthorized"),
            (TrustSetNotLoaded, "trust_set_not_loaded"),
            (PolicyArtifactInvalid, "policy_artifact_invalid"),
        ];

        assert_eq!(cases.len(), PermissionDenyReason::ALL.len());
        for (reason, expected_label) in cases {
            assert_eq!(reason.as_str(), expected_label, "{reason:?}");
        }
    }

    fn rules_with_alias_permission(alias_allowed: bool) -> PermissionRules {
        PermissionRules {
            version: 1,
            overrides: HashMap::from([(
                "srv1".to_owned(),
                HashMap::from([
                    ("tool-alias".to_owned(), alias_allowed),
                    ("canonical-tool".to_owned(), true),
                ]),
            )]),
        }
    }

    #[test]
    fn deny_reason_allows_fresh_rules_with_both_names_allowed() {
        let state = PermissionState::Fresh {
            rules: rules_with_alias_permission(true),
            fetched_at: Instant::now(),
        };

        assert_eq!(
            state.deny_reason("srv1", "tool-alias", "canonical-tool"),
            None
        );
    }

    #[test]
    fn deny_reason_rejects_fresh_rules_when_either_name_lacks_an_allow() {
        let state = PermissionState::Fresh {
            rules: rules_with_alias_permission(true),
            fetched_at: Instant::now(),
        };

        assert_eq!(
            state.deny_reason("srv1", "unknown-alias", "canonical-tool"),
            Some(PermissionDenyReason::PermissionAbsent)
        );
        assert_eq!(
            state.deny_reason("srv1", "tool-alias", "unknown-canonical-tool"),
            Some(PermissionDenyReason::PermissionAbsent)
        );
    }

    #[test]
    fn deny_reason_rejects_fresh_rules_with_an_explicit_alias_deny() {
        let state = PermissionState::Fresh {
            rules: rules_with_alias_permission(false),
            fetched_at: Instant::now(),
        };

        assert_eq!(
            state.deny_reason("srv1", "tool-alias", "canonical-tool"),
            Some(PermissionDenyReason::PermissionAbsent)
        );
    }

    #[test]
    fn deny_reason_rejects_fresh_rules_for_an_unknown_server() {
        let state = PermissionState::Fresh {
            rules: rules_with_alias_permission(true),
            fetched_at: Instant::now(),
        };

        assert_eq!(
            state.deny_reason("srv2", "tool-alias", "canonical-tool"),
            Some(PermissionDenyReason::PermissionAbsent)
        );
    }

    #[test]
    fn deny_reason_rejects_stale_rules_even_with_both_names_allowed() {
        let state = PermissionState::Stale {
            rules: rules_with_alias_permission(true),
            expired_at: Instant::now(),
        };

        assert_eq!(
            state.deny_reason("srv1", "tool-alias", "canonical-tool"),
            Some(PermissionDenyReason::PermissionCacheExpired)
        );
    }

    #[test]
    fn deny_reason_preserves_the_unavailable_reason() {
        let state = PermissionState::Unavailable {
            reason: PermissionDenyReason::CpUnreachable,
        };

        assert_eq!(
            state.deny_reason("srv1", "tool-alias", "canonical-tool"),
            Some(PermissionDenyReason::CpUnreachable)
        );
    }

    #[test]
    fn permission_rules_allows_denies_missing_or_empty_server_rules() {
        let rules = PermissionRules {
            version: 1,
            overrides: HashMap::from([("empty".to_string(), HashMap::new())]),
        };

        assert!(!rules.allows("missing", "alias", "tool"));
        assert!(!rules.allows("empty", "alias", "tool"));
    }

    #[test]
    fn permission_rules_allows_requires_explicit_allows_for_both_names() {
        let cases = [
            ("canonical missing", HashMap::from([("alias", true)]), false),
            (
                "canonical denied",
                HashMap::from([("alias", true), ("tool", false)]),
                false,
            ),
            ("alias missing", HashMap::from([("tool", true)]), false),
            (
                "alias denied",
                HashMap::from([("alias", false), ("tool", true)]),
                false,
            ),
            (
                "both allowed",
                HashMap::from([("alias", true), ("tool", true)]),
                true,
            ),
        ];

        for (case, tools, expected) in cases {
            let rules = PermissionRules {
                version: 1,
                overrides: HashMap::from([(
                    "server".to_string(),
                    tools
                        .into_iter()
                        .map(|(name, allowed)| (name.to_string(), allowed))
                        .collect(),
                )]),
            };

            assert_eq!(rules.allows("server", "alias", "tool"), expected, "{case}");
        }
    }

    #[test]
    fn permission_rules_allows_ignores_allows_on_other_servers() {
        let rules = PermissionRules {
            version: 1,
            overrides: HashMap::from([
                (
                    "alias-only".to_string(),
                    HashMap::from([("alias".to_string(), true)]),
                ),
                (
                    "both-allowed".to_string(),
                    HashMap::from([("alias".to_string(), true), ("tool".to_string(), true)]),
                ),
            ]),
        };

        assert!(!rules.allows("alias-only", "alias", "tool"));
        assert!(rules.allows("both-allowed", "alias", "tool"));
    }

    // regression for CAB-2541
    #[test]
    fn regression_same_tool_name_rules_are_scoped_per_server() {
        let state = PermissionState::Fresh {
            rules: PermissionRules {
                version: 1,
                overrides: HashMap::from([
                    (
                        "server-a".to_string(),
                        HashMap::from([("shared_tool".to_string(), true)]),
                    ),
                    (
                        "server-b".to_string(),
                        HashMap::from([("shared_tool".to_string(), false)]),
                    ),
                    (
                        "server-c".to_string(),
                        HashMap::from([("other_tool".to_string(), true)]),
                    ),
                ]),
            },
            fetched_at: Instant::now(),
        };
        let denied = Some(PermissionDenyReason::PermissionAbsent);

        assert_eq!(
            state.deny_reason("server-a", "shared_tool", "shared_tool"),
            None
        );
        for server in ["server-b", "server-c", "server-d"] {
            assert_eq!(
                state.deny_reason(server, "shared_tool", "shared_tool"),
                denied,
                "{server}"
            );
        }
    }

    #[test]
    fn policy_identity_permits_higher_version_for_same_tenant() {
        let next = PolicyIdentity {
            version: 3,
            ..ACCEPTED_POLICY
        };

        assert!(ACCEPTED_POLICY.permits(next));
    }

    #[test]
    fn policy_identity_permits_equal_version_for_same_tenant() {
        assert!(ACCEPTED_POLICY.permits(ACCEPTED_POLICY));
    }

    #[test]
    fn policy_identity_rejects_lower_version_for_same_tenant() {
        let next = PolicyIdentity {
            version: 1,
            ..ACCEPTED_POLICY
        };

        assert!(!ACCEPTED_POLICY.permits(next));
    }

    #[test]
    fn policy_identity_rejects_higher_version_for_different_tenant() {
        let next = PolicyIdentity {
            tenant_uuid: uuid::Uuid::from_u128(2),
            version: 3,
        };

        assert!(!ACCEPTED_POLICY.permits(next));
    }

    #[test]
    fn regression_base_url_trims_whitespace_and_trailing_slashes() {
        let client = Client::new();
        let ttl = Duration::from_secs(60);
        let expected = "http://cp.example.com";
        for base_url in [
            "http://cp.example.com/",
            " http://cp.example.com/ ",
            "\thttp://cp.example.com///\n",
        ] {
            let service = ToolPermissionService::new(client.clone(), base_url, ttl);
            assert_eq!(service.base_url, expected, "input: {base_url:?}");
        }
    }

    #[test]
    fn regression_base_url_normalizes_blank_values_to_empty() {
        let client = Client::new();
        let ttl = Duration::from_secs(60);
        for base_url in ["", " \t\n", "///", " /// "] {
            let service = ToolPermissionService::new(client.clone(), base_url, ttl);
            assert!(service.base_url.is_empty(), "input: {base_url:?}");
        }
    }

    #[test]
    fn regression_jittered_delay_stays_within_bounds() {
        let base = Duration::from_secs(10);
        let minimum = Duration::from_secs(9);

        assert_eq!(jittered(base, 0.1, 0.0), base);
        assert_eq!(jittered(base, 0.1, 1.0), minimum);
        assert_eq!(jittered(base, 0.1, 0.5), Duration::from_millis(9_500));
        for sample in [0.0, 0.25, 0.5, 0.75, 1.0] {
            assert!((minimum..=base).contains(&jittered(base, 0.1, sample)));
        }
    }

    #[test]
    fn regression_jittered_clamps_fraction_and_sample() {
        let base = Duration::from_secs(10);
        let minimum = Duration::from_secs(8);

        assert_eq!(jittered(base, 0.5, 1.0), minimum);
        assert_eq!(jittered(base, -0.5, 1.0), base);
        assert_eq!(jittered(base, 0.2, 2.0), minimum);
        assert_eq!(jittered(base, 0.2, -1.0), base);
        assert_eq!(jittered(base, f64::NAN, 1.0), base);
        assert_eq!(jittered(base, 0.2, f64::NAN), base);
    }

    #[test]
    fn regression_jittered_handles_zero_and_maximum_delay() {
        assert_eq!(jittered(Duration::ZERO, 0.2, 1.0), Duration::ZERO);
        assert_eq!(jittered(Duration::MAX, 0.0, 1.0), Duration::MAX);
        assert_eq!(jittered(Duration::MAX, 0.2, 0.0), Duration::MAX);
        assert_eq!(
            jittered(Duration::MAX, 0.2, 1.0),
            Duration::MAX - Duration::MAX / 5
        );
    }

    #[test]
    fn regression_jittered_rounds_the_reduction_down() {
        let base = Duration::from_nanos(8);

        assert_eq!(jittered(base, 0.1, 1.0), base);
        assert_eq!(jittered(base, 0.2, 1.0), Duration::from_nanos(7));
    }

    #[tokio::test]
    async fn regression_policy_refresher_loads_local_policy_and_releases_service() {
        let (_files, service) = local_policy_service(serde_json::json!([]));
        let service = Arc::new(service);
        assert_eq!(
            service.policy_readiness_failure(),
            Some("policy_not_loaded")
        );

        service.spawn_policy_refresher(vec!["tenant-a".into()]);
        tokio::time::timeout(Duration::from_secs(5), async {
            while service.policy_readiness_failure().is_some() {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .expect("the refresher must load the signed local policy");

        let weak = Arc::downgrade(&service);
        drop(service);
        assert!(weak.upgrade().is_none(), "idle worker retained the service");
    }

    #[tokio::test(start_paused = true)]
    async fn regression_policy_refresher_restarts_after_worker_exit() {
        let service = Arc::new(ToolPermissionService::new(
            Client::new(),
            "",
            Duration::from_secs(60),
        ));
        let (completed, mut refreshes) = tokio::sync::mpsc::unbounded_channel();
        service.supervise_policy_refresher(move |service| {
            let completed = completed.clone();
            async move {
                // Simulate a worker exiting after one refresh. Missing trust avoids HTTP.
                let service = service.upgrade().unwrap();
                service.refresh_policies(&["tenant-a".into()], 0.0).await;
                completed.send(()).unwrap();
            }
        });

        for _ in 0..2 {
            tokio::time::timeout(BOOT_RETRY_INTERVAL * 2, refreshes.recv())
                .await
                .expect("the supervisor must restart the worker")
                .expect("the worker must complete a refresh");
        }
    }

    #[tokio::test(start_paused = true)]
    async fn regression_policy_refresher_owns_restarted_worker_until_service_drop() {
        use std::sync::atomic::{AtomicBool, Ordering};

        let (_files, service) = local_policy_service(serde_json::json!([]));
        let service = Arc::new(service);
        let first = AtomicBool::new(true);
        let (loaded, mut loads) = tokio::sync::mpsc::channel(1);
        service.supervise_policy_refresher(move |service| {
            let exit_before_load = first.swap(false, Ordering::Relaxed);
            let loaded = loaded.clone();
            async move {
                if exit_before_load {
                    return;
                }
                let service = service.upgrade().unwrap();
                service.refresh_policies(&["tenant-a".into()], 0.0).await;
                drop(service);
                loaded.send(()).await.unwrap();
                // Keep the worker idle until cancelled, without retaining the service.
                loaded.closed().await;
            }
        });

        tokio::time::timeout(BOOT_RETRY_INTERVAL * 2, loads.recv())
            .await
            .expect("the replacement worker must refresh the policy")
            .expect("the supervisor stopped before refreshing");
        assert_eq!(service.policy_readiness_failure(), None);

        drop(service);
        assert!(tokio::time::timeout(BOOT_RETRY_INTERVAL, loads.recv())
            .await
            .expect("dropping the service must cancel the supervisor and its worker")
            .is_none());
    }

    #[tokio::test(start_paused = true)]
    async fn regression_policy_refresher_restarts_after_worker_panic() {
        let service = Arc::new(ToolPermissionService::new(
            Client::new(),
            "",
            Duration::from_secs(60),
        ));
        let (started, mut starts) = tokio::sync::mpsc::channel(1);
        service.supervise_policy_refresher(move |_| {
            let started = started.clone();
            async move {
                started.send(tokio::time::Instant::now()).await.unwrap();
                panic!("simulated policy refresher panic");
            }
        });

        tokio::time::timeout(BOOT_RETRY_INTERVAL * 2, async {
            let first = starts.recv().await.expect("worker must start");
            let second = starts
                .recv()
                .await
                .expect("worker must restart after panic");
            assert!(second.duration_since(first) >= BOOT_RETRY_INTERVAL);
        })
        .await
        .expect("supervisor must recover within two retry intervals");
    }

    #[tokio::test]
    async fn regression_policy_refresh_deadline_jitters_ttl_and_boot_retry() {
        for (ttl, expected_delay) in [
            (Duration::from_secs(1), Duration::from_millis(800)),
            (Duration::from_secs(60), Duration::from_secs(4)),
        ] {
            let svc = ToolPermissionService::new(Client::new(), "", ttl);
            let before = Instant::now();
            let deadline = svc.refresh_policies(&[], 1.0).await;
            let after = Instant::now();
            assert!((before + expected_delay..=after + expected_delay).contains(&deadline));
        }
    }

    /// Regression for CAB-2536: replicas that cannot reach the Control Plane
    /// must not all retry at the same instant. Different samples spread the
    /// boot retry over `[BOOT_RETRY_INTERVAL * 0.8, BOOT_RETRY_INTERVAL]`.
    #[tokio::test]
    async fn regression_replicas_spread_boot_retry_with_different_samples() {
        let svc = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60));
        let minimum = BOOT_RETRY_INTERVAL - BOOT_RETRY_INTERVAL / MAX_JITTER_DIVISOR;

        let mut delays = Vec::new();
        for sample in [0.0, 0.5, 1.0] {
            let before = Instant::now();
            let deadline = svc.refresh_policies(&[], sample).await;
            let after = Instant::now();
            assert!(deadline >= before + minimum, "sample {sample}");
            assert!(deadline <= after + BOOT_RETRY_INTERVAL, "sample {sample}");
            delays.push(deadline.saturating_duration_since(before));
        }

        // Without a loaded policy the retry interval applies, not the TTL.
        assert!(svc.policy_readiness_failure().is_some());
        // Full-jitter and no-jitter replicas are at least ~1s apart.
        assert!(delays[0] > delays[2] + Duration::from_millis(900));
        assert!(delays[0] > delays[1] && delays[1] > delays[2]);
    }

    #[tokio::test]
    async fn regression_jitter_spreads_refresh_deadlines_before_shared_cache_expiry() {
        let (_files, service) = local_policy_service(serde_json::json!([]));
        let tenants = ["tenant-a".to_owned()];
        service.load_policy(&tenants[0]).await.unwrap();
        let expiry = service.cache.get(&tenants[0]).unwrap().expires_at;

        // Hold the loaded policy and its expiry fixed across replica samples.
        let mut previous = service.refresh_policies(&tenants, 0.0).await;
        assert_eq!(previous, expiry);
        for (sample, seconds) in [(0.5, 54), (1.0, 48)] {
            let delay = Duration::from_secs(seconds);
            let before = Instant::now();
            let deadline = service.refresh_policies(&tenants, sample).await;
            let after = Instant::now();

            assert!((before + delay..=after + delay).contains(&deadline));
            assert!(deadline < previous);
            previous = deadline;
        }
        assert_eq!(service.cache.get(&tenants[0]).unwrap().expires_at, expiry);
    }

    #[tokio::test]
    async fn regression_policy_refresh_deadline_respects_cache_expiry() {
        let svc = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60))
            .with_trust_store(Some(test_trust_store()));
        let tenant_id = "tenant-a";
        let artifact = policy::artifact(tenant_id, serde_json::json!([]));
        let verified = svc.verify_artifact(tenant_id, &artifact).unwrap();
        let mut cached = svc.parse_and_accept_artifact(artifact, verified).unwrap();
        let expires_at = Instant::now() + Duration::from_secs(2);
        cached.expires_at = expires_at;
        svc.cache.insert(tenant_id.to_owned(), cached);

        for sample in [0.0, 0.5, 1.0] {
            let deadline = svc.refresh_policies(&[tenant_id.to_owned()], sample).await;
            assert_eq!(deadline, expires_at);
        }
    }

    pub(crate) async fn authenticated_service(
        server: &MockServer,
        ttl: Duration,
    ) -> ToolPermissionService {
        Mock::given(method("POST"))
            .and(path("/token"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "access_token": "fixture-service-access", "expires_in": 300
            })))
            .mount(server)
            .await;
        // Both endpoints use the same mock server. Reuse its connection so parallel
        // tests do not exhaust the file descriptor limit on macOS.
        let auth = service_client(server, service_key_path());
        ToolPermissionService::new(auth.http_client().clone(), &server.uri(), ttl)
            .with_auth(Arc::new(auth))
            .with_trust_store(Some(test_trust_store()))
    }

    /// Test signing key written once to a process-wide temporary directory.
    fn service_key_path() -> std::path::PathBuf {
        static KEY: std::sync::OnceLock<std::path::PathBuf> = std::sync::OnceLock::new();
        KEY.get_or_init(|| {
            let dir = tempfile::tempdir().unwrap().keep();
            let path = dir.join("service-key.pem");
            std::fs::write(&path, crate::auth::jwt::tests::test_signing_pem()).unwrap();
            path
        })
        .clone()
    }

    fn service_client(server: &MockServer, key_path: std::path::PathBuf) -> ToolProxyClient {
        ToolProxyClient::new(
            &server.uri(),
            Some(crate::control_plane::OidcConfig::new(
                format!("{}/token", server.uri()),
                "fixture-service".into(),
                crate::control_plane::ClientCredential::PrivateKeyJwt {
                    key_path,
                    key_id: None,
                },
            )),
        )
    }

    #[tokio::test]
    async fn permissions_require_private_key_jwt_service_identity() {
        let server = MockServer::start().await;
        Mock::given(method("POST"))
            .and(path("/token"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "access_token": "fixture-service-access", "expires_in": 300
            })))
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path_regex(r"/v1/tenants/.+/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "s1", "tool_name": "allowed_tool", "allowed": true}
            ])))
            .mount(&server)
            .await;
        let secret_client = ToolProxyClient::new(
            &server.uri(),
            Some(crate::control_plane::OidcConfig::new(
                format!("{}/token", server.uri()),
                "fixture-service".into(),
                crate::control_plane::ClientCredential::Secret("fixture-only".into()),
            )),
        );
        let svc = ToolPermissionService::new(Client::new(), &server.uri(), Duration::from_secs(60))
            .with_auth(Arc::new(secret_client))
            .with_trust_store(Some(test_trust_store()));
        assert!(!svc.is_tool_allowed("tenant1", S1, "allowed_tool").await);
        assert_eq!(svc.readiness_failure_reason(), Some("cp_unauthorized"));
        assert!(server.received_requests().await.unwrap().is_empty());

        let svc = authenticated_service(&server, Duration::from_secs(60)).await;
        assert!(svc.is_tool_allowed("tenant1", S1, "allowed_tool").await);
    }

    #[tokio::test]
    async fn permissions_default_to_deny_without_explicit_allow() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex(r"/v1/tenants/.+/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "s1", "tool_name": "allowed_tool", "allowed": true}
            ])))
            .mount(&server)
            .await;
        let svc = authenticated_service(&server, Duration::from_secs(60)).await;
        assert!(svc.is_tool_allowed("tenant1", S1, "allowed_tool").await);
        assert!(!svc.is_tool_allowed("tenant1", S1, "unlisted_tool").await);
    }

    pub(crate) fn test_trust_store() -> Arc<PolicyTrustStore> {
        static PATH: std::sync::OnceLock<std::path::PathBuf> = std::sync::OnceLock::new();
        let path = PATH.get_or_init(|| {
            let path = tempfile::tempdir().unwrap().keep().join("trust.json");
            std::fs::write(&path, VALID_JWKS).unwrap();
            path
        });
        PolicyTrustStore::open(path)
    }

    pub(crate) fn permissions_response(items: serde_json::Value) -> impl wiremock::Respond {
        move |request: &wiremock::Request| {
            let tenant = request.url.path().split('/').nth(3).unwrap();
            let entries: Vec<_> = items
                .as_array()
                .unwrap()
                .iter()
                .map(|item| {
                    serde_json::json!({"mcp_server": item["mcp_server_id"],
                    "tool": item["tool_name"], "allowed": item["allowed"]})
                })
                .collect();
            ResponseTemplate::new(200).set_body_raw(
                policy::artifact(tenant, serde_json::json!(entries)),
                "application/jose",
            )
        }
    }

    // regression for CAB-2227
    #[tokio::test]
    async fn test_no_permissions_denies() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([])))
            .mount(&server)
            .await;

        let svc = authenticated_service(&server, Duration::from_secs(60)).await;

        assert!(!svc.is_tool_allowed("tenant1", SRV1, "any_tool").await);
    }

    // regression for CAB-2227
    #[tokio::test]
    async fn test_tool_permissions_missing_tool_denies() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
            ])))
            .mount(&server)
            .await;

        let svc = authenticated_service(&server, Duration::from_secs(60)).await;

        assert!(!svc.is_tool_allowed("tenant1", SRV1, "unknown_tool").await);
    }

    // regression for CAB-2227
    #[tokio::test]
    async fn test_tool_permissions_cp_unreachable_denies() {
        let server = MockServer::start().await;
        let mut svc = authenticated_service(&server, Duration::from_secs(60)).await;
        svc.base_url = "http://127.0.0.1:1".to_string();
        assert!(!svc.is_tool_allowed("tenant1", SRV1, "any_tool").await);
        assert!(server
            .received_requests()
            .await
            .unwrap()
            .iter()
            .any(|request| request.url.path() == "/token"));
    }

    // regression for CAB-2227
    #[tokio::test]
    async fn test_tool_permissions_expired_cache_denies() {
        let server = MockServer::start().await;
        // Serve the cold fetch once; the post-expiry refetch finds no
        // matching mock (404) — i.e. CP no longer returns the permissions.
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
            ])))
            .up_to_n_times(1)
            .expect(1)
            .mount(&server)
            .await;

        let svc = authenticated_service(&server, Duration::from_millis(1)).await;

        // Cold fetch from a healthy CP populates the cache.
        assert!(svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
        tokio::time::sleep(Duration::from_millis(20)).await;

        // Cache expired AND the refetch fails: the gateway must stay
        // fail-closed and deny (Stale).
        assert!(!svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
    }

    // regression for CAB-2227
    #[tokio::test]
    async fn regression_tool_permissions_expired_cache_refetches_when_cp_reachable() {
        let server = MockServer::start().await;
        // CP stays healthy and keeps serving the same allow set across the
        // TTL boundary. Two fetches are expected: the cold one and the
        // post-expiry refetch.
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
            ])))
            .expect(2)
            .mount(&server)
            .await;

        let svc = authenticated_service(&server, Duration::from_millis(1)).await;

        // Cold fetch — allowed.
        assert!(svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
        tokio::time::sleep(Duration::from_millis(20)).await;

        // Cache expired but CP is reachable: an expired entry must trigger a
        // refetch, not a spurious deny. The legitimate call still succeeds.
        assert!(svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
    }

    #[tokio::test]
    async fn test_denied_tool() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "srv1", "tool_name": "blocked_tool", "allowed": false},
                {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
            ])))
            .mount(&server)
            .await;

        let svc = authenticated_service(&server, Duration::from_secs(60)).await;

        assert!(!svc.is_tool_allowed("tenant1", SRV1, "blocked_tool").await);
        assert!(svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
        assert!(!svc.is_tool_allowed("tenant1", SRV1, "unknown_tool").await);
    }

    #[tokio::test]
    async fn test_cache_hit() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "s1", "tool_name": "cached_tool", "allowed": false}
            ])))
            .expect(1) // Only one fetch, second call hits cache
            .mount(&server)
            .await;

        let svc = authenticated_service(&server, Duration::from_secs(60)).await;

        assert!(!svc.is_tool_allowed("tenant1", S1, "cached_tool").await);
        assert!(!svc.is_tool_allowed("tenant1", S1, "cached_tool").await);
    }

    // regression for CAB-2541
    #[tokio::test]
    async fn regression_fetched_policy_scopes_same_tool_name_per_server() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "server-b", "tool_name": "shared_tool", "allowed": false},
                {"mcp_server_id": "server-a", "tool_name": "shared_tool", "allowed": true},
                {"mcp_server_id": "server-c", "tool_name": "shared_tool", "allowed": true},
                {"mcp_server_id": "server-c", "tool_name": "other_tool", "allowed": true}
            ])))
            .expect(1)
            .mount(&server)
            .await;

        let svc = authenticated_service(&server, Duration::from_secs(60)).await;

        assert!(
            svc.is_tool_allowed("tenant1", Some("server-a"), "shared_tool")
                .await
        );
        assert_eq!(
            svc.check_tool_permission_decision(
                "tenant1",
                Some("server-b"),
                "shared_tool",
                "shared_tool"
            )
            .await,
            Some(PermissionDenyReason::PermissionAbsent)
        );
        assert!(
            svc.is_tool_allowed("tenant1", Some("server-c"), "shared_tool")
                .await
        );
        assert!(
            !svc.is_tool_allowed("tenant1", Some("server-a"), "other_tool")
                .await
        );
        assert!(
            !svc.is_tool_allowed("tenant1", Some("server-d"), "shared_tool")
                .await
        );
    }

    #[tokio::test]
    async fn regression_complete_signed_policy_keeps_server_decisions_independent() {
        let files = tempfile::tempdir().unwrap();
        let service = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60))
            .with_local_artifacts_dir(files.path())
            .with_trust_store(Some(test_trust_store()));
        let mut items = Vec::new();
        for index in 0..120 {
            items.push(serde_json::json!({"mcp_server": "first",
                "tool": format!("allowed_{index}"), "allowed": true}));
        }
        items.extend([
            serde_json::json!({"mcp_server": "first", "tool": "blocked", "allowed": true}),
            serde_json::json!({"mcp_server": "second", "tool": "blocked", "allowed": false}),
        ]);
        std::fs::write(
            files.path().join("tenant-a.jws"),
            policy::artifact("tenant-a", serde_json::json!(items)),
        )
        .unwrap();
        assert!(
            service
                .is_tool_allowed("tenant-a", Some("first"), "blocked")
                .await
        );
        assert!(
            !service
                .is_tool_allowed("tenant-a", Some("second"), "blocked")
                .await
        );
        for server_id in [None, Some(""), Some(" ")] {
            assert_eq!(
                service
                    .check_tool_permission_decision("tenant-a", server_id, "blocked", "blocked")
                    .await,
                Some(PermissionDenyReason::ServerIdNotConfigured)
            );
        }
        assert!(
            service
                .is_tool_allowed("tenant-a", Some("first"), "allowed_119")
                .await
        );
        assert!(
            !service
                .is_tool_allowed("tenant-a", Some("first"), "unlisted")
                .await
        );
    }

    #[tokio::test]
    async fn regression_invalid_or_absent_artifact_never_uses_unsigned_permissions() {
        let cases = [
            "missing",
            "unsigned",
            "expired",
            "no_expiry",
            "bad_signature",
            "wrong_tenant",
            "wrong_issuer",
            "wrong_audience",
            "missing_entries",
            "duplicate",
        ];
        for case in cases {
            let server = MockServer::start().await;
            let service = authenticated_service(&server, Duration::from_secs(60)).await;
            let entries =
                serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":true}]);
            let mut claims = policy::claims("tenant-a", entries.clone());
            match case {
                "expired" => {
                    claims["expires_at"] =
                        serde_json::json!((Utc::now() - chrono::Duration::seconds(1)).to_rfc3339())
                }
                "no_expiry" => {
                    claims.as_object_mut().unwrap().remove("expires_at");
                }
                "wrong_tenant" => claims["tenant_id"] = serde_json::json!("tenant-b"),
                "wrong_issuer" => claims["iss"] = serde_json::json!("other-issuer"),
                "wrong_audience" => claims["aud"] = serde_json::json!("other-audience"),
                "missing_entries" => {
                    claims.as_object_mut().unwrap().remove("permissions");
                }
                "duplicate" => claims["permissions"] = serde_json::json!([entries[0], entries[0]]),
                _ => {}
            }
            let mut artifact = policy::sign(&claims);
            if case == "bad_signature" {
                let start = artifact.rfind('.').unwrap() + 1;
                artifact.replace_range(
                    start..start + 1,
                    if &artifact[start..start + 1] == "A" {
                        "B"
                    } else {
                        "A"
                    },
                );
            }
            let response = match case {
                "missing" => ResponseTemplate::new(404),
                "unsigned" => ResponseTemplate::new(200).set_body_json(serde_json::json!({"items":[{"tool_name":"allowed", "mcp_server_id":"s1", "allowed":true}], "total":1})),
                _ => ResponseTemplate::new(200).set_body_raw(artifact, "application/jose"),
            };
            Mock::given(method("GET"))
                .and(path("/v1/tenants/tenant-a/tool-permissions"))
                .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({"items":[{"tool_name":"allowed", "mcp_server_id":"s1", "allowed":true}], "total":1})))
                .expect(0).mount(&server).await;
            Mock::given(method("GET"))
                .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
                .respond_with(response)
                .mount(&server)
                .await;
            assert!(
                !service.is_tool_allowed("tenant-a", S1, "allowed").await,
                "{case}"
            );
            assert_eq!(
                service.policy_readiness_failure(),
                Some("policy_not_loaded"),
                "{case}"
            );
        }
    }

    #[tokio::test]
    async fn regression_signed_expiry_still_denies_when_control_plane_cannot_renew() {
        let server = MockServer::start().await;
        let service = authenticated_service(&server, Duration::from_secs(60)).await;
        let mut claims = policy::claims(
            "tenant-a",
            serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":true}]),
        );
        claims["expires_at"] =
            serde_json::json!((Utc::now() + chrono::Duration::seconds(2)).to_rfc3339());
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .respond_with(
                ResponseTemplate::new(200).set_body_raw(policy::sign(&claims), "application/jose"),
            )
            .mount(&server)
            .await;
        serve_tenant_policy(&server, "tenant-b", ok_tool_policy()).await;
        let tenants = ["tenant-a".to_owned(), "tenant-b".to_owned()];
        service.refresh_policies(&tenants, 0.0).await;
        assert!(service.is_tool_allowed("tenant-a", S1, "allowed").await);
        assert_eq!(service.policy_readiness_failure(), None);

        tokio::time::sleep(Duration::from_millis(2050)).await;
        service.cache.invalidate("tenant-b");
        service.load_policy("tenant-b").await.unwrap();
        assert_eq!(service.policy_readiness_failure(), Some("policy_stale"));
        assert!(!service.is_tool_allowed("tenant-a", S1, "allowed").await);
        assert!(encode_policy_metrics(&service)
            .lines()
            .any(|line| line == r#"stoa_tool_policy_readiness{reason="policy_stale"} 1"#));
    }

    #[tokio::test]
    async fn regression_refresher_renews_before_signed_expiry() {
        use wiremock::matchers::query_param;
        let server = MockServer::start().await;
        let service = Arc::new(authenticated_service(&server, Duration::from_secs(60)).await);
        let entries = serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":true}]);
        let mut claims = policy::claims("tenant-a", entries.clone());
        claims["expires_at"] =
            serde_json::json!((Utc::now() + chrono::Duration::seconds(31)).to_rfc3339());
        let original_expiry =
            chrono::DateTime::parse_from_rfc3339(claims["expires_at"].as_str().unwrap())
                .unwrap()
                .with_timezone(&Utc);
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .respond_with(
                ResponseTemplate::new(200).set_body_raw(policy::sign(&claims), "application/jose"),
            )
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .and(query_param("reissue", "true"))
            .respond_with(move |_: &wiremock::Request| {
                ResponseTemplate::new(200).set_body_raw(
                    policy::artifact("tenant-a", entries.clone()),
                    "application/jose",
                )
            })
            .with_priority(1)
            .expect(1)
            .mount(&server)
            .await;
        service.load_policy("tenant-a").await.unwrap();
        service.spawn_policy_refresher(vec!["tenant-a".into()]);
        tokio::time::timeout(Duration::from_secs(3), async {
            loop {
                assert_eq!(service.policy_readiness_failure(), None);
                let verified = {
                    let readiness = service.readiness.lock();
                    let loaded = readiness.boot["tenant-a"].as_ref().unwrap();
                    service
                        .verify_artifact("tenant-a", &loaded.artifact)
                        .unwrap()
                };
                if verified.expires_at > original_expiry {
                    break;
                }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .expect("renew while the original policy is still valid");
        assert!(service.is_tool_allowed("tenant-a", S1, "allowed").await);
        assert_eq!(service.policy_readiness_failure(), None);
    }

    #[tokio::test]
    async fn regression_near_expiry_on_cold_load_requests_reissue() {
        use wiremock::matchers::query_param;
        let server = MockServer::start().await;
        let service = authenticated_service(&server, Duration::from_secs(60)).await;
        let mut claims = policy::claims(
            "tenant-a",
            serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":true}]),
        );
        claims["expires_at"] =
            serde_json::json!((Utc::now() + chrono::Duration::seconds(2)).to_rfc3339());
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .respond_with(
                ResponseTemplate::new(200).set_body_raw(policy::sign(&claims), "application/jose"),
            )
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .and(query_param("reissue", "true"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id":"s1", "tool_name":"allowed", "allowed":true}])))
            .with_priority(1)
            .expect(1)
            .mount(&server)
            .await;
        service.load_policy("tenant-a").await.unwrap();
        tokio::time::sleep(Duration::from_millis(2050)).await;
        assert_eq!(service.policy_readiness_failure(), None);
        assert!(service.is_tool_allowed("tenant-a", S1, "allowed").await);
    }

    async fn assert_policies_from_two_replicas(newer_version: bool) {
        use wiremock::matchers::query_param;

        let replica_a = MockServer::start().await;
        let replica_b = MockServer::start().await;
        let mut service = authenticated_service(&replica_b, Duration::from_secs(60)).await;
        let now = Utc::now();
        for (replica, age, version) in [
            (&replica_a, 60, if newer_version { 3 } else { 2 }),
            (&replica_b, 30, 2),
        ] {
            let mut claims = policy::claims(
                "tenant-a",
                serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":true}]),
            );
            let issued_at = now - chrono::Duration::seconds(age);
            claims["version"] = serde_json::json!(version);
            claims["issued_at"] = serde_json::json!(issued_at.to_rfc3339());
            claims["expires_at"] =
                serde_json::json!((issued_at + chrono::Duration::seconds(900)).to_rfc3339());
            Mock::given(method("GET"))
                .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
                .and(query_param("reissue", "false"))
                .respond_with(
                    ResponseTemplate::new(200)
                        .set_body_raw(policy::sign(&claims), "application/jose"),
                )
                .expect(if newer_version { 1 } else { 2 })
                .mount(replica)
                .await;
        }
        let replicas = if newer_version {
            vec![&replica_b, &replica_a]
        } else {
            vec![&replica_b, &replica_a, &replica_b, &replica_a]
        };
        for replica in replicas {
            // Route cache misses to each replica while retaining the gateway's
            // accepted identity and version, as with a load-balanced CP URL.
            service.base_url = replica.uri();
            service.cache.invalidate(&"tenant-a".to_owned());
            service
                .load_policy("tenant-a")
                .await
                .expect("valid policies from either replica must load");
            assert!(service.is_tool_allowed("tenant-a", S1, "allowed").await);
            assert!(!service.is_tool_allowed("tenant-a", S1, "unlisted").await);
            assert_eq!(service.policy_readiness_failure(), None);
        }
        replica_a.verify().await;
        replica_b.verify().await;
    }

    #[tokio::test]
    async fn regression_two_replicas_accept_same_version_with_earlier_issuance() {
        assert_policies_from_two_replicas(false).await;
    }

    #[tokio::test]
    async fn regression_two_replicas_accept_newer_version_with_earlier_issuance() {
        assert_policies_from_two_replicas(true).await;
    }

    #[tokio::test]
    async fn regression_policy_rollback_and_tenant_replacement_are_refused() {
        for case in ["version", "tenant_uuid"] {
            let server = MockServer::start().await;
            let service = authenticated_service(&server, Duration::from_secs(60)).await;
            let mut claims = policy::claims(
                "tenant-a",
                serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":false}]),
            );
            claims["version"] = serde_json::json!(2);
            Mock::given(method("GET"))
                .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
                .respond_with(
                    ResponseTemplate::new(200)
                        .set_body_raw(policy::sign(&claims), "application/jose"),
                )
                .up_to_n_times(1)
                .with_priority(1)
                .expect(1)
                .mount(&server)
                .await;
            assert!(!service.is_tool_allowed("tenant-a", S1, "allowed").await);
            assert_eq!(service.policy_readiness_failure(), None);
            service.cache.invalidate(&"tenant-a".to_owned());
            claims["permissions"][0]["allowed"] = serde_json::json!(true);
            match case {
                "version" => claims["version"] = serde_json::json!(1),
                _ => {
                    claims["tenant_uuid"] =
                        serde_json::json!("11111111-1111-4111-8111-111111111111")
                }
            }
            Mock::given(method("GET"))
                .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
                .respond_with(
                    ResponseTemplate::new(200)
                        .set_body_raw(policy::sign(&claims), "application/jose"),
                )
                .mount(&server)
                .await;
            assert!(
                !service.is_tool_allowed("tenant-a", S1, "allowed").await,
                "{case}"
            );
        }
    }

    #[tokio::test]
    async fn regression_policy_metadata_and_size_are_bounded() {
        for case in [
            "version",
            "issued_at",
            "future_issued_at",
            "validity",
            "size",
        ] {
            let server = MockServer::start().await;
            let service = authenticated_service(&server, Duration::from_secs(60)).await;
            let mut claims = policy::claims(
                "tenant-a",
                serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":true}]),
            );
            match case {
                "version" => claims["version"] = serde_json::json!(0),
                "issued_at" => {
                    claims.as_object_mut().unwrap().remove("issued_at");
                }
                "future_issued_at" => {
                    claims["issued_at"] =
                        serde_json::json!((Utc::now() + chrono::Duration::minutes(5)).to_rfc3339())
                }
                "validity" => {
                    claims["expires_at"] =
                        serde_json::json!((Utc::now() + chrono::Duration::hours(2)).to_rfc3339())
                }
                // A valid signature and entry, but an oversized signed payload.
                _ => claims["padding"] = serde_json::json!("x".repeat(1024 * 1024)),
            }
            Mock::given(method("GET"))
                .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
                .respond_with(
                    ResponseTemplate::new(200)
                        .set_body_raw(policy::sign(&claims), "application/jose"),
                )
                .mount(&server)
                .await;
            assert!(
                !service.is_tool_allowed("tenant-a", S1, "allowed").await,
                "{case}"
            );
        }
    }

    #[tokio::test]
    async fn regression_chunked_policy_body_stops_at_size_limit() {
        use futures::StreamExt;
        let server = MockServer::start().await;
        let mut service = authenticated_service(&server, Duration::from_secs(60)).await;
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        service.base_url = format!("http://{}", listener.local_addr().unwrap());
        let app = axum::Router::new().route(
            "/v1/tenants/tenant-a/tool-permissions/artifact",
            axum::routing::get(|| async {
                let body = futures::stream::iter([Ok::<_, std::io::Error>(
                    axum::body::Bytes::from(vec![b'x'; 1024 * 1024 + 1]),
                )])
                .chain(futures::stream::pending());
                axum::response::Response::new(axum::body::Body::from_stream(body))
            }),
        );
        let task = tokio::spawn(async move {
            axum::serve(listener, app).await.unwrap();
        });
        let result = tokio::time::timeout(
            Duration::from_secs(2),
            service.is_tool_allowed("tenant-a", S1, "allowed"),
        )
        .await;
        task.abort();
        assert!(!result.expect("stop reading oversized chunked bodies without waiting for EOF"));
        assert_eq!(
            service.readiness_failure_reason(),
            Some("policy_artifact_invalid")
        );
    }

    #[tokio::test]
    async fn regression_unconfigured_trust_denies_load_and_calls_without_network() {
        let server = MockServer::start().await;
        let service = authenticated_service(&server, Duration::from_secs(60))
            .await
            .with_trust_store(None);
        assert_eq!(
            service.load_policy("tenant-a").await,
            Err(PermissionDenyReason::TrustSetNotLoaded)
        );
        assert!(!service.is_tool_allowed("tenant-a", S1, "allowed").await);
        assert_eq!(
            service.policy_readiness_failure(),
            Some("trust_set_not_loaded")
        );
        assert!(encode_policy_metrics(&service).lines().any(|line| {
            line == r#"stoa_tool_policy_refresh_failures_total{reason="trust_set_not_loaded"} 1"#
        }));
        assert!(server.received_requests().await.unwrap().is_empty());
    }

    #[tokio::test]
    async fn regression_cached_policy_is_reverified_after_explicit_trust_reload() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("trust.json");
        std::fs::write(&path, VALID_JWKS).unwrap();
        let trust = PolicyTrustStore::open(&path);
        std::fs::write(
            dir.path().join("tenant-a.jws"),
            policy::artifact(
                "tenant-a",
                serde_json::json!([{"mcp_server":"s1", "tool":"allowed", "allowed":true}]),
            ),
        )
        .unwrap();
        let service = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60))
            .with_local_artifacts_dir(dir.path())
            .with_trust_store(Some(trust.clone()));
        assert!(service.is_tool_allowed("tenant-a", S1, "allowed").await);
        std::fs::write(
            &path,
            VALID_JWKS.replace("cp-policy-202611-1", "cp-policy-202611-2"),
        )
        .unwrap();
        trust.reload().unwrap();
        let warnings = capture_policy_warnings(|| {
            for _ in 0..2 {
                let metrics = encode_policy_metrics(&service);
                assert!(metrics
                    .lines()
                    .any(|line| line == r#"stoa_tool_policy_readiness{reason="policy_stale"} 1"#));
                assert!(metrics.lines().any(|line| {
                    line == r#"stoa_tool_policy_refresh_failures_total{reason="policy_artifact_invalid"} 0"#
                }));
            }
        });
        assert_eq!(warnings.len(), 1);
        assert_eq!(
            warnings[0]["fields"]["message"],
            "Signed tool policy refused"
        );
        assert_eq!(warnings[0]["fields"]["tenant_id"], "tenant-a");
        assert!(!service.is_tool_allowed("tenant-a", S1, "allowed").await);
    }

    #[tokio::test]
    async fn permissions_401_refreshes_service_token_once() {
        use wiremock::matchers::header;
        let server = MockServer::start().await;
        let service = authenticated_service(&server, Duration::from_secs(60)).await;
        Mock::given(method("POST"))
            .and(path("/token"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "access_token": "rejected-service-token", "expires_in": 300
            })))
            .with_priority(1)
            .up_to_n_times(1)
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .and(header("Authorization", "Bearer rejected-service-token"))
            .respond_with(ResponseTemplate::new(401))
            .expect(1)
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .and(header("Authorization", "Bearer fixture-service-access"))
            .respond_with(permissions_response(serde_json::json!([{
                "mcp_server_id": "fixture", "tool_name": "allowed", "allowed": true
            }])))
            .expect(1)
            .mount(&server)
            .await;
        assert!(
            service
                .is_tool_allowed("tenant-a", Some("fixture"), "allowed")
                .await
        );
        let requests = server.received_requests().await.unwrap();
        assert_eq!(
            requests.iter().filter(|r| r.url.path() == "/token").count(),
            2
        );
        assert!(requests
            .iter()
            .filter(|r| r.url.path().ends_with("/tool-permissions/artifact"))
            .all(|r| r.headers.contains_key("Authorization")));
    }

    /// One-key trust set built from the published RFC 8032 §7.1 public key.
    pub(crate) const VALID_JWKS: &str = policy::JWKS;

    #[tokio::test]
    async fn trust_set_not_loaded_denies_before_contacting_cp() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
            ])))
            .mount(&server)
            .await;
        let dir = tempfile::tempdir().unwrap();
        let trust = PolicyTrustStore::open(dir.path().join("trust.json"));
        let svc = authenticated_service(&server, Duration::from_secs(60))
            .await
            .with_trust_store(Some(trust.clone()));
        assert_eq!(svc.readiness_failure_reason(), Some("trust_set_not_loaded"));
        assert!(!svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
        assert!(server.received_requests().await.unwrap().is_empty());

        std::fs::write(dir.path().join("trust.json"), VALID_JWKS).unwrap();
        assert_eq!(trust.reload(), Ok(1));
        assert_eq!(svc.readiness_failure_reason(), None);
        assert!(svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
    }

    #[tokio::test]
    async fn permissions_403_is_final() {
        let server = MockServer::start().await;
        let service = authenticated_service(&server, Duration::from_secs(60)).await;
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .respond_with(ResponseTemplate::new(403))
            .expect(1)
            .mount(&server)
            .await;
        assert!(!service.is_tool_allowed("tenant-a", S1, "allowed").await);
        assert_eq!(service.readiness_failure_reason(), Some("cp_unauthorized"));
        assert_eq!(
            server
                .received_requests()
                .await
                .unwrap()
                .iter()
                .filter(|r| r.url.path() == "/token")
                .count(),
            1
        );
    }

    #[tokio::test]
    async fn regression_alias_allow_does_not_widen_canonical_deny() {
        // The requested name is an allowed alias; the canonical tool it
        // resolves to is denied or unlisted. The call must be denied.
        for canonical in [
            Some(
                serde_json::json!({"mcp_server_id": "s1", "tool_name": "new_tool", "allowed": false}),
            ),
            None,
        ] {
            let server = MockServer::start().await;
            let mut items = vec![serde_json::json!(
                {"mcp_server_id": "s1", "tool_name": "old_tool", "allowed": true}
            )];
            items.extend(canonical);
            Mock::given(method("GET"))
                .and(path_regex(r"/v1/tenants/.+/tool-permissions/artifact"))
                .respond_with(permissions_response(serde_json::Value::Array(items)))
                .mount(&server)
                .await;
            let svc = authenticated_service(&server, Duration::from_secs(60)).await;
            assert!(
                !svc.is_tool_call_allowed("tenant1", S1, "old_tool", "new_tool")
                    .await
            );
            assert_eq!(
                svc.check_tool_permission_decision("tenant1", S1, "old_tool", "new_tool")
                    .await,
                Some(PermissionDenyReason::PermissionAbsent)
            );
            assert!(svc.is_tool_allowed("tenant1", S1, "old_tool").await);
        }
    }

    #[tokio::test]
    async fn regression_alias_explicit_deny_wins_over_canonical_allow() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex(r"/v1/tenants/.+/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "s1", "tool_name": "old_tool", "allowed": false},
                {"mcp_server_id": "s1", "tool_name": "new_tool", "allowed": true}
            ])))
            .mount(&server)
            .await;
        let svc = authenticated_service(&server, Duration::from_secs(60)).await;
        assert!(
            !svc.is_tool_call_allowed("tenant1", S1, "old_tool", "new_tool")
                .await
        );
        assert_eq!(
            svc.check_tool_permission_decision("tenant1", S1, "old_tool", "new_tool")
                .await,
            Some(PermissionDenyReason::PermissionAbsent)
        );
        // The canonical name keeps working under its own allow.
        assert!(
            svc.is_tool_call_allowed("tenant1", S1, "new_tool", "new_tool")
                .await
        );
        assert!(svc.is_tool_allowed("tenant1", S1, "new_tool").await);
    }

    /// Serve `reply` to exactly one `GET /v1/tenants/*/tool-permissions/artifact` request.
    pub(crate) async fn serve_policy_once(
        server: &MockServer,
        reply: impl wiremock::Respond + 'static,
    ) {
        Mock::given(method("GET"))
            .and(path_regex("/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(reply)
            .up_to_n_times(1)
            .mount(server)
            .await;
    }

    /// Complete policy whose only explicit allow is `ok_tool`.
    pub(crate) fn ok_tool_policy() -> impl wiremock::Respond {
        permissions_response(serde_json::json!([
            {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
        ]))
    }

    #[tokio::test]
    async fn regression_startup_without_control_plane_denies_and_blocks_readiness() {
        let server = MockServer::start().await;
        let mut svc = authenticated_service(&server, Duration::from_secs(60)).await;
        svc.base_url = "http://127.0.0.1:1".to_string();
        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));
        assert_eq!(
            svc.load_policy("tenant1").await,
            Err(PermissionDenyReason::CpUnreachable)
        );
        assert!(!svc.is_tool_allowed("tenant1", SRV1, "any_tool").await);
        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));
    }

    #[tokio::test]
    async fn regression_first_policy_load_failure_then_success_opens_readiness() {
        let server = MockServer::start().await;
        serve_policy_once(&server, ResponseTemplate::new(503)).await;
        serve_policy_once(&server, ok_tool_policy()).await;
        let svc = authenticated_service(&server, Duration::from_secs(60)).await;

        assert_eq!(
            svc.load_policy("tenant1").await,
            Err(PermissionDenyReason::CpUnreachable)
        );
        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));

        assert_eq!(svc.load_policy("tenant1").await, Ok(()));
        assert_eq!(svc.policy_readiness_failure(), None);
        assert!(svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
        assert!(!svc.is_tool_allowed("tenant1", SRV1, "other_tool").await);
    }

    fn encode_policy_metrics(service: &ToolPermissionService) -> String {
        use prometheus::Encoder;

        let mut output = Vec::new();
        prometheus::TextEncoder::new()
            .encode(&service.collect_policy_metrics(&[]), &mut output)
            .unwrap();
        String::from_utf8(output).unwrap()
    }

    fn capture_policy_warnings(action: impl FnOnce()) -> Vec<serde_json::Value> {
        let logs = crate::control_plane::tool_proxy::tests::LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .json()
            .with_max_level(tracing::Level::WARN)
            .with_writer(logs.clone())
            .finish();
        tracing::subscriber::with_default(subscriber, action);
        let output = logs.0.lock();
        std::str::from_utf8(&output)
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .filter(|event: &serde_json::Value| event["level"] == "WARN")
            .collect()
    }

    #[test]
    fn regression_policy_load_warnings_are_rate_limited_by_reason() {
        let svc = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60));
        let warnings = capture_policy_warnings(|| {
            svc.record_policy_load_failure("tenant-a", PermissionDenyReason::CpUnreachable);
            svc.clone()
                .record_policy_load_failure("tenant-b", PermissionDenyReason::CpUnreachable);
            svc.record_policy_load_failure("tenant-c", PermissionDenyReason::CpUnreachable);
            svc.record_policy_load_failure("tenant-b", PermissionDenyReason::TrustSetNotLoaded);
        });
        assert_eq!(warnings.len(), 2);
        assert_eq!(warnings[0]["fields"]["reason"], "cp_unreachable");
        assert_eq!(warnings[0]["fields"]["suppressed_failures"], 0);
        assert_eq!(warnings[1]["fields"]["reason"], "trust_set_not_loaded");
        assert_eq!(warnings[1]["fields"]["suppressed_failures"], 0);

        let cause = PolicyWarningCause::LoadFailure(PermissionDenyReason::CpUnreachable);
        for expected in [2, 0] {
            svc.warning_windows
                .lock()
                .get_mut(&cause)
                .unwrap()
                .next_warning = Instant::now();
            let warnings = capture_policy_warnings(|| {
                svc.record_policy_load_failure("tenant-a", PermissionDenyReason::CpUnreachable);
            });
            assert_eq!(warnings.len(), 1);
            assert_eq!(warnings[0]["fields"]["suppressed_failures"], expected);
        }
        assert!(encode_policy_metrics(&svc).lines().any(|line| {
            line == r#"stoa_tool_policy_refresh_failures_total{reason="cp_unreachable"} 5"#
        }));
    }

    const CP_UNREACHABLE_WARNING: PolicyWarningCause =
        PolicyWarningCause::LoadFailure(PermissionDenyReason::CpUnreachable);

    #[test]
    fn policy_warning_window_rearms_after_reporting_suppressed_failures() {
        let svc = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60));
        svc.warning_windows.lock().insert(
            CP_UNREACHABLE_WARNING,
            PolicyWarningWindow {
                next_warning: Instant::now(),
                suppressed_failures: 2,
            },
        );

        assert_eq!(
            svc.take_suppressed_failures(CP_UNREACHABLE_WARNING),
            Some(2)
        );
        assert_eq!(svc.take_suppressed_failures(CP_UNREACHABLE_WARNING), None);
        assert_eq!(
            svc.warning_windows.lock()[&CP_UNREACHABLE_WARNING].suppressed_failures,
            1
        );
    }

    #[test]
    fn policy_warning_window_saturates_suppressed_failures() {
        let svc = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60));
        svc.warning_windows.lock().insert(
            CP_UNREACHABLE_WARNING,
            PolicyWarningWindow {
                next_warning: Instant::now() + POLICY_WARN_INTERVAL,
                suppressed_failures: u64::MAX,
            },
        );

        assert_eq!(svc.take_suppressed_failures(CP_UNREACHABLE_WARNING), None);
        assert_eq!(
            svc.warning_windows.lock()[&CP_UNREACHABLE_WARNING].suppressed_failures,
            u64::MAX
        );
    }

    #[test]
    fn regression_artifact_refusals_warn_once_per_verification_cause() {
        let svc = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60))
            .with_trust_store(Some(test_trust_store()));
        let artifact = policy::artifact("tenant-a", serde_json::json!([]));
        let warnings = capture_policy_warnings(|| {
            for (tenant, artifact) in [
                ("tenant-a", "not-a-jws"),
                ("tenant-b", "not-a-jws"),
                ("tenant-b", artifact.as_str()),
            ] {
                assert_eq!(
                    svc.verify_artifact(tenant, artifact).unwrap_err(),
                    PermissionDenyReason::PolicyArtifactInvalid
                );
            }
        });
        assert_eq!(warnings.len(), 2);
        for warning in &warnings {
            assert_eq!(warning["fields"]["message"], "Signed tool policy refused");
        }
        assert_eq!(warnings[0]["fields"]["tenant_id"], "tenant-a");
        assert_eq!(warnings[1]["fields"]["tenant_id"], "tenant-b");
        assert_ne!(
            warnings[0]["fields"]["reason"],
            warnings[1]["fields"]["reason"]
        );
    }

    #[tokio::test]
    async fn regression_stale_policy_denies_and_blocks_readiness() {
        let server = MockServer::start().await;
        serve_policy_once(&server, ok_tool_policy()).await;
        let mut svc = authenticated_service(&server, Duration::from_millis(1)).await;

        assert_eq!(svc.load_policy("tenant1").await, Ok(()));
        assert_eq!(svc.policy_readiness_failure(), None);
        // Tighten after the freshness assertion to avoid a 1 ms race after loading.
        svc.max_policy_age = Duration::from_millis(1);
        tokio::time::sleep(Duration::from_millis(20)).await;

        // Past the cap and no longer served: readiness fails and the call is denied as stale.
        assert!(encode_policy_metrics(&svc)
            .lines()
            .any(|line| line == r#"stoa_tool_policy_readiness{reason="policy_stale"} 1"#));
        assert_eq!(svc.policy_readiness_failure(), Some("policy_stale"));
        assert!(!svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
        assert_eq!(
            svc.readiness_failure_reason(),
            Some("permission_cache_expired")
        );
    }

    #[tokio::test]
    async fn regression_startup_refresher_loads_policy_before_first_call() {
        let server = MockServer::start().await;
        serve_policy_once(&server, ok_tool_policy()).await;
        let svc = Arc::new(authenticated_service(&server, Duration::from_secs(60)).await);
        svc.spawn_policy_refresher(vec!["tenant1".into()]);
        tokio::time::timeout(Duration::from_secs(5), async {
            while svc.policy_readiness_failure().is_some() {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .expect("startup loader must load the policy");
        // The first call is served from the warmed cache: still one fetch.
        assert!(svc.is_tool_allowed("tenant1", SRV1, "ok_tool").await);
    }

    #[test]
    fn regression_cache_ttl_is_capped_at_hard_limit() {
        let svc = ToolPermissionService::new(Client::new(), "http://cp", MAX_POLICY_AGE * 2);
        assert_eq!(svc.cache_ttl, MAX_POLICY_AGE);
    }

    #[tokio::test]
    async fn regression_blank_tenant_denies_without_reading_an_allow() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path_regex(r"/v1/tenants/.*/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
            ])))
            .mount(&server)
            .await;
        let svc = authenticated_service(&server, Duration::from_secs(60)).await;
        assert!(!svc.is_tool_allowed("", SRV1, "ok_tool").await);
        assert!(!svc.is_tool_allowed("   ", SRV1, "ok_tool").await);
        assert!(
            server.received_requests().await.unwrap().is_empty(),
            "a blank tenant must not be authorized from a Control Plane allow"
        );
    }

    #[tokio::test]
    async fn regression_tenant_cache_does_not_authorize_another_tenant() {
        let server = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-a/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([
                {"mcp_server_id": "srv1", "tool_name": "ok_tool", "allowed": true}
            ])))
            .expect(1)
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/v1/tenants/tenant-b/tool-permissions/artifact"))
            .respond_with(permissions_response(serde_json::json!([])))
            .expect(1)
            .mount(&server)
            .await;
        let svc = authenticated_service(&server, Duration::from_secs(60)).await;
        assert!(svc.is_tool_allowed("tenant-a", SRV1, "ok_tool").await);
        assert!(svc.is_tool_allowed("tenant-a", SRV1, "ok_tool").await);
        assert!(!svc.is_tool_allowed("tenant-b", SRV1, "ok_tool").await);
        assert!(!svc.is_tool_allowed("tenant-b", SRV1, "ok_tool").await);
    }

    #[tokio::test]
    async fn local_signed_artifact_loads_without_control_plane_and_enforces_signature() {
        let dir = tempfile::tempdir().unwrap();
        let artifacts_dir = dir.path().join("policies");
        std::fs::create_dir_all(&artifacts_dir).unwrap();
        let signed = policy::artifact(
            "tenant-local",
            serde_json::json!([
                {"mcp_server": "srv1", "tool": "ok_tool", "allowed": true}
            ]),
        );
        std::fs::write(
            artifacts_dir.join("tenant-tampered.jws"),
            format!("{signed}x"),
        )
        .unwrap();

        let svc = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60))
            .with_local_artifacts_dir(&artifacts_dir)
            .with_trust_store(Some(test_trust_store()));

        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));
        assert_eq!(
            svc.load_policy("tenant-local").await,
            Err(PermissionDenyReason::PermissionAbsent)
        );
        let metrics = encode_policy_metrics(&svc);
        assert!(metrics
            .lines()
            .any(|line| { line == r#"stoa_tool_policy_readiness{reason="policy_not_loaded"} 1"# }));
        let failed_load =
            r#"stoa_tool_policy_refresh_failures_total{reason="permission_absent"} 1"#;
        assert!(metrics.lines().any(|line| line == failed_load));

        let artifact_path = artifacts_dir.join("tenant-local.jws");
        std::fs::write(&artifact_path, &signed).unwrap();
        svc.load_policy("tenant-local")
            .await
            .expect("valid local signed artifact must load");
        let metrics = encode_policy_metrics(&svc);
        assert!(metrics
            .lines()
            .any(|line| line == r#"stoa_tool_policy_readiness{reason="ok"} 1"#));
        assert!(metrics
            .lines()
            .any(|line| { line == r#"stoa_tool_policy_readiness{reason="policy_not_loaded"} 0"# }));
        assert!(metrics.lines().any(|line| line == failed_load));

        assert_eq!(svc.policy_readiness_failure(), None);
        assert!(svc.is_tool_allowed("tenant-local", SRV1, "ok_tool").await);
        assert!(
            !svc.is_tool_allowed("tenant-local", SRV1, "other_tool")
                .await
        );

        let mut cached = svc.cache.get("tenant-local").unwrap();
        cached.expires_at = Instant::now();
        svc.cache.insert("tenant-local".to_owned(), cached);
        std::fs::remove_file(artifact_path).unwrap();
        assert_eq!(
            svc.check_tool_permission_decision("tenant-local", SRV1, "ok_tool", "ok_tool")
                .await,
            Some(PermissionDenyReason::PermissionCacheExpired)
        );
        assert!(encode_policy_metrics(&svc).lines().any(|line| {
            line == r#"stoa_tool_policy_refresh_failures_total{reason="permission_absent"} 2"#
        }));

        assert!(
            !svc.is_tool_allowed("tenant-tampered", SRV1, "ok_tool")
                .await
        );
        assert!(
            !svc.is_tool_allowed("../tenant-local", SRV1, "ok_tool")
                .await
        );
    }

    /// Service reading one local signed artifact for `tenant-a`, with no Control Plane.
    fn local_policy_service(
        items: serde_json::Value,
    ) -> (tempfile::TempDir, ToolPermissionService) {
        let files = tempfile::tempdir().unwrap();
        std::fs::write(
            files.path().join("tenant-a.jws"),
            policy::artifact("tenant-a", items),
        )
        .unwrap();
        let service = ToolPermissionService::new(Client::new(), "", Duration::from_secs(60))
            .with_local_artifacts_dir(files.path())
            .with_trust_store(Some(test_trust_store()));
        (files, service)
    }

    async fn local_decision(
        service: &ToolPermissionService,
        server_id: &str,
        requested: &str,
        canonical: &str,
    ) -> Option<PermissionDenyReason> {
        service
            .check_tool_permission_decision("tenant-a", Some(server_id), requested, canonical)
            .await
    }

    #[tokio::test]
    async fn regression_tool_allow_on_one_server_never_applies_to_another() {
        let (_files, service) = local_policy_service(serde_json::json!([
            {"mcp_server": "first", "tool": "query", "allowed": true},
            {"mcp_server": "second", "tool": "other", "allowed": true}
        ]));
        assert_eq!(
            local_decision(&service, "first", "query", "query").await,
            None
        );
        // "second" has rules but no entry for this tool; "third" has no rules at all.
        for server_id in ["second", "third"] {
            assert_eq!(
                local_decision(&service, server_id, "query", "query").await,
                Some(PermissionDenyReason::PermissionAbsent),
                "server {server_id}"
            );
        }
    }

    #[tokio::test]
    async fn regression_alias_needs_its_own_allow_on_the_same_server() {
        let (_files, service) = local_policy_service(serde_json::json!([
            {"mcp_server": "first", "tool": "new_tool", "allowed": true},
            {"mcp_server": "second", "tool": "old_tool", "allowed": true}
        ]));
        // On "first" the canonical name is allowed but the alias is unlisted.
        // On "second" the alias is allowed but the canonical name is unlisted;
        // the canonical allow on "first" must not carry over.
        for server_id in ["first", "second"] {
            assert_eq!(
                local_decision(&service, server_id, "old_tool", "new_tool").await,
                Some(PermissionDenyReason::PermissionAbsent),
                "server {server_id}"
            );
        }
        assert_eq!(
            local_decision(&service, "first", "new_tool", "new_tool").await,
            None
        );
    }

    #[tokio::test]
    async fn regression_tool_and_server_names_match_case_sensitively() {
        let (_files, service) = local_policy_service(serde_json::json!([
            {"mcp_server": "Srv-A", "tool": "Read_File", "allowed": true}
        ]));
        assert_eq!(
            local_decision(&service, "Srv-A", "Read_File", "Read_File").await,
            None
        );
        for (server_id, requested, canonical) in [
            ("Srv-A", "read_file", "read_file"),
            ("Srv-A", "READ_FILE", "READ_FILE"),
            ("srv-a", "Read_File", "Read_File"),
            ("SRV-A", "Read_File", "Read_File"),
            // A case variant never passes as an alias of the allowed name.
            ("Srv-A", "read_file", "Read_File"),
            ("Srv-A", "Read_File", "read_file"),
        ] {
            assert_eq!(
                local_decision(&service, server_id, requested, canonical).await,
                Some(PermissionDenyReason::PermissionAbsent),
                "{server_id}/{requested} -> {canonical}"
            );
        }
    }

    /// Serve `reply` on the artifact path of `tenant` only.
    async fn serve_tenant_policy(
        server: &MockServer,
        tenant: &str,
        reply: impl wiremock::Respond + 'static,
    ) {
        Mock::given(method("GET"))
            .and(path(format!(
                "/v1/tenants/{tenant}/tool-permissions/artifact"
            )))
            .respond_with(reply)
            .mount(server)
            .await;
    }

    /// Service with `tenant-a` answering a valid policy and `tenant-b` a 503.
    async fn one_tenant_failing_service(server: &MockServer) -> ToolPermissionService {
        serve_tenant_policy(server, "tenant-a", ok_tool_policy()).await;
        serve_tenant_policy(server, "tenant-b", ResponseTemplate::new(503)).await;
        authenticated_service(server, Duration::from_secs(60)).await
    }

    #[tokio::test]
    async fn regression_policy_refresh_deadline_uses_jittered_ttl_after_successful_load() {
        let server = MockServer::start().await;
        serve_tenant_policy(&server, "tenant-a", ok_tool_policy()).await;
        let svc = authenticated_service(&server, Duration::from_secs(60)).await;

        let before = Instant::now();
        let deadline = svc.refresh_policies(&["tenant-a".to_owned()], 1.0).await;
        let after = Instant::now();

        // 60s TTL shortened by the full 20% jitter, not the 5s boot retry.
        let expected_delay = Duration::from_secs(48);
        assert!((before + expected_delay..=after + expected_delay).contains(&deadline));
        assert_eq!(svc.policy_readiness_failure(), None);
        assert_eq!(svc.readiness_failure_reason(), None);
    }

    #[tokio::test]
    async fn regression_policy_refresh_deadline_retries_when_last_tenant_fails() {
        let server = MockServer::start().await;
        let svc = one_tenant_failing_service(&server).await;

        let before = Instant::now();
        let deadline = svc
            .refresh_policies(&["tenant-a".to_owned(), "tenant-b".to_owned()], 1.0)
            .await;
        let after = Instant::now();

        // 5s boot retry shortened by the full 20% jitter.
        let retry_delay = Duration::from_secs(4);
        assert!((before + retry_delay..=after + retry_delay).contains(&deadline));
        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));
        assert_eq!(svc.readiness_failure_reason(), Some("cp_unreachable"));
    }

    #[tokio::test]
    async fn regression_policy_refresh_deadline_retries_when_first_tenant_fails() {
        let server = MockServer::start().await;
        let svc = one_tenant_failing_service(&server).await;

        let before = Instant::now();
        let deadline = svc
            .refresh_policies(&["tenant-b".to_owned(), "tenant-a".to_owned()], 1.0)
            .await;
        let after = Instant::now();

        // A later success does not lift the retry bound set by the earlier failure.
        let retry_delay = Duration::from_secs(4);
        assert!((before + retry_delay..=after + retry_delay).contains(&deadline));
        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));
        // Last decision wins: the trailing success clears the recorded failure.
        assert_eq!(svc.readiness_failure_reason(), None);
    }

    #[tokio::test]
    async fn regression_readiness_recovers_only_when_missing_boot_tenant_loads() {
        let server = MockServer::start().await;
        serve_policy_once(&server, ok_tool_policy()).await;
        serve_policy_once(&server, ResponseTemplate::new(503)).await;
        serve_policy_once(&server, ok_tool_policy()).await;
        serve_policy_once(&server, ok_tool_policy()).await;
        let svc = authenticated_service(&server, Duration::from_secs(60)).await;
        let tenants = ["tenant-a".into(), "tenant-b".into()];
        svc.refresh_policies(&tenants, 0.0).await;
        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));

        svc.load_policy("other").await.unwrap();
        assert_eq!(svc.policy_readiness_failure(), Some("policy_not_loaded"));
        assert!(encode_policy_metrics(&svc)
            .lines()
            .any(|line| line == r#"stoa_tool_policy_readiness{reason="policy_not_loaded"} 1"#));

        svc.load_policy("tenant-b").await.unwrap();
        assert_eq!(svc.policy_readiness_failure(), None);
        assert!(encode_policy_metrics(&svc)
            .lines()
            .any(|line| line == r#"stoa_tool_policy_readiness{reason="ok"} 1"#));
    }

    /// Accept a freshly signed policy expiring `signed_validity` from now and
    /// return how long it stays cached (`expires_at - fetched_at`).
    fn cached_policy_lifetime(cache_ttl: Duration, signed_validity: chrono::Duration) -> Duration {
        let service = ToolPermissionService::new(Client::new(), "", cache_ttl)
            .with_trust_store(Some(test_trust_store()));
        let mut claims = policy::claims(
            "tenant-a",
            serde_json::json!([{"mcp_server": "s1", "tool": "allowed", "allowed": true}]),
        );
        claims["expires_at"] = serde_json::json!((Utc::now() + signed_validity).to_rfc3339());
        let artifact = policy::sign(&claims);
        let verified = service.verify_artifact("tenant-a", &artifact).unwrap();
        let cached = service
            .parse_and_accept_artifact(artifact, verified)
            .unwrap();
        cached.expires_at - cached.policy.fetched_at
    }

    #[test]
    fn regression_cached_policy_expiry_uses_cache_ttl_when_signed_expiry_is_far() {
        let lifetime =
            cached_policy_lifetime(Duration::from_secs(60), chrono::Duration::minutes(15));
        assert_eq!(lifetime, Duration::from_secs(60));
    }

    #[test]
    fn regression_cached_policy_expiry_short_cache_ttl_wins() {
        let lifetime =
            cached_policy_lifetime(Duration::from_secs(1), chrono::Duration::minutes(15));
        assert_eq!(lifetime, Duration::from_secs(1));
    }

    #[test]
    fn regression_cached_policy_expiry_subtracts_refresh_margin() {
        let lifetime =
            cached_policy_lifetime(Duration::from_secs(600), chrono::Duration::seconds(120));
        assert!(
            lifetime > Duration::from_secs(89) && lifetime <= Duration::from_secs(90),
            "lifetime {lifetime:?} must be the signed validity minus the 30s margin"
        );
    }

    #[test]
    fn regression_cached_policy_expiry_within_margin_is_capped_by_boot_retry() {
        let lifetime =
            cached_policy_lifetime(Duration::from_secs(60), chrono::Duration::seconds(20));
        assert_eq!(lifetime, BOOT_RETRY_INTERVAL);
        assert_eq!(lifetime, Duration::from_secs(5));
    }

    #[test]
    fn regression_cached_policy_expiry_never_outlives_remaining_validity() {
        let lifetime =
            cached_policy_lifetime(Duration::from_secs(60), chrono::Duration::seconds(3));
        assert!(
            lifetime > Duration::from_secs(2) && lifetime <= Duration::from_secs(3),
            "lifetime {lifetime:?} must be the remaining signed validity, not the 5s retry"
        );
    }
}
