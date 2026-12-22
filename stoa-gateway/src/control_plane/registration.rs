//! Gateway Auto-Registration (ADR-028)
//!
//! Implements the "Apple ecosystem" experience where gateways self-register
//! with the Control Plane at startup and maintain presence via heartbeat.
//!
//! Registration retries with exponential backoff (5s → 10s → 20s → ... → 300s max)
//! so that gateways that start before the Control Plane become visible once the
//! CP is ready (CAB-1915).
//!
//! # Example
//!
//! ```ignore
//! let registrar = GatewayRegistrar::new(
//!     "https://api.gostoa.dev".to_string(),
//!     "gw_secret_key".to_string(),
//! );
//!
//! // Start background registration + heartbeat (retries until CP is ready)
//! registrar.start_registration_and_heartbeat(config, state, 30);
//! ```

use serde::{Deserialize, Serialize};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::RwLock;
use tracing::{debug, error, info, warn};
use uuid::Uuid;

use crate::config::Config;
use crate::state::AppState;

/// Registration payload sent to Control Plane
#[derive(Debug, Clone, Serialize)]
pub struct RegistrationPayload {
    /// Hostname of this gateway instance
    pub hostname: String,

    /// Gateway mode (edge_mcp, sidecar, proxy, shadow)
    pub mode: String,

    /// Gateway version
    pub version: String,

    /// Environment (dev, staging, prod)
    pub environment: String,

    /// Declared capabilities
    pub capabilities: Vec<String>,

    /// Admin API URL for Control Plane to call back
    pub admin_url: String,

    /// Optional tenant restriction
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tenant_id: Option<String>,

    /// URL of the third-party gateway managed by this Link instance
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target_gateway_url: Option<String>,

    /// Public DNS URL of this gateway (e.g. https://mcp.gostoa.dev) for Console display (CAB-1940)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub public_url: Option<String>,

    /// Web UI URL of the third-party gateway managed by this Link instance
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ui_url: Option<String>,

    /// Canonical deployment topology mode (edge, connect, sidecar)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub deployment_mode: Option<String>,

    /// Gateway technology STOA fronts or controls
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target_gateway_type: Option<String>,

    /// Execution topology (native-edge, remote-agent, same-pod)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub topology: Option<String>,

    /// Optional sidecar proof evidence
    #[serde(skip_serializing_if = "Option::is_none")]
    pub topology_proof: Option<serde_json::Value>,
}

/// Heartbeat payload sent every 30 seconds
#[derive(Debug, Clone, Serialize)]
pub struct HeartbeatPayload {
    /// Uptime in seconds
    pub uptime_seconds: u64,

    /// Number of registered routes
    pub routes_count: usize,

    /// Number of registered policies
    pub policies_count: usize,

    /// Number of discovered APIs / tools (CAB-1916)
    pub discovered_apis: usize,

    /// Total requests processed (optional)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub requests_total: Option<u64>,

    /// Current error rate (optional)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error_rate: Option<f64>,
}

/// Response from Control Plane registration
#[derive(Debug, Clone, Deserialize)]
pub struct RegistrationResponse {
    /// Assigned gateway ID
    pub id: Uuid,

    /// Gateway name (derived from hostname-mode-env)
    pub name: String,

    /// Current status
    pub status: String,
}

/// Error types for registration operations
#[derive(Debug, thiserror::Error)]
pub enum RegistrationError {
    #[error("HTTP request failed: {0}")]
    HttpError(#[from] reqwest::Error),

    #[error("Invalid API key")]
    InvalidApiKey,

    #[error("Gateway not found (purged from Control Plane)")]
    NotFound,

    #[error("Control Plane unreachable: {0}")]
    Unreachable(String),

    #[error("Registration rejected: {0}")]
    Rejected(String),

    #[error("Hostname detection failed: {0}")]
    HostnameError(String),
}

/// Gateway registrar for auto-registration with Control Plane
pub struct GatewayRegistrar {
    /// HTTP client for Control Plane API
    client: reqwest::Client,

