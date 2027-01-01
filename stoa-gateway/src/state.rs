//! Application State
//!
//! Shared state across all handlers.

use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tracing::Instrument;

use crate::auth::api_key::ApiKeyValidator;
use crate::auth::jwt::{JwtValidator, JwtValidatorConfig};
use crate::auth::mtls::MtlsStats;
use crate::auth::oidc::{OidcProvider, OidcProviderConfig};
use crate::auth::subscription::SubscriptionValidator;
use crate::cache::{PromptCache, PromptCacheConfig, SemanticCache, SemanticCacheConfig};
use crate::config::{Config, Environment};
use crate::control_plane::PolicyTrustStore;
use crate::control_plane::{ClientCredential, OidcConfig, ToolPermissionService, ToolProxyClient};
use crate::diagnostics::DiagnosticEngine;
use crate::events::polling::EventBuffer;
use crate::federation::FederationCache;
use crate::governance::zombie::{ZombieConfig, ZombieDetector};
use crate::guardrails::{GuardrailPolicyStore, TokenBudgetTracker};
use crate::llm::{LlmRouter, ProviderRegistry};
use crate::mcp::pending_requests::PendingRequestTracker;
use crate::mcp::session::SessionManager;
use crate::mcp::tools::ToolRegistry;
use crate::memory::MemoryMonitor;
use crate::metering::{KafkaConfig, MeteringProducer, MeteringProducerConfig};
use crate::observability::SnapshotStore;
use crate::policy::source_rights::SourceRightsContext;
use crate::policy::{PolicyDecision, PolicyEngine, PolicyEngineConfig, PolicyInput};
#[cfg(feature = "pingora")]
use crate::proxy::pingora_pool::PingoraPool;
use crate::proxy::{ConsumerCredentialStore, CredentialStore};
use crate::quota::{
    BudgetCache, BudgetCacheConfig, ConsumerRateLimiter, QuotaManager, QuotaManagerConfig,
    RateLimiterConfig,
};
use crate::rate_limit::RateLimiter;
use crate::resilience::{
    CircuitBreaker, CircuitBreakerConfig, CircuitBreakerRegistry, FallbackChain,
};
use crate::routes::{PolicyRegistry, RouteRegistry};
use crate::skills::health::SkillHealthTracker;
use crate::skills::resolver::SkillResolver;
use crate::telemetry::deploy::DeployProgressEmitter;
use crate::uac::cache::VersionedPolicyCache;
use crate::uac::enforcer::ClassificationEnforcer;
use crate::uac::{Action, ContractRegistry};

/// Application state shared across all handlers
#[derive(Clone)]
pub struct AppState {
    pub config: Config,
    /// Sends audited decisions to the Control Plane; `None` without a signing key.
    pub(crate) audit_forwarder: Option<Arc<crate::audit::AuditForwarder>>,
    pub(crate) decision_journal: Option<Arc<crate::audit::decision_journal::DecisionJournal>>,
    /// Timestamp when the gateway process started (for uptime tracking)
    pub start_time: Instant,
    pub tool_registry: Arc<ToolRegistry>,
    pub(crate) idempotency: Arc<crate::mcp::idempotency::Store>,
    pub session_manager: Arc<SessionManager>,
    /// Tracks pending server-initiated requests (sampling, roots/list) across WS sessions.
    pub pending_requests: Arc<PendingRequestTracker>,
    pub rate_limiter: Arc<RateLimiter>,
    pub api_key_validator: Arc<ApiKeyValidator>,
    pub(crate) subscription_sync: Option<Arc<crate::auth::subscription_sync::SubscriptionSync>>,
    /// OAuth2 subscription validator — validates JWT azp claim against active subscriptions
    pub subscription_validator: Arc<SubscriptionValidator>,
    pub uac_enforcer: Arc<UacEnforcer>,
    pub(crate) source_rights_trust: Option<Arc<PolicyTrustStore>>,
    pub control_plane: Option<Arc<ToolProxyClient>>,
    pub route_registry: Arc<RouteRegistry>,
    pub policy_registry: Arc<PolicyRegistry>,
    /// JWT validator for user token authentication (None if Keycloak not configured)
    pub jwt_validator: Option<Arc<JwtValidator>>,
    /// Semantic cache for read-only tool responses (Phase 6)
    pub semantic_cache: Arc<SemanticCache>,
    /// Circuit breaker for Control Plane API calls (Phase 6)
    pub cp_circuit_breaker: Arc<CircuitBreaker>,
    /// Kafka metering producer (Phase 3: CAB-1105)
    /// None if Kafka metering is disabled or unavailable.
    pub metering_producer: Option<Arc<MeteringProducer>>,
    /// Zombie session detector (CAB-362)
    /// None if zombie detection is disabled.
    pub zombie_detector: Option<Arc<ZombieDetector>>,
    /// Per-upstream circuit breaker registry (CAB-362)
    pub circuit_breakers: Arc<CircuitBreakerRegistry>,
    /// Fallback chain config for tool execution (CAB-708)
    pub fallback_chain: FallbackChain,
    /// mTLS validation stats (CAB-864)
    pub mtls_stats: Arc<MtlsStats>,
    pub(crate) bulkhead: Arc<crate::proxy::dynamic::Bulkhead>,
    /// Per-consumer rate limiter (CAB-1121 P4)
    pub consumer_rate_limiter: Arc<ConsumerRateLimiter>,
    /// Daily/monthly quota manager (CAB-1121 P4)
    pub quota_manager: Arc<QuotaManager>,
    /// BYOK credential store for backend API auth (CAB-1250)
    pub credential_store: Arc<CredentialStore>,
    /// Per-consumer credential store for backend API auth (CAB-1432)
    pub consumer_credential_store: Arc<ConsumerCredentialStore>,
    /// Event buffer for polling fallback (CAB-1179)
    pub event_buffer: Arc<EventBuffer>,
    /// UAC contract registry (CAB-1299)
    pub contract_registry: Arc<ContractRegistry>,
    /// Classification-based enforcer for contract routes (CAB-1299)
    /// None when classification enforcement is disabled.
    pub classification_enforcer: Option<Arc<ClassificationEnforcer>>,
    /// Skill resolver for CSS cascade context injection (CAB-1314)
    pub skill_resolver: Arc<SkillResolver>,
    /// Per-skill health tracker with circuit breaker (CAB-1551)
    pub skill_health: Arc<SkillHealthTracker>,
    /// Federation allow-list cache for sub-account routing (CAB-1362)
    pub federation_cache: Arc<FederationCache>,
    /// Per-tenant token budget tracker (CAB-1337 Phase 2)
    /// None when token budget tracking is disabled.
    pub token_budget: Option<Arc<TokenBudgetTracker>>,
    /// Per-tenant guardrail policy store (CAB-1337 Phase 3)
    /// Populated by K8s CRD watcher; empty store = all tenants use global defaults.
    pub guardrail_policy_store: Arc<GuardrailPolicyStore>,
    /// Deploy progress emitter for structured telemetry during API sync (CAB-1421)
    pub deploy_progress: DeployProgressEmitter,
    /// Prompt cache for reusable patterns across agent sessions (CAB-1123)
    pub prompt_cache: Arc<PromptCache>,
    /// Self-diagnostic engine for auto-RCA and hop detection (CAB-1316)
    pub diagnostic_engine: Arc<DiagnosticEngine>,
    /// Pull-based budget cache for department chargeback enforcement (CAB-1456)
    /// None when budget enforcement is disabled.
    pub budget_cache: Option<Arc<BudgetCache>>,
    /// Control plane and identity services. Never add upstream roots here.
    pub http_client: reqwest::Client,
    /// Backend traffic only, including lazy MCP discovery.
    pub(crate) upstream_http_client: reqwest::Client,
    pub(crate) llm_proxy_client: reqwest::Client,
    pub(crate) proxy_clients: Arc<crate::proxy::dynamic::ProxyClients>,
    pub(crate) api_proxy_client: reqwest::Client,
    /// TTL-cached Keycloak admin tokens keyed by "admin:{realm}" (CAB-1542)
    pub admin_token_cache: moka::sync::Cache<String, String>,
    /// Lazy MCP discovery with cache-first upstream probing (CAB-1552)
    pub mcp_discovery: Arc<crate::mcp::lazy_discovery::LazyMcpDiscovery>,
    /// Pre-serialized MCP capabilities JSON (CAB-1558 arena optimization).
    /// Built once at startup — avoids per-request serde + allocation overhead.
    pub capabilities_json: Vec<u8>,
    /// LLM provider router for subscription-aware Azure OpenAI routing (CAB-1615).
    /// None when LLM router is disabled or has no providers configured.
    pub llm_router: Option<Arc<LlmRouter>>,
    /// LLM cost calculator for per-request cost tracking via Prometheus (CAB-1487 wiring).
    /// Shares the same ProviderRegistry as llm_router. None when LLM router is disabled.
    pub cost_calculator: Option<Arc<crate::llm::CostCalculator>>,
    /// API proxy backend registry for internal dogfooding (CAB-1722).
    /// None when api_proxy.enabled is false.
    pub api_proxy_registry: Option<Arc<crate::proxy::ApiProxyRegistry>>,
    /// HEGEMON agent gateway state (CAB-1709).
    /// None when STOA_HEGEMON_ENABLED=false (default).
    pub hegemon: Option<Arc<crate::hegemon::HegemonState>>,
    /// A2A agent registry for inter-agent communication (CAB-1754).
    /// None when STOA_A2A_ENABLED=false (default).
    pub a2a_registry: Option<Arc<crate::a2a::registry::AgentRegistry>>,
    /// Tenant tool permission cache — checks if tools are allowed per tenant.
    /// Fetches from CP-API and denies unless a fresh explicit allow exists.
    pub tool_permissions: Option<Arc<ToolPermissionService>>,
    /// Dedicated local RS256 + DPoP auth for the autonomous agent-roles PoC.
    /// Strictly separated from OIDC `jwt_validator`. None unless `STOA_POC_AGENTS_ENABLED=true`.
    pub local_agent_auth: Option<Arc<crate::auth::local_agent_token::LocalAgentAuth>>,
    /// Signed local agent-role policy store with durable anti-rollback floor (`0600`)
    /// and 15-minute maximum validity.
    pub role_policy_store: Option<Arc<crate::control_plane::role_policy::RolePolicyStore>>,
    /// Outbound address policy attached to PoC dynamic tools and OAuth2 token fetches.
    pub outbound_policy: Arc<crate::proxy::outbound_policy::OutboundAddressPolicy>,
    /// Unified atomic admission controller for PoC revocation (`chain_id`) and 2-level budgets.
    pub poc_admission: Arc<crate::auth::poc_admission::PocAdmissionController>,
    /// Error snapshot store for 5xx response capture (CAB-1645).
    pub snapshot_store: Arc<SnapshotStore>,
    /// Memory budget monitor for backpressure (CAB-1829).
    pub memory_monitor: MemoryMonitor,
    /// eBPF sync client for kernel-level policy enforcement (CAB-1848).
    /// None when STOA_EBPF_DAEMON_URL is not set.
    pub ebpf_client: Option<Arc<crate::ebpf::EbpfSyncClient>>,
    /// Pingora shared connection pool for proxy path (CAB-1849).
    /// Feature-gated: only available when built with `--features pingora`.
    /// When present, proxy routes use Pingora's cross-worker pool instead of reqwest.
    #[cfg(feature = "pingora")]
    pub pingora_pool: Option<Arc<PingoraPool>>,
}

