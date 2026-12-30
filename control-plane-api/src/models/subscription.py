"""Subscription SQLAlchemy model for API subscriptions"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Enum as SQLEnum, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.database import Base


class SubscriptionStatus(enum.StrEnum):
    """Subscription status enum"""

    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REVOKED = "revoked"
    EXPIRED = "expired"
    REJECTED = "rejected"


class ProvisioningStatus(enum.StrEnum):
    """Gateway provisioning status for webMethods integration (CAB-800)"""

    NONE = "none"  # No provisioning needed
    PENDING = "pending"  # Awaiting provisioning
    PROVISIONING = "provisioning"  # In progress
    READY = "ready"  # Route active in gateway
    FAILED = "failed"  # Provisioning failed
    DEPROVISIONING = "deprovisioning"  # Removal in progress
    DEPROVISIONING_FAILED = "deprovisioning_failed"  # Removal failed after retries
    DEPROVISIONED = "deprovisioned"  # Removed from gateway


class Subscription(Base):
    """Subscription model - represents an API subscription with API key"""

    __tablename__ = "subscriptions"

    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Subscriber info (from Developer Portal)
    application_id = Column(String(255), nullable=False, index=True)
    application_name = Column(String(255), nullable=False)
    subscriber_id = Column(String(255), nullable=False, index=True)  # Keycloak user ID
    subscriber_email = Column(String(255), nullable=False)

    # API info
    api_id = Column(String(255), nullable=False, index=True)
    api_name = Column(String(255), nullable=False)
    api_version = Column(String(50), nullable=False)
    tenant_id = Column(String(255), nullable=False, index=True)

    # Consumer reference (nullable for backward compatibility — CAB-1121)
    consumer_id = Column(UUID(as_uuid=True), nullable=True, index=True)

    # Subscription plan
    plan_id = Column(String(255), nullable=True)
    plan_name = Column(String(255), nullable=True, default="default")

    # OAuth2 client reference (from PortalApplication.keycloak_client_id)
    oauth_client_id = Column(String(255), nullable=True, index=True)

    # API Key (hashed for security) — nullable for OAuth2-only subscriptions
    api_key_hash = Column(String(512), nullable=True)
    api_key_prefix = Column(String(20), nullable=True)  # Prefix: stoa_sk_ + 4 hex

    # Key rotation with grace period (CAB-314)
    previous_api_key_hash = Column(String(512), nullable=True, index=True)  # Old key during grace period
    previous_key_expires_at = Column(DateTime, nullable=True)  # When old key becomes invalid
    last_rotated_at = Column(DateTime, nullable=True)  # Last rotation timestamp
    rotation_count = Column(Integer, nullable=False, default=0)  # Number of rotations

    # Status
    status = Column(
        SQLEnum(SubscriptionStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=SubscriptionStatus.PENDING,
    )
    status_reason = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    approved_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)

    # TTL extension tracking (CAB-86)
    ttl_extension_count = Column(Integer, nullable=False, default=0, server_default="0")
    ttl_total_extended_days = Column(Integer, nullable=False, default=0, server_default="0")

    # Audit fields
    approved_by = Column(String(255), nullable=True)  # Admin user ID who approved
    revoked_by = Column(String(255), nullable=True)  # Admin user ID who revoked
    rejected_by = Column(String(255), nullable=True)  # Admin user ID who rejected
    rejected_at = Column(DateTime, nullable=True)

    # Environment scoping (CAB-1665)
    environment = Column(String(50), nullable=True)

    # Gateway provisioning (CAB-800)
    provisioning_status = Column(
        String(32), nullable=False, default=ProvisioningStatus.NONE.value, server_default="none"
    )
    gateway_app_id = Column(String(255), nullable=True)  # webMethods application ID
    provisioned_gateway_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    provisioning_error = Column(Text, nullable=True)  # Last error message
    provisioned_at = Column(DateTime, nullable=True)  # When route was created

    # Indexes for common queries
    __table_args__ = (
        Index("ix_subscriptions_tenant_api", "tenant_id", "api_id"),
        Index("ix_subscriptions_subscriber_status", "subscriber_id", "status"),
        Index("ix_subscriptions_application_api", "application_id", "api_id"),
        Index("ix_subscriptions_provisioning_status", "provisioning_status"),
        Index("ix_subscriptions_oauth_client_api", "oauth_client_id", "api_id"),
    )

    def __repr__(self) -> str:
        return f"<Subscription {self.id} app={self.application_name} api={self.api_name}>"
