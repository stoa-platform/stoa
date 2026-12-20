//! Federation sub-account context (CAB-1362)
//!
//! Extracted from JWT claims by federation middleware.
//! Injected as request extension for downstream handlers.

use std::collections::HashSet;

/// Federation sub-account context extracted from JWT claims.
/// Injected as request extension by federation_middleware.
#[derive(Debug, Clone)]
pub struct SubAccountContext {
    /// Sub-account identifier
    pub sub_account_id: String,
    /// Master account that owns this sub-account
    pub master_account_id: String,
    /// Tenant the master account belongs to
    pub tenant_id: String,
    /// Allowed tools for this sub-account (None = not yet loaded)
    pub allowed_tools: Option<HashSet<String>>,
}

impl SubAccountContext {
    /// Check if a tool is allowed for this sub-account.
    ///
    /// - `Some(set)` → tool must be in the set
    /// - `None` → allow-list unavailable, deny
    pub fn is_tool_allowed(&self, tool_name: &str) -> bool {
        allows_tool_call(self.allowed_tools.as_ref(), tool_name, tool_name)
    }
}

/// Require both names in the same sub-account allowlist. Deny if it is unavailable.
pub(crate) fn allows_tool_call(
    allowed_tools: Option<&HashSet<String>>,
    requested_name: &str,
    canonical_name: &str,
) -> bool {
    allowed_tools.is_some_and(|tools| {
        tools.contains(requested_name)
            && (requested_name == canonical_name || tools.contains(canonical_name))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ctx_with_tools(tools: Vec<&str>) -> SubAccountContext {
        SubAccountContext {
            sub_account_id: "sub-1".to_string(),
            master_account_id: "master-1".to_string(),
            tenant_id: "acme".to_string(),
            allowed_tools: Some(tools.into_iter().map(String::from).collect()),
        }
    }

    #[test]
    fn test_tool_allowed() {
        let ctx = ctx_with_tools(vec!["tool_a", "tool_b"]);
        assert!(ctx.is_tool_allowed("tool_a"));
        assert!(ctx.is_tool_allowed("tool_b"));
    }

    #[test]
    fn test_tool_denied() {
        let ctx = ctx_with_tools(vec!["tool_a"]);
        assert!(!ctx.is_tool_allowed("tool_c"));
    }

    #[test]
    fn regression_sub_account_requires_both_tool_names() {
        let alias = "legacy_tool";
        let canonical = "tool";
        for (names, allowed) in [
            (vec![], false),
            (vec![alias], false),
            (vec![canonical], false),
            (vec![alias, canonical], true),
        ] {
            let ctx = ctx_with_tools(names);
            assert_eq!(
                allows_tool_call(ctx.allowed_tools.as_ref(), alias, canonical),
                allowed,
                "allowlist: {:?}",
                ctx.allowed_tools
            );
        }
        assert!(!allows_tool_call(None, alias, canonical));
    }

    #[test]
    fn test_none_is_denied() {
        let ctx = SubAccountContext {
            sub_account_id: "sub-1".to_string(),
            master_account_id: "master-1".to_string(),
            tenant_id: "acme".to_string(),
            allowed_tools: None,
        };
        assert!(!ctx.is_tool_allowed("anything"));
    }

    #[test]
    fn test_empty_allow_list_denies_all_tools() {
        // An explicit empty set means no tools are allowed (differs from None)
        let ctx = ctx_with_tools(vec![]);
        assert!(!ctx.is_tool_allowed("any_tool"));
        assert!(!ctx.is_tool_allowed("tool_a"));
        assert!(!ctx.is_tool_allowed(""));
    }

    #[test]
    fn test_allow_list_is_case_sensitive() {
        let ctx = ctx_with_tools(vec!["MyTool"]);
        // Exact match works
        assert!(ctx.is_tool_allowed("MyTool"));
        // Different case does not match
        assert!(!ctx.is_tool_allowed("mytool"));
        assert!(!ctx.is_tool_allowed("MYTOOL"));
    }

    #[test]
    fn test_clone_preserves_allowed_tools() {
        let ctx = ctx_with_tools(vec!["tool_a", "tool_b"]);
        let cloned = ctx.clone();
        assert!(cloned.is_tool_allowed("tool_a"));
        assert!(cloned.is_tool_allowed("tool_b"));
        assert!(!cloned.is_tool_allowed("tool_c"));
        assert_eq!(cloned.sub_account_id, ctx.sub_account_id);
    }
}