    /// Control Plane base URL
    cp_url: String,

    /// API key for authentication
    api_key: String,

    /// Assigned gateway ID (after registration)
    gateway_id: RwLock<Option<Uuid>>,

    /// Start time for uptime calculation
    start_time: std::time::Instant,
}

impl GatewayRegistrar {
    /// Create a new registrar
    pub fn new(cp_url: String, api_key: String) -> Self {
        Self::with_client(cp_url, api_key, reqwest::Client::new())
    }

    pub fn with_client(cp_url: String, api_key: String, client: reqwest::Client) -> Self {
        Self {
            client,
            cp_url,
            api_key,
            gateway_id: RwLock::new(None),
            start_time: std::time::Instant::now(),
        }
    }

    /// Register this gateway with the Control Plane
    ///
    /// Returns the assigned gateway ID on success.
    pub async fn register(&self, config: &Config) -> Result<Uuid, RegistrationError> {
        let hostname = self.get_hostname()?;
        let mode = config.gateway_mode.to_string();
        let capabilities = self.detect_capabilities(config);
        let topology_proof =
            config
                .topology_proof
                .as_deref()
                .and_then(|raw| match serde_json::from_str(raw) {
                    Ok(value) => Some(value),
                    Err(error) => {
                        warn!(error = %error, "Ignoring invalid STOA_TOPOLOGY_PROOF JSON");
                        None
                    }
                });

        let payload = RegistrationPayload {
            hostname: hostname.clone(),
            mode: mode.clone(),
            version: env!("CARGO_PKG_VERSION").to_string(),
            environment: config.environment.to_string(),
            capabilities,
            admin_url: config
                .advertise_url
                .clone()
                .unwrap_or_else(|| format!("http://{}:{}", hostname, config.port)),
            tenant_id: None, // Platform-wide gateway
            target_gateway_url: config.target_gateway_url.clone(),
            public_url: config.gateway_public_url.clone(),
            ui_url: config.gateway_ui_url.clone(),
            deployment_mode: config.deployment_mode.clone(),
            target_gateway_type: config.target_gateway_type.clone(),
            topology: config.topology.clone(),
            topology_proof,
        };

        info!(
            hostname = %payload.hostname,
            mode = %payload.mode,
            environment = %payload.environment,
            "Registering gateway with Control Plane"
        );

        let url = format!("{}/v1/internal/gateways/register", self.cp_url);

        let response = self
            .client
            .post(&url)
            .timeout(Duration::from_secs(30))
            .header("X-Gateway-Key", &self.api_key)
            .header("Content-Type", "application/json")
            .json(&payload)
            .send()
            .await?;

        match response.status() {
            status if status.is_success() => {
                let reg_response: RegistrationResponse = response.json().await?;
                info!(
                    gateway_id = %reg_response.id,
                    name = %reg_response.name,
                    "Gateway registered successfully"
                );

                // Store the gateway ID
                *self.gateway_id.write().await = Some(reg_response.id);

                Ok(reg_response.id)
            }
            reqwest::StatusCode::UNAUTHORIZED => {
                error!("Invalid API key for gateway registration");
                Err(RegistrationError::InvalidApiKey)
            }
            reqwest::StatusCode::FORBIDDEN => {
                error!("Gateway registration forbidden - check API key configuration");
                Err(RegistrationError::InvalidApiKey)
            }
            status => {
                error!(status = %status, "Gateway registration failed");
                Err(RegistrationError::Rejected(format!("Status {status}")))
            }
        }
    }

