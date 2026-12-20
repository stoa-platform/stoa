# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for masked base URLs on MCP server writes (CAB-3117)."""

import pytest
from fastapi import HTTPException

from src.routers._mcp_server_validation import connector_url_update

CURRENT_URL = "https://mcp.example.com/v2/rpc"
MASKED_URL = "https://mcp.example.com/********"


@pytest.mark.parametrize(
    "submitted_url",
    [
        pytest.param(None, id="omitted"),
        pytest.param("https://mcp.example.com/v3", id="unmasked"),
    ],
)
def test_connector_url_update_passes_through_unmasked_input(submitted_url: str | None) -> None:
    assert connector_url_update(submitted_url, current_url=CURRENT_URL) == submitted_url


@pytest.mark.parametrize(
    ("submitted_url", "current_url"),
    [
        pytest.param(MASKED_URL, CURRENT_URL, id="path"),
        pytest.param(
            "https://********@mcp.example.com/********?********",
            "https://user:tok@mcp.example.com/private?x=1",
            id="userinfo-path-and-query",
        ),
    ],
)
def test_regression_cab3117_masked_base_url_round_trip_is_omitted(submitted_url: str, current_url: str) -> None:
    assert connector_url_update(submitted_url, current_url=current_url) is None


@pytest.mark.parametrize(
    ("submitted_url", "kwargs"),
    [
        pytest.param(
            "https://other.example.com/********",
            {"current_url": CURRENT_URL},
            id="update-with-different-host",
        ),
        pytest.param(MASKED_URL, {}, id="create"),
    ],
)
def test_connector_url_update_rejects_unmatched_masks(submitted_url: str, kwargs: dict[str, str]) -> None:
    with pytest.raises(HTTPException) as exc_info:
        connector_url_update(submitted_url, **kwargs)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "Provide the full base URL or omit it when updating."