pub(crate) struct HttpClientBuilders {
    pub(crate) http_client: reqwest::ClientBuilder,
    pub(crate) upstream_http_client: reqwest::ClientBuilder,
}

pub(crate) fn http_client_builders(
    tls: &crate::proxy::upstream_tls::UpstreamTls,
) -> HttpClientBuilders {
    let pooled = |builder: reqwest::ClientBuilder| {
        builder
            .redirect(reqwest::redirect::Policy::none())
            .pool_max_idle_per_host(20)
            .timeout(Duration::from_secs(15))
    };
    HttpClientBuilders {
        http_client: pooled(reqwest::Client::builder()),
        upstream_http_client: pooled(tls.builder()),
    }
}

impl AppState {
    pub fn new(config: Config) -> Self {
        let memory_monitor = MemoryMonitor::with_watermarks(
            config.memory_limit_mb,
            config.memory_backpressure_high_ratio,
            config.memory_backpressure_low_ratio,
        );
        Self::with_memory_monitor(config, memory_monitor)
    }

    pub fn with_memory_monitor(config: Config, memory_monitor: MemoryMonitor) -> Self {
        Self::try_with_memory_monitor(config, memory_monitor)
            .expect("Invalid gateway state configuration")
    }

    pub fn try_with_memory_monitor(
        config: Config,
        memory_monitor: MemoryMonitor,
    ) -> Result<Self, String> {
        let tls =
            crate::proxy::upstream_tls::UpstreamTls::load(config.upstream_ca_cert.as_deref())?;
        let clients = http_client_builders(&tls);
        let http_client = clients
            .http_client
            .build()
            .map_err(|e| format!("Failed to build shared HTTP client: {e}"))?;
        let upstream_http_client = clients
            .upstream_http_client
            .build()
            .map_err(|e| format!("Failed to build upstream HTTP client: {e}"))?;
        let policy_trust = config
            .policy_trust_jwks_file
            .as_deref()
            .map(PolicyTrustStore::open);
        let decision_journal = crate::audit::decision_journal::DecisionJournal::from_config(
            &config,
            policy_trust.as_deref(),
        )?;
        let audit_forwarder = crate::audit::AuditForwarder::from_config(&config, &http_client)?;
        let tool_registry = Arc::new(ToolRegistry::new());
        let session_manager = Arc::new(SessionManager::new(config.mcp_session_ttl_minutes));
        let rate_limiter = Arc::new(RateLimiter::new(&config));
        let api_key_validator =
            Arc::new(ApiKeyValidator::with_client(&config, http_client.clone()));

        let policy_engine = Arc::new(resolve_policy_engine(&config));
        let uac_enforcer = Arc::new(UacEnforcer::new(policy_engine));

        // Initialize per-upstream circuit breaker registry (CAB-362, wired in CAB-1542 Phase 2)
        let cb_config = CircuitBreakerConfig {
            failure_threshold: config.cb_failure_threshold,
            reset_timeout: std::time::Duration::from_secs(config.cb_reset_timeout_secs),
            success_threshold: config.cb_success_threshold,
            ..CircuitBreakerConfig::default()
        };
        let circuit_breakers = Arc::new(CircuitBreakerRegistry::new(cb_config));
        tracing::info!("Per-upstream circuit breaker registry initialized");

        let control_plane_url = config.normalized_control_plane_url();
        let keycloak_url = config
            .keycloak_url
            .as_deref()
            .map(str::trim)
            .filter(|url| !url.is_empty());
        let keycloak_internal_url = config
            .keycloak_internal_url
            .as_deref()
            .map(str::trim)
            .filter(|url| !url.is_empty());

        let control_plane = control_plane_url.map(|cp_url| {
            // Build OIDC config if Keycloak credentials are provided.
            // Use internal URL for token endpoint (service-to-service), fall back to external URL.
            // A signing key (private_key_jwt) takes precedence over a client secret.
            let credential = match (
                &config.keycloak_client_key_path,
                &config.keycloak_client_secret,
            ) {
                (Some(key_path), _) => Some(ClientCredential::PrivateKeyJwt {
                    key_path: key_path.into(),
                    key_id: config.keycloak_client_key_id.clone(),
                }),
                (None, Some(client_secret)) => {
                    tracing::warn!(
                        "Service client uses a client secret; set STOA_KEYCLOAK_CLIENT_KEY_PATH \
                         for private_key_jwt (required to read tenant tool permissions)"
                    );
                    Some(ClientCredential::Secret(client_secret.clone()))
                }
                (None, None) => None,
            };
            let oidc = match (keycloak_url, &config.keycloak_client_id, credential) {
                (Some(url), Some(client_id), Some(credential)) => {
                    let realm = config.keycloak_realm.as_deref().unwrap_or("stoa");
                    let token_base = keycloak_internal_url.unwrap_or(url);
                    let token_url = format!(
                        "{}/realms/{}/protocol/openid-connect/token",
                        token_base.trim_end_matches('/'),
                        realm
                    );
                    let mut oidc = OidcConfig::new(token_url, client_id.clone(), credential);
                    oidc.max_token_ttl =
                        std::time::Duration::from_secs(config.service_token_max_ttl_secs);
                    Some(oidc)
                }
                _ => None,
            };

            // Passed through unmodified: a blank override is refused at signing
            // time instead of silently falling back to the transport URL.
            let mut tool_proxy = ToolProxyClient::with_client(cp_url, oidc, http_client.clone())
                .with_client_assertion_audience(config.keycloak_client_assertion_audience.clone());
            // Pass API key for internal tool discovery (CAB-1817: sidecars use X-Gateway-Key)
            if let Some(ref key) = config.control_plane_api_key {
                tool_proxy = tool_proxy.with_api_key(key.clone());
            }
            Arc::new(tool_proxy.with_circuit_breakers(circuit_breakers.clone()))
        });
        let route_registry = Arc::new(RouteRegistry::new());
        let policy_registry = Arc::new(PolicyRegistry::new());

        // Build JWT validator if Keycloak is configured (for user token validation)
        let jwt_validator = if let Some(url) = keycloak_url {
            let realm = config.keycloak_realm.as_deref().unwrap_or("stoa");
            let issuer_url = format!("{}/realms/{}", url.trim_end_matches('/'), realm);
            let client_id = config
                .keycloak_client_id
                .as_deref()
                .unwrap_or("stoa-mcp-gateway");

            let oidc_config = OidcProviderConfig {
                issuer_url,
                audience: client_id.to_string(),
                internal_base_url: keycloak_internal_url.map(str::to_string),
                ..OidcProviderConfig::default()
            };
            let oidc_provider =
                Arc::new(OidcProvider::with_client(oidc_config, http_client.clone()));
            // A signature and issuer do not identify the intended resource.
            // Configure the Keycloak audience mapper before deploying this gate.
            let jwt_config = JwtValidatorConfig {
                allow_legacy_tenant_claim: config.allow_legacy_tenant_claim,
                ..JwtValidatorConfig::default()
            };
            let mut validator = JwtValidator::with_config(oidc_provider, jwt_config);
            validator.sender = crate::auth::sender_constraint::SenderVerifier {
                dpop: crate::auth::dpop::DpopValidator::new(config.dpop.clone()),
                public_url: config.gateway_public_url.clone(),
            };
            tracing::info!("JWT validator initialized for user token authentication");
            Some(Arc::new(validator))
        } else {
            if config.environment == Environment::Dev && control_plane_url.is_none() {
                tracing::debug!("Keycloak not configured — JWT user auth disabled");
            } else {
                tracing::warn!("Keycloak not configured — JWT user auth disabled");
            }
            None
        };

        // Initialize semantic cache for tool responses (Phase 6)
        let semantic_cache = Arc::new(SemanticCache::new(SemanticCacheConfig::default()));
        tracing::info!("Semantic cache initialized");

        // Initialize circuit breaker for CP API (Phase 6)
        let cp_circuit_breaker = CircuitBreaker::new("cp-api", CircuitBreakerConfig::default());
        tracing::info!("Circuit breaker initialized for CP API");

        // Initialize zombie detector (CAB-362)
        let zombie_detector = if config.zombie_detection_enabled {
            let zd = Arc::new(ZombieDetector::new(ZombieConfig {
                session_ttl_secs: config.agent_session_ttl_secs,
                attestation_interval: config.attestation_interval,
                ..ZombieConfig::default()
            }));
            tracing::info!("Zombie session detector initialized");
            Some(zd)
        } else {
            tracing::info!("Zombie detection disabled");
            None
        };

        // Initialize Kafka metering producer (Phase 3: CAB-1105)
        let metering_producer = if config.kafka_enabled {
            let kafka_config = KafkaConfig {
                brokers: config.kafka_brokers.clone(),
                metering_topic: config.kafka_metering_topic.clone(),
                errors_topic: config.kafka_errors_topic.clone(),
                enabled: true,
            };
            let producer_config = MeteringProducerConfig::from(&kafka_config);
            match MeteringProducer::new(producer_config) {
                Ok(producer) => {
                    tracing::info!(
                        brokers = %config.kafka_brokers,
                        "Kafka metering producer initialized"
                    );
                    Some(Arc::new(producer))
                }
                Err(e) => {
                    tracing::warn!(error = %e, "Kafka metering initialization failed");
                    None
                }
            }
        } else {
            tracing::info!("Kafka metering disabled (STOA_KAFKA_ENABLED=false)");
            None
        };

        // Initialize per-consumer rate limiter (CAB-1121 P4)
        let consumer_rate_limiter = Arc::new(ConsumerRateLimiter::new(RateLimiterConfig {
            default_rate_per_minute: config.quota_default_rate_per_minute,
            ..RateLimiterConfig::default()
        }));
        if config.quota_enforcement_enabled {
            tracing::info!(
                rate_per_minute = config.quota_default_rate_per_minute,
                daily_limit = config.quota_default_daily_limit,
                "Generic consumer quota enforcement enabled"
            );
        } else {
            tracing::info!(
                "Generic consumer quota enforcement disabled (STOA_QUOTA_ENFORCEMENT_ENABLED=false)"
            );
        }

        // Initialize daily/monthly quota manager (CAB-1121 P4)
        let quota_manager = Arc::new(QuotaManager::new(QuotaManagerConfig {
            default_daily_limit: config.quota_default_daily_limit,
            reset_check_interval_secs: config.quota_sync_interval_secs,
        }));

        // Initialize fallback chain (CAB-708)
        let fallback_chain = FallbackChain::new(
            config.fallback_enabled,
            config.fallback_chains.as_deref(),
            config.fallback_timeout_ms,
        );

        // Initialize BYOK credential store (CAB-1250)
        let credential_store = Arc::new(CredentialStore::with_client(http_client.clone()));

        // Initialize per-consumer credential store (CAB-1432)
        let consumer_credential_store = Arc::new(ConsumerCredentialStore::new());

        // Initialize event buffer for polling fallback (CAB-1179)
        let event_buffer = Arc::new(EventBuffer::new());

        let contract_state_path = config
            .contract_state_path
            .clone()
            .or_else(|| config.standalone.then(|| "contracts.json".into()));
        let contract_registry = Arc::new(ContractRegistry::with_state_path(contract_state_path));

        // Initialize classification enforcer (CAB-1299) — soft mode
        let classification_enforcer = if config.classification_enforcement_enabled {
            let policy_cache = Arc::new(VersionedPolicyCache::new(3600));
            let enforcer = ClassificationEnforcer::new(policy_cache);
            tracing::info!("Classification enforcement enabled (soft mode — log only)");
            Some(Arc::new(enforcer))
        } else {
            tracing::info!("Classification enforcement disabled");
            None
        };

        // Initialize skill resolver (CAB-1314)
        let skill_resolver = Arc::new(SkillResolver::new(config.skill_cache_ttl_secs));
        tracing::info!(
            cache_ttl_secs = config.skill_cache_ttl_secs,
            "Skill resolver initialized"
        );

        // Initialize skill health tracker with circuit breaker (CAB-1551)
        let skill_cb_config = CircuitBreakerConfig {
            failure_threshold: config.cb_failure_threshold,
            reset_timeout: std::time::Duration::from_secs(config.cb_reset_timeout_secs),
            success_threshold: config.cb_success_threshold,
            ..CircuitBreakerConfig::default()
        };
        let skill_health = Arc::new(SkillHealthTracker::new(skill_cb_config));

        // Initialize federation cache (CAB-1362)
        let federation_cache = Arc::new(FederationCache::new(
            config.federation_cache_ttl_secs,
            config.federation_cache_max_entries,
            control_plane.clone(),
        ));
        if config.federation_enabled {
            tracing::info!(
                ttl_secs = config.federation_cache_ttl_secs,
                max_entries = config.federation_cache_max_entries,
                "Federation routing enabled"
            );
        } else {
            tracing::info!("Federation routing disabled (STOA_FEDERATION_ENABLED=false)");
        }

        // Initialize token budget tracker (CAB-1337 Phase 2)
        let token_budget = if config.token_budget_enabled {
            let window_secs = config.token_budget_window_hours * 3600;
            let tracker = Arc::new(TokenBudgetTracker::new(
                config.token_budget_default_limit,
                window_secs,
            ));
            tracing::info!(
                default_limit = config.token_budget_default_limit,
                window_hours = config.token_budget_window_hours,
                "Token budget tracker initialized"
            );
            Some(tracker)
        } else {
            tracing::info!("Token budget tracking disabled (STOA_TOKEN_BUDGET_ENABLED=false)");
            None
        };

        // Initialize mTLS stats (CAB-864)
        let mtls_stats = Arc::new(MtlsStats::new());
        if config.mtls.enabled {
            tracing::info!(
                require_binding = config.mtls.require_binding,
                trusted_proxies = config.mtls.trusted_proxies.len(),
                allowed_issuers = config.mtls.allowed_issuers.len(),
                "mTLS certificate validation enabled"
            );
        } else {
            tracing::info!("mTLS disabled (STOA_MTLS_ENABLED=false)");
        }

        // Initialize prompt cache (CAB-1123)
        let prompt_cache = Arc::new(PromptCache::new(PromptCacheConfig {
            max_entries: config.prompt_cache_max_entries,
            default_ttl: std::time::Duration::from_secs(config.prompt_cache_ttl_secs),
        }));

        // Initialize deploy progress emitter (CAB-1421)
        let deploy_progress = DeployProgressEmitter::new(
            config.kafka_deploy_progress_topic.clone(),
            metering_producer.clone(),
        );
        tracing::info!(
            topic = %config.kafka_deploy_progress_topic,
            kafka_enabled = config.kafka_enabled,
            "Deploy progress emitter initialized"
        );

        // Initialize budget cache (CAB-1456)
        let budget_cache = if config.budget_enforcement_enabled {
            match config
                .billing_api_url
                .clone()
                .or_else(|| config.control_plane_url.clone())
            {
                Some(billing_url) => {
                    let cache = Arc::new(BudgetCache::with_client(
                        BudgetCacheConfig {
                            billing_api_url: billing_url.clone(),
                            cache_ttl_secs: config.budget_cache_ttl_secs,
                            gateway_key: config.control_plane_api_key.clone(),
                        },
                        http_client.clone(),
                    ));
                    tracing::info!(
                        billing_api_url = %billing_url,
                        cache_ttl_secs = config.budget_cache_ttl_secs,
                        "Budget enforcement enabled"
                    );
                    Some(cache)
                }
                None => {
                    tracing::warn!(
                        "Budget enforcement skipped: neither STOA_BILLING_API_URL nor STOA_CONTROL_PLANE_URL is set"
                    );
                    None
                }
            }
        } else {
            tracing::info!("Budget enforcement disabled (STOA_BUDGET_ENFORCEMENT_ENABLED=false)");
            None
        };

        // Initialize diagnostic engine (CAB-1316)
        let diagnostic_engine = Arc::new(DiagnosticEngine::new(1000));
        tracing::info!("Diagnostic engine initialized (buffer: 1000 reports)");

        // Backend clients share the configured upstream roots, but have distinct pool settings.
        let proxy_clients = Arc::new(crate::proxy::dynamic::ProxyClients::new(&tls));
        let api_proxy_client = crate::proxy::api_proxy_handler::build_api_proxy_client(&tls)
            .map_err(|e| format!("Failed to build API proxy client: {e}"))?;
        let llm_proxy_client = tls
            .builder()
            .timeout(Duration::from_secs(config.llm_proxy_timeout_secs))
            .connect_timeout(Duration::from_secs(10))
            .pool_max_idle_per_host(64)
            .http1_only()
            .build()
            .map_err(|e| format!("Failed to build LLM proxy client: {e}"))?;

        // OAuth2 subscription validator — reuses shared HTTP client (Council adj #6)
        let subscription_sync = config.snapshot_settings()?.map(|s| {
            // Tracing is initialized after Config::validate.
            if s.remote_http {
                tracing::warn!("Subscription snapshots use HTTP beyond loopback. Use HTTPS to protect the gateway key and subscription data.");
            }
            let registry = crate::auth::subscription_snapshot::SubscriptionSnapshotRegistry::new(
                s.gateway, s.grace,
            )
            .with_file(s.path);
            Arc::new(crate::auth::subscription_sync::SubscriptionSync::new(
                Arc::new(registry),
                http_client.clone(),
                s.url,
                s.key,
                s.interval,
            ))
        });
        let mut subscription_validator = SubscriptionValidator::new(
            config.control_plane_url.clone().unwrap_or_default(),
            http_client.clone(),
        )
        .with_cache_ttl(Duration::from_secs(config.subscription_cache_ttl_secs));
        subscription_validator = subscription_validator.with_snapshots(subscription_sync.clone());
        if let Some(key) = &config.control_plane_api_key {
            subscription_validator = subscription_validator.with_api_key(key.clone());
        }

        // Keycloak admin token cache: 4-min TTL, max 64 entries (CAB-1542)
        let admin_token_cache = moka::sync::Cache::builder()
            .max_capacity(64)
            .time_to_live(std::time::Duration::from_secs(240))
            .build();

        // Lazy MCP discovery: cache-first upstream probing (CAB-1552)
        let mcp_discovery = Arc::new(crate::mcp::lazy_discovery::LazyMcpDiscovery::new(
            &config,
            upstream_http_client.clone(),
            circuit_breakers.clone(),
        ));

        // Pre-serialize MCP capabilities JSON at startup (CAB-1558 arena optimization).
        // The response body is constant — only the X-MCP-Tool-Count header varies per request.
        let capabilities_json =
            serde_json::to_vec(&crate::mcp::discovery::build_capabilities_response())
                .expect("capabilities response must serialize");

        // Initialize LLM provider router for subscription-aware routing (CAB-1615)
        let llm_router = if config.llm_router.enabled && !config.llm_router.providers.is_empty() {
            let registry = ProviderRegistry::new(config.llm_router.providers.clone()).into_shared();
            let router = LlmRouter::new(
                registry,
                circuit_breakers.clone(),
                config.llm_router.default_strategy,
            );
            tracing::info!(
                providers = config.llm_router.providers.len(),
                subscriptions = config.llm_router.subscription_mapping.len(),
                strategy = ?config.llm_router.default_strategy,
                "LLM provider router initialized"
            );
            Some(Arc::new(router))
        } else {
            tracing::info!("LLM provider router disabled");
            None
        };

        // Initialize LLM cost calculator — shares ProviderRegistry from router (CAB-1487 wiring)
        let cost_calculator = llm_router.as_ref().map(|router| {
            let calc = crate::llm::CostCalculator::new(router.registry().clone());
            tracing::info!("LLM cost calculator initialized");
            Arc::new(calc)
        });

        // Initialize API proxy backend registry (CAB-1722)
        let api_proxy_registry = if config.api_proxy.enabled {
            let registry = crate::proxy::ApiProxyRegistry::from_config(&config.api_proxy);
            tracing::info!(
                backends = registry.count(),
                "API proxy registry initialized"
            );
            Some(Arc::new(registry))
        } else {
            tracing::debug!("API proxy disabled");
            None
        };

        // Initialize HEGEMON agent gateway (CAB-1709)
        let hegemon = if config.hegemon_enabled {
            let heg = crate::hegemon::HegemonState::new(&config, metering_producer.clone());
            tracing::info!("HEGEMON agent gateway enabled");
            Some(Arc::new(heg))
        } else {
            tracing::info!("HEGEMON agent gateway disabled (STOA_HEGEMON_ENABLED=false)");
            None
        };

        // Initialize error snapshot store (CAB-1645)
        let snapshot_store = if config.snapshot_enabled {
            let store = SnapshotStore::new(config.snapshot_max_count, config.snapshot_max_age_secs);
            tracing::info!(
                max_count = config.snapshot_max_count,
                max_age_secs = config.snapshot_max_age_secs,
                body_max_bytes = config.snapshot_body_max_bytes,
                "Error snapshot capture enabled"
            );
            Arc::new(store)
        } else {
            tracing::info!("Error snapshot capture disabled (STOA_SNAPSHOT_ENABLED=false)");
            Arc::new(SnapshotStore::disabled())
        };

        // Tenant tool permissions require a valid signed policy and a pinned trust set.
        // Supports either a Control Plane HTTP endpoint or a local directory of signed
        // `<tenant_id>.jws` artifacts for autonomous mode.
        let source_rights_trust = config
            .source_rights_jwks_file
            .as_deref()
            .map(PolicyTrustStore::open);
        let tool_permissions = if let Some(dir) = config
            .policy_local_artifacts_dir
            .as_deref()
            .filter(|_| config.poc_agents_enabled)
        {
            tracing::info!(
                artifacts_dir = %dir,
                "Tenant tool permission cache enabled (local signed artifacts, 60s TTL)"
            );
            Some(Arc::new(
                ToolPermissionService::new(http_client.clone(), "", Duration::from_secs(60))
                    .with_local_artifacts_dir(dir)
                    .with_policy_identity(&config.policy_expected_issuer, &config.policy_audience)
                    .with_trust_store(policy_trust.clone()),
            ))
        } else {
            control_plane_url
                .zip(control_plane.as_ref())
                .map(|(cp_url, cp)| {
                    tracing::info!("Tenant tool permission cache enabled (60s TTL)");
                    Arc::new(
                        ToolPermissionService::new(
                            http_client.clone(),
                            cp_url,
                            Duration::from_secs(60),
                        )
                        .with_auth(cp.clone())
                        .with_policy_identity(
                            &config.policy_expected_issuer,
                            &config.policy_audience,
                        )
                        .with_trust_store(policy_trust.clone()),
                    )
                })
        };

        if tool_permissions.is_some()
            && config.serves_mcp_tools()
            && !config.has_mcp_tool_server_ids()
        {
            tracing::warn!(
                reason = crate::control_plane::tool_permissions::PermissionDenyReason::ServerIdNotConfigured.as_str(),
                "Set STOA_MCP_SERVER_ID or STOA_MCP_TOOL_SERVER_IDS to authorize signed tool permissions"
            );
        }

        // Dedicated local RS256 + DPoP auth for autonomous agent-roles PoC (separated from OIDC).
        let local_agent_auth = if config.poc_agents_enabled {
            let auth = crate::auth::local_agent_token::LocalAgentAuth::new()
                .expect("Failed to generate ephemeral local RS256 keypair for PoC");
            tracing::info!(
                kid = %auth.kid(),
                "Dedicated local RS256 agent auth initialized (boot-ephemeral key)"
            );
            Some(Arc::new(auth))
        } else {
            None
        };

        let role_policy_store = if config.poc_agents_enabled {
            config.poc_role_artifacts_dir.as_ref().map(|roles_dir| {
                let floor_dir = config
                    .poc_role_floor_dir
                    .clone()
                    .unwrap_or_else(|| format!("{roles_dir}/.floors"));
                tracing::info!(
                    roles_dir = %roles_dir,
                    floor_dir = %floor_dir,
                    "Signed local agent-role policy store enabled"
                );
                Arc::new(
                    crate::control_plane::role_policy::RolePolicyStore::new(
                        roles_dir,
                        floor_dir,
                        &config.policy_expected_issuer,
                        &config.policy_audience,
                        policy_trust,
                    )
                    .with_allowed_tenants(config.policy_boot_tenants.iter().cloned()),
                )
            })
        } else {
            None
        };

        let outbound_policy = Arc::new(
            crate::proxy::outbound_policy::OutboundAddressPolicy::new(
                config.poc_outbound_allowed_origins.iter(),
            )
            .with_tls(tls),
        );

        let poc_admission = Arc::new(crate::auth::poc_admission::PocAdmissionController::new(
            crate::auth::poc_admission::PocAdmissionConfig {
                max_revoked_chains: config.poc_max_revoked_chains,
                default_chain_budget: config.poc_chain_budget,
                default_caller_budget: config.poc_caller_budget,
                max_admission_entries: config.poc_max_admission_entries,
                caller_budget_window_secs: config.poc_caller_budget_window_secs,
            },
        ));

        // Initialize A2A agent registry (CAB-1754)
        let a2a_registry = if config.a2a_enabled {
            let registry = crate::a2a::registry::AgentRegistry::new(
                config.a2a_max_agents,
                config.a2a_max_tasks,
            );
            tracing::info!("A2A agent registry enabled");
            Some(Arc::new(registry))
        } else {
            tracing::info!("A2A protocol disabled (STOA_A2A_ENABLED=false)");
            None
        };

        let start_time = Instant::now();

        Ok(Self {
            audit_forwarder,
            decision_journal,
            idempotency: Arc::new(crate::mcp::idempotency::Store::new(&config)?),
            config,
            start_time,
            tool_registry,
            session_manager,
            pending_requests: Arc::new(PendingRequestTracker::new()),
            rate_limiter,
            api_key_validator,
            subscription_sync,
            subscription_validator: Arc::new(subscription_validator),
            uac_enforcer,
            source_rights_trust,
            control_plane,
            route_registry,
            policy_registry,
            jwt_validator,
            semantic_cache,
            cp_circuit_breaker,
            metering_producer,
            zombie_detector,
            circuit_breakers,
            fallback_chain,
            mtls_stats,
            bulkhead: Default::default(),
            consumer_rate_limiter,
            quota_manager,
            credential_store,
            consumer_credential_store,
            event_buffer,
            contract_registry,
            classification_enforcer,
            skill_resolver,
            skill_health,
            federation_cache,
            token_budget,
            guardrail_policy_store: Arc::new(GuardrailPolicyStore::new()),
            deploy_progress,
            prompt_cache,
            diagnostic_engine,
            budget_cache,
            http_client,
            upstream_http_client,
            llm_proxy_client,
            proxy_clients,
            api_proxy_client,
            admin_token_cache,
            mcp_discovery,
            capabilities_json,
            llm_router,
            cost_calculator,
            api_proxy_registry,
            hegemon,
            a2a_registry,
            tool_permissions,
            local_agent_auth,
            role_policy_store,
            outbound_policy,
            poc_admission,
            snapshot_store,
            memory_monitor,
            ebpf_client: std::env::var("STOA_EBPF_DAEMON_URL")
                .ok()
                .map(|url| Arc::new(crate::ebpf::EbpfSyncClient::new(&url))),
            #[cfg(feature = "pingora")]
            pingora_pool: {
                let pool = PingoraPool::new();
                tracing::info!("Pingora connection pool initialized (shared cross-worker)");
                Some(Arc::new(pool))
            },
        })
    }