    /// Start background registration with retry, then heartbeat loop (CAB-1915).
    ///
    /// In K8s, the gateway may start before the Control Plane API is ready.
    /// This method retries registration with exponential backoff (5s → 300s max),
    /// then starts the heartbeat loop once registered.
    pub fn start_registration_and_heartbeat(
        self: Arc<Self>,
        config: Config,
        state: Arc<AppState>,
        heartbeat_interval_secs: u64,
    ) {
        let registrar = self.clone();

        tokio::spawn(async move {
            const INITIAL_DELAY_SECS: u64 = 5;
            const MAX_DELAY_SECS: u64 = 300;

            let mut delay_secs = INITIAL_DELAY_SECS;
            let mut attempt = 0u32;

            loop {
                attempt += 1;

                match registrar.register(&config).await {
                    Ok(id) => {
                        if attempt > 1 {
                            info!(
                                gateway_id = %id,
                                attempts = attempt,
                                "Registered with Control Plane after retry"
                            );
                        } else {
                            info!(gateway_id = %id, "Registered with Control Plane");
                        }
                        // Registration succeeded — run heartbeat loop
                        let needs_reregister = registrar
                            .run_heartbeat_loop(&state, heartbeat_interval_secs)
                            .await;

                        if needs_reregister {
                            // Gateway was purged — reset backoff and re-register
                            info!("Re-registration requested, restarting registration loop");
                            delay_secs = INITIAL_DELAY_SECS;
                            attempt = 0;
                            continue;
                        }
                        return; // heartbeat loop stopped permanently
                    }
                    Err(RegistrationError::InvalidApiKey) => {
                        error!(
                            "Gateway registration rejected: invalid API key — \
                             check STOA_CONTROL_PLANE_API_KEY. Will not retry."
                        );
                        return; // Permanent failure, no point retrying
                    }
                    Err(e) => {
                        warn!(
                            error = %e,
                            attempt = attempt,
                            retry_in_secs = delay_secs,
                            "Registration failed, will retry"
                        );
                        tokio::time::sleep(Duration::from_secs(delay_secs)).await;
                        delay_secs = (delay_secs * 2).min(MAX_DELAY_SECS);
                    }
                }
            }
        });
    }

    /// Start background heartbeat loop
    ///
    /// Spawns a tokio task that sends heartbeats at the configured interval.
    /// Note: this method does not handle re-registration. Use
    /// `start_registration_and_heartbeat` for the full lifecycle.
    pub fn start_heartbeat(self: Arc<Self>, state: Arc<AppState>, interval_secs: u64) {
        let registrar = self.clone();

        tokio::spawn(async move {
            let needs_reregister = registrar.run_heartbeat_loop(&state, interval_secs).await;
            if needs_reregister {
                warn!("Gateway purged but start_heartbeat has no registration context — heartbeat stopped");
            }
        });
    }

    /// Internal heartbeat loop — sends heartbeats at the configured interval.
    ///
    /// Returns `true` if re-registration is needed (gateway was purged from CP),
    /// `false` if the loop should stop permanently.
    async fn run_heartbeat_loop(&self, state: &AppState, interval_secs: u64) -> bool {
        let mut interval = tokio::time::interval(Duration::from_secs(interval_secs));
        let mut consecutive_not_found = 0u32;
        const RE_REGISTER_THRESHOLD: u32 = 3;

        loop {
            interval.tick().await;

            let gateway_id = *self.gateway_id.read().await;

            if let Some(id) = gateway_id {
                let payload = HeartbeatPayload {
                    uptime_seconds: self.start_time.elapsed().as_secs(),
                    routes_count: state.route_registry.count(),
                    policies_count: state.policy_registry.count(),
                    discovered_apis: state.tool_registry.count(),
                    requests_total: Some(crate::metrics::get_requests_total()),
                    error_rate: Some(crate::metrics::get_error_rate()),
                };

                match self.send_heartbeat(id, payload).await {
                    Ok(()) => {
                        consecutive_not_found = 0;
                        debug!(gateway_id = %id, "Heartbeat sent");
                    }
                    Err(RegistrationError::NotFound) => {
                        consecutive_not_found += 1;
                        warn!(
                            gateway_id = %id,
                            consecutive = consecutive_not_found,
                            "Heartbeat 404 — gateway not found on Control Plane"
                        );
                        if consecutive_not_found >= RE_REGISTER_THRESHOLD {
                            warn!(
                                gateway_id = %id,
                                "Gateway purged from Control Plane, re-registering"
                            );
                            *self.gateway_id.write().await = None;
                            return true; // Signal re-registration needed
                        }
                    }
                    Err(e) => {
                        warn!(error = %e, "Failed to send heartbeat");
                    }
                }
            }
        }
    }

