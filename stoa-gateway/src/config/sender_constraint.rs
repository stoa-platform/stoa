//! Sender-Constraint Configuration (CAB-1607).
//!
//! Unified sender-constraint configuration for mTLS + DPoP pipeline.
//!
//! Token bindings are always checked, including when policy is disabled.
//! - mTLS: cnf.x5t#S256 matches client certificate thumbprint (RFC 8705)
//! - DPoP: cnf.jkt matches DPoP proof JWK thumbprint (RFC 9449)
//!
//! Per-tenant policy: tenants can require DPoP, mTLS, or both.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SenderConstraintConfig {
    /// Enable additional requirements on otherwise unbound tokens.
    /// Env: STOA_SENDER_CONSTRAINT__ENABLED
    #[serde(default)]
    pub enabled: bool,

    /// Require a cnf.jkt binding for all protected tokens.
    /// Env: STOA_SENDER_CONSTRAINT__DPOP_REQUIRED
    #[serde(default)]
    pub dpop_required: bool,

    /// Require a cnf.x5t#S256 binding for all protected tokens.
    /// Env: STOA_SENDER_CONSTRAINT__MTLS_REQUIRED
    #[serde(default)]
    pub mtls_required: bool,
}