    pub fn policy_ready(&self) -> bool {
        let policy = self.uac_enforcer.policy_engine();
        !is_regulated_profile(self.config.environment)
            || (policy.is_enabled() && policy.is_loaded())
    }

    /// True when running in dev mode without a Control Plane or startup policy tenants.
    ///
    /// Scoped dev-only exception allowing local standalone runs without a Control Plane;
    /// staging/prod and any configuration with a Control Plane URL or startup policy
    /// tenants keep ADR-070 fail-closed readiness gating.
    pub fn is_standalone_dev(&self) -> bool {
        self.config.environment == Environment::Dev
            && self
                .config
                .control_plane_url
                .as_deref()
                .is_none_or(|url| url.trim().is_empty())
            && self.config.policy_boot_tenants.is_empty()
    }

    pub fn restore_subscriptions(&self) {
        if let Some(sync) = &self.subscription_sync {
            if let Err(error) = sync.registry.restore() {
                tracing::warn!(%error,"Could not restore subscription snapshot");
            }
        }
    }

    pub(crate) fn start_subscription_sync(&self) {
        if let Some(sync) = &self.subscription_sync {
            sync.start();
        }
    }

    /// Start background tasks
    pub fn start_background_tasks(&self) {
        self.start_subscription_sync();
        if self.config.allows_explicit_local_dev_access() {
            tracing::warn!(
                mode = "explicit_local_dev",
                local_tenant = crate::auth::tenant::LOCAL_DEV_TENANT,
                "Local unauthenticated MCP tool access is enabled with a restricted local identity; restricted to explicit local dev without Keycloak and without a Control Plane. Set STOA_KEYCLOAK_URL or STOA_CONTROL_PLANE_URL to make JWT authentication mandatory again."
            );
        }

        match &self.tool_permissions {
            Some(permissions) if !self.config.policy_boot_tenants.is_empty() => {
                permissions.spawn_policy_refresher(self.config.policy_boot_tenants.clone());
            }
            None if self.is_standalone_dev() => {
                tracing::info!(
                    mode = "local_dev",
                    "Control Plane not configured; running in local dev mode without Control Plane tool policies. Set STOA_CONTROL_PLANE_URL and STOA_POLICY_BOOT_TENANTS for Control Plane tool policies, and STOA_KEYCLOAK_URL for JWT user authentication."
                );
            }
            _ => tracing::error!(
                reason = "startup_policy_inputs_missing",
                "No Control Plane URL or no startup policy tenants; readiness stays failed"
            ),
        }

        if let Some(forwarder) = &self.audit_forwarder {
            tokio::spawn(forwarder.clone().run());
        }

        // Start memory budget polling (CAB-1829)
        self.memory_monitor.start_polling();

        // Start prompt cache file watcher (CAB-1123)
        if let Some(ref watch_dir) = self.config.prompt_cache_watch_dir {
            crate::cache::watcher::spawn_cache_file_watcher(
                watch_dir.clone(),
                self.prompt_cache.clone(),
            );
        }

        // Start session cleanup
        self.session_manager.clone().start_cleanup_task();

        // Start rate limiter cleanup
        self.rate_limiter.clone().start_cleanup_task();

        // Contract quota windows need cleanup even when generic quotas are disabled.
        self.consumer_rate_limiter.clone().start_cleanup_task();
        if self.config.quota_enforcement_enabled {
            self.quota_manager.clone().start_reset_task();
        }

        // Start event buffer cleanup (CAB-1179)
        self.event_buffer.clone().start_cleanup_task();

        // Start token budget sync task (CAB-1337 Phase 2)
        if let Some(ref tracker) = self.token_budget {
            TokenBudgetTracker::spawn_sync_task(tracker.clone());
        }

        // Start budget cache refresh task (CAB-1456)
        if let Some(ref cache) = self.budget_cache {
            cache.clone().start_refresh_task();
        }

        // Start route reload watch loop (CAB-1828)
        if !self.config.standalone
            && self.config.route_reload_enabled
            && self.config.normalized_control_plane_url().is_some()
        {
            let reload_state = self.clone();
            let interval_secs = self.config.route_reload_interval_secs;
            tokio::spawn(async move {
                let mut interval =
                    tokio::time::interval(tokio::time::Duration::from_secs(interval_secs));
                // Skip the first immediate tick — startup already has the latest routes
                interval.tick().await;
                loop {
                    interval.tick().await;
                    match crate::handlers::admin::reload_routes_from_cp(&reload_state).await {
                        Ok(count) => {
                            crate::metrics::record_route_reload("watch", "success", count);
                            tracing::debug!(routes = count, "Route table reloaded (watch loop)");
                        }
                        Err(e) => {
                            crate::metrics::record_route_reload("watch", "error", 0);
                            tracing::warn!(error = %e, "Route reload watch loop failed");
                        }
                    }
                }
            });
            tracing::info!(
                interval_secs = interval_secs,
                "Route reload watch loop started (CAB-1828)"
            );
        }

        // Start snapshot eviction task (CAB-1645)
        if self.snapshot_store.is_enabled() {
            let store = self.snapshot_store.clone();
            tokio::spawn(async move {
                let mut interval = tokio::time::interval(tokio::time::Duration::from_secs(60));
                loop {
                    interval.tick().await;
                    store.evict_expired();
                }
            });
            tracing::info!("Snapshot eviction background task started (60s interval)");
        }

        // Start zombie reaper (CAB-362)
        if let Some(ref zd) = self.zombie_detector {
            let zombie_detector = zd.clone();
            let session_manager = self.session_manager.clone();
            tokio::spawn(async move {
                let mut interval = tokio::time::interval(tokio::time::Duration::from_secs(60));
                loop {
                    interval.tick().await;
                    async {
                        // Mark zombies first
                        zombie_detector.check_zombies().await;
                        // Reap dead sessions and cross-remove from SessionManager
                        let reaped = zombie_detector.reap_dead_sessions().await;
                        for id in &reaped {
                            session_manager.remove(id).await;
                        }
                    }
                    .instrument(tracing::info_span!(
                        "governance.zombie_reap",
                        otel.kind = "internal"
                    ))
                    .await;
                }
            });
            tracing::info!("Zombie reaper background task started (60s interval)");
        }
    }
}

