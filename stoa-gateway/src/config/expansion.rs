//! Catalog tool expansion mode (CAB-2113 Phase 0).
//!
//! Set `STOA_TOOL_EXPANSION_MODE=per-op` to expose one tool per OpenAPI operation.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "kebab-case")]
pub enum ExpansionMode {
    /// One `{action, params}` tool per API (legacy `/apis`).
    #[default]
    Coarse,
    /// One tool per OpenAPI operation via `/apis/expanded`.
    PerOp,
}

#[cfg(test)]
mod tests {
    use super::ExpansionMode;

    #[test]
    fn expansion_mode_accepts_per_op() {
        let mode: ExpansionMode = serde_json::from_str(r#""per-op""#).unwrap();
        assert_eq!(mode, ExpansionMode::PerOp);
    }

    #[test]
    fn regression_expansion_mode_rejects_per_operation() {
        assert!(serde_json::from_str::<ExpansionMode>(r#""per_operation""#).is_err());
    }

    #[test]
    fn expansion_mode_defaults_to_coarse() {
        assert_eq!(ExpansionMode::default(), ExpansionMode::Coarse);
    }
}
