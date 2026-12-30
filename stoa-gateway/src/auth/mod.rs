//! Authentication module
//!
//! Supports:
//! - JWT validation (Bearer tokens) via OIDC/JWKS
//! - API Key validation (X-API-Key header)
//! - RBAC enforcement (role + scope + tenant isolation)
//! - Combined auth middleware

pub mod access_requirement;
pub mod agent;
pub mod api_key;
pub mod claims;
pub mod dpop;
pub mod jwt;
pub mod local_agent_token;
pub mod middleware;
pub mod mtls;
pub mod oidc;
pub mod poc_admission;
pub mod profile_enforcement;
pub mod rbac;
pub mod sender_constraint;
pub mod strong_auth;
pub mod subscription;
pub mod subscription_snapshot;
pub mod subscription_sync;
pub mod tenant;
mod validation_cache;