pub fn resolve_policy_engine(config: &Config) -> PolicyEngine {
    let regulated = is_regulated_profile(config.environment);

    if regulated && !config.policy_enabled {
        panic!("policy engine unavailable in regulated profile: policy_enabled=false");
    }
    if regulated && config.policy_path.is_none() {
        panic!("policy engine unavailable in regulated profile: policy_path is required");
    }
    if regulated
        && config
            .policy_path
            .as_ref()
            .is_some_and(|path| !Path::new(path).exists())
    {
        panic!("policy engine unavailable in regulated profile: policy file missing");
    }
    if !regulated && !config.policy_enabled {
        tracing::warn!(
            reason = "policy_disabled_in_dev",
            "Policy engine disabled in dev profile; using permissive mode"
        );
    }

    let policy_config = PolicyEngineConfig {
        policy_path: config.policy_path.clone(),
        enabled: config.policy_enabled,
        ..PolicyEngineConfig::default()
    };

    match PolicyEngine::new(policy_config) {
        Ok(engine) => engine,
        Err(error) if regulated => {
            panic!("policy engine unavailable in regulated profile: {error}");
        }
        Err(error) => {
            tracing::warn!(error = %error, "Policy engine init failed in dev; using disabled fallback");
            PolicyEngine::new(PolicyEngineConfig {
                enabled: false,
                ..PolicyEngineConfig::default()
            })
            .expect("dev disabled policy engine")
        }
    }
}