    /// Send a single heartbeat
    async fn send_heartbeat(
        &self,
        gateway_id: Uuid,
        payload: HeartbeatPayload,
    ) -> Result<(), RegistrationError> {
        let url = format!(
            "{}/v1/internal/gateways/{}/heartbeat",
            self.cp_url, gateway_id
        );

        let response = self
            .client
            .post(&url)
            .timeout(Duration::from_secs(30))
            .header("X-Gateway-Key", &self.api_key)
            .header("Content-Type", "application/json")
            .json(&payload)
            .send()
            .await?;

        if response.status().is_success() {
            Ok(())
        } else if response.status() == reqwest::StatusCode::NOT_FOUND {
            Err(RegistrationError::NotFound)
        } else {
            Err(RegistrationError::Rejected(format!(
                "Heartbeat failed: {}",
                response.status()
            )))
        }
    }

    /// Get the stable instance name for registration.
    ///
    /// Uses STOA_INSTANCE_NAME env var if set (stable across pod restarts),
    /// otherwise falls back to the pod hostname (changes on every rollout).
    fn get_hostname(&self) -> Result<String, RegistrationError> {
        if let Ok(name) = std::env::var("STOA_INSTANCE_NAME") {
            if !name.is_empty() {
                return Ok(name);
            }
        }
        hostname::get()
            .map(|h| h.to_string_lossy().to_string())
            .map_err(|e| RegistrationError::HostnameError(e.to_string()))
    }

    /// Detect capabilities based on configuration
    fn detect_capabilities(&self, config: &Config) -> Vec<String> {
        let mut caps = vec![
            "rest".to_string(),     // Always support REST
            "oidc".to_string(),     // OIDC enforcement
            "metering".to_string(), // Usage metering
        ];

        // MCP support depends on mode
        match config.gateway_mode {
            crate::mode::GatewayMode::EdgeMcp => {
                caps.push("mcp".to_string());
                caps.push("sse".to_string());
            }
            crate::mode::GatewayMode::Sidecar => {
                caps.push("ext_authz".to_string());
            }
            crate::mode::GatewayMode::Proxy => {
                caps.push("rate_limiting".to_string());
            }
            crate::mode::GatewayMode::Shadow => {
                caps.push("traffic_capture".to_string());
            }
        }

        // Rate limiting if configured
        if config.rate_limit_default.is_some() && !caps.contains(&"rate_limiting".to_string()) {
            caps.push("rate_limiting".to_string());
        }

        // Policy engine
        if config.policy_enabled {
            caps.push("policy".to_string());
        }

        caps
    }

