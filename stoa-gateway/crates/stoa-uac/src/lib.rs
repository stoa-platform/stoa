//! Universal API Contract v1 data model and validation.

#[cfg(test)]
mod conformance;

pub mod classifications;
pub mod llm;
pub mod schema;

pub use classifications::{Classification, ClassificationConfig};
pub use llm::{LlmCapability, LlmCapabilityType, LlmConfig, LlmProvider};
pub use schema::{
    is_jwt_validation_policy, ContractPolicy, ContractStatus, EndpointLlm, EndpointLlmExample,
    EndpointSideEffects, UacContractSpec, UacEndpoint,
};

/// JSON Schema (draft 2020-12) for the UAC v1 wire format.
/// Use [`UacContractSpec::validate`] for additional semantic checks.
pub const UAC_CONTRACT_V1_SCHEMA: &str = include_str!("../uac-contract-v1.schema.json");

use serde::{Deserialize, Serialize};

/// UAC Actions
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum Action {
    // Read operations
    Read,
    List,
    Search,

    // Write operations
    Create,
    Update,
    Delete,

    // API-specific
    CreateApi,
    UpdateApi,
    DeleteApi,
    PublishApi,
    DeprecateApi,

    // Subscription
    Subscribe,
    Unsubscribe,
    ManageSubscription,

    // Admin
    ManageUsers,
    ManageTenants,
    ManageContracts,
    ViewMetrics,
    ViewLogs,
    ViewAudit,
}

impl Action {
    /// Check if this action requires write permission
    pub fn is_write(&self) -> bool {
        matches!(
            self,
            Action::Create
                | Action::Update
                | Action::Delete
                | Action::CreateApi
                | Action::UpdateApi
                | Action::DeleteApi
                | Action::PublishApi
                | Action::DeprecateApi
                | Action::Subscribe
                | Action::Unsubscribe
                | Action::ManageSubscription
                | Action::ManageUsers
                | Action::ManageTenants
                | Action::ManageContracts
        )
    }

    /// Check if this action requires admin permission
    pub fn is_admin(&self) -> bool {
        matches!(
            self,
            Action::ManageUsers
                | Action::ManageTenants
                | Action::ManageContracts
                | Action::ViewAudit
        )
    }
}

impl std::fmt::Display for Action {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{:?}", self)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_action_write_check() {
        assert!(!Action::Read.is_write());
        assert!(Action::Create.is_write());
        assert!(Action::CreateApi.is_write());
    }

    #[test]
    fn test_action_admin_check() {
        assert!(!Action::Read.is_admin());
        assert!(!Action::CreateApi.is_admin());
        assert!(Action::ManageUsers.is_admin());
    }
}
