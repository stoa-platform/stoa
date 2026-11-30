"""Catalog SQLAlchemy models for API and MCP tools caching (CAB-682)"""
import enum
import uuid

from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from src.database import Base
from src.tenant_id import MAX_TENANT_ID_LENGTH


class SyncType(enum.StrEnum):
    """Sync operation type"""
    FULL = "full"
    TENANT = "tenant"
    API = "api"


class SyncStatus(enum.StrEnum):
    """Sync operation status"""
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


class AudienceEnum(enum.StrEnum):
    """API audience visibility level (CAB-1323)"""
    PUBLIC = "public"
    INTERNAL = "internal"
    PARTNER = "partner"


class APICatalog(Base):
    """Cached API catalog entry from GitLab"""
    __tablename__ = "api_catalog"

    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Identity
    tenant_id = Column(String(MAX_TENANT_ID_LENGTH), nullable=False, index=True)
    api_id = Column(String(100), nullable=False)
    api_name = Column(String(255), nullable=False)
    version = Column(String(50), nullable=False, default="1.0.0", server_default="1.0.0")

    # Status and classification
    status = Column(String(50), default="active", nullable=False)
    category = Column(String(100), nullable=True, index=True)
    tags = Column(JSONB, default=list, nullable=False)

    # Portal visibility
    portal_published = Column(Boolean, default=False, nullable=False, index=True)
    audience = Column(
        String(20), nullable=False, default=AudienceEnum.PUBLIC, server_default="public", index=True
    )

    # Content
    api_metadata = Column("metadata", JSONB, nullable=False)  # Full api.yaml content
    openapi_spec = Column(JSONB, nullable=True)  # OpenAPI spec if available

    # Git tracking
    git_path = Column(String(500), nullable=True)
    git_commit_sha = Column(String(40), nullable=True)
    # GitOps create rewrite (CAB-2182 B-HASH, migration 097): sha256 of api.yaml bytes
    catalog_content_hash = Column(String(64), nullable=True)
    # Catalog release/versioning contract (migration 099)
    catalog_release_id = Column(String(80), nullable=True)
    catalog_release_tag = Column(String(255), nullable=True)
    catalog_pr_url = Column(String(500), nullable=True)
    catalog_pr_number = Column(Integer, nullable=True)
    catalog_source_branch = Column(String(255), nullable=True)
    catalog_merge_commit_sha = Column(String(40), nullable=True)

    # Gateway targeting (which gateways this API should be deployed to)
    target_gateways = Column(JSONB, default=list, nullable=False, server_default="[]")
    # List of gateway instance names: ["webmethods-prod", "kong-staging"]
    # Empty list = catalog-only (not deployed to any gateway)

    # Sync tracking
    synced_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deleted_at = Column(DateTime(timezone=True), nullable=True)  # Soft delete

    # Partial unique indexes (CAB-1938) — only active (non-deleted) rows
    # Primary uniqueness: (tenant_id, api_name, version) WHERE deleted_at IS NULL
    # Routing uniqueness: (tenant_id, api_id) WHERE deleted_at IS NULL
    # Note: partial indexes created in migration 084 via raw SQL; declared here for documentation
    __table_args__ = (
        Index(
            'ix_api_catalog_tenant_name_version',
            'tenant_id', 'api_name', 'version',
            unique=True,
            postgresql_where=Column('deleted_at').is_(None),
        ),
        Index(
            'ix_api_catalog_tenant_api_active',
            'tenant_id', 'api_id',
            unique=True,
            postgresql_where=Column('deleted_at').is_(None),
        ),
    )

    def __repr__(self) -> str:
        return f"<APICatalog {self.tenant_id}/{self.api_id}>"

    @property
    def is_active(self) -> bool:
        """Check if API is not soft-deleted"""
        return self.deleted_at is None


class MCPToolsCatalog(Base):
    """Cached MCP tools catalog entry from GitLab"""
    __tablename__ = "mcp_tools_catalog"

    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Identity
    tenant_id = Column(String(MAX_TENANT_ID_LENGTH), nullable=False, index=True)
    tool_name = Column(String(100), nullable=False)
    display_name = Column(String(255), nullable=True)

    # Description
    description = Column(Text, nullable=True)
    category = Column(String(100), nullable=True, index=True)

    # Schemas
    input_schema = Column(JSONB, nullable=True)
    output_schema = Column(JSONB, nullable=True)

    # Additional metadata
    tool_metadata = Column("metadata", JSONB, default=dict, nullable=False)

    # Git tracking
    git_path = Column(String(500), nullable=True)
    git_commit_sha = Column(String(40), nullable=True)

    # Sync tracking
    synced_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deleted_at = Column(DateTime(timezone=True), nullable=True)  # Soft delete

    # Composite unique constraint
    __table_args__ = (
        Index('ix_mcp_tools_tenant_tool', 'tenant_id', 'tool_name', unique=True),
    )

    def __repr__(self) -> str:
        return f"<MCPToolsCatalog {self.tenant_id}/{self.tool_name}>"

    @property
    def is_active(self) -> bool:
        """Check if tool is not soft-deleted"""
        return self.deleted_at is None


class CatalogSyncStatus(Base):
    """Tracking table for catalog sync operations"""
    __tablename__ = "catalog_sync_status"

    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Sync info
    sync_type = Column(String(50), nullable=False)  # 'full', 'tenant', 'api'
    status = Column(String(50), nullable=False)  # 'running', 'success', 'failed'

    # Timing
    started_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Results
    items_synced = Column(Integer, default=0, nullable=False)
    errors = Column(JSONB, default=list, nullable=False)

    # Git tracking
    git_commit_sha = Column(String(40), nullable=True)

    def __repr__(self) -> str:
        return f"<CatalogSyncStatus {self.sync_type} {self.status}>"

    @property
    def duration_seconds(self) -> float | None:
        """Calculate duration in seconds"""
        if self.completed_at and self.started_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None
