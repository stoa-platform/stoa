//! MCP Protocol Binder
//!
//! Transforms a UAC contract into MCP tools registered in the ToolRegistry.
//! Each endpoint becomes a DynamicTool with an explicit or namespaced name.

use std::sync::Arc;

use crate::mcp::tools::dynamic_tool::DynamicTool;
use crate::mcp::tools::validation::ValidationErrors;
use crate::mcp::tools::{ToolAnnotations, ToolDefinition, ToolRegistry, ToolSchema};
use crate::proxy::credentials::CredentialStore;
use crate::uac::schema::{EndpointSideEffects, UacContractSpec, UacEndpoint};
use crate::uac::Action;

use super::{BindingOutput, ProtocolBinder};

/// MCP protocol binder — generates MCP tools from UAC contracts.
pub struct McpBinder {
    tool_registry: Arc<ToolRegistry>,
    /// Backend credential store attached to the generated tools.
    credential_store: Option<Arc<CredentialStore>>,
    /// Optional outbound address policy attached to the generated tools.
    outbound_policy: Option<Arc<crate::proxy::outbound_policy::OutboundAddressPolicy>>,
}

impl McpBinder {
    /// Create a new MCP binder backed by the given tool registry.
    pub fn new(tool_registry: Arc<ToolRegistry>) -> Self {
        Self {
            tool_registry,
            credential_store: None,
            outbound_policy: None,
        }
    }

    /// Attach the backend credential store so generated tools authenticate
    /// upstream with the credential stored under `DynamicTool::credential_key`.
    pub fn with_credential_store(mut self, store: Arc<CredentialStore>) -> Self {
        self.credential_store = Some(store);
        self
    }

    /// Attach an outbound address policy to every generated dynamic tool.
    pub fn with_outbound_policy(
        mut self,
        policy: Arc<crate::proxy::outbound_policy::OutboundAddressPolicy>,
    ) -> Self {
        self.outbound_policy = Some(policy);
        self
    }

    /// Legacy tool name prefix. Ownership is tracked independently of names.
    pub fn tool_prefix(contract_key: &str) -> String {
        // contract_key = "tenant_id:contract_name"
        // prefix = "uac:tenant_id:contract_name:"
        format!("uac:{}:", contract_key)
    }

    /// Map HTTP method to UAC Action.
    fn method_to_action(method: &str) -> Action {
        match method.to_uppercase().as_str() {
            "GET" => Action::Read,
            "POST" => Action::Create,
            "PUT" | "PATCH" => Action::Update,
            "DELETE" => Action::Delete,
            _ => Action::Read,
        }
    }

    /// Resolve the tool action from endpoint-level LLM metadata when present.
    fn endpoint_action(endpoint: &UacEndpoint, primary_method: &str) -> Action {
        match endpoint.llm.as_ref().map(|llm| llm.side_effects) {
            Some(EndpointSideEffects::None) | Some(EndpointSideEffects::Read) => Action::Read,
            Some(EndpointSideEffects::Destructive) => Action::Delete,
            Some(EndpointSideEffects::Write) | None => Self::method_to_action(primary_method),
        }
    }

