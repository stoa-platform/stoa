# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Write handling for masked MCP server URLs."""

from fastapi import HTTPException

from ..schemas.mcp_connector import CONNECTOR_MASK, mask_connector_url


def connector_url_update(base_url: str | None, *, current_url: str | None = None) -> str | None:
    """Treat a round-tripped display URL as an omitted update."""
    if base_url is None or CONNECTOR_MASK not in base_url:
        return base_url
    if current_url is not None and base_url == mask_connector_url(current_url):
        return None
    raise HTTPException(status_code=422, detail="Provide the full base URL or omit it when updating.")
