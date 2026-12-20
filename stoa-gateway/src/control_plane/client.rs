//! Control Plane API Client
//!
//! CAB-912: HTTP client for interacting with the FastAPI control plane.
//!
//! Operations:
//! - Create API record in database
//! - Update API state
//! - Rollback API creation on Git failure

use reqwest::Client;
use serde::{Deserialize, Serialize};
use thiserror::Error;
use tracing::{debug, error, info};

use crate::mcp::protocol::ApiState;
use crate::uac::Classification;

// =============================================================================
// Error Types
// =============================================================================

#[derive(Debug, Error)]
pub enum ControlPlaneError {
    #[error("HTTP request failed: {0}")]
    Http(#[from] reqwest::Error),

    #[error("API error: {status} - {message}")]
    Api { status: u16, message: String },

    #[error("API not found: {id}")]
    NotFound { id: String },

    #[error("API already exists: {name} in tenant {tenant}")]
    AlreadyExists { tenant: String, name: String },

    #[error("Rollback failed: {0}")]
    RollbackFailed(String),
}

// =============================================================================
// API Types
// =============================================================================

/// Request to create an API in the control plane.
#[derive(Debug, Clone, Serialize)]
pub struct CreateApiRequest {
    /// Tenant ID
    pub tenant_id: String,

    /// API name
    pub name: String,

    /// API endpoint
    pub endpoint: String,

    /// Classification
    pub classification: Classification,

    /// Applied policies
    pub policies: Vec<String>,

    /// Backend URL
    #[serde(skip_serializing_if = "Option::is_none")]
    pub backend_url: Option<String>,

    /// Description
    #[serde(skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,

    /// Initial state
    pub state: ApiState,

    /// Policy version used for creation
    pub policy_version: String,

    /// User who created the API
    pub created_by: String,
}

/// Response from creating an API.
#[derive(Debug, Clone, Deserialize)]
pub struct CreateApiResponse {
    /// Created API ID
    pub id: String,

    /// API name
    pub name: String,

    /// Current state
    pub state: String,

    /// Public URL (if active)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub public_url: Option<String>,

    /// Created timestamp
    pub created_at: String,
}

/// Request to update API state.
#[derive(Debug, Clone, Serialize)]
pub struct UpdateStateRequest {
    /// New state
    pub state: String,

    /// Reason for state change
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,

    /// Git commit ID (if applicable)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub git_commit_id: Option<String>,

    /// Merge request URL (if applicable)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub merge_request_url: Option<String>,
}

/// API record from the control plane.
#[derive(Debug, Clone, Deserialize)]
pub struct ApiRecord {
    pub id: String,
    pub tenant_id: String,
    pub name: String,
    pub endpoint: String,
    pub classification: String,
    pub state: String,
    pub policies: Vec<String>,
    pub policy_version: String,
    pub created_at: String,
    pub created_by: String,
}

// =============================================================================
// Client Configuration
// =============================================================================

/// Configuration for control plane client.
#[derive(Debug, Clone)]
pub struct ControlPlaneConfig {
    /// Control plane API URL
    pub api_url: String,

    /// Request timeout in seconds
    pub timeout_seconds: u64,
}

impl Default for ControlPlaneConfig {
    fn default() -> Self {
        Self {
            api_url: "https://api.gostoa.dev".to_string(),
            timeout_seconds: 30,
        }
    }
}

// =============================================================================
// Control Plane Client
// =============================================================================

/// Client for the FastAPI control plane.
pub struct ControlPlaneClient {
    client: Client,
    config: ControlPlaneConfig,
}

impl ControlPlaneClient {
    /// Create a new control plane client.
    pub fn new(config: ControlPlaneConfig) -> Result<Self, ControlPlaneError> {
        let client = Client::builder()
            .timeout(std::time::Duration::from_secs(config.timeout_seconds))
            .build()?;

        Ok(Self { client, config })
    }