    /// Get the registered gateway ID (if any)
    pub async fn gateway_id(&self) -> Option<Uuid> {
        *self.gateway_id.read().await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;
    use crate::mode::GatewayMode;
    use wiremock::matchers::{header, method, path};
    use wiremock::{Mock, MockServer, ResponseTemplate};

    #[test]
    fn test_registration_payload_serialization() {
        let payload = RegistrationPayload {
            hostname: "gateway-abc123".to_string(),
            mode: "edge_mcp".to_string(),
            version: "0.1.0".to_string(),
            environment: "dev".to_string(),
            capabilities: vec!["rest".to_string(), "mcp".to_string()],
            admin_url: "http://gateway-abc123:8080".to_string(),
            tenant_id: None,
            target_gateway_url: None,
            public_url: None,
            ui_url: None,
            deployment_mode: None,
            target_gateway_type: None,
            topology: None,
            topology_proof: None,
        };

        let json = serde_json::to_string(&payload).expect("Should serialize");
        assert!(json.contains("gateway-abc123"));
        assert!(json.contains("edge_mcp"));
        assert!(!json.contains("tenant_id")); // None should be skipped
        assert!(!json.contains("target_gateway_url")); // None should be skipped
        assert!(!json.contains("public_url")); // None should be skipped
        assert!(!json.contains("ui_url")); // None should be skipped
        assert!(!json.contains("deployment_mode")); // None should be skipped
    }

    #[test]
    fn test_registration_payload_with_tenant() {
        let payload = RegistrationPayload {
            hostname: "gw-1".to_string(),
            mode: "sidecar".to_string(),
            version: "0.1.0".to_string(),
            environment: "staging".to_string(),
            capabilities: vec!["rest".to_string()],
            admin_url: "http://gw-1:8081".to_string(),
            tenant_id: Some("acme".to_string()),
            target_gateway_url: Some("https://webmethods-prod:5555".to_string()),
            public_url: Some("https://vps-wm-link.gostoa.dev".to_string()),
            ui_url: Some("https://vps-wm-ui.gostoa.dev".to_string()),
            deployment_mode: Some("connect".to_string()),
            target_gateway_type: Some("webmethods".to_string()),
            topology: Some("remote-agent".to_string()),
            topology_proof: None,
        };

        let json = serde_json::to_string(&payload).unwrap();
        assert!(json.contains("tenant_id"));
        assert!(json.contains("acme"));
        assert!(json.contains("target_gateway_url"));
        assert!(json.contains("webmethods-prod:5555"));
        assert!(json.contains("public_url"));
        assert!(json.contains("vps-wm-link.gostoa.dev"));
        assert!(json.contains("ui_url"));
        assert!(json.contains("vps-wm-ui.gostoa.dev"));
        assert!(json.contains("deployment_mode"));
        assert!(json.contains("remote-agent"));
    }

    #[test]
    fn test_heartbeat_payload_serialization() {
        let payload = HeartbeatPayload {
            uptime_seconds: 3600,
            routes_count: 10,
            policies_count: 5,
            discovered_apis: 3,
            requests_total: Some(1000),
            error_rate: None,
        };

        let json = serde_json::to_string(&payload).expect("Should serialize");
        assert!(json.contains("3600"));
        assert!(json.contains("1000"));
        assert!(json.contains("\"discovered_apis\":3"));
        assert!(!json.contains("error_rate")); // None should be skipped
    }

    #[test]
    fn test_heartbeat_payload_full() {
        let payload = HeartbeatPayload {
            uptime_seconds: 7200,
            routes_count: 5,
            policies_count: 3,
            discovered_apis: 8,
            requests_total: Some(5000),
            error_rate: Some(0.02),
        };

        let json = serde_json::to_string(&payload).unwrap();
        assert!(json.contains("error_rate"));
        assert!(json.contains("0.02"));
    }

    #[test]
    fn test_registrar_creation() {
        let registrar = GatewayRegistrar::new(
            "https://api.example.com".to_string(),
            "test-key".to_string(),
        );

        assert_eq!(registrar.cp_url, "https://api.example.com");
        assert_eq!(registrar.api_key, "test-key");
    }

    #[test]
    fn test_registration_response_deserialize() {
        let json = r#"{
            "id": "550e8400-e29b-41d4-a716-446655440000",
            "name": "gw-edge-dev",
            "status": "active"
        }"#;

        let resp: RegistrationResponse = serde_json::from_str(json).unwrap();
        assert_eq!(resp.name, "gw-edge-dev");
        assert_eq!(resp.status, "active");
    }

    #[test]
    fn test_registration_error_display() {
        let e = RegistrationError::InvalidApiKey;
        assert_eq!(e.to_string(), "Invalid API key");

        let e = RegistrationError::Unreachable("timeout".to_string());
        assert!(e.to_string().contains("timeout"));

        let e = RegistrationError::Rejected("duplicate".to_string());
        assert!(e.to_string().contains("duplicate"));

        let e = RegistrationError::HostnameError("no hostname".to_string());
        assert!(e.to_string().contains("no hostname"));
    }

