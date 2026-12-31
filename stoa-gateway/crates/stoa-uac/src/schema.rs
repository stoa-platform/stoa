//! UAC Contract Schema Types
//!
//! Core types for the Universal API Contract v1 specification.
//! "Define Once, Expose Everywhere" — a single contract generates
//! REST routes, MCP tools, and protocol bindings automatically.
//!
//! These types mirror `uac-contract-v1.schema.json` (cross-language parity).

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashMap;

use super::classifications::Classification;
use super::llm::LlmConfig;

// =============================================================================
// Endpoint LLM Metadata
// =============================================================================

/// Effect level for LLM-facing endpoint metadata.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum EndpointSideEffects {
    None,
    Read,
    Write,
    Destructive,
}

/// Example input/output hint for an LLM-facing endpoint tool.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EndpointLlmExample {
    /// Example input object for the projected MCP tool
    pub input: Value,
    /// Optional partial output shape expected from the example
    #[serde(skip_serializing_if = "Option::is_none")]
    pub expected_output_contains: Option<Value>,
}

/// One visible ASCII token safe inside the quoted acr_values challenge.
pub fn valid_acr(acr: &str) -> bool {
    !acr.is_empty() && !acr.contains(['"', '\\']) && acr.bytes().all(|b| b.is_ascii_graphic())
}

/// LLM-facing metadata for a UAC endpoint.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EndpointLlm {
    /// Short human-readable tool summary
    pub summary: String,
    /// Agent-facing intent describing when to use this endpoint
    pub intent: String,
    /// Stable MCP tool name to expose for this endpoint
    pub tool_name: String,
    /// Effect level of invoking this endpoint
    pub side_effects: EndpointSideEffects,
    /// Whether autonomous agents may use this endpoint
    pub safe_for_agents: bool,
    /// Whether a human approval step is required before invocation
    pub requires_human_approval: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub required_acr: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max_auth_age_secs: Option<u64>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub require_authorization_details: bool,
    /// Example inputs for MCP clients and smoke validation
    pub examples: Vec<EndpointLlmExample>,
}

// =============================================================================
// Contract Status
// =============================================================================

/// Lifecycle status of a UAC contract.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum ContractStatus {
    /// Contract is being defined, not yet active
    #[default]
    Draft,
    /// Contract is live and generating bindings
    Published,
    /// Contract is marked for removal
    Deprecated,
}

impl std::fmt::Display for ContractStatus {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ContractStatus::Draft => write!(f, "draft"),
            ContractStatus::Published => write!(f, "published"),
            ContractStatus::Deprecated => write!(f, "deprecated"),
        }
    }
}

// =============================================================================
// UAC Endpoint
// =============================================================================

/// A single API endpoint within a UAC contract.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UacEndpoint {
    /// URL path pattern (e.g. "/payments/{id}")
    pub path: String,
    /// Allowed HTTP methods (e.g. ["GET", "POST"])
    #[serde(default)]
    pub methods: Vec<String>,
    /// Backend URL to proxy requests to
    #[serde(default)]
    pub backend_url: String,
    /// Single method shorthand — merged into `methods` during deserialization
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub method: Option<String>,
    /// Human-readable description of this endpoint
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
    /// OpenAPI operationId — used for MCP tool naming
    #[serde(skip_serializing_if = "Option::is_none")]
    pub operation_id: Option<String>,
    /// JSON Schema for request body validation
    #[serde(skip_serializing_if = "Option::is_none")]
    pub input_schema: Option<Value>,
    /// JSON Schema for response body
    #[serde(skip_serializing_if = "Option::is_none")]
    pub output_schema: Option<Value>,
    /// Optional LLM-facing metadata for MCP tool projection
    #[serde(skip_serializing_if = "Option::is_none")]
    pub llm: Option<EndpointLlm>,
}