    fn side_effects_label(side_effects: EndpointSideEffects) -> &'static str {
        match side_effects {
            EndpointSideEffects::None => "none",
            EndpointSideEffects::Read => "read",
            EndpointSideEffects::Write => "write",
            EndpointSideEffects::Destructive => "destructive",
        }
    }

    /// Build the generated MCP tool name.
    ///
    /// For LLM-ready endpoints, endpoint.llm.tool_name is the stable MCP tool
    /// name. Legacy endpoints keep the namespaced UAC fallback.
    fn tool_name(contract: &UacContractSpec, endpoint: &UacEndpoint, index: usize) -> String {
        if let Some(llm) = endpoint.llm.as_ref() {
            return llm.tool_name.clone();
        }

        let op_id = endpoint
            .operation_id
            .clone()
            .unwrap_or_else(|| format!("{}-{}", contract.name, index));

        format!("uac:{}:{}:{}", contract.tenant_id, contract.name, op_id)
    }

    /// Build the agent-facing tool description.
    fn description(
        contract: &UacContractSpec,
        endpoint: &UacEndpoint,
        primary_method: &str,
    ) -> String {
        let legacy = format!(
            "{} {} — {} [{}]",
            primary_method, endpoint.path, contract.name, contract.tenant_id
        );

        let Some(llm) = endpoint.llm.as_ref() else {
            return legacy;
        };

        let mut lines = vec![
            legacy,
            format!("Summary: {}", llm.summary),
            format!("Intent: {}", llm.intent),
            format!(
                "Side effects: {}",
                Self::side_effects_label(llm.side_effects)
            ),
            format!("Safe for agents: {}", llm.safe_for_agents),
            format!("Requires human approval: {}", llm.requires_human_approval),
        ];

        if llm.requires_human_approval {
            lines.push("HUMAN APPROVAL REQUIRED".to_string());
        }

        lines.join("\n")
    }

    /// Generate tool definitions from a contract (pure function, no side effects).
    pub fn generate_tool_definitions(contract: &UacContractSpec) -> Vec<ToolDefinition> {
        contract
            .endpoints
            .iter()
            .enumerate()
            .map(|(i, endpoint)| {
                // Use first method for action hint (most endpoints have one primary method)
                let primary_method = endpoint
                    .methods
                    .first()
                    .map(|m| m.as_str())
                    .unwrap_or("GET");
                let action = Self::endpoint_action(endpoint, primary_method);
                let tool_name = Self::tool_name(contract, endpoint, i);
                let description = Self::description(contract, endpoint, primary_method);

                // Build input schema from endpoint schema or default empty object
                let input_schema = endpoint
                    .input_schema
                    .as_ref()
                    .map(crate::mcp::tools::dynamic_tool::schema_from_value)
                    .unwrap_or_else(|| ToolSchema {
                        schema_type: "object".to_string(),
                        properties: Default::default(),
                        required: vec![],
                    });

                ToolDefinition {
                    name: tool_name,
                    description,
                    input_schema,
                    output_schema: endpoint.output_schema.clone(),
                    annotations: Some(ToolAnnotations::from_action(action)),
                    tenant_id: Some(contract.tenant_id.clone()),
                }
            })
            .collect()
    }

    /// Report a tool that `bind` would refuse, without changing the registry.
    pub(crate) fn check(&self, contract: &UacContractSpec) -> Result<(), ValidationErrors> {
        self.tool_registry
            .check_contract_tools(&self.create_dynamic_tools(contract))
    }

    /// Create DynamicTool instances from a contract for registration.
    fn create_dynamic_tools(
        &self,
        contract: &UacContractSpec,
    ) -> Vec<Arc<dyn crate::mcp::tools::Tool>> {
        contract
            .endpoints
            .iter()
            .enumerate()
            .map(|(i, endpoint)| {
                let primary_method = endpoint
                    .methods
                    .first()
                    .map(|m| m.as_str())
                    .unwrap_or("GET");
                let action = Self::endpoint_action(endpoint, primary_method);
                let tool_name = Self::tool_name(contract, endpoint, i);
                let description = Self::description(contract, endpoint, primary_method);

                let input_schema = endpoint
                    .input_schema
                    .as_ref()
                    .map(crate::mcp::tools::dynamic_tool::schema_from_value)
                    .unwrap_or_else(|| ToolSchema {
                        schema_type: "object".to_string(),
                        properties: Default::default(),
                        required: vec![],
                    });

                let llm = endpoint.llm.as_ref();
                let tool = DynamicTool::new(
                    &tool_name,
                    &description,
                    &endpoint.backend_url,
                    primary_method,
                    input_schema,
                    &contract.tenant_id,
                )
                .with_action(action)
                .with_human_approval(
                    endpoint
                        .llm
                        .as_ref()
                        .is_some_and(|llm| llm.requires_human_approval),
                )
                .with_authorization_details(llm.is_some_and(|l| l.require_authorization_details))
                .with_step_up(
                    llm.and_then(|l| l.required_acr.clone()),
                    llm.and_then(|l| l.max_auth_age_secs),
                )
                .with_annotations(ToolAnnotations::from_action(action))
                .with_credential_store(self.credential_store.clone())
                .with_outbound_policy(self.outbound_policy.clone());

                Arc::new(tool) as Arc<dyn crate::mcp::tools::Tool>
            })
            .collect()
    }
}

impl ProtocolBinder for McpBinder {
    async fn bind(&self, contract: &UacContractSpec) -> Result<BindingOutput, String> {
        let contract_key = contract.canonical_key();
        if contract.tenant_id.contains(':')
            || contract.tenant_id.trim().is_empty()
            || contract.name.trim().is_empty()
        {
            return Err("Invalid MCP contract key".into());
        }
        let tools = self.create_dynamic_tools(contract);
        let definitions = Self::generate_tool_definitions(contract);
        self.tool_registry
            .replace_contract_tools(&contract.tenant_id, &contract.name, tools)
            .map_err(|error| error.to_string())?;

        tracing::info!(
            contract = %contract_key,
            tools = definitions.len(),
            "MCP binder: tools generated"
        );

        Ok(BindingOutput::Tools(definitions))
    }

