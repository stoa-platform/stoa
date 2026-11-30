"""
Contract and Protocol Binding models for UAC Protocol Switcher

Contracts represent Universal API Contracts that can be exposed via multiple protocols.
ProtocolBindings track which protocols are enabled for each contract.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from src.database import Base


class ProtocolType(enum.StrEnum):
    """Supported protocol types for UAC bindings."""

    REST = "rest"
    GRAPHQL = "graphql"
    GRPC = "grpc"
    MCP = "mcp"
    KAFKA = "kafka"


class Contract(Base):
    """
    Universal API Contract model.

    A contract defines an API once and can expose it via multiple protocols (REST, GraphQL, gRPC, MCP, Kafka).
    """

    __tablename__ = "contracts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(String(255), nullable=False, index=True)

    # Contract identification
    name = Column(String(255), nullable=False)
    display_name = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    version = Column(String(50), nullable=False, default="1.0.0")

    # Contract status
    status = Column(
        String(50), nullable=False, default="draft"
    )  # draft, published, deprecated

    # OpenAPI/Schema reference (the source of truth)
    openapi_spec_url = Column(String(512), nullable=True)
    schema_hash = Column(String(64), nullable=True)  # For detecting schema changes
    policies = Column(JSON(none_as_null=True), nullable=True)

    # Deprecation / lifecycle (CAB-1335)
    deprecated_at = Column(DateTime, nullable=True)
    sunset_at = Column(DateTime, nullable=True)
    replacement_contract_id = Column(String(36), nullable=True)
    deprecation_reason = Column(Text, nullable=True)
    grace_period_days = Column(Integer, nullable=True)

    # Timestamps
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    created_by = Column(String(255), nullable=True)

    # Relationships
    bindings = relationship(
        "ProtocolBinding", back_populates="contract", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_contracts_tenant_name", "tenant_id", "name"),
        Index("ix_contracts_tenant_status", "tenant_id", "status"),
    )

    @property
    def is_deprecated(self) -> bool:
        """Check if contract is deprecated."""
        return self.status == "deprecated"

    @property
    def is_sunset(self) -> bool:
        """Check if contract has passed its sunset date."""
        if not self.sunset_at:
            return False
        return datetime.utcnow() >= self.sunset_at

    def __repr__(self):
        return f"<Contract {self.tenant_id}/{self.name}:{self.version}>"


class ProtocolBinding(Base):
    """
    Protocol binding for a contract.

    Each binding represents an enabled protocol (REST, GraphQL, etc.) for a contract.
    """

    __tablename__ = "protocol_bindings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contract_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contracts.id", ondelete="CASCADE"),
        nullable=False,
    )
    protocol = Column(
        SQLEnum(ProtocolType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    enabled = Column(Boolean, default=False, nullable=False)

    # Protocol-specific endpoint info
    endpoint = Column(String(512), nullable=True)
    playground_url = Column(String(512), nullable=True)

    # MCP-specific fields
    tool_name = Column(String(255), nullable=True)

    # GraphQL-specific fields (comma-separated operations)
    operations = Column(Text, nullable=True)

    # gRPC-specific fields
    proto_file_url = Column(String(512), nullable=True)

    # Kafka-specific fields
    topic_name = Column(String(255), nullable=True)

    # Generation metadata
    generated_at = Column(DateTime, nullable=True)
    generation_error = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationship
    contract = relationship("Contract", back_populates="bindings")

    __table_args__ = (
        Index("ix_bindings_contract_protocol", "contract_id", "protocol", unique=True),
    )

    def __repr__(self):
        return f"<ProtocolBinding {self.contract_id}:{self.protocol}>"


class McpGeneratedTool(Base):
    """
    MCP tool generated from a UAC contract endpoint (CAB-605).

    Each row represents one tool that the gateway can expose to AI agents.
    Generated by UacToolGenerator when an MCP binding is enabled.
    """

    __tablename__ = "mcp_generated_tools"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contract_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contracts.id", ondelete="CASCADE"),
        nullable=False,
    )
    tenant_id = Column(String(255), nullable=False)
    tool_name = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    input_schema = Column(Text, nullable=True)  # JSON
    output_schema = Column(Text, nullable=True)  # JSON
    backend_url = Column(String(512), nullable=True)
    http_method = Column(String(10), nullable=True)
    path_pattern = Column(String(512), nullable=True)
    version = Column(String(50), nullable=False)
    spec_hash = Column(String(64), nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    contract = relationship("Contract")

    __table_args__ = (
        Index("ix_mcp_gen_tools_tenant", "tenant_id"),
        Index("ix_mcp_gen_tools_contract", "contract_id"),
        Index("ix_mcp_gen_tools_name", "tenant_id", "tool_name", unique=True),
    )

    def __repr__(self):
        return f"<McpGeneratedTool {self.tenant_id}:{self.tool_name}>"