/// A policy the publisher attached to a contract.
///
/// `type: "jwt_validation"` (also `jwt`, `bearer`, `auth-jwt`) is enforced on
/// the REST proxy. This is distinct from classification `required_policies`,
/// which always includes `auth-jwt` and stays advisory.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ContractPolicy {
    #[serde(rename = "type", alias = "policy_type", alias = "policyType")]
    pub policy_type: String,
    #[serde(default)]
    pub config: Value,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ConsumerQuotaConfig {
    consumers: Vec<ConsumerQuotaEntry>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ConsumerQuotaEntry {
    consumer_id: String,
    rate_limit_per_minute: u32,
}

// =============================================================================
// UAC Contract Spec
// =============================================================================

/// The Universal API Contract specification.
///
/// A UAC contract defines an API surface that can be automatically
/// exposed via multiple protocols (REST, MCP, GraphQL, gRPC, Kafka).
/// Classification determines security requirements (DORA ICT risk aligned).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UacContractSpec {
    /// Unique contract name within tenant (kebab-case)
    pub name: String,
    /// Optional explicit key override (default: `tenant_id:name`)
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub key: Option<String>,
    /// Semantic version (e.g. "1.0.0")
    pub version: String,
    /// Owning tenant identifier
    pub tenant_id: String,
    /// Human-readable display name
    #[serde(skip_serializing_if = "Option::is_none")]
    pub display_name: Option<String>,
    /// Contract description
    #[serde(skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
    /// ICT risk classification (H/VH/VVH, DORA-aligned)
    #[serde(default)]
    pub classification: Classification,
    /// API endpoints exposed by this contract
    #[serde(default)]
    pub endpoints: Vec<UacEndpoint>,
    /// Required policies derived from classification (auto-populated)
    #[serde(default)]
    pub required_policies: Vec<String>,
    /// Lifecycle status
    #[serde(default)]
    pub status: ContractStatus,
    /// URL of the source OpenAPI spec
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source_spec_url: Option<String>,
    /// SHA-256 hash of the source spec for drift detection
    #[serde(skip_serializing_if = "Option::is_none")]
    pub spec_hash: Option<String>,
    /// Optional LLM backend configuration.
    /// When present, `expand_endpoints()` generates synthetic REST/MCP endpoints.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub llm_config: Option<LlmConfig>,
    /// Caller authentication declared by the target (`inboundAuth` in stoactl).
    /// `jwt`, `bearer`, `oauth2`, `oidc`, or `client_credentials` stores a
    /// `jwt_validation` policy on the generated REST routes.
    #[serde(
        default,
        alias = "inboundAuth",
        skip_serializing_if = "Option::is_none"
    )]
    pub inbound_auth: Option<String>,
    /// Resource-server audience required by the generated REST JWT policy.
    #[serde(
        default,
        alias = "inboundAuthAudience",
        skip_serializing_if = "Option::is_none"
    )]
    pub inbound_auth_audience: Option<String>,
    /// Explicit policies. A `jwt_validation` entry is enforced on the REST proxy.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub policies: Vec<ContractPolicy>,
    /// Explicit opt-in for anonymous access to the generated REST routes.
    ///
    /// REST routes of a contract without caller authentication (no JWT
    /// `inbound_auth` and no `jwt_validation` policy) answer 401 unless this
    /// is `true`. Route-level backend credentials are never forwarded for a
    /// caller without an identity, even on a public contract.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub public: bool,
}

impl UacContractSpec {
    /// Tenant-qualified contract name, independent of any explicit key override.
    pub fn canonical_key(&self) -> String {
        format!("{}:{}", self.tenant_id, self.name)
    }