fn is_regulated_profile(environment: Environment) -> bool {
    matches!(environment, Environment::Prod | Environment::Staging)
}

/// UAC Enforcer using OPA Policy Engine
///
/// Evaluates scope-based access control policies for tool invocations.
/// Implements ADR-012 12-Scope Model.
pub struct UacEnforcer {
    policy_engine: Arc<PolicyEngine>,
}

/// Caller identity context for UAC policy evaluation.
#[derive(Debug, Clone)]
pub struct PolicyCallerCtx {
    /// Trusted registry ownership; None is an explicitly global tool.
    pub resource_tenant_id: Option<String>,
    pub user_id: Option<String>,
    pub user_email: Option<String>,
    pub scopes: Vec<String>,
    pub roles: Vec<String>,
}

impl UacEnforcer {
    /// Create a new UAC enforcer with the given policy engine
    pub fn new(policy_engine: Arc<PolicyEngine>) -> Self {
        Self { policy_engine }
    }

    /// Get a reference to the policy engine (for SIGHUP reload)
    pub fn policy_engine(&self) -> &Arc<PolicyEngine> {
        &self.policy_engine
    }

    /// Check if a tool invocation is allowed (legacy signature for compatibility)
    pub async fn check(&self, tenant_id: &str, action: Action) -> Result<(), String> {
        // Legacy check with empty context — allows all by default for backwards compat
        // New code should use check_with_context() for proper policy evaluation
        self.check_with_context(
            PolicyCallerCtx {
                resource_tenant_id: None,
                user_id: None,
                user_email: None,
                scopes: vec!["stoa:read".to_string()],
                roles: vec![],
            },
            tenant_id,
            "unknown",
            action,
        )
    }