    #[test]
    fn test_detect_capabilities_edge_mcp() {
        let registrar = GatewayRegistrar::new("http://cp".to_string(), "key".to_string());
        let config = Config {
            gateway_mode: GatewayMode::EdgeMcp,
            policy_enabled: true,
            ..Config::default()
        };

        let caps = registrar.detect_capabilities(&config);
        assert!(caps.contains(&"rest".to_string()));
        assert!(caps.contains(&"oidc".to_string()));
        assert!(caps.contains(&"metering".to_string()));
        assert!(caps.contains(&"mcp".to_string()));
        assert!(caps.contains(&"sse".to_string()));
        assert!(caps.contains(&"policy".to_string()));
    }

    #[test]
    fn test_detect_capabilities_sidecar() {
        let registrar = GatewayRegistrar::new("http://cp".to_string(), "key".to_string());
        let config = Config {
            gateway_mode: GatewayMode::Sidecar,
            policy_enabled: false,
            ..Config::default()
        };

        let caps = registrar.detect_capabilities(&config);
        assert!(caps.contains(&"ext_authz".to_string()));
        assert!(!caps.contains(&"mcp".to_string()));
        assert!(!caps.contains(&"policy".to_string()));
    }

    #[test]
    fn test_detect_capabilities_proxy_with_rate_limit() {
        let registrar = GatewayRegistrar::new("http://cp".to_string(), "key".to_string());
        let config = Config {
            gateway_mode: GatewayMode::Proxy,
            rate_limit_default: Some(1000),
            policy_enabled: false,
            ..Config::default()
        };

        let caps = registrar.detect_capabilities(&config);
        assert!(caps.contains(&"rate_limiting".to_string()));
    }

    #[test]
    fn test_detect_capabilities_shadow() {
        let registrar = GatewayRegistrar::new("http://cp".to_string(), "key".to_string());
        let config = Config {
            gateway_mode: GatewayMode::Shadow,
            policy_enabled: false,
            ..Config::default()
        };

        let caps = registrar.detect_capabilities(&config);
        assert!(caps.contains(&"traffic_capture".to_string()));
        assert!(!caps.contains(&"mcp".to_string()));
    }

    #[test]
    fn test_get_hostname() {
        let registrar = GatewayRegistrar::new("http://cp".to_string(), "key".to_string());
        let hostname = registrar.get_hostname();
        assert!(hostname.is_ok());
        assert!(!hostname.unwrap().is_empty());
    }

