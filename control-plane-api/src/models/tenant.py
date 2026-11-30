"""Tenant SQLAlchemy model.

Model for multi-tenant management stored in the database.
"""

import enum
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from src.database import Base
from src.tenant_id import MAX_TENANT_ID_LENGTH


class TenantStatus(enum.StrEnum):
    """Tenant status enum."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class TenantProvisioningStatus(enum.StrEnum):
    """Tenant provisioning status enum."""

    PENDING = "pending"
    PROVISIONING = "provisioning"
    READY = "ready"
    FAILED = "failed"


class Tenant(Base):
    """Tenant model - represents an organization/tenant in the platform."""

    __tablename__ = "tenants"

    # Primary key - slug-style identifier (e.g., "oasis-gunters")
    id = Column(String(MAX_TENANT_ID_LENGTH), primary_key=True)

    # Stable identity that outlives slug reuse: a tenant deleted then recreated gets a
    # new value. Set once at creation, never accepted from the API. The database default
    # mirrors migration 110 so schemas built from this model (dev init_db, integration
    # fixtures) also accept raw SQL seeds that omit the column.
    uuid = Column(
        UUID(as_uuid=True),
        nullable=False,
        unique=True,
        index=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )

    # Display name (e.g., "OASIS Gunters")
    name = Column(String(255), nullable=False)

    # Optional description
    description = Column(Text, nullable=True)

    # Status: active, suspended, archived
    status = Column(String(32), default=TenantStatus.ACTIVE.value, nullable=False)

    # Tenant settings (JSON) - quotas, features, etc.
    settings = Column(JSON, default=dict, nullable=False)

    # Provisioning fields
    provisioning_status = Column(String(32), default=TenantProvisioningStatus.PENDING.value, nullable=False)
    provisioning_error = Column(Text, nullable=True)
    provisioning_started_at = Column(DateTime(timezone=True), nullable=True)
    kc_group_id = Column(String(255), nullable=True)
    provisioning_attempts = Column(Integer, default=0, server_default="0", nullable=False)

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def __repr__(self):
        return f"<Tenant(id='{self.id}', name='{self.name}', status='{self.status}')>"

    def to_dict(self) -> dict:
        """Convert to dictionary for API response."""
        return {
            "id": self.id,
            "name": self.name,
            "display_name": self.name,  # Alias for compatibility
            "description": self.description or "",
            "status": self.status,
            "settings": self.settings or {},
            "provisioning_status": self.provisioning_status,
            "provisioning_error": self.provisioning_error,
            "provisioning_started_at": (
                self.provisioning_started_at.isoformat() if self.provisioning_started_at else None
            ),
            "kc_group_id": self.kc_group_id,
            "provisioning_attempts": self.provisioning_attempts,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
