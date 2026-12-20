# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.mcp_client import _sse_url


def test_regression_mcp_sse_url_preserves_existing_endpoint() -> None:
    assert _sse_url("https://example.org/sse/") == "https://example.org/sse"
    assert _sse_url("https://example.org/sse?region=eu") == "https://example.org/sse?region=eu"
    assert _sse_url("https://example.org/mcp/sse") == "https://example.org/mcp/sse"
    assert _sse_url("https://example.org/mcp/?region=eu") == "https://example.org/mcp/sse?region=eu"
    assert _sse_url("https://example.org") == "https://example.org/sse"
