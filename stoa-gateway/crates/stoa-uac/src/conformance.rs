use super::*;
use serde_json::{json, Value};
use std::path::Path;

fn contract() -> Value {
    json!({
        "name": "order-api", "version": "1.2.0", "tenant_id": "demo",
        "classification": "VH", "status": "published",
        "required_policies": ["rate-limit", "auth-jwt", "mtls", "audit-logging"],
        "endpoints": [{
            "path": "/orders/{id}", "methods": ["GET"],
            "backend_url": "https://example.test/orders",
            "operation_id": "getOrder",
            "input_schema": {"type": "object", "required": ["id"]},
            "output_schema": {"type": "object"},
            "llm": {
                "summary": "Read an order", "intent": "Find one order by ID",
                "tool_name": "get_order", "side_effects": "read",
                "safe_for_agents": true, "requires_human_approval": false,
                "examples": [{"input": {"id": 7}, "expected_output_contains": {"id": 7}}]
            }
        }]
    })
}

fn llm_contract() -> Value {
    let mut input = contract();
    input["endpoints"] = json!([]);
    input["llm_config"] = json!({
        "capabilities": [{
            "capability": "chat",
            "providers": [{
                "name": "demo", "model": "small",
                "backend_url": "https://example.test/llm", "priority": 1
            }]
        }],
        "default_timeout_ms": 30000
    });
    input
}

#[test]
fn regression_cab3225_uac_schema_matches_control_plane_mirror() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let mirror = root.join("../../../control-plane-api/src/schemas/uac_contract_v1_schema.json");
    let bytes = std::fs::read(mirror).expect("read the Control Plane schema mirror");
    assert!(
        bytes == UAC_CONTRACT_V1_SCHEMA.as_bytes(),
        "Control Plane mirror differs from the canonical stoa-uac schema"
    );
    assert_eq!(
        serde_json::from_slice::<Value>(&bytes).unwrap(),
        serde_json::from_str::<Value>(UAC_CONTRACT_V1_SCHEMA).unwrap()
    );

    let legacy = root.join("../../uac-contract-v1.schema.json");
    let canonical = root.join("uac-contract-v1.schema.json");
    assert!(legacy.symlink_metadata().unwrap().is_symlink());
    assert_eq!(
        legacy.canonicalize().unwrap(),
        canonical.canonicalize().unwrap()
    );
}

#[test]
fn uac_v1_enums_match_schema() {
    let schema: Value = serde_json::from_str(UAC_CONTRACT_V1_SCHEMA).unwrap();
    let defs = &schema["$defs"];
    assert_eq!(
        json!([Classification::H, Classification::VH, Classification::Vvh]),
        defs["Classification"]["enum"]
    );
    assert_eq!(
        json!([
            ContractStatus::Draft,
            ContractStatus::Published,
            ContractStatus::Deprecated
        ]),
        defs["ContractStatus"]["enum"]
    );
    assert_eq!(
        json!([
            EndpointSideEffects::None,
            EndpointSideEffects::Read,
            EndpointSideEffects::Write,
            EndpointSideEffects::Destructive
        ]),
        defs["EndpointLlm"]["properties"]["side_effects"]["enum"]
    );
    assert_eq!(
        json!([
            LlmCapabilityType::Chat,
            LlmCapabilityType::Summarize,
            LlmCapabilityType::Embed,
            LlmCapabilityType::Classify,
            LlmCapabilityType::Generate
        ]),
        defs["LlmCapability"]["properties"]["capability"]["enum"]
    );
}

#[test]
fn uac_v1_round_trip_preserves_the_wire_format() {
    let schema: Value = serde_json::from_str(UAC_CONTRACT_V1_SCHEMA).unwrap();
    let validator = jsonschema::validator_for(&schema).unwrap();
    let mut minimal = contract();
    minimal["endpoints"][0]
        .as_object_mut()
        .unwrap()
        .remove("llm");
    let mut draft = contract();
    draft["status"] = json!("draft");
    draft["endpoints"] = json!([]);
    let llm = llm_contract();
    let mut cases = vec![minimal, contract(), draft.clone(), llm.clone()];
    let mut protected = contract();
    protected["endpoints"][0]["llm"]["required_acr"] = json!("urn:acr:2");
    protected["endpoints"][0]["llm"]["max_auth_age_secs"] = json!(u64::MAX);
    protected["endpoints"][0]["llm"]["require_authorization_details"] = json!(true);
    cases.push(protected);
    for mut input in [draft, llm] {
        input.as_object_mut().unwrap().remove("endpoints");
        cases.push(input);
    }

    for mut input in cases {
        validator.validate(&input).unwrap();
        let spec: UacContractSpec = serde_json::from_value(input.clone()).unwrap();
        assert_eq!(spec.canonical_key(), "demo:order-api");
        assert!(spec.validate().is_empty());
        let output = serde_json::to_value(spec).unwrap();
        validator.validate(&output).unwrap();
        // Serde materializes the default only when endpoints were omitted.
        if input.get("endpoints").is_none() {
            input["endpoints"] = json!([]);
        }
        assert_eq!(output, input);
    }
}

#[test]
fn uac_v1_rejects_malformed_contracts() {
    let schema: Value = serde_json::from_str(UAC_CONTRACT_V1_SCHEMA).unwrap();
    let validator = jsonschema::validator_for(&schema).unwrap();
    for (pointer, value) in [
        ("/classification", json!("low")),
        ("/status", json!("live")),
        ("/endpoints", json!([])),
        ("/endpoints/0/methods", json!([])),
        ("/endpoints/0/llm/side_effects", json!("unknown")),
        ("/endpoints/0/llm/examples/0/input", json!(42)),
    ] {
        let mut input = contract();
        *input.pointer_mut(pointer).unwrap() = value;
        assert!(!validator.is_valid(&input), "{pointer}");
        if let Ok(spec) = serde_json::from_value::<UacContractSpec>(input) {
            assert!(!spec.validate().is_empty(), "{pointer}");
        }
    }

    for acr in ["", "a b", "a\n", "é", "\\", "\""] {
        let mut input = contract();
        input["endpoints"][0]["llm"]["required_acr"] = json!(acr);
        assert!(!validator.is_valid(&input));
        let spec: UacContractSpec = serde_json::from_value(input).unwrap();
        assert!(!spec.validate().is_empty());
    }

    let mut missing = contract();
    missing.as_object_mut().unwrap().remove("endpoints");
    assert!(!validator.is_valid(&missing));
    let spec: UacContractSpec = serde_json::from_value(missing).unwrap();
    assert!(!spec.validate().is_empty());
    assert!(!validator.is_valid(&serde_json::to_value(spec).unwrap()));

    // Check the original document before Serde can discard unknown properties.
    let mut unknown = contract();
    unknown["unexpected"] = json!(true);
    assert!(!validator.is_valid(&unknown));
}