    async fn unbind(&self, contract_key: &str) -> Result<usize, String> {
        let Some((tenant, contract)) = contract_key.split_once(':') else {
            return Ok(0);
        };
        if tenant.trim().is_empty() || contract.trim().is_empty() {
            return Ok(0);
        }
        let removed = self.tool_registry.remove_contract_tools(tenant, contract);

        tracing::info!(
            contract = %contract_key,
            removed,
            "MCP binder: tools removed"
        );

        Ok(removed)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::uac::classifications::Classification;
    use crate::uac::schema::{
        ContractStatus, EndpointLlm, EndpointLlmExample, EndpointSideEffects, UacContractSpec,
        UacEndpoint,
    };

    fn sample_contract() -> UacContractSpec {
        let mut spec = UacContractSpec::new("payments", "acme");
        spec.status = ContractStatus::Published;
        spec.endpoints = vec![
            UacEndpoint {
                path: "/payments".to_string(),
                methods: vec!["GET".to_string(), "POST".to_string()],
                backend_url: "https://backend.acme.com/v1/payments".to_string(),
                method: None,
                description: None,
                operation_id: Some("list_payments".to_string()),
                input_schema: None,
                output_schema: None,
                llm: None,
            },
            UacEndpoint {
                path: "/payments/{id}".to_string(),
                methods: vec!["DELETE".to_string()],
                backend_url: "https://backend.acme.com/v1/payments".to_string(),
                method: None,
                description: None,
                operation_id: Some("delete_payment".to_string()),
                input_schema: None,
                output_schema: None,
                llm: None,
            },
        ];
        spec
    }

    #[test]
    fn test_tool_prefix() {
        assert_eq!(
            McpBinder::tool_prefix("acme:payments"),
            "uac:acme:payments:"
        );
    }

    #[test]
    fn test_method_to_action() {
        assert_eq!(McpBinder::method_to_action("GET"), Action::Read);
        assert_eq!(McpBinder::method_to_action("POST"), Action::Create);
        assert_eq!(McpBinder::method_to_action("PUT"), Action::Update);
        assert_eq!(McpBinder::method_to_action("PATCH"), Action::Update);
        assert_eq!(McpBinder::method_to_action("DELETE"), Action::Delete);
        assert_eq!(McpBinder::method_to_action("OPTIONS"), Action::Read);
    }

    #[test]
    fn test_generate_definitions_count() {
        let contract = sample_contract();
        let defs = McpBinder::generate_tool_definitions(&contract);
        assert_eq!(defs.len(), 2);
    }

    #[test]
    fn test_generate_definitions_tool_names() {
        let contract = sample_contract();
        let defs = McpBinder::generate_tool_definitions(&contract);
        assert_eq!(defs[0].name, "uac:acme:payments:list_payments");
        assert_eq!(defs[1].name, "uac:acme:payments:delete_payment");
    }

    #[test]
    fn test_generate_definitions_uses_llm_tool_name() {
        let mut contract = sample_contract();
        contract.endpoints[0].llm = Some(EndpointLlm {
            summary: "List customer payments.".to_string(),
            intent: "Use to inspect payments without changing state.".to_string(),
            tool_name: "list_customer_payments".to_string(),
            side_effects: EndpointSideEffects::Read,
            safe_for_agents: true,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![EndpointLlmExample {
                input: serde_json::json!({}),
                expected_output_contains: None,
            }],
        });

        let defs = McpBinder::generate_tool_definitions(&contract);
        assert_eq!(defs[0].name, "list_customer_payments");
    }

    #[test]
    fn test_generate_definitions_name_fallback() {
        let mut contract = sample_contract();
        contract.endpoints[0].operation_id = None;
        let defs = McpBinder::generate_tool_definitions(&contract);
        assert_eq!(defs[0].name, "uac:acme:payments:payments-0");
    }

    #[test]
    fn test_generate_definitions_description() {
        let contract = sample_contract();
        let defs = McpBinder::generate_tool_definitions(&contract);
        assert!(defs[0].description.contains("GET"));
        assert!(defs[0].description.contains("/payments"));
        assert!(defs[0].description.contains("acme"));
    }

    #[test]
    fn binder_propagates_human_approval_requirement() {
        let mut contract = sample_contract();
        contract.endpoints[1].llm = Some(EndpointLlm {
            summary: "Delete a payment.".to_string(),
            intent: "Use only after a human has approved permanent removal.".to_string(),
            tool_name: "delete_payment_after_approval".to_string(),
            side_effects: EndpointSideEffects::Destructive,
            safe_for_agents: false,
            requires_human_approval: true,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![EndpointLlmExample {
                input: serde_json::json!({ "id": "pay-123" }),
                expected_output_contains: None,
            }],
        });

        let defs = McpBinder::generate_tool_definitions(&contract);
        assert!(defs[1].description.contains("Summary: Delete a payment."));
        assert!(defs[1]
            .description
            .contains("Intent: Use only after a human has approved permanent removal."));
        assert!(defs[1].description.contains("Side effects: destructive"));
        assert!(defs[1]
            .description
            .contains("Requires human approval: true"));
        assert!(defs[1].description.contains("HUMAN APPROVAL REQUIRED"));

        let tools = McpBinder::new(Arc::default()).create_dynamic_tools(&contract);
        assert!(tools[1].requires_human_approval());
        assert!(!tools[0].requires_human_approval());
        assert_eq!(tools[1].description(), defs[1].description);
    }

    #[test]
    fn test_generate_definitions_action_from_method() {
        let contract = sample_contract();
        let defs = McpBinder::generate_tool_definitions(&contract);
        // First endpoint: GET → read_only_hint: true
        let ann0 = defs[0].annotations.as_ref().expect("annotations");
        assert_eq!(ann0.read_only_hint, Some(true));
        // Second endpoint: DELETE → destructive_hint: true
        let ann1 = defs[1].annotations.as_ref().expect("annotations");
        assert_eq!(ann1.destructive_hint, Some(true));
    }

    #[test]
    fn test_generate_definitions_tenant_id() {
        let contract = sample_contract();
        let defs = McpBinder::generate_tool_definitions(&contract);
        assert_eq!(defs[0].tenant_id.as_deref(), Some("acme"));
        assert_eq!(defs[1].tenant_id.as_deref(), Some("acme"));
    }

    #[test]
    fn test_generate_definitions_with_input_schema() {
        let mut contract = sample_contract();
        contract.endpoints[0].input_schema = Some(serde_json::json!({
            "type": "object",
            "properties": {
                "amount": {"type": "number"}
            },
            "required": ["amount"]
        }));
        let defs = McpBinder::generate_tool_definitions(&contract);
        assert_eq!(defs[0].input_schema.properties.len(), 1);
        assert!(defs[0].input_schema.properties.contains_key("amount"));
        assert_eq!(defs[0].input_schema.required, vec!["amount"]);
    }

    #[test]
    fn test_generate_definitions_with_output_schema() {
        let mut contract = sample_contract();
        contract.endpoints[0].output_schema = Some(serde_json::json!({"type": "array"}));
        let defs = McpBinder::generate_tool_definitions(&contract);
        assert!(defs[0].output_schema.is_some());
    }

    #[tokio::test]
    async fn test_bind_registers_tools() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let contract = sample_contract();
        let result = binder.bind(&contract).await;
        assert!(result.is_ok());

        // Tools should be in the registry
        assert_eq!(registry.count(), 2);
        assert!(registry.exists("uac:acme:payments:list_payments"));
        assert!(registry.exists("uac:acme:payments:delete_payment"));
    }

