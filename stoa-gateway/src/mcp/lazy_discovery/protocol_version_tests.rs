use super::parse_capabilities;
use serde_json::json;

#[test]
fn regression_nested_protocol_version() {
    let body = json!({ "result": { "protocolVersion": "2025-11-25" } });
    let caps = parse_capabilities(&body);
    assert_eq!(caps.protocol_version.as_deref(), Some("2025-11-25"));
}