    /// Regression test for CAB-1895: auto-registration wrote pod hostname:8080
    /// instead of K8s service URL. When STOA_ADVERTISE_URL is set, registration
    /// must use it as admin_url.
    #[tokio::test]
    async fn regression_cab_1895_advertise_url_overrides_hostname() {
        let mock_server = MockServer::start().await;
        let gw_id = Uuid::new_v4();

        let expected_url = "http://stoa-gateway.stoa-system.svc.cluster.local:80";

        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .and(header("X-Gateway-Key", "test-key"))
            .and(wiremock::matchers::body_string_contains(expected_url))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "id": gw_id.to_string(),
                "name": "gw-edge-prod",
                "status": "active"
            })))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "test-key".to_string());
        let config = Config {
            advertise_url: Some(expected_url.to_string()),
            ..Config::default()
        };

        let result = registrar.register(&config).await;
        assert!(
            result.is_ok(),
            "Registration should succeed with advertise_url"
        );
        assert_eq!(result.unwrap(), gw_id);
    }

    /// When STOA_ADVERTISE_URL is not set, registration falls back to hostname:port.
    #[tokio::test]
    async fn test_register_without_advertise_url_uses_hostname() {
        let mock_server = MockServer::start().await;
        let gw_id = Uuid::new_v4();

        // Match any request — we just verify admin_url contains `:8080` (default port)
        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .and(wiremock::matchers::body_string_contains(":8080"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "id": gw_id.to_string(),
                "name": "gw-edge-dev",
                "status": "active"
            })))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "test-key".to_string());
        let config = Config {
            advertise_url: None,
            ..Config::default()
        };

        let result = registrar.register(&config).await;
        assert!(
            result.is_ok(),
            "Registration should succeed with hostname fallback"
        );
    }

    #[tokio::test]
    async fn test_gateway_id_initially_none() {
        let registrar = GatewayRegistrar::new("http://cp".to_string(), "key".to_string());
        assert!(registrar.gateway_id().await.is_none());
    }

    #[tokio::test]
    async fn test_register_success() {
        let mock_server = MockServer::start().await;

        let gw_id = Uuid::new_v4();
        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .and(header("X-Gateway-Key", "test-key"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "id": gw_id.to_string(),
                "name": "gw-edge-dev",
                "status": "active"
            })))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "test-key".to_string());
        let config = Config::default();

        let result = registrar.register(&config).await;
        assert!(result.is_ok());
        assert_eq!(result.unwrap(), gw_id);
        assert_eq!(registrar.gateway_id().await, Some(gw_id));
    }

    #[tokio::test]
    async fn test_register_unauthorized() {
        let mock_server = MockServer::start().await;

        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .respond_with(ResponseTemplate::new(401))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "bad-key".to_string());
        let config = Config::default();

        let result = registrar.register(&config).await;
        assert!(result.is_err());
        assert!(matches!(
            result.unwrap_err(),
            RegistrationError::InvalidApiKey
        ));
    }

    #[tokio::test]
    async fn test_register_forbidden() {
        let mock_server = MockServer::start().await;

        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .respond_with(ResponseTemplate::new(403))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "key".to_string());
        let config = Config::default();

        let result = registrar.register(&config).await;
        assert!(matches!(
            result.unwrap_err(),
            RegistrationError::InvalidApiKey
        ));
    }

    #[tokio::test]
    async fn test_register_server_error() {
        use crate::control_plane::tool_proxy::tests::LogBuffer;
        use tracing::instrument::WithSubscriber;

        const PRIVATE_MARKER: &str = "PRIVATE_MARKER";
        let mock_server = MockServer::start().await;

        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .respond_with(ResponseTemplate::new(500).set_body_string(PRIVATE_MARKER))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "key".to_string());
        let config = Config::default();

        // Keep a second dispatcher alive in case the parallel 503 test registers this callsite first.
        let _quiet = tracing::Dispatch::new(tracing::subscriber::NoSubscriber::new());
        let logs = LogBuffer::default();
        let subscriber = tracing_subscriber::fmt()
            .with_ansi(false)
            .with_writer(logs.clone())
            .finish();
        let error = registrar
            .register(&config)
            .with_subscriber(subscriber)
            .await
            .unwrap_err();

        assert!(matches!(
            &error,
            RegistrationError::Rejected(message) if message == "Status 500 Internal Server Error"
        ));
        assert_eq!(registrar.gateway_id().await, None);
        assert!(!error.to_string().contains(PRIVATE_MARKER));
        assert!(!format!("{error:?}").contains(PRIVATE_MARKER));

        let trace = String::from_utf8(logs.0.lock().clone()).unwrap();
        assert!(trace.contains("Gateway registration failed"));
        assert!(trace.contains("status=500"));
        assert!(!trace.contains(PRIVATE_MARKER));
    }

    #[tokio::test]
    async fn test_send_heartbeat_success() {
        let mock_server = MockServer::start().await;
        let gw_id = Uuid::new_v4();

        Mock::given(method("POST"))
            .and(path(format!("/v1/internal/gateways/{}/heartbeat", gw_id)))
            .and(header("X-Gateway-Key", "key"))
            .respond_with(ResponseTemplate::new(200))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "key".to_string());

        let payload = HeartbeatPayload {
            uptime_seconds: 60,
            routes_count: 5,
            policies_count: 2,
            discovered_apis: 3,
            requests_total: None,
            error_rate: None,
        };

        let result = registrar.send_heartbeat(gw_id, payload).await;
        assert!(result.is_ok());
    }

    #[tokio::test]
    async fn test_send_heartbeat_failure() {
        let mock_server = MockServer::start().await;
        let gw_id = Uuid::new_v4();

        Mock::given(method("POST"))
            .and(path(format!("/v1/internal/gateways/{}/heartbeat", gw_id)))
            .respond_with(ResponseTemplate::new(503))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "key".to_string());

        let payload = HeartbeatPayload {
            uptime_seconds: 60,
            routes_count: 0,
            policies_count: 0,
            discovered_apis: 0,
            requests_total: None,
            error_rate: None,
        };

        let result = registrar.send_heartbeat(gw_id, payload).await;
        assert!(result.is_err());
    }

    /// Regression test for CAB-1915: gateway that starts before CP API must
    /// retry registration until CP becomes available, then start heartbeat.
    /// The old code tried once at startup and silently gave up on failure,
    /// leaving the edge-mcp gateway invisible in the Console.
    #[tokio::test]
    async fn regression_cab_1915_retry_registration_on_cp_unavailable() {
        use std::sync::atomic::{AtomicU32, Ordering};

        let mock_server = MockServer::start().await;
        let gw_id = Uuid::new_v4();
        let attempt_count = Arc::new(AtomicU32::new(0));

        // First 2 attempts fail with 503 (CP not ready), third succeeds.
        let counter = attempt_count.clone();
        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .respond_with(move |_: &wiremock::Request| {
                let n = counter.fetch_add(1, Ordering::SeqCst);
                if n < 2 {
                    ResponseTemplate::new(503).set_body_string("service unavailable")
                } else {
                    ResponseTemplate::new(200).set_body_json(serde_json::json!({
                        "id": gw_id.to_string(),
                        "name": "gw-edgemcp-prod",
                        "status": "active"
                    }))
                }
            })
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "test-key".to_string());

        // Verify initial registration fails (simulating CP not ready)
        let config = Config::default();
        let result = registrar.register(&config).await;
        assert!(
            result.is_err(),
            "First attempt should fail (CP returns 503)"
        );

        // Second attempt also fails
        let result = registrar.register(&config).await;
        assert!(
            result.is_err(),
            "Second attempt should fail (CP returns 503)"
        );

        // Third attempt succeeds (CP is now ready)
        let result = registrar.register(&config).await;
        assert!(result.is_ok(), "Third attempt should succeed (CP is ready)");
        assert_eq!(result.unwrap(), gw_id);
        assert_eq!(attempt_count.load(Ordering::SeqCst), 3);
    }

    /// Regression: heartbeat 404 returns NotFound error (gateway purged from CP).
    /// This enables the heartbeat loop to detect purged instances and re-register.
    #[tokio::test]
    async fn regression_heartbeat_404_returns_not_found() {
        let mock_server = MockServer::start().await;
        let gw_id = Uuid::new_v4();

        Mock::given(method("POST"))
            .and(path(format!("/v1/internal/gateways/{}/heartbeat", gw_id)))
            .respond_with(ResponseTemplate::new(404).set_body_json(serde_json::json!({
                "detail": "Gateway instance not found"
            })))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "key".to_string());

        let payload = HeartbeatPayload {
            uptime_seconds: 3600,
            routes_count: 5,
            policies_count: 2,
            discovered_apis: 3,
            requests_total: None,
            error_rate: None,
        };

        let result = registrar.send_heartbeat(gw_id, payload).await;
        assert!(result.is_err());
        assert!(
            matches!(result.unwrap_err(), RegistrationError::NotFound),
            "404 should return NotFound, not generic Rejected"
        );
    }

    /// Regression test for CAB-1915: invalid API key should NOT be retried
    /// (permanent failure, not a transient issue).
    #[tokio::test]
    async fn regression_cab_1915_no_retry_on_invalid_api_key() {
        let mock_server = MockServer::start().await;

        Mock::given(method("POST"))
            .and(path("/v1/internal/gateways/register"))
            .respond_with(ResponseTemplate::new(401))
            .mount(&mock_server)
            .await;

        let registrar = GatewayRegistrar::new(mock_server.uri(), "bad-key".to_string());
        let config = Config::default();

        let result = registrar.register(&config).await;
        assert!(matches!(
            result.unwrap_err(),
            RegistrationError::InvalidApiKey
        ));
    }
}
