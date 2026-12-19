use super::*;
use serde_json::{json, Value};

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
    for input in [minimal, contract()] {
        validator.validate(&input).unwrap();
        let spec: UacContractSpec = serde_json::from_value(input.clone()).unwrap();
        assert_eq!(spec.canonical_key(), "demo:order-api");
        assert!(spec.validate().is_empty());
        let output = serde_json::to_value(spec).unwrap();
        validator.validate(&output).unwrap();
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
}