    /// Create an API in the control plane database.
    pub async fn create_api(
        &self,
        request: CreateApiRequest,
    ) -> Result<CreateApiResponse, ControlPlaneError> {
        let url = format!("{}/api/v1/apis", self.config.api_url);

        debug!(
            url = %url,
            tenant = %request.tenant_id,
            name = %request.name,
            "Creating API in control plane"
        );

        let started = std::time::Instant::now();
        let response = self.client.post(&url).json(&request).send().await?;

        if response.status() == reqwest::StatusCode::CONFLICT {
            return Err(ControlPlaneError::AlreadyExists {
                tenant: request.tenant_id,
                name: request.name,
            });
        }

        if !response.status().is_success() {
            let status = response.status().as_u16();
            let message = response.text().await.unwrap_or_default();
            log_error_status("create_api", status, started);
            return Err(ControlPlaneError::Api { status, message });
        }

        let created: CreateApiResponse = response.json().await?;
        info!(
            id = %created.id,
            name = %created.name,
            state = %created.state,
            "API created in control plane"
        );

        Ok(created)
    }

    /// Update API state.
    pub async fn update_state(
        &self,
        api_id: &str,
        request: UpdateStateRequest,
    ) -> Result<ApiRecord, ControlPlaneError> {
        let url = format!("{}/api/v1/apis/{}/state", self.config.api_url, api_id);

        debug!(
            url = %url,
            api_id = %api_id,
            new_state = %request.state,
            "Updating API state"
        );

        let started = std::time::Instant::now();
        let response = self.client.patch(&url).json(&request).send().await?;

        if response.status() == reqwest::StatusCode::NOT_FOUND {
            return Err(ControlPlaneError::NotFound {
                id: api_id.to_string(),
            });
        }

        if !response.status().is_success() {
            let status = response.status().as_u16();
            let message = response.text().await.unwrap_or_default();
            log_error_status("update_api_state", status, started);
            return Err(ControlPlaneError::Api { status, message });
        }

        let record: ApiRecord = response.json().await?;
        info!(
            id = %record.id,
            state = %record.state,
            "API state updated"
        );

        Ok(record)
    }

    /// Delete an API (rollback).
    pub async fn delete_api(&self, api_id: &str) -> Result<(), ControlPlaneError> {
        let url = format!("{}/api/v1/apis/{}", self.config.api_url, api_id);

        debug!(url = %url, api_id = %api_id, "Deleting API (rollback)");

        let started = std::time::Instant::now();
        let response = self.client.delete(&url).send().await?;

        if response.status() == reqwest::StatusCode::NOT_FOUND {
            // Already deleted, that's fine
            return Ok(());
        }

        if !response.status().is_success() {
            let status = response.status().as_u16();
            let message = response.text().await.unwrap_or_default();
            log_error_status("delete_api", status, started);
            return Err(ControlPlaneError::RollbackFailed(message));
        }

        info!(api_id = %api_id, "API deleted (rollback successful)");
        Ok(())
    }

    /// Check if an API already exists.
    pub async fn api_exists(&self, tenant_id: &str, name: &str) -> Result<bool, ControlPlaneError> {
        let url = format!(
            "{}/api/v1/tenants/{}/apis/{}",
            self.config.api_url, tenant_id, name
        );

        let response = self.client.head(&url).send().await?;

        Ok(response.status().is_success())
    }