    /// Validate the consumer quota policy and return per-minute limits by consumer ID.
    pub fn consumer_quotas(&self) -> Result<Option<HashMap<String, u32>>, &'static str> {
        let mut policies = self
            .policies
            .iter()
            .filter(|policy| is_consumer_quota_policy(&policy.policy_type));
        let Some(policy) = policies.next() else {
            return Ok(None);
        };
        if policies.next().is_some() {
            return Err("only one consumer_quota policy is allowed");
        }
        if !self.requires_jwt_validation() {
            return Err("consumer_quota requires JWT authentication");
        }
        let config: ConsumerQuotaConfig =
            serde_json::from_value(policy.config.clone()).map_err(|_| {
                "consumer_quota requires config.consumers with valid IDs and integer limits"
            })?;
        let mut limits = HashMap::with_capacity(config.consumers.len());
        for entry in config.consumers {
            if entry.consumer_id.trim().is_empty() || entry.rate_limit_per_minute == 0 {
                return Err("consumer_quota requires non-blank consumer IDs and positive limits");
            }
            if limits
                .insert(entry.consumer_id, entry.rate_limit_per_minute)
                .is_some()
            {
                return Err("consumer_quota consumer IDs must be unique");
            }
        }
        Ok(Some(limits))
    }

    /// Create a minimal contract spec for testing or quick creation.
    pub fn new(name: impl Into<String>, tenant_id: impl Into<String>) -> Self {
        let classification = Classification::default(); // H
        let required_policies = classification
            .required_policies()
            .into_iter()
            .map(|s| s.to_string())
            .collect();

        Self {
            name: name.into(),
            key: None,
            version: "1.0.0".to_string(),
            tenant_id: tenant_id.into(),
            display_name: None,
            description: None,
            classification,
            endpoints: vec![],
            required_policies,
            status: ContractStatus::Draft,
            source_spec_url: None,
            spec_hash: None,
            llm_config: None,
            inbound_auth: None,
            inbound_auth_audience: None,
            policies: Vec::new(),
            public: false,
        }
    }

    /// True when this contract's own policy (not the classification list)
    /// requires a bearer JWT on published REST routes.
    pub fn requires_jwt_validation(&self) -> bool {
        inbound_auth_requires_jwt(self.inbound_auth.as_deref())
            || self
                .policies
                .iter()
                .any(|policy| is_jwt_validation_policy(&policy.policy_type))
    }

    /// True when the generated REST routes accept callers without an identity.
    ///
    /// Only an explicit `public: true` on a contract that declares no
    /// `inbound_auth` and no JWT policy opens the routes. Everything else is
    /// deny-by-default, including an `inbound_auth` value this gateway does
    /// not support.
    pub fn allows_anonymous_rest(&self) -> bool {
        self.public && self.inbound_auth.is_none() && !self.requires_jwt_validation()
    }

    /// Recompute required_policies from the current classification.
    pub fn refresh_policies(&mut self) {
        self.required_policies = self
            .classification
            .required_policies()
            .into_iter()
            .map(|s| s.to_string())
            .collect();
    }

    /// Validate the contract spec.
    ///
    /// Returns a list of validation errors (empty = valid).
    pub fn validate(&self) -> Vec<String> {
        let mut errors = Vec::new();

        for (i, policy) in self.policies.iter().enumerate() {
            let policy_type = &policy.policy_type;
            if !is_jwt_validation_policy(policy_type) && !is_consumer_quota_policy(policy_type) {
                errors.push(format!(
                    "policies[{i}].type has unknown policy type {policy_type:?}"
                ));
            }
        }

        if let Err(error) = self.consumer_quotas() {
            errors.push(error.to_string());
        }

        if self.name.is_empty() {
            errors.push("name must not be empty".to_string());
        }
        if self.version.is_empty() {
            errors.push("version must not be empty".to_string());
        }
        if self.tenant_id.is_empty() {
            errors.push("tenant_id must not be empty".to_string());
        }
        if self.endpoints.is_empty()
            && self.llm_config.is_none()
            && self.status == ContractStatus::Published
        {
            errors.push("published contract must have at least one endpoint".to_string());
        }

        if let Some(audience) = &self.inbound_auth_audience {
            if audience.trim().is_empty()
                || audience.contains(['*', '?'])
                || audience.eq_ignore_ascii_case("account")
            {
                errors
                    .push("inbound_auth_audience must be a specific resource audience".to_string());
            }
            if !self.requires_jwt_validation() {
                errors.push("inbound_auth_audience requires JWT authentication".to_string());
            }
        }

        if let Some(value) = self.inbound_auth.as_deref() {
            if !inbound_auth_requires_jwt(Some(value)) {
                errors.push(format!(
                    "inbound_auth must be one of: {}",
                    SUPPORTED_INBOUND_AUTH.join(", ")
                ));
            }
        }

        if self.public && (self.inbound_auth.is_some() || self.requires_jwt_validation()) {
            errors.push(
                "public: true cannot be combined with inbound_auth or a jwt_validation policy"
                    .to_string(),
            );
        }

        // Validate LLM config if present
        if let Some(ref llm) = self.llm_config {
            errors.extend(llm.validate());
        }

        // Validate each endpoint
        let mut llm_tool_names: HashMap<&str, usize> = HashMap::new();
        for (i, ep) in self.endpoints.iter().enumerate() {
            if ep.path.is_empty() {
                errors.push(format!("endpoints[{}].path must not be empty", i));
            } else if !ep.path.starts_with('/') {
                errors.push(format!("endpoints[{}].path must start with '/'", i));
            }
            if ep.methods.is_empty() {
                errors.push(format!("endpoints[{}].methods must not be empty", i));
            }
            // backend_url only required for Published contracts — Draft/Deprecated can omit it
            if ep.backend_url.is_empty() && self.status == ContractStatus::Published {
                errors.push(format!("endpoints[{}].backend_url must not be empty", i));
            }
            if let Some(llm) = &ep.llm {
                if llm.required_acr.as_deref().is_some_and(|v| !valid_acr(v)) {
                    errors.push(format!("endpoints[{i}].llm.required_acr is invalid"));
                }
                if llm.summary.is_empty() {
                    errors.push(format!("endpoints[{}].llm.summary must not be empty", i));
                }
                if llm.intent.is_empty() {
                    errors.push(format!("endpoints[{}].llm.intent must not be empty", i));
                }
                if llm.tool_name.is_empty() {
                    errors.push(format!("endpoints[{}].llm.tool_name must not be empty", i));
                } else if let Some(previous_index) =
                    llm_tool_names.insert(llm.tool_name.as_str(), i)
                {
                    errors.push(format!(
                        "endpoints[{}].llm.tool_name duplicate tool_name '{}' already used by endpoints[{}]",
                        i, llm.tool_name, previous_index
                    ));
                }
                if llm.side_effects == EndpointSideEffects::Destructive
                    && !llm.requires_human_approval
                {
                    errors.push(format!(
                        "endpoints[{}].llm destructive side_effects requires requires_human_approval=true",
                        i
                    ));
                }
                if llm.examples.is_empty() {
                    errors.push(format!("endpoints[{}].llm.examples must not be empty", i));
                }
                for (j, example) in llm.examples.iter().enumerate() {
                    if !example.input.is_object() {
                        errors.push(format!(
                            "endpoints[{}].llm.examples[{}].input must be an object",
                            i, j
                        ));
                    }
                    if example
                        .expected_output_contains
                        .as_ref()
                        .is_some_and(|expected| !expected.is_object())
                    {
                        errors.push(format!(
                            "endpoints[{}].llm.examples[{}].expected_output_contains must be an object",
                            i, j
                        ));
                    }
                }
            }
        }

        errors
    }
}

