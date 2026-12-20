"""Pydantic schemas for MCP Connector Catalog endpoints.

App Store pattern: browse catalog, authorize via OAuth, auto-configure server.
"""

import re
from typing import Annotated
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

CONNECTOR_MASK = "********"
_PUBLIC_MCP_PATHS = {"", "/", "/mcp", "/mcp/", "/sse", "/sse/"}
# Only display a complete host and optional port, including bracketed IPv6.
_DISPLAY_AUTHORITY = re.compile(r"(?:[a-zA-Z0-9._-]+|\[[a-fA-F0-9:.]+\])(?::[0-9]+)?")


def mask_connector_url(value: str) -> str:
    """Keep the origin and standard MCP paths visible."""
    if value == "internal://stoa-gateway":
        return value
    try:
        parts = urlsplit(value)
        hostname, port = parts.hostname, parts.port
    except ValueError:
        return CONNECTOR_MASK
    _, separator, authority = parts.netloc.rpartition("@")
    if (
        parts.scheme not in {"http", "https", "ws", "wss"}
        or not hostname
        or not _DISPLAY_AUTHORITY.fullmatch(authority)
        or "\\" in parts.netloc
        or any(ord(char) <= 32 or ord(char) == 127 for char in value)
    ):
        return CONNECTOR_MASK
    host = f"[{hostname}]" if authority.startswith("[") else hostname
    if port is not None:
        host = f"{host}:{port}"
    return urlunsplit(
        (
            parts.scheme,
            f"{CONNECTOR_MASK}@{host}" if separator else host,
            parts.path if parts.path in _PUBLIC_MCP_PATHS else f"/{CONNECTOR_MASK}",
            CONNECTOR_MASK if parts.query else "",
            CONNECTOR_MASK if parts.fragment else "",
        )
    )


ConnectorDisplayURL = Annotated[str, AfterValidator(mask_connector_url)]

# ============== Template Schemas ==============


class ConnectorTemplateResponse(BaseModel):
    """A pre-configured MCP connector template."""

    id: UUID
    slug: str
    display_name: str
    description: str | None = None
    icon_url: str | None = None
    category: str
    mcp_base_url: ConnectorDisplayURL
    transport: str
    oauth_scopes: str | None = None
    oauth_pkce_required: bool = False
    documentation_url: str | None = None
    is_featured: bool = False
    enabled: bool = True
    sort_order: int = 0
    # Connection status (populated per-request based on tenant + environment)
    is_connected: bool = False
    connected_server_id: UUID | None = None
    connection_health: str | None = None
    connected_environment: str | None = None
    # True when provider requires manual OAuth app setup (no DCR, no client_id configured)
    needs_setup: bool = False

    model_config = ConfigDict(from_attributes=True)


class ConnectorCatalogResponse(BaseModel):
    """Response for the connector catalog listing."""

    connectors: list[ConnectorTemplateResponse]
    total_count: int


# ============== Authorize Schemas ==============


class AuthorizeRequest(BaseModel):
    """Request to initiate an OAuth authorization flow."""

    tenant_id: str | None = Field(None, description="Tenant to connect for (null = personal)")
    redirect_after: str | None = Field(None, description="UI URL to redirect after callback")
    client_id: str | None = Field(None, description="OAuth app client_id (saved for future use)")
    client_secret: str | None = Field(None, description="OAuth app client_secret (stored in Vault)")


class AuthorizeResponse(BaseModel):
    """Response with the OAuth authorize URL to redirect the user to."""

    authorize_url: str = Field(..., description="Full OAuth authorize URL with state, scope, etc.")
    state: str = Field(..., description="CSRF state token (for reference)")


# ============== Callback Schemas ==============


class CallbackRequest(BaseModel):
    """Request from the OAuth callback (code + state exchange)."""

    code: str = Field(..., description="Authorization code from the provider")
    state: str = Field(..., description="CSRF state token to validate")


class CallbackResponse(BaseModel):
    """Response after successful OAuth callback — the created server."""

    server_id: UUID
    server_name: str
    display_name: str
    slug: str
    tools_sync_triggered: bool = False
    redirect_url: str | None = None

    model_config = ConfigDict(from_attributes=True)


# ============== Disconnect Schema ==============


class DisconnectResponse(BaseModel):
    """Response after disconnecting a connector."""

    slug: str
    disconnected: bool = True
    server_id: UUID | None = None


# ============== Promote Schemas ==============


class PromoteRequest(BaseModel):
    """Request to promote a connector to a target environment."""

    target_environment: str = Field(..., description="Target environment: dev, staging, production")
    tenant_id: str | None = Field(None, description="Tenant to promote for (cpi-admin only)")
    confirm: bool = Field(False, description="Required for high-risk connectors promoting to production")


class PromoteResponse(BaseModel):
    """Response after promoting a connector to a target environment."""

    slug: str
    source_environment: str
    target_environment: str
    server_id: UUID
    server_name: str
    credentials_cloned: bool = False

    model_config = ConfigDict(from_attributes=True)
