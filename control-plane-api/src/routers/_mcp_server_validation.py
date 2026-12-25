# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Write handling for masked MCP server URLs."""

from fastapi import HTTPException

from ..config import is_valid_http_url
from ..schemas.mcp_connector import CONNECTOR_MASK, mask_connector_url


def connector_url_update(base_url: str | None, *, current_url: str | None = None) -> str | None:
    """Return the new URL, or None for no change: a client may send back the URL it read."""
    if base_url is None:
        return None
    if current_url is not None and base_url in (current_url, mask_connector_url(current_url)):
        return None
    if CONNECTOR_MASK in base_url:
        raise HTTPException(status_code=422, detail="Provide the full base URL or omit it when updating.")
    if not is_valid_http_url(base_url):
        raise HTTPException(status_code=422, detail="base_url must be an http or https URL")
    return base_url