/// Policy type names that mean "validate the caller RS256 bearer".
pub fn is_jwt_validation_policy(policy_type: &str) -> bool {
    matches!(
        policy_type.trim().to_ascii_lowercase().as_str(),
        "jwt_validation" | "jwt" | "auth-jwt" | "bearer"
    )
}

fn is_consumer_quota_policy(policy_type: &str) -> bool {
    policy_type.trim().eq_ignore_ascii_case("consumer_quota")
}

/// `inbound_auth` values accepted on a contract. All of them mean "validate
/// the caller RS256 bearer" on the generated REST routes.
const SUPPORTED_INBOUND_AUTH: &[&str] = &[
    "jwt",
    "bearer",
    "oauth2",
    "oidc",
    "client_credentials",
    "jwt_validation",
];

fn inbound_auth_requires_jwt(value: Option<&str>) -> bool {
    let normalized = value.unwrap_or("").trim().to_ascii_lowercase();
    SUPPORTED_INBOUND_AUTH.contains(&normalized.as_str())
}

// =============================================================================
// Tests
// =============================================================================

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_endpoint() -> UacEndpoint {
        UacEndpoint {
            path: "/payments/{id}".to_string(),
            methods: vec!["GET".to_string(), "POST".to_string()],
            backend_url: "https://backend.acme.com/v1/payments".to_string(),
            method: None,
            description: None,
            operation_id: Some("get_payment".to_string()),
            input_schema: None,
            output_schema: None,
            llm: None,
        }
    }

    fn sample_contract() -> UacContractSpec {
        let mut spec = UacContractSpec::new("payment-service", "acme");
        spec.display_name = Some("Payment Service".to_string());
        spec.description = Some("Process payments".to_string());
        spec.endpoints = vec![sample_endpoint()];
        spec
    }

    fn sample_quota_policy(policy_type: &str) -> ContractPolicy {
        ContractPolicy {
            policy_type: policy_type.into(),
            config: serde_json::json!({
                "consumers": [{"consumer_id": "reader", "rate_limit_per_minute": 5}]
            }),
        }
    }

    fn sample_llm_example() -> EndpointLlmExample {
        EndpointLlmExample {
            input: serde_json::json!({"id": "pay_123"}),
            expected_output_contains: Some(serde_json::json!({"id": "pay_123"})),
        }
    }

    #[test]
    fn contract_audience_round_trips_and_rejects_generic_values() {
        let mut spec = sample_contract();
        spec.inbound_auth = Some("jwt".into());
        for audience in ["", "*", "items?", "ACCOUNT"] {
            spec.inbound_auth_audience = Some(audience.into());
            assert!(spec
                .validate()
                .iter()
                .any(|error| error.contains("specific resource audience")));
        }
        let mut value = serde_json::to_value(&spec).expect("serialize");
        value
            .as_object_mut()
            .expect("object")
            .remove("inbound_auth_audience");
        value["inboundAuthAudience"] = serde_json::json!("items-read");
        let parsed: UacContractSpec = serde_json::from_value(value).expect("parse alias");
        assert_eq!(parsed.inbound_auth_audience.as_deref(), Some("items-read"));
        let round_trip: UacContractSpec =
            serde_json::from_value(serde_json::to_value(parsed).expect("serialize"))
                .expect("read back");
        assert_eq!(
            round_trip.inbound_auth_audience.as_deref(),
            Some("items-read")
        );
    }

    #[test]
    fn regression_rest_routes_are_deny_by_default_unless_public() {
        let mut spec = sample_contract();
        assert!(!spec.public);
        assert!(!spec.allows_anonymous_rest());

        spec.public = true;
        assert!(spec.allows_anonymous_rest());
        assert!(spec.validate().is_empty());

        spec.inbound_auth = Some("jwt".into());
        assert!(!spec.allows_anonymous_rest());
        assert!(spec
            .validate()
            .iter()
            .any(|error| error.contains("public: true cannot be combined")));
    }

    #[test]
    fn regression_unknown_inbound_auth_is_rejected() {
        for value in ["mtls", "apikey", "api_key", "none", "", "  "] {
            let mut spec = sample_contract();
            spec.inbound_auth = Some(value.into());
            assert!(
                spec.validate()
                    .iter()
                    .any(|error| error.starts_with("inbound_auth must be one of")),
                "{value:?} must be rejected"
            );
            assert!(!spec.requires_jwt_validation());
            assert!(!spec.allows_anonymous_rest());
        }
        for value in [
            "jwt",
            " JWT ",
            "bearer",
            "oauth2",
            "oidc",
            "client_credentials",
            "jwt_validation",
        ] {
            let mut spec = sample_contract();
            spec.inbound_auth = Some(value.into());
            assert!(spec.validate().is_empty(), "{value:?} must be accepted");
        }
    }

    #[test]
    fn regression_public_with_any_inbound_auth_is_rejected_and_stays_closed() {
        for value in ["mtls", "apikey", "jwt", "oidc"] {
            let mut spec = sample_contract();
            spec.public = true;
            spec.inbound_auth = Some(value.into());
            assert!(
                spec.validate()
                    .iter()
                    .any(|error| error.contains("public: true cannot be combined")),
                "public + {value:?} must be rejected"
            );
            // Even when validation is bypassed (e.g. a reloaded contract), the
            // generated routes are not opened.
            assert!(
                !spec.allows_anonymous_rest(),
                "public + {value:?} must stay closed"
            );
        }
    }

    #[test]
    fn public_flag_parses_and_is_omitted_when_false() {
        let parsed: UacContractSpec = serde_json::from_str(
            r#"{"name":"open","version":"1.0.0","tenant_id":"demo","public":true,"endpoints":[]}"#,
        )
        .unwrap();
        assert!(parsed.public);

        let closed = serde_json::to_value(sample_contract()).expect("serialize");
        assert!(closed.get("public").is_none());
    }

    #[test]
    fn test_serde_roundtrip() {
        let spec = sample_contract();
        let json = serde_json::to_string(&spec).expect("serialize");
        let deserialized: UacContractSpec = serde_json::from_str(&json).expect("deserialize");

        assert_eq!(deserialized.name, "payment-service");
        assert_eq!(deserialized.tenant_id, "acme");
        assert_eq!(deserialized.classification, Classification::H);
        assert_eq!(deserialized.status, ContractStatus::Draft);
        assert_eq!(deserialized.endpoints.len(), 1);
        assert_eq!(deserialized.endpoints[0].path, "/payments/{id}");
    }

    #[test]
    fn test_default_classification_is_h() {
        let spec = UacContractSpec::new("test-api", "tenant-1");
        assert_eq!(spec.classification, Classification::H);
    }

    #[test]
    fn classification_auth_jwt_does_not_require_route_jwt() {
        let spec = UacContractSpec::new("test-api", "tenant-1");
        assert!(spec.required_policies.iter().any(|p| p == "auth-jwt"));
        assert!(!spec.requires_jwt_validation());
    }

    #[test]
    fn inbound_auth_and_policy_require_jwt() {
        let mut spec = UacContractSpec::new("live-api", "demo");
        spec.inbound_auth = Some("jwt".into());
        assert!(spec.requires_jwt_validation());

        let parsed: UacContractSpec = serde_json::from_str(
            r#"{"name":"live-api","version":"1.0.0","tenant_id":"demo","inboundAuth":"oauth2","endpoints":[]}"#,
        )
        .unwrap();
        assert!(parsed.requires_jwt_validation());

        let from_policy: UacContractSpec = serde_json::from_str(
            r#"{"name":"live-api","version":"1.0.0","tenant_id":"demo","policies":[{"type":"jwt_validation"}]}"#,
        )
        .unwrap();
        assert!(from_policy.requires_jwt_validation());
        assert_eq!(from_policy.policies[0].policy_type, "jwt_validation");
    }

    #[test]
    fn consumer_quota_policy_types_are_normalized() {
        for policy_type in ["Consumer_Quota", " consumer_quota", " consumer_quota "] {
            let mut spec = sample_contract();
            spec.inbound_auth = Some("jwt".into());
            spec.policies.push(sample_quota_policy(policy_type));

            assert!(
                spec.validate().is_empty(),
                "{policy_type:?} must be accepted"
            );
            let quotas = spec.consumer_quotas().unwrap().unwrap();
            assert_eq!(quotas.get("reader"), Some(&5));
        }
    }

    #[test]
    fn unknown_contract_policy_types_are_rejected() {
        for policy_type in [
            "consummer_quota",
            "",
            "  ",
            "rate_limit",
            "ip_whitelist",
            "oauth",
        ] {
            let mut spec = sample_contract();
            spec.inbound_auth = Some("jwt".into());
            spec.policies.push(sample_quota_policy(policy_type));

            assert_eq!(
                spec.validate(),
                vec![format!(
                    "policies[0].type has unknown policy type {policy_type:?}"
                )]
            );
            assert_eq!(spec.consumer_quotas(), Ok(None));
        }
    }

    #[test]
    fn duplicate_normalized_consumer_quota_policies_are_rejected() {
        let mut spec = sample_contract();
        spec.inbound_auth = Some("jwt".into());
        spec.policies = vec![
            sample_quota_policy("Consumer_Quota"),
            sample_quota_policy(" consumer_quota "),
        ];

        let error = "only one consumer_quota policy is allowed";
        assert_eq!(spec.consumer_quotas(), Err(error));
        assert_eq!(spec.validate(), vec![error.to_string()]);
    }

    #[test]
    fn unknown_consumer_quota_config_fields_are_rejected() {
        let mut spec = sample_contract();
        spec.inbound_auth = Some("jwt".into());
        let mut extra_config_field = sample_quota_policy("consumer_quota");
        let mut extra_entry_field = extra_config_field.clone();
        extra_config_field.config["extra"] = serde_json::json!(true);
        extra_entry_field.config["consumers"][0]["extra"] = serde_json::json!(true);

        let error = "consumer_quota requires config.consumers with valid IDs and integer limits";
        for policy in [extra_config_field, extra_entry_field] {
            spec.policies = vec![policy];
            assert_eq!(spec.consumer_quotas(), Err(error));
            assert_eq!(spec.validate(), vec![error.to_string()]);
        }
    }

    #[test]
    fn test_required_policies_auto_populated() {
        let spec = UacContractSpec::new("test-api", "tenant-1");
        assert!(spec.required_policies.contains(&"rate-limit".to_string()));
        assert!(spec.required_policies.contains(&"auth-jwt".to_string()));
    }

    #[test]
    fn test_refresh_policies_vvh() {
        let mut spec = UacContractSpec::new("critical-api", "tenant-1");
        spec.classification = Classification::Vvh;
        spec.refresh_policies();

        assert!(spec.required_policies.contains(&"rate-limit".to_string()));
        assert!(spec.required_policies.contains(&"auth-jwt".to_string()));
        assert!(spec.required_policies.contains(&"mtls".to_string()));
        assert!(spec
            .required_policies
            .contains(&"audit-logging".to_string()));
        assert!(spec
            .required_policies
            .contains(&"data-encryption".to_string()));
        assert!(spec
            .required_policies
            .contains(&"geo-restriction".to_string()));
    }

    #[test]
    fn test_validate_empty_name() {
        let mut spec = sample_contract();
        spec.name = String::new();
        let errors = spec.validate();
        assert!(errors.iter().any(|e| e.contains("name")));
    }

    #[test]
    fn test_validate_published_without_endpoints() {
        let mut spec = UacContractSpec::new("test", "t1");
        spec.status = ContractStatus::Published;
        let errors = spec.validate();
        assert!(errors
            .iter()
            .any(|e| e.contains("published contract must have at least one endpoint")));
    }

    #[test]
    fn test_validate_endpoint_empty_path() {
        let mut spec = sample_contract();
        spec.endpoints[0].path = String::new();
        let errors = spec.validate();
        assert!(errors.iter().any(|e| e.contains("path must not be empty")));
    }

    #[test]
    fn test_validate_valid_contract() {
        let spec = sample_contract();
        let errors = spec.validate();
        assert!(errors.is_empty(), "Expected no errors, got: {:?}", errors);
    }

    #[test]
    fn test_contract_status_serde() {
        let json = serde_json::to_string(&ContractStatus::Published).expect("serialize");
        assert_eq!(json, "\"published\"");

        let status: ContractStatus = serde_json::from_str("\"deprecated\"").expect("deserialize");
        assert_eq!(status, ContractStatus::Deprecated);
    }

    #[test]
    fn test_contract_status_display() {
        assert_eq!(format!("{}", ContractStatus::Draft), "draft");
        assert_eq!(format!("{}", ContractStatus::Published), "published");
        assert_eq!(format!("{}", ContractStatus::Deprecated), "deprecated");
    }

    #[test]
    fn test_endpoint_with_schemas() {
        let endpoint = UacEndpoint {
            path: "/users".to_string(),
            methods: vec!["POST".to_string()],
            backend_url: "https://api.example.com/users".to_string(),
            method: None,
            description: None,
            operation_id: Some("create_user".to_string()),
            input_schema: Some(serde_json::json!({
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "email": {"type": "string", "format": "email"}
                },
                "required": ["name", "email"]
            })),
            output_schema: Some(serde_json::json!({
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"}
                }
            })),
            llm: None,
        };

        let json = serde_json::to_value(&endpoint).expect("serialize");
        assert!(json.get("input_schema").is_some());
        assert!(json.get("output_schema").is_some());
    }

    #[test]
    fn test_endpoint_optional_fields_omitted() {
        let endpoint = UacEndpoint {
            path: "/health".to_string(),
            methods: vec!["GET".to_string()],
            backend_url: "https://api.example.com/health".to_string(),
            method: None,
            description: None,
            operation_id: None,
            input_schema: None,
            output_schema: None,
            llm: None,
        };

        let json = serde_json::to_value(&endpoint).expect("serialize");
        assert!(json.get("operation_id").is_none());
        assert!(json.get("input_schema").is_none());
        assert!(json.get("output_schema").is_none());
        assert!(json.get("llm").is_none());
    }

    #[test]
    fn test_endpoint_with_llm_metadata() {
        let endpoint = UacEndpoint {
            path: "/health".to_string(),
            methods: vec!["GET".to_string()],
            backend_url: "https://api.example.com/health".to_string(),
            method: None,
            description: None,
            operation_id: Some("health".to_string()),
            input_schema: None,
            output_schema: None,
            llm: Some(EndpointLlm {
                summary: "Read health".to_string(),
                intent: "Let agents inspect service health.".to_string(),
                tool_name: "health_read".to_string(),
                side_effects: EndpointSideEffects::Read,
                safe_for_agents: true,
                requires_human_approval: false,
                required_acr: None,
                max_auth_age_secs: None,
                require_authorization_details: false,
                examples: vec![EndpointLlmExample {
                    input: serde_json::json!({"verbose": false}),
                    expected_output_contains: Some(serde_json::json!({"status": "ok"})),
                }],
            }),
        };

        let json = serde_json::to_value(&endpoint).expect("serialize");
        assert_eq!(json["llm"]["tool_name"], "health_read");
        assert_eq!(
            json["llm"]["examples"][0]["expected_output_contains"]["status"],
            "ok"
        );

        let roundtrip: UacEndpoint = serde_json::from_value(json).expect("deserialize");
        let llm = roundtrip.llm.expect("llm metadata");
        assert_eq!(llm.side_effects, EndpointSideEffects::Read);
        assert_eq!(llm.examples.len(), 1);
    }

    #[test]
    fn test_validate_duplicate_llm_tool_name() {
        let mut spec = sample_contract();
        spec.endpoints.push(sample_endpoint());
        spec.endpoints[0].llm = Some(EndpointLlm {
            summary: "Read one".to_string(),
            intent: "Read one payment.".to_string(),
            tool_name: "payments_read".to_string(),
            side_effects: EndpointSideEffects::Read,
            safe_for_agents: true,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![sample_llm_example()],
        });
        spec.endpoints[1].llm = Some(EndpointLlm {
            summary: "Read two".to_string(),
            intent: "Read another payment.".to_string(),
            tool_name: "payments_read".to_string(),
            side_effects: EndpointSideEffects::Read,
            safe_for_agents: true,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![sample_llm_example()],
        });

        let errors = spec.validate();
        assert!(errors.iter().any(|e| e.contains("duplicate tool_name")));
    }

    #[test]
    fn test_validate_destructive_llm_requires_approval() {
        let mut spec = sample_contract();
        spec.endpoints[0].llm = Some(EndpointLlm {
            summary: "Delete payment".to_string(),
            intent: "Delete a payment permanently.".to_string(),
            tool_name: "payment_delete".to_string(),
            side_effects: EndpointSideEffects::Destructive,
            safe_for_agents: false,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![sample_llm_example()],
        });

        let errors = spec.validate();
        assert!(errors
            .iter()
            .any(|e| e.contains("destructive") && e.contains("requires_human_approval")));
    }

    #[test]
    fn test_validate_llm_examples_required() {
        let mut spec = sample_contract();
        spec.endpoints[0].llm = Some(EndpointLlm {
            summary: "Read payment".to_string(),
            intent: "Read one payment.".to_string(),
            tool_name: "payment_read".to_string(),
            side_effects: EndpointSideEffects::Read,
            safe_for_agents: true,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![],
        });

        let errors = spec.validate();
        assert!(errors
            .iter()
            .any(|e| e.contains("llm.examples must not be empty")));
    }

    #[test]
    fn test_validate_llm_example_input_must_be_object() {
        let mut spec = sample_contract();
        spec.endpoints[0].llm = Some(EndpointLlm {
            summary: "Read payment".to_string(),
            intent: "Read one payment.".to_string(),
            tool_name: "payment_read".to_string(),
            side_effects: EndpointSideEffects::Read,
            safe_for_agents: true,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![EndpointLlmExample {
                input: serde_json::json!("pay_123"),
                expected_output_contains: None,
            }],
        });

        let errors = spec.validate();
        assert!(errors
            .iter()
            .any(|e| e.contains("examples[0].input must be an object")));
    }

    // === LLM Config integration tests ===

    #[test]
    fn test_published_contract_with_llm_config_valid() {
        use crate::llm::{LlmCapability, LlmCapabilityType, LlmConfig, LlmProvider};

        let mut spec = UacContractSpec::new("ai-service", "acme");
        spec.status = ContractStatus::Published;
        // No explicit endpoints, but has llm_config
        spec.llm_config = Some(LlmConfig {
            capabilities: vec![LlmCapability {
                capability: LlmCapabilityType::Summarize,
                providers: vec![LlmProvider {
                    name: "anthropic".to_string(),
                    model: "claude-sonnet-4-5-20250929".to_string(),
                    backend_url: "https://api.anthropic.com/v1".to_string(),
                    priority: 1,
                }],
            }],
            default_timeout_ms: Some(30000),
        });

        let errors = spec.validate();
        assert!(errors.is_empty(), "Expected no errors, got: {:?}", errors);
    }

    #[test]
    fn test_llm_validation_errors_propagate() {
        use crate::llm::{LlmCapability, LlmCapabilityType, LlmConfig, LlmProvider};

        let mut spec = UacContractSpec::new("ai-service", "acme");
        spec.llm_config = Some(LlmConfig {
            capabilities: vec![LlmCapability {
                capability: LlmCapabilityType::Chat,
                providers: vec![LlmProvider {
                    name: "test".to_string(),
                    model: String::new(),       // invalid
                    backend_url: String::new(), // invalid
                    priority: 0,
                }],
            }],
            default_timeout_ms: None,
        });

        let errors = spec.validate();
        assert!(errors
            .iter()
            .any(|e| e.contains("backend_url must not be empty")));
        assert!(errors.iter().any(|e| e.contains("model must not be empty")));
    }

    #[test]
    fn test_serde_roundtrip_with_llm_config() {
        use crate::llm::{LlmCapability, LlmCapabilityType, LlmConfig, LlmProvider};

        let mut spec = sample_contract();
        spec.llm_config = Some(LlmConfig {
            capabilities: vec![LlmCapability {
                capability: LlmCapabilityType::Embed,
                providers: vec![LlmProvider {
                    name: "openai".to_string(),
                    model: "text-embedding-3-small".to_string(),
                    backend_url: "https://api.openai.com/v1".to_string(),
                    priority: 1,
                }],
            }],
            default_timeout_ms: None,
        });

        let json = serde_json::to_string(&spec).expect("serialize");
        let deserialized: UacContractSpec = serde_json::from_str(&json).expect("deserialize");

        assert!(deserialized.llm_config.is_some());
        let llm = deserialized.llm_config.as_ref().expect("llm_config");
        assert_eq!(llm.capabilities.len(), 1);
        assert_eq!(llm.capabilities[0].capability, LlmCapabilityType::Embed);
    }
    #[test]
    fn regression_contract_has_no_implicit_default_tenant() {
        assert!(serde_json::from_value::<UacContractSpec>(
            serde_json::json!({"name":"test","version":"1.0.0"})
        )
        .is_err());
    }
}