    #[tokio::test]
    async fn demo_httpbin_contract_tool_calls_get_on_backend() {
        use crate::mcp::tools::{ToolContent, ToolContext};
        use serde_json::json;
        use wiremock::matchers::{method, path};
        use wiremock::{Mock, MockServer, ResponseTemplate};

        let upstream = MockServer::start().await;
        Mock::given(method("GET"))
            .and(path("/get"))
            .respond_with(
                ResponseTemplate::new(200)
                    .set_body_json(json!({"ok": true, "path": "/get", "service": "mock-backend"})),
            )
            .expect(1)
            .mount(&upstream)
            .await;

        let mut contract: UacContractSpec =
            serde_json::from_str(include_str!("../../../../specs/uac/demo-httpbin.uac.json"))
                .expect("valid demo contract JSON");
        assert!(contract.validate().is_empty());
        let endpoint = &mut contract.endpoints[0];
        let suffix = endpoint
            .backend_url
            .strip_prefix("http://mock-backend:9090")
            .expect("demo backend origin");
        endpoint.backend_url = format!("{}{}", upstream.uri(), suffix);
        assert!(contract.validate().is_empty());

        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());
        binder.bind(&contract).await.expect("bind demo contract");

        let tool = registry
            .get_for_tenant("demo_httpbin_get", "demo-tenant")
            .expect("demo tenant tool");
        assert!(registry
            .get_for_tenant("demo_httpbin_get", "demo")
            .is_none());
        let context = ToolContext {
            tenant_id: "demo-tenant".to_string(),
            user_id: None,
            user_email: None,
            request_id: "demo-httpbin-test".to_string(),
            roles: vec![],
            scopes: vec!["stoa:read".to_string()],
            raw_token: None,
            admin_authorization: Err("Admin action not permitted"),
            sub_account_id: None,
            master_account_id: None,
            skill_instructions: None,
            progress_token: None,
            consumer_id: "stoa-demo-mcp-invoker".to_string(),
            single_attempt: false,
            from_control_plane: false,
        };
        let result = tool
            .execute(json!({}), &context)
            .await
            .expect("execute demo tool");
        assert!(result.content.iter().any(|content| {
            matches!(content, ToolContent::Text { text } if text.contains("\"/get\""))
        }));