    /// Check if a tool invocation is allowed with full context
    ///
    /// This is the primary method for policy evaluation. It builds a PolicyInput
    /// from the provided context and evaluates it against the OPA policy.
    pub fn check_with_context(
        &self,
        caller: PolicyCallerCtx,
        tenant_id: &str,
        tool_name: &str,
        action: Action,
    ) -> Result<(), String> {
        self.check_with_source_rights(caller, tenant_id, tool_name, action, None, false)
    }

    pub(crate) fn check_with_source_rights(
        &self,
        caller: PolicyCallerCtx,
        tenant_id: &str,
        tool_name: &str,
        action: Action,
        source_rights: Option<SourceRightsContext>,
        listing: bool,
    ) -> Result<(), String> {
        let mut input = PolicyInput::new(
            caller.user_id,
            caller.user_email,
            tenant_id.to_string(),
            tool_name.to_string(),
            action,
            caller.scopes,
            caller.roles,
        );

        input.resource_tenant_id = caller.resource_tenant_id;
        input.source_rights = source_rights;
        input.listing = listing;

        match self.policy_engine.evaluate(&input) {
            PolicyDecision::Allow => Ok(()),
            PolicyDecision::Deny { reason } => Err(reason),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Environment;
    use serde_json::Value;
    use std::io::Write;

    async fn mock_validation(server: &wiremock::MockServer, route: &str, body: Value) -> AppState {
        use wiremock::matchers::{body_json, header, method, path};
        use wiremock::{Mock, ResponseTemplate};

        Mock::given(method("POST"))
            .and(path(format!("/v1/subscriptions/{route}")))
            .and(header("X-Gateway-Key", "gateway-service"))
            .and(body_json(body))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "valid": true, "tenant_id": "demo", "subscription_id": "sub",
                "oauth_client_id": "consumer", "api_id": "orders", "security_profile": "oauth2_public", "expires_at": null
            })))
            .expect(1)
            .mount(server)
            .await;
        AppState::new(Config {
            standalone: false,
            control_plane_url: Some(server.uri()),
            control_plane_api_key: Some("gateway-service".into()),
            ..Config::default()
        })
    }

    #[tokio::test]
    async fn regression_validate_key_sends_gateway_key() {
        let server = wiremock::MockServer::start().await;
        let consumer_key = "consumer-key";
        let body = serde_json::json!({"api_key": consumer_key});
        let state = mock_validation(&server, "validate-key", body).await;
        let validator = state.api_key_validator;
        validator.validate("consumer-key").await.unwrap();
    }

    #[tokio::test]
    async fn regression_validate_subscription_sends_gateway_key() {
        let server = wiremock::MockServer::start().await;
        let body = serde_json::json!({"oauth_client_id": "consumer", "api_id": "orders"});
        let state = mock_validation(&server, "validate-subscription", body).await;
        let validator = state.subscription_validator;
        validator
            .validate("demo", "consumer", "orders")
            .await
            .unwrap();
    }

    fn make_disabled_enforcer() -> UacEnforcer {
        let engine = PolicyEngine::new(PolicyEngineConfig {
            enabled: false,
            ..PolicyEngineConfig::default()
        })
        .expect("disabled engine");
        UacEnforcer::new(Arc::new(engine))
    }

    fn make_enabled_enforcer() -> UacEnforcer {
        let engine = PolicyEngine::new(PolicyEngineConfig {
            enabled: true,
            ..PolicyEngineConfig::default()
        })
        .expect("enabled engine");
        UacEnforcer::new(Arc::new(engine))
    }

    fn config_with_policy(environment: Environment, policy_enabled: bool) -> Config {
        Config {
            environment,
            policy_enabled,
            ..Config::default()
        }
    }

    // regression for CAB-2227
    #[test]
    #[should_panic(expected = "policy engine unavailable in regulated profile")]
    fn regression_gateway_boot_fails_when_policy_file_missing_in_prod() {
        AppState::new(config_with_policy(Environment::Prod, true));
    }

    // regression for CAB-2227
    #[test]
    #[should_panic(expected = "policy engine unavailable in regulated profile")]
    fn regression_gateway_boot_fails_when_policy_file_corrupt_in_prod() {
        let mut file = tempfile::NamedTempFile::new().expect("temp policy file");
        writeln!(file, "package stoa.authz\nallow if {{").expect("write corrupt policy");
        let mut config = config_with_policy(Environment::Prod, true);
        config.policy_path = Some(file.path().display().to_string());

        AppState::new(config);
    }

    // regression for CAB-2227
    #[test]
    fn regression_gateway_allows_policy_disabled_only_in_dev_profile() {
        let dev_engine = AppState::new(config_with_policy(Environment::Dev, false));
        assert!(!dev_engine.uac_enforcer.policy_engine().is_enabled());
        assert!(dev_engine.policy_ready());

        let prod_result = std::panic::catch_unwind(|| {
            AppState::new(config_with_policy(Environment::Prod, false));
        });
        assert!(prod_result.is_err());
    }

    // regression for CAB-2227
    #[test]
    #[should_panic(expected = "policy engine unavailable in regulated profile")]
    fn regression_gateway_boot_fails_when_policy_file_missing_in_staging() {
        AppState::new(config_with_policy(Environment::Staging, true));
    }

    #[test]
    fn disabled_enforcer_constructs() {
        let enforcer = make_disabled_enforcer();
        let _engine = enforcer.policy_engine();
    }

    #[test]
    fn enabled_enforcer_constructs() {
        let enforcer = make_enabled_enforcer();
        let _engine = enforcer.policy_engine();
    }

    #[test]
    fn enabled_enforcer_uses_registry_owner() {
        let enforcer = make_enabled_enforcer();
        for (owner, allowed) in [(Some("acme"), true), (Some("beta"), false), (None, true)] {
            let result = enforcer.check_with_context(
                PolicyCallerCtx {
                    resource_tenant_id: owner.map(str::to_string),
                    user_id: Some("user-1".into()),
                    user_email: None,
                    scopes: vec!["stoa:read".into()],
                    roles: vec![],
                },
                "acme",
                "example_tool",
                Action::Read,
            );
            assert_eq!(result.is_ok(), allowed);
        }
    }

    #[test]
    fn disabled_engine_allows_read() {
        let enforcer = make_disabled_enforcer();
        let result = enforcer.check_with_context(
            PolicyCallerCtx {
                resource_tenant_id: None,
                user_id: Some("user-1".into()),
                user_email: None,
                scopes: vec!["stoa:read".into()],
                roles: vec!["viewer".into()],
            },
            "tenant-1",
            "stoa_catalog",
            Action::Read,
        );
        assert!(result.is_ok());
    }

    #[test]
    fn disabled_engine_allows_admin() {
        let enforcer = make_disabled_enforcer();
        let result = enforcer.check_with_context(
            PolicyCallerCtx {
                resource_tenant_id: None,
                user_id: Some("admin".into()),
                user_email: Some("admin@test.com".into()),
                scopes: vec!["stoa:admin".into()],
                roles: vec!["cpi-admin".into()],
            },
            "tenant-1",
            "stoa_security",
            Action::ManageContracts,
        );
        assert!(result.is_ok());
    }

    #[test]
    fn disabled_engine_allows_write() {
        let enforcer = make_disabled_enforcer();
        let result = enforcer.check_with_context(
            PolicyCallerCtx {
                resource_tenant_id: None,
                user_id: None,
                user_email: None,
                scopes: vec![],
                roles: vec![],
            },
            "tenant-1",
            "stoa_subscription",
            Action::Create,
        );
        assert!(result.is_ok());
    }

    #[tokio::test]
    async fn legacy_check_disabled_engine_allows() {
        let enforcer = make_disabled_enforcer();
        let result = enforcer.check("tenant-1", Action::Read).await;
        assert!(result.is_ok());
    }

    #[test]
    fn start_time_tracks_uptime() {
        let before = Instant::now();
        std::thread::sleep(std::time::Duration::from_millis(10));
        let state = AppState::new(Config::default());
        let elapsed = state.start_time.elapsed();
        // start_time should have been set during AppState::new,
        // so elapsed should be small (well under 1 second)
        assert!(elapsed.as_secs() < 1);
        assert!(state.start_time >= before);
    }

    #[tokio::test]
    async fn dev_without_control_plane_skips_cp_client_and_startup_policy_error() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        let state = AppState::new(Config {
            environment: Environment::Dev,
            control_plane_url: None,
            policy_boot_tenants: Vec::new(),
            budget_enforcement_enabled: true,
            billing_api_url: None,
            quota_enforcement_enabled: false,
            ..Config::default()
        });
        assert!(state.control_plane.is_none());
        assert!(state.tool_permissions.is_none());
        assert!(state.budget_cache.is_none());
        assert!(state.is_standalone_dev());

        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_writer(logs.clone())
            .with_ansi(false)
            .finish();
        let _guard = tracing::subscriber::set_default(subscriber);
        state.start_background_tasks();
        let captured = String::from_utf8(logs.0.lock().clone()).unwrap();

        assert!(
            !captured.contains("startup_policy_inputs_missing"),
            "unexpected startup policy error in dev without CP: {captured}"
        );
        assert!(captured.contains("STOA_CONTROL_PLANE_URL"), "{captured}");
        assert!(captured.contains("STOA_POLICY_BOOT_TENANTS"), "{captured}");
        assert!(captured.contains("STOA_KEYCLOAK_URL"), "{captured}");
    }

    #[tokio::test]
    async fn dev_with_control_plane_and_no_policy_boot_tenants_logs_startup_policy_error() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        let state = AppState::new(Config {
            environment: Environment::Dev,
            control_plane_url: Some("http://127.0.0.1:1".to_string()),
            policy_boot_tenants: Vec::new(),
            quota_enforcement_enabled: false,
            ..Config::default()
        });
        assert!(state.control_plane.is_some());
        assert!(state.tool_permissions.is_some());
        assert!(!state.is_standalone_dev());

        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_writer(logs.clone())
            .with_ansi(false)
            .finish();
        let _guard = tracing::subscriber::set_default(subscriber);
        state.start_background_tasks();
        let captured = String::from_utf8(logs.0.lock().clone()).unwrap();

        assert!(
            captured.contains("startup_policy_inputs_missing"),
            "expected startup_policy_inputs_missing error: {captured}"
        );
    }

    #[tokio::test]
    async fn regression_route_reload_watch_requires_non_blank_control_plane_url() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        for (url, should_start) in [("", false), ("  ", false), ("http://127.0.0.1:1", true)] {
            let state = AppState::new(Config {
                standalone: false,
                route_reload_enabled: true,
                control_plane_url: Some(url.to_string()),
                ..Config::default()
            });
            let logs = LogBuffer::default();
            let subscriber = tracing_subscriber::fmt()
                .with_writer(logs.clone())
                .with_ansi(false)
                .finish();
            tracing::subscriber::with_default(subscriber, || state.start_background_tasks());

            let captured = String::from_utf8(logs.0.lock().clone()).unwrap();
            assert_eq!(
                captured.contains("Route reload watch loop started"),
                should_start,
                "unexpected route reload startup for control-plane URL {url:?}: {captured}"
            );
        }
    }

    #[tokio::test]
    async fn regulated_profiles_without_control_plane_log_startup_policy_error() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        let mut policy_file = tempfile::NamedTempFile::new().expect("temp policy file");
        write!(
            policy_file,
            "{}",
            PolicyEngineConfig::default().default_policy
        )
        .expect("write policy");
        let policy_path = policy_file.path().display().to_string();

        for environment in [Environment::Staging, Environment::Prod] {
            let state = AppState::new(Config {
                environment,
                policy_enabled: true,
                policy_path: Some(policy_path.clone()),
                control_plane_url: None,
                policy_boot_tenants: Vec::new(),
                quota_enforcement_enabled: false,
                ..Config::default()
            });
            assert!(state.control_plane.is_none(), "{environment:?}");
            assert!(!state.is_standalone_dev(), "{environment:?}");

            let logs = LogBuffer::default();
            let subscriber = tracing_subscriber::fmt()
                .with_writer(logs.clone())
                .with_ansi(false)
                .finish();
            let _guard = tracing::subscriber::set_default(subscriber);
            state.start_background_tasks();
            let captured = String::from_utf8(logs.0.lock().clone()).unwrap();

            assert!(
                captured.contains("startup_policy_inputs_missing"),
                "expected startup_policy_inputs_missing in {environment:?}: {captured}"
            );
        }
    }

    #[tokio::test]
    async fn explicit_local_dev_emits_single_startup_warn_and_implicit_dev_does_not() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;

        // Implicit dev: standalone readiness still works, no explicit-local-dev WARN.
        let implicit = AppState::new(Config {
            quota_enforcement_enabled: false,
            ..Config::default()
        });
        assert!(implicit.is_standalone_dev());
        assert!(!implicit.config.allows_explicit_local_dev_access());

        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_writer(logs.clone())
            .with_ansi(false)
            .finish();
        {
            let _guard = tracing::subscriber::set_default(subscriber);
            implicit.start_background_tasks();
        }
        let implicit_captured = String::from_utf8(logs.0.lock().clone()).unwrap();
        assert!(
            !implicit_captured.contains("explicit_local_dev"),
            "implicit dev must not emit explicit_local_dev warning: {implicit_captured}"
        );

        // Explicit dev with whitespace URLs: treated as unset, emits one WARN.
        let explicit = AppState::new(Config {
            environment: Environment::Dev,
            environment_explicit: true,
            keycloak_url: Some("  ".to_string()),
            control_plane_url: Some("".to_string()),
            quota_enforcement_enabled: false,
            ..Config::default()
        });
        assert!(explicit.jwt_validator.is_none());
        assert!(explicit.control_plane.is_none());
        assert!(explicit.config.allows_explicit_local_dev_access());

        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_writer(logs.clone())
            .with_ansi(false)
            .finish();
        {
            let _guard = tracing::subscriber::set_default(subscriber);
            explicit.start_background_tasks();
        }
        let explicit_captured = String::from_utf8(logs.0.lock().clone()).unwrap();
        assert_eq!(
            explicit_captured.matches("explicit_local_dev").count(),
            1,
            "expected a single explicit_local_dev WARN: {explicit_captured}"
        );
        assert!(explicit_captured.contains("WARN"), "{explicit_captured}");
        assert!(
            explicit_captured.contains("STOA_KEYCLOAK_URL"),
            "{explicit_captured}"
        );
        assert!(
            explicit_captured.contains("STOA_CONTROL_PLANE_URL"),
            "{explicit_captured}"
        );
    }
}
