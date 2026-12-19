// SPDX-License-Identifier: Apache-2.0

use super::ErrorCategory;

#[test]
fn regression_opa_word_boundary() {
    for (message, expected) in [
        ("context propagation timed out", ErrorCategory::Timeout),
        ("opa2 timed out", ErrorCategory::Timeout),
        ("[OPA] timed out", ErrorCategory::Policy),
    ] {
        assert_eq!(
            ErrorCategory::classify(None, Some(message)),
            expected,
            "{message}"
        );
    }
}