        let requests = upstream.received_requests().await.unwrap();
        assert_eq!(requests.len(), 1);
        assert_eq!(requests[0].url.path(), "/get");
    }

    #[tokio::test]
    async fn test_bind_replaces_existing_tools() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let contract = sample_contract();
        binder.bind(&contract).await.expect("first bind");
        assert_eq!(registry.count(), 2);

        // Re-bind with fewer endpoints
        let mut updated = sample_contract();
        updated.endpoints.pop();
        binder.bind(&updated).await.expect("second bind");
        assert_eq!(registry.count(), 1);
    }

    #[tokio::test]
    async fn test_unbind_removes_tools() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let contract = sample_contract();
        binder.bind(&contract).await.expect("bind");
        assert_eq!(registry.count(), 2);

        let removed = binder.unbind("acme:payments").await.expect("unbind");
        assert_eq!(removed, 2);
        assert_eq!(registry.count(), 0);
    }

    #[tokio::test]
    async fn regression_unbind_removes_llm_named_tools() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let mut contract = sample_contract();
        contract.endpoints[0].llm = Some(EndpointLlm {
            summary: "List customer payments.".to_string(),
            intent: "Use to inspect payments without changing state.".to_string(),
            tool_name: "list_customer_payments".to_string(),
            side_effects: EndpointSideEffects::Read,
            safe_for_agents: true,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![EndpointLlmExample {
                input: serde_json::json!({}),
                expected_output_contains: None,
            }],
        });

        binder.bind(&contract).await.expect("bind");
        assert!(registry.exists("list_customer_payments"));

        let removed = binder.unbind("acme:payments").await.expect("unbind");
        assert_eq!(removed, 2);
        assert_eq!(registry.count(), 0);
    }

    #[tokio::test]
    async fn test_unbind_nonexistent_returns_zero() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let removed = binder.unbind("unknown:contract").await.expect("unbind");
        assert_eq!(removed, 0);
    }

    #[tokio::test]
    async fn test_bind_does_not_affect_non_contract_tools() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        // Register a manually added tool
        let manual_tool = Arc::new(DynamicTool::new(
            "manual_tool",
            "Manual",
            "http://localhost",
            "GET",
            ToolSchema {
                schema_type: "object".to_string(),
                properties: Default::default(),
                required: vec![],
            },
            "acme",
        ));
        registry.register(manual_tool);

        let contract = sample_contract();
        binder.bind(&contract).await.expect("bind");
        assert_eq!(registry.count(), 3); // 1 manual + 2 contract

        binder.unbind("acme:payments").await.expect("unbind");
        assert_eq!(registry.count(), 1); // manual tool survives
        assert!(registry.exists("manual_tool"));
    }

    #[test]
    fn test_classification_does_not_affect_tool_generation() {
        let mut contract = sample_contract();
        contract.classification = Classification::Vvh;
        let defs = McpBinder::generate_tool_definitions(&contract);
        // Classification is route-level concern, tools still generated
        assert_eq!(defs.len(), 2);
    }

    #[tokio::test]
    async fn bound_tools_authenticate_upstream_with_backend_credentials() {
        use crate::mcp::tools::dynamic_tool::tests::{
            api_key_for, api_key_store, api_keys_received, orders_upstream,
        };

        // The credential key carries the contract tenant, then the tool name.
        let key = "mcp-tool:t1:uac:t1:payments:list_payments";
        let upstream = orders_upstream().await;
        let mut contract = sample_contract();
        contract.tenant_id = "t1".to_string();
        contract.endpoints[0].backend_url = format!("{}/orders", upstream.uri());
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone())
            .with_credential_store(api_key_store(&[key], &upstream.uri()));
        binder.bind(&contract).await.unwrap();

        let tool = registry.get("uac:t1:payments:list_payments").unwrap();
        let keys = api_keys_received(tool.as_ref(), "t1", &upstream).await;
        assert_eq!(keys, [api_key_for(key)]);
    }

    // ---------------------------------------------------------------------
    // Known limits (CAB-2854, follow-up of CAB-2634).
    //
    // These tests record the current tool-name collision behaviour inside a
    // single tenant. They are a baseline, not a specification: a later fix
    // that rejects or disambiguates collisions is expected to change them.
    // ---------------------------------------------------------------------

    fn collision_endpoint(path: &str, operation_id: Option<&str>) -> UacEndpoint {
        UacEndpoint {
            path: path.to_string(),
            methods: vec!["GET".to_string()],
            backend_url: format!("https://backend.acme.com/v1{path}"),
            method: None,
            description: None,
            operation_id: operation_id.map(str::to_string),
            input_schema: None,
            output_schema: None,
            llm: None,
        }
    }

    fn collision_contract(name: &str, endpoints: Vec<UacEndpoint>) -> UacContractSpec {
        let mut spec = UacContractSpec::new(name, "acme");
        spec.status = ContractStatus::Published;
        spec.endpoints = endpoints;
        spec
    }

    fn lookup_llm_contract(name: &str, path: &str) -> UacContractSpec {
        let mut endpoint = collision_endpoint(path, None);
        endpoint.llm = Some(EndpointLlm {
            summary: format!("Look up {name}."),
            intent: format!("Use to read {name} without changing state."),
            tool_name: "lookup".to_string(),
            side_effects: EndpointSideEffects::Read,
            safe_for_agents: true,
            requires_human_approval: false,
            required_acr: None,
            max_auth_age_secs: None,
            require_authorization_details: false,
            examples: vec![EndpointLlmExample {
                input: serde_json::json!({}),
                expected_output_contains: None,
            }],
        });
        collision_contract(name, vec![endpoint])
    }

    fn named_contract(tenant: &str, name: &str) -> UacContractSpec {
        let mut contract = lookup_llm_contract("orders", "/orders");
        contract.tenant_id = tenant.into();
        contract.endpoints[0].llm.as_mut().unwrap().tool_name = name.into();
        contract
    }

    #[tokio::test]
    async fn regression_cab_3314_llm_tool_name_tenant_isolation() {
        use crate::mcp::tools::dynamic_tool::tests::{ctx_for_tenant, orders_upstream};

        let upstream = orders_upstream().await;
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());
        let mut original = named_contract("tenant-a", "lookup");
        original.endpoints[0].backend_url = format!("{}/orders", upstream.uri());
        binder.bind(&original).await.unwrap();
        let before = registry.get("lookup").unwrap();

        let other = named_contract("tenant-b", "lookup");
        let err = binder.bind(&other).await.unwrap_err();
        assert!(err.contains("collision") && !err.contains("tenant-a"));
        assert_eq!(binder.unbind(&other.canonical_key()).await.unwrap(), 0);
        assert!(registry.get_for_tenant("lookup", "tenant-b").is_none());
        let tool = registry.get_for_tenant("lookup", "tenant-a").unwrap();
        assert!(Arc::ptr_eq(&before, &tool));
        assert_eq!(tool.tenant_id(), Some("tenant-a"));
        tool.execute(serde_json::json!({}), &ctx_for_tenant("tenant-a"))
            .await
            .unwrap();
        let requests = upstream.received_requests().await.unwrap();
        assert_eq!(requests.len(), 1);
        assert_eq!(requests[0].url.path(), "/orders");
    }

    #[tokio::test]
    async fn reserved_and_global_tools_cannot_be_shadowed() {
        use crate::mcp::tools::StoaCreateApiTool;

        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());
        for name in [
            "stoa_platform_health",
            "stoa_tools",
            "stoa_tenants",
            "stoa_catalog",
            "stoa_api_spec",
            "stoa_subscription",
            "stoa_cache_load",
            "stoa_cache_get",
            "stoa_cache_invalidate",
            "stoa_create_api",
            "stoa_platform_info",
            "stoa_metrics",
            "stoa_logs",
            "stoa_alerts",
            "stoa_uac",
            "stoa_security",
            "stoa_custom",
        ] {
            let error = binder
                .bind(&named_contract("tenant-b", name))
                .await
                .unwrap_err();
            assert!(error.contains("reserved"), "{name}: {error}");
        }
        assert_eq!(registry.count(), 0);
        registry.register(Arc::new(StoaCreateApiTool::new(
            reqwest::Client::new(),
            "http://localhost".to_string(),
        )));
        let before = registry.get("stoa_create_api").unwrap();
        assert!(binder
            .bind(&named_contract("tenant-b", "stoa_create_api"))
            .await
            .is_err());
        assert!(!registry.unregister_owned("stoa_create_api", "tenant-b"));
        assert!(Arc::ptr_eq(
            &before,
            &registry
                .get_for_tenant("stoa_create_api", "tenant-b")
                .unwrap()
        ));
    }

    #[tokio::test]
    async fn regression_kafka_bridge_names_are_reserved() {
        use crate::events::polling::EventBuffer;
        use crate::kafka::bridge::create_kafka_bridge_tools;
        use crate::metering::{MeteringProducer, MeteringProducerConfig};

        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());
        let producer = Arc::new(MeteringProducer::noop(MeteringProducerConfig {
            brokers: "localhost:9092".to_string(),
            metering_topic: "test.metering".to_string(),
            errors_topic: "test.errors".to_string(),
        }));
        let tools = create_kafka_bridge_tools(producer, Arc::new(EventBuffer::new()), None);
        assert_eq!(tools.len(), 2);
        for tool in tools {
            let name = tool.name().to_string();
            let contract = named_contract("tenant-b", &name);
            let error = binder.bind(&contract).await.unwrap_err();
            assert!(error.contains("reserved"), "{name}: {error}");
            // The platform can still register its own tool under that name.
            registry.try_register(Arc::from(tool)).unwrap();
            assert_eq!(registry.get(&name).unwrap().tenant_id(), None);
        }
        // Only the two exact names are reserved, not the whole prefix.
        let contract = named_contract("tenant-b", "kafka_orders");
        binder.bind(&contract).await.unwrap();
    }

    #[tokio::test]
    async fn bind_batch_collision_preserves_previous_contract() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());
        binder
            .bind(&named_contract("tenant-a", "lookup"))
            .await
            .unwrap();
        let original = registry.get("lookup").unwrap();
        let mut batch = named_contract("tenant-b", "lookup");
        batch
            .endpoints
            .extend(named_contract("tenant-b", "free").endpoints);
        for rebind in [false, true] {
            if rebind {
                binder
                    .bind(&named_contract("tenant-b", "old"))
                    .await
                    .unwrap();
            }
            let old = registry.get("old");
            for _ in 0..2 {
                assert!(binder.bind(&batch).await.unwrap_err().contains("collision"));
                assert!(!registry.exists("free"));
                assert!(Arc::ptr_eq(&original, &registry.get("lookup").unwrap()));
                if let Some(previous) = &old {
                    assert!(Arc::ptr_eq(previous, &registry.get("old").unwrap()));
                }
                batch.endpoints.reverse();
            }
            assert_eq!(
                binder.unbind(&batch.canonical_key()).await.unwrap(),
                usize::from(rebind)
            );
        }
        batch.endpoints[0].llm.as_mut().unwrap().tool_name = "invalid name".into();
        batch.endpoints.reverse();
        assert!(binder.bind(&batch).await.is_err());
        assert!(!registry.exists("free"));
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn concurrent_binds_have_one_owner() {
        let registry = Arc::new(ToolRegistry::new());
        let barrier = Arc::new(tokio::sync::Barrier::new(2));
        let [a, b] = ["tenant-a", "tenant-b"].map(|tenant| {
            let binder = McpBinder::new(registry.clone());
            let barrier = barrier.clone();
            tokio::spawn(async move {
                let contract = named_contract(tenant, "lookup");
                barrier.wait().await;
                binder.bind(&contract).await
            })
        });
        let (a, b) = (a.await.unwrap(), b.await.unwrap());
        let (winner, loser, err) = match (a, b) {
            (Ok(_), Err(e)) => ("tenant-a", "tenant-b", e),
            (Err(e), Ok(_)) => ("tenant-b", "tenant-a", e),
            _ => panic!("expected exactly one successful bind"),
        };
        assert!(err.contains("collision"));
        assert!(!registry.unregister_owned("lookup", loser));
        assert_eq!(registry.count(), 1);
        assert_eq!(registry.get("lookup").unwrap().tenant_id(), Some(winner));
    }

    #[tokio::test]
    async fn contract_bindings_survive_binder_recreation() {
        let registry = Arc::new(ToolRegistry::new());
        let mut contract = named_contract("tenant-b", "lookup");
        contract
            .endpoints
            .push(collision_endpoint("/list", Some("list")));
        McpBinder::new(registry.clone())
            .bind(&contract)
            .await
            .unwrap();
        let binder = McpBinder::new(registry.clone());
        let legacy = "uac:tenant-b:orders:list";
        assert!(registry.exists(legacy));
        contract.endpoints.remove(1);
        let llm = contract.endpoints[0].llm.as_mut().unwrap();
        llm.tool_name = "updated".into();
        binder.bind(&contract).await.unwrap();
        assert!(!registry.exists(legacy) && !registry.exists("lookup"));
        let previous = registry.get("updated").unwrap();
        assert_eq!(previous.required_action(), Action::Read);

        let llm = contract.endpoints[0].llm.as_mut().unwrap();
        llm.side_effects = EndpointSideEffects::Destructive;
        llm.requires_human_approval = true;
        llm.safe_for_agents = false;
        binder.bind(&contract).await.unwrap();
        let tool = registry.get_for_tenant("updated", "tenant-b").unwrap();
        assert!(!Arc::ptr_eq(&previous, &tool));
        assert!(tool.requires_human_approval());
        assert_eq!(tool.required_action(), Action::Delete);
        assert_eq!(
            tool.definition().annotations.unwrap().destructive_hint,
            Some(true)
        );
        assert_eq!(
            McpBinder::new(registry.clone())
                .unbind(&contract.canonical_key())
                .await
                .unwrap(),
            1
        );
        assert_eq!(registry.count(), 0);
    }

    #[tokio::test]
    async fn unbind_and_rebind_only_remove_owned_contract_tools() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());
        let contract = named_contract("tenant-b", "lookup");
        binder.bind(&contract).await.unwrap();
        let foreign = "uac:tenant-b:orders:foreign";
        let global = "orders:global";
        let hijack = binder.bind(&named_contract("tenant-a", foreign)).await;
        assert!(hijack.unwrap_err().contains("another owner"));
        assert!(!registry.exists(foreign));
        let public = DynamicTool::new(
            global,
            "Public",
            "http://localhost",
            "GET",
            registry.get("lookup").unwrap().input_schema(),
            "tenant-a",
        )
        .into_public();
        registry.register(Arc::new(public));
        for key in ["", "tenant-b", ":orders", "tenant-b:", "tenant-b:unknown"] {
            assert_eq!(binder.unbind(key).await.unwrap(), 0);
        }
        assert!(registry.exists("lookup"));
        binder
            .bind(&named_contract("tenant-b", "other"))
            .await
            .unwrap();
        assert!(!registry.exists("lookup"));
        assert_eq!(binder.unbind(&contract.canonical_key()).await.unwrap(), 1);
        assert_eq!(binder.unbind(&contract.canonical_key()).await.unwrap(), 0);
        assert_eq!(registry.get(global).unwrap().tenant_id(), None);
    }

    #[tokio::test]
    async fn known_limit_shared_llm_tool_name_last_bind_wins() {
        // Known limit: two contracts in one tenant with the same llm.tool_name silently overwrite each other.
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let orders = lookup_llm_contract("orders", "/orders");
        let billing = lookup_llm_contract("billing", "/billing");

        binder.bind(&orders).await.expect("bind orders");
        binder.bind(&billing).await.expect("bind billing");

        assert_eq!(registry.count(), 1);
        let tool = registry.get("lookup").expect("shared tool registered");
        let description = tool.description();
        assert!(description.contains("billing"), "got: {description}");
        assert!(description.contains("/billing"), "got: {description}");
        assert!(!description.contains("orders"), "got: {description}");
    }

    #[tokio::test]
    async fn regression_unbind_preserves_tool_replaced_by_another_contract() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        binder
            .bind(&lookup_llm_contract("orders", "/orders"))
            .await
            .expect("bind orders");
        binder
            .bind(&lookup_llm_contract("billing", "/billing"))
            .await
            .expect("bind billing");
        assert!(registry.exists("lookup"));

        let removed = binder.unbind("acme:orders").await.expect("unbind orders");

        assert_eq!(removed, 0);
        assert!(registry
            .get("lookup")
            .unwrap()
            .description()
            .contains("billing"));
        assert_eq!(binder.unbind("acme:billing").await.unwrap(), 1);
    }

    #[tokio::test]
    async fn known_limit_operation_id_collides_with_index_fallback() {
        // Known limit: an explicit operation_id can equal the "{contract}-{index}" fallback of another endpoint.
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let contract = collision_contract(
            "pay",
            vec![
                collision_endpoint("/first", Some("pay-1")),
                collision_endpoint("/second", None),
            ],
        );

        assert!(contract.validate().is_empty(), "{:?}", contract.validate());

        let defs = McpBinder::generate_tool_definitions(&contract);
        assert_eq!(defs.len(), 2);
        assert_eq!(defs[0].name, "uac:acme:pay:pay-1");
        assert_eq!(defs[1].name, "uac:acme:pay:pay-1");

        let output = binder.bind(&contract).await.expect("bind");
        match output {
            BindingOutput::Tools(bound) => assert_eq!(bound.len(), 2),
            _ => panic!("expected BindingOutput::Tools"),
        }
        assert_eq!(registry.count(), 1);
        let tool = registry.get("uac:acme:pay:pay-1").expect("tool registered");
        assert!(tool.description().contains("/second"));
    }

    #[tokio::test]
    async fn regression_rebind_preserves_tools_of_contract_sharing_prefix() {
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let pay = collision_contract("pay", vec![collision_endpoint("/charge", Some("charge"))]);
        let pay_v2 = collision_contract(
            "pay:v2",
            vec![collision_endpoint("/refund", Some("refund"))],
        );

        binder.bind(&pay).await.expect("bind pay");
        binder.bind(&pay_v2).await.expect("bind pay:v2");
        assert_eq!(registry.count(), 2);
        assert!(registry.exists("uac:acme:pay:charge"));
        assert!(registry.exists("uac:acme:pay:v2:refund"));

        binder.bind(&pay).await.expect("re-bind pay");

        assert_eq!(registry.count(), 2);
        assert!(registry.exists("uac:acme:pay:charge"));
        assert!(registry.exists("uac:acme:pay:v2:refund"));
        assert_eq!(binder.unbind("acme:pay:v2").await.unwrap(), 1);
        assert!(registry.exists("uac:acme:pay:charge"));
    }

    #[tokio::test]
    async fn known_limit_control_distinct_names_stay_isolated() {
        // Positive control: distinct contract and tool names keep their tools apart through bind and unbind.
        let registry = Arc::new(ToolRegistry::new());
        let binder = McpBinder::new(registry.clone());

        let orders = collision_contract(
            "orders",
            vec![collision_endpoint("/orders", Some("list_orders"))],
        );
        let billing = collision_contract(
            "billing",
            vec![collision_endpoint("/invoices", Some("list_invoices"))],
        );

        binder.bind(&orders).await.expect("bind orders");
        binder.bind(&billing).await.expect("bind billing");
        assert_eq!(registry.count(), 2);

        // Re-binding one contract leaves the other untouched.
        binder.bind(&orders).await.expect("re-bind orders");
        assert_eq!(registry.count(), 2);
        assert!(registry.exists("uac:acme:billing:list_invoices"));

        let removed = binder.unbind("acme:orders").await.expect("unbind orders");
        assert_eq!(removed, 1);
        assert_eq!(registry.count(), 1);
        assert!(!registry.exists("uac:acme:orders:list_orders"));
        let billing_tool = registry
            .get("uac:acme:billing:list_invoices")
            .expect("billing tool survives");
        assert!(billing_tool.description().contains("/invoices"));
    }
}