    /// Get an API by ID.
    pub async fn get_api(&self, api_id: &str) -> Result<ApiRecord, ControlPlaneError> {
        let url = format!("{}/api/v1/apis/{}", self.config.api_url, api_id);

        let response = self.client.get(&url).send().await?;

        if response.status() == reqwest::StatusCode::NOT_FOUND {
            return Err(ControlPlaneError::NotFound {
                id: api_id.to_string(),
            });
        }

        if !response.status().is_success() {
            let status = response.status().as_u16();
            let message = response.text().await.unwrap_or_default();
            return Err(ControlPlaneError::Api { status, message });
        }

        Ok(response.json().await?)
    }
}

/// Record a failed control plane call by operation, status and duration only.
fn log_error_status(operation: &'static str, status: u16, started: std::time::Instant) {
    let duration_ms = started.elapsed().as_millis() as u64;
    error!(
        operation,
        status, duration_ms, "Control plane returned error status"
    );
}

// =============================================================================
// Tests
// =============================================================================

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_config_default() {
        let config = ControlPlaneConfig::default();
        assert_eq!(config.api_url, "https://api.gostoa.dev");
        assert_eq!(config.timeout_seconds, 30);
    }

    #[test]
    fn test_create_request_serialization() {
        let request = CreateApiRequest {
            tenant_id: "acme".to_string(),
            name: "weather".to_string(),
            endpoint: "/v1/weather".to_string(),
            classification: Classification::H,
            policies: vec!["rate-limit".to_string()],
            backend_url: None,
            description: None,
            state: ApiState::PendingSync,
            policy_version: "abc123".to_string(),
            created_by: "user@acme.com".to_string(),
        };

        let json = serde_json::to_string(&request).unwrap();
        assert!(json.contains("\"tenant_id\":\"acme\""));
        assert!(json.contains("\"classification\":\"H\""));
        assert!(json.contains("\"state\":\"pending_sync\""));
    }

    #[test]
    fn test_create_request_vh_classification() {
        let request = CreateApiRequest {
            tenant_id: "acme".to_string(),
            name: "payments".to_string(),
            endpoint: "/v1/payments".to_string(),
            classification: Classification::VH,
            policies: vec![],
            backend_url: None,
            description: None,
            state: ApiState::PendingReview,
            policy_version: "abc123".to_string(),
            created_by: "user@acme.com".to_string(),
        };

        let json = serde_json::to_string(&request).unwrap();
        assert!(json.contains("\"classification\":\"VH\""));
        assert!(json.contains("\"state\":\"pending_review\""));
    }

    #[tokio::test]
    async fn regression_cab3101_error_status_events_omit_remote_message() {
        use crate::control_plane::tool_proxy::tests::{assert_timed, capture_logs};
        use wiremock::{matchers::any, Mock, MockServer, ResponseTemplate};
        let server = MockServer::start().await;
        let reply = ResponseTemplate::new(503).set_body_string("remote-msg-marker");
        Mock::given(any()).respond_with(reply).mount(&server).await;
        let config = ControlPlaneConfig {
            api_url: server.uri(),
            timeout_seconds: 5,
        };
        let client = ControlPlaneClient::new(config).unwrap();
        let create = CreateApiRequest {
            tenant_id: "acme".into(),
            name: "weather".into(),
            endpoint: "/v1/weather".into(),
            classification: Classification::H,
            policies: vec![],
            backend_url: None,
            description: None,
            state: ApiState::PendingSync,
            policy_version: "v1".into(),
            created_by: "user@acme.test".into(),
        };
        let update = UpdateStateRequest {
            state: "active".into(),
            reason: None,
            git_commit_id: None,
            merge_request_url: None,
        };

        let (errors, logs) = capture_logs(async {
            [
                client.create_api(create).await.unwrap_err(),
                client.update_state("api-1", update).await.unwrap_err(),
                client.delete_api("api-1").await.unwrap_err(),
            ]
        })
        .await;

        // Returned errors keep the remote message; the events do not.
        for error in errors {
            assert!(error.to_string().contains("remote-msg-marker"), "{error}");
        }
        assert!(!logs.contains("remote-msg-marker"), "{logs}");
        let expected = r#"
        ERROR Control plane returned error status operation="create_api" status=503
        ERROR Control plane returned error status operation="update_api_state" status=503
        ERROR Control plane returned error status operation="delete_api" status=503
        "#;
        assert_timed(&logs, expected);
    }
}
