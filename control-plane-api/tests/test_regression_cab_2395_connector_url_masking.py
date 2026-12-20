"""Regression coverage for credential redaction in connector URLs."""

import pytest

from src.schemas.mcp_connector import mask_connector_url


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://mcp.linear.app", "https://mcp.linear.app"),
        ("https://mcp.linear.app/sse", "https://mcp.linear.app/sse"),
        ("https://api.githubcopilot.com/mcp/", "https://api.githubcopilot.com/mcp/"),
        ("https://mcp.example.test/mcp/private", "https://mcp.example.test/********"),
        (
            "https://user:dummy-secret@[2001:db8::1]:8443/sse?private#private",
            "https://********@[2001:db8::1]:8443/sse?********#********",
        ),
        ("https://mcp.example.test:8443/mcp", "https://mcp.example.test:8443/mcp"),
        ("https://private@/sse", "********"),
        ("https://[2001:db8::1/sse", "********"),
        ("https://mcp.example.test:private/mcp", "********"),
        ("https://user%3Adummy-secret%40mcp.example.test/mcp", "********"),
        ("https://mcp.example.test\\private/mcp", "********"),
        ("https://mcp.example.test\\path@private/sse", "********"),
        ("https://mcp.test/sse?api_key=dummy-secret&token=value", "https://mcp.test/sse?********"),
        ("https://user%40test:dummy%23secret@mcp.test/mcp", "https://********@mcp.test/mcp"),
        ("https://user%253Adummy-secret%2540mcp.test", "********"),
        ("https://token=dummy-secret;mcp.test/mcp", "********"),
        ("https://[::1]dummy-secret/sse", "********"),
        ("https://dummy-secret\uff20mcp.test/sse", "********"),
        ("internal://stoa-gateway", "internal://stoa-gateway"),
        ("private", "********"),
    ],
)
def test_regression_cab_2395_mask_connector_url_is_idempotent(value: str, expected: str) -> None:
    assert mask_connector_url(value) == expected
    assert mask_connector_url(expected) == expected
