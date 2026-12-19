// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

use super::parse_via_headers;
use axum::http::{HeaderMap, HeaderValue};

#[test]
fn regression_via_missing_receiver() {
    let mut headers = HeaderMap::new();
    headers.insert("via", HeaderValue::from_static("1.1, 2.0 edge"));

    let chain = parse_via_headers(&headers);
    assert_eq!(chain.total_hops, 1);
    assert_eq!(chain.hops[0].protocol, "2.0");
    assert_eq!(chain.detected_intermediaries, ["edge"]);
}
