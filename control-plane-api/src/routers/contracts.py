"""
Contracts and Protocol Bindings Router

Endpoints for managing Universal API Contracts (UAC) and their protocol bindings.
The Protocol Switcher UI uses these endpoints to enable/disable bindings.
"""

import asyncio
import uuid
from datetime import datetime
from typing import Any, cast

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import User, get_current_user
from src.auth.rbac import decide_tenant_access, require_role
from src.config import settings
from src.database import get_db
from src.logging_config import get_logger
from src.models.contract import (
    Contract,
    McpGeneratedTool,
    ProtocolBinding,
    ProtocolType,
)
from src.models.gateway_instance import (
    GatewayInstance,
    GatewayInstanceStatus,
    GatewayType,
)
from src.schemas.contract import (
    BindingsListResponse,
    ContractCreate,
    ContractDeprecationInfo,
    ContractListResponse,
    ContractResponse,
    ContractUpdate,
    ContractVersionsResponse,
    ContractVersionSummary,
    DeleteContractResponse,
    DeprecateContractRequest,
    DisableBindingResponse,
    EnableBindingRequest,
    EnableBindingResponse,
    GeneratedBindingResponse,
    McpToolDefinition,
    McpToolsGenerateResponse,
    McpToolsListResponse,
    ProtocolBindingResponse,
    PublishContractResponse,
    TenantToolsResponse,
)
from src.services.cache_service import contract_cache
from src.services.credential_resolver import (
    AgentManagedGatewayError,
    create_adapter_with_credentials,
)
from src.services.gateway_overview_service import GatewayOverviewService
from src.services.uac_tool_generator import ToolNameError, UacToolGenerator
from src.services.uac_transformer import fetch_contract_spec

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/tenants/{tenant_id}/contracts", tags=["Contracts"])
require_contract_writer = require_role(["tenant-admin", "cpi-admin"])

_GATEWAY_READ_TIMEOUT_SECONDS = 5


# ============ Helper Functions ============


def _has_tenant_access(user: User, tenant_id: str) -> bool:
    """Check if user has access to the specified tenant."""
    try:
        decide_tenant_access(user, tenant_id, mode="resource")
    except HTTPException:
        return False
    return True


async def _get_or_create_default_bindings(
    db: AsyncSession, contract: Contract, *, persist: bool = True
) -> list[ProtocolBinding]:
    """Get existing bindings or create default disabled bindings for all protocols."""
    result = await db.execute(select(ProtocolBinding).where(ProtocolBinding.contract_id == contract.id))
    bindings = list(result.scalars().all())

    # Check which protocols already have bindings
    existing_protocols = {b.protocol for b in bindings}

    # Create missing bindings for all protocol types
    for protocol in ProtocolType:
        if protocol not in existing_protocols:
            binding = ProtocolBinding(
                id=uuid.uuid4(),
                contract_id=contract.id,
                protocol=protocol,
                enabled=False,
            )
            if persist:
                db.add(binding)
            bindings.append(binding)

    if persist and len(existing_protocols) < len(ProtocolType):
        await db.flush()

    return bindings


async def _get_traffic_24h(binding: ProtocolBinding) -> int | None:
    """Get traffic count for the last 24 hours.

    Returns None until Prometheus integration is available.
    Prometheus integration deferred — see CAB-1176.
    """
    if not binding.enabled:
        return None

    return None


def _generate_endpoint_info(contract: Contract, protocol: ProtocolType) -> dict:
    """
    Generate protocol-specific endpoint information.

    For REST and MCP: uses UAC transformer when an OpenAPI spec URL is available,
    otherwise generates base URLs from config. For GraphQL/gRPC/Kafka: stub endpoints.
    """
    base_url = (
        f"https://api.{settings.BASE_DOMAIN}" if hasattr(settings, "BASE_DOMAIN") else "https://api.stoa.example.com"
    )
    gateway_url = (
        f"https://mcp.{settings.BASE_DOMAIN}" if hasattr(settings, "BASE_DOMAIN") else "https://mcp.stoa.example.com"
    )
    contract_name = contract.name.replace("_", "-").lower()

    if protocol == ProtocolType.REST:
        return {
            "endpoint": f"{base_url}/apis/{contract.tenant_id}/{contract_name}",
            "playground_url": f"{base_url}/docs/{contract_name}",
        }

    if protocol == ProtocolType.MCP:
        tool_name = f"{contract.tenant_id}_{contract_name.replace('-', '_')}"
        return {
            "endpoint": f"{gateway_url}/mcp/v1/tools",
            "tool_name": tool_name,
            "playground_url": f"{gateway_url}/mcp/playground?tool={tool_name}",
        }

    if protocol == ProtocolType.GRAPHQL:
        return {
            "endpoint": f"{base_url}/graphql",
            "playground_url": f"{base_url}/graphql/playground?contract={contract_name}",
            "operations": ["query", "mutation"],
        }

    if protocol == ProtocolType.GRPC:
        return {
            "endpoint": f"grpc://{contract_name}.grpc.stoa.example.com:443",
            "proto_file_url": f"{base_url}/proto/{contract_name}.proto",
        }

    # Kafka
    return {
        "endpoint": f"kafka://{contract_name}.events.stoa.example.com:9092",
        "topic_name": f"stoa.{contract_name}.events",
    }


def _contract_to_response(contract: Contract, bindings: list[ProtocolBinding]) -> ContractResponse:
    """Convert Contract model + bindings to response schema."""
    return ContractResponse(
        id=contract.id,
        tenant_id=contract.tenant_id,
        name=contract.name,
        display_name=contract.display_name,
        description=contract.description,
        version=contract.version,
        status=contract.status,
        openapi_spec_url=contract.openapi_spec_url,
        policies=contract.policies,
        deprecated_at=contract.deprecated_at,
        sunset_at=contract.sunset_at,
        replacement_contract_id=contract.replacement_contract_id,
        deprecation_reason=contract.deprecation_reason,
        grace_period_days=contract.grace_period_days,
        created_at=contract.created_at,
        updated_at=contract.updated_at,
        created_by=contract.created_by,
        bindings=[_binding_to_response(b) for b in bindings],
    )


def _binding_to_response(binding: ProtocolBinding, traffic_24h: int | None = None) -> ProtocolBindingResponse:
    """Convert ProtocolBinding model to response schema."""
    operations = None
    if binding.operations:
        operations = [op.strip() for op in binding.operations.split(",")]

    return ProtocolBindingResponse(
        protocol=binding.protocol,
        enabled=binding.enabled,
        endpoint=binding.endpoint,
        playground_url=binding.playground_url,
        tool_name=binding.tool_name,
        operations=operations,
        proto_file_url=binding.proto_file_url,
        topic_name=binding.topic_name,
        traffic_24h=traffic_24h,
        generated_at=binding.generated_at,
        generation_error=binding.generation_error,
    )


# ============ Contract Endpoints ============


@router.post("", response_model=ContractResponse, status_code=201)
async def create_contract(
    tenant_id: str,
    request: ContractCreate,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new Universal API Contract.

    Creates the contract and initializes all protocol bindings as disabled.
    """
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    # Check for duplicate name
    existing = await db.execute(
        select(Contract).where(and_(Contract.tenant_id == tenant_id, Contract.name == request.name))
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail=f"Contract '{request.name}' already exists in this tenant",
        )

    contract = Contract(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        name=request.name,
        display_name=request.display_name,
        description=request.description,
        version=request.version,
        openapi_spec_url=request.openapi_spec_url,
        policies=request.model_dump()["policies"],
        status="draft",
        created_by=user.id,
    )
    db.add(contract)
    await db.flush()

    # Create default bindings (all disabled)
    bindings = await _get_or_create_default_bindings(db, contract)

    # Invalidate contract list cache for this tenant
    await contract_cache.delete_by_prefix(f"contracts:{tenant_id}")

    logger.info(
        "Contract created",
        contract_id=str(contract.id),
        tenant_id=tenant_id,
        name=request.name,
        user_id=user.id,
    )

    return _contract_to_response(contract, bindings)


@router.get("", response_model=ContractListResponse)
async def list_contracts(
    tenant_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None, description="Filter by status"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List contracts for the specified tenant (cached, TTL 60s)."""
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    # Check cache
    is_admin = "cpi-admin" in (user.roles or [])
    cache_key = f"contracts:{tenant_id}:{is_admin}:{page}:{page_size}:{status}"
    cached = await contract_cache.get(cache_key)
    if cached is not None:
        return cached

    query = select(Contract).where(Contract.tenant_id == tenant_id)
    count_query = select(func.count(Contract.id)).where(Contract.tenant_id == tenant_id)

    if status:
        query = query.where(Contract.status == status)
        count_query = count_query.where(Contract.status == status)

    # Get total count
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Paginate
    offset = (page - 1) * page_size
    query = query.offset(offset).limit(page_size).order_by(Contract.created_at.desc())

    result = await db.execute(query)
    contracts = result.scalars().all()

    items = []
    for contract in contracts:
        bindings = await _get_or_create_default_bindings(db, contract, persist=False)
        items.append(_contract_to_response(contract, bindings))

    response = ContractListResponse(items=items, total=total, page=page, page_size=page_size)
    await contract_cache.set(cache_key, response)
    return response


@router.get("/{contract_id}", response_model=ContractResponse)
async def get_contract(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a specific contract by ID."""
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    bindings = await _get_or_create_default_bindings(db, contract, persist=False)
    binding_responses = []
    for b in bindings:
        traffic = await _get_traffic_24h(b)
        binding_responses.append(_binding_to_response(b, traffic))

    return ContractResponse(
        id=contract.id,
        tenant_id=contract.tenant_id,
        name=contract.name,
        display_name=contract.display_name,
        description=contract.description,
        version=contract.version,
        status=contract.status,
        openapi_spec_url=contract.openapi_spec_url,
        policies=contract.policies,
        deprecated_at=contract.deprecated_at,
        sunset_at=contract.sunset_at,
        replacement_contract_id=contract.replacement_contract_id,
        deprecation_reason=contract.deprecation_reason,
        grace_period_days=contract.grace_period_days,
        created_at=contract.created_at,
        updated_at=contract.updated_at,
        created_by=contract.created_by,
        bindings=binding_responses,
    )


@router.patch("/{contract_id}", response_model=ContractResponse)
async def update_contract(
    tenant_id: str,
    contract_id: uuid.UUID,
    request: ContractUpdate,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """Update a contract."""
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    # Update fields
    if request.display_name is not None:
        contract.display_name = request.display_name
    if request.description is not None:
        contract.description = request.description
    if request.version is not None:
        contract.version = request.version
    if request.status is not None:
        contract.status = request.status.value
    if request.openapi_spec_url is not None:
        contract.openapi_spec_url = request.openapi_spec_url
    if "policies" in request.model_fields_set:
        contract.policies = request.model_dump()["policies"]

    await db.flush()

    # Invalidate contract list cache for this tenant
    await contract_cache.delete_by_prefix(f"contracts:{contract.tenant_id}")

    bindings = await _get_or_create_default_bindings(db, contract)

    logger.info(
        "Contract updated",
        contract_id=str(contract_id),
        user_id=user.id,
    )

    return _contract_to_response(contract, bindings)


async def _gateway_state(gateway: GatewayInstance, tenant_id: str, name: str) -> str:
    """Read, without changing anything, whether a gateway serves a contract."""
    try:
        async with asyncio.timeout(_GATEWAY_READ_TIMEOUT_SECONDS):
            adapter = await create_adapter_with_credentials(
                gateway.gateway_type.value,
                gateway.base_url,
                gateway.auth_config,
                source=gateway.source,
                gateway_name=gateway.name,
                deployment_mode=gateway.deployment_mode,
                topology=gateway.topology,
            )
            await adapter.connect()
            try:
                return "served" if await adapter.serves_contract(tenant_id, name) else "not_found"
            finally:
                await adapter.disconnect()
    except Exception as exc:
        # An error of the HTTP client can quote the admin token.
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        logger.warning("Contracts of the gateway not read", gateway=gateway.name, reason=reason)
    return "not_checked"


async def _gateway_states(db: AsyncSession, user: User, tenant_id: str, name: str) -> dict[str, str]:
    """Check the STOA gateways that the caller may see, whatever their last known status."""
    result = await db.execute(
        select(GatewayInstance).where(
            GatewayInstance.gateway_type.in_([t for t in GatewayType if t.value.startswith("stoa")]),
            GatewayInstance.deleted_at.is_(None),
            or_(GatewayInstance.tenant_id == tenant_id, GatewayInstance.tenant_id.is_(None)),
        )
    )
    gateways = [
        gateway
        for gateway in result.scalars().all()
        if "cpi-admin" in user.roles or GatewayOverviewService.visible_to_tenant(gateway, tenant_id)
    ]
    states = await asyncio.gather(*(_gateway_state(gateway, tenant_id, name) for gateway in gateways))
    return {gateway.name: state for gateway, state in zip(gateways, states, strict=True)}


@router.delete("/{contract_id}", response_model=DeleteContractResponse)
async def delete_contract(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """Delete a contract and all its bindings, and tell in `gateways` where it is still served.

    Nothing is deleted on the gateways: the control plane cannot prove that it published what they serve.
    """
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    name = contract.name
    gateways = await _gateway_states(db, user, tenant_id, name)

    await db.delete(contract)  # Cascade deletes bindings

    # Invalidate contract list cache for this tenant
    await contract_cache.delete_by_prefix(f"contracts:{tenant_id}")

    logger.info(
        "Contract deleted",
        contract_id=str(contract_id),
        tenant_id=tenant_id,
        user_id=user.id,
        gateways=gateways,
    )

    return DeleteContractResponse(id=contract_id, name=name, gateways=gateways)


# ============ Publish Endpoint ============


@router.post("/{contract_id}/publish", response_model=PublishContractResponse)
async def publish_contract(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """
    Publish a draft contract.

    Sets status to 'published' and enables REST + MCP bindings with generated endpoints.
    """
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    if contract.status == "published":
        raise HTTPException(status_code=409, detail="Contract is already published")

    # Set status to published
    contract.status = "published"

    # Enable REST and MCP bindings with generated endpoints
    bindings = await _get_or_create_default_bindings(db, contract)
    generated: list[GeneratedBindingResponse] = []

    for binding in bindings:
        if binding.protocol.value in ("rest", "mcp"):
            endpoint_info = _generate_endpoint_info(contract, binding.protocol)
            binding.enabled = True
            binding.endpoint = endpoint_info.get("endpoint")
            binding.playground_url = endpoint_info.get("playground_url")
            binding.tool_name = endpoint_info.get("tool_name")
            binding.generated_at = datetime.utcnow()
            binding.generation_error = None
            generated.append(
                GeneratedBindingResponse(
                    protocol=binding.protocol.value,
                    endpoint=binding.endpoint or "",
                    tool_name=binding.tool_name,
                )
            )

    await db.flush()

    # Invalidate cache
    await contract_cache.delete_by_prefix(f"contracts:{tenant_id}")

    logger.info(
        "Contract published",
        contract_id=str(contract_id),
        tenant_id=tenant_id,
        bindings_generated=len(generated),
        user_id=user.id,
    )

    return PublishContractResponse(
        contract=_contract_to_response(contract, bindings),
        bindings_generated=generated,
    )


# ============ Lifecycle Endpoints (CAB-1335) ============


@router.post("/{contract_id}/deprecate", response_model=ContractDeprecationInfo)
async def deprecate_contract(
    tenant_id: str,
    contract_id: uuid.UUID,
    request: DeprecateContractRequest,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """
    Deprecate a published contract with optional sunset date.

    Sets the contract status to 'deprecated' and records deprecation metadata
    including reason, sunset date (RFC 8594), and optional replacement contract.
    """
    from src.services.contract_lifecycle_service import (
        deprecate_contract as _deprecate,
    )

    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    try:
        contract = await _deprecate(
            db=db,
            contract=contract,
            reason=request.reason,
            sunset_at=request.sunset_at,
            replacement_contract_id=request.replacement_contract_id,
            grace_period_days=request.grace_period_days,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Invalidate cache
    await contract_cache.delete_by_prefix(f"contracts:{contract.tenant_id}")

    logger.info(
        "Contract deprecated via API",
        contract_id=str(contract_id),
        user_id=user.id,
    )

    return ContractDeprecationInfo(
        contract_id=contract.id,
        contract_name=contract.name,
        version=contract.version,
        status=contract.status,
        deprecated_at=contract.deprecated_at,
        sunset_at=contract.sunset_at,
        replacement_contract_id=contract.replacement_contract_id,
        deprecation_reason=contract.deprecation_reason,
        grace_period_days=contract.grace_period_days,
        is_sunset=contract.is_sunset,
    )


@router.post("/{contract_id}/reactivate", response_model=ContractResponse)
async def reactivate_contract(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """
    Reactivate a deprecated contract (undo deprecation).

    Only allowed if the sunset date has not passed.
    """
    from src.services.contract_lifecycle_service import (
        reactivate_contract as _reactivate,
    )

    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    try:
        contract = await _reactivate(db=db, contract=contract)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Invalidate cache
    await contract_cache.delete_by_prefix(f"contracts:{contract.tenant_id}")

    bindings = await _get_or_create_default_bindings(db, contract)

    return _contract_to_response(contract, bindings)


@router.get("/{contract_id}/deprecation", response_model=ContractDeprecationInfo)
async def get_deprecation_info(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get deprecation details for a contract."""
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    return ContractDeprecationInfo(
        contract_id=contract.id,
        contract_name=contract.name,
        version=contract.version,
        status=contract.status,
        deprecated_at=contract.deprecated_at,
        sunset_at=contract.sunset_at,
        replacement_contract_id=contract.replacement_contract_id,
        deprecation_reason=contract.deprecation_reason,
        grace_period_days=contract.grace_period_days,
        is_sunset=contract.is_sunset,
    )


@router.get(
    "/by-name/{contract_name}/versions",
    response_model=ContractVersionsResponse,
)
async def list_contract_versions(
    tenant_id: str,
    contract_name: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    List all versions of a contract by name.

    Returns version history including deprecation status, ordered by creation date
    (latest first).
    """
    from src.services.contract_lifecycle_service import (
        get_active_version,
        list_versions,
    )

    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    versions = await list_versions(db, tenant_id, contract_name)
    if not versions:
        raise HTTPException(
            status_code=404,
            detail=f"No contract found with name '{contract_name}'",
        )

    active = await get_active_version(db, tenant_id, contract_name)

    return ContractVersionsResponse(
        contract_name=contract_name,
        tenant_id=tenant_id,
        versions=[
            ContractVersionSummary(
                id=c.id,
                version=c.version,
                status=c.status,
                created_at=c.created_at,
                deprecated_at=c.deprecated_at,
                sunset_at=c.sunset_at,
            )
            for c in versions
        ],
        latest_version=active.version if active else None,
        active_count=sum(1 for c in versions if c.status == "published"),
    )


# ============ Bindings Endpoints ============


@router.get("/{contract_id}/bindings", response_model=BindingsListResponse, operation_id="list_contract_bindings")
async def list_bindings(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    List all protocol bindings for a contract.

    Returns all 5 protocols (REST, MCP, GraphQL, gRPC, Kafka) with their status.
    Used by the Protocol Switcher UI component.
    """
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    bindings = await _get_or_create_default_bindings(db, contract, persist=False)

    binding_responses = []
    for binding in bindings:
        traffic = await _get_traffic_24h(binding)
        binding_responses.append(_binding_to_response(binding, traffic))

    return BindingsListResponse(
        contract_id=contract.id,
        contract_name=contract.name,
        bindings=binding_responses,
    )


@router.post("/{contract_id}/bindings", response_model=EnableBindingResponse)
async def enable_binding(
    tenant_id: str,
    contract_id: uuid.UUID,
    request: EnableBindingRequest,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """
    Enable a protocol binding for a contract.

    This triggers the UAC engine to generate the binding (endpoint, tool, etc.).
    """
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    # Get or create the binding
    binding_result = await db.execute(
        select(ProtocolBinding).where(
            and_(
                ProtocolBinding.contract_id == contract_id,
                ProtocolBinding.protocol == request.protocol,
            )
        )
    )
    binding = binding_result.scalar_one_or_none()

    if not binding:
        binding = ProtocolBinding(
            id=uuid.uuid4(),
            contract_id=contract_id,
            protocol=request.protocol,
            enabled=False,
        )
        db.add(binding)

    if binding.enabled:
        raise HTTPException(
            status_code=409,
            detail=f"{request.protocol.value.upper()} binding is already enabled",
        )

    # Generate endpoint info
    endpoint_info = _generate_endpoint_info(contract, request.protocol)

    # Update binding
    binding.enabled = True
    binding.endpoint = endpoint_info.get("endpoint")
    binding.playground_url = endpoint_info.get("playground_url")
    binding.tool_name = endpoint_info.get("tool_name")
    binding.proto_file_url = endpoint_info.get("proto_file_url")
    binding.topic_name = endpoint_info.get("topic_name")
    if endpoint_info.get("operations"):
        binding.operations = ",".join(endpoint_info["operations"])
    binding.generated_at = datetime.utcnow()
    binding.generation_error = None

    await db.flush()

    # --- Best-effort UAC gateway dispatch ---
    # Only dispatch to online STOA gateways visible to the contract's tenant.
    # Dispatch failures leave the binding enabled and populate generation_error.
    # The gateway replaces the whole contract, so sending one without endpoints would
    # erase those it already serves, for example a contract published with stoactl.
    _stoa_types = [
        GatewayType.STOA,
        GatewayType.STOA_EDGE_MCP,
        GatewayType.STOA_SIDECAR,
        GatewayType.STOA_PROXY,
        GatewayType.STOA_SHADOW,
    ]
    gw_result = await db.execute(
        select(GatewayInstance).where(
            and_(
                GatewayInstance.gateway_type.in_(_stoa_types),
                GatewayInstance.status == GatewayInstanceStatus.ONLINE,
                GatewayInstance.deleted_at.is_(None),
                or_(
                    GatewayInstance.tenant_id == contract.tenant_id,
                    GatewayInstance.tenant_id.is_(None),
                ),
            )
        )
    )
    gateways = gw_result.scalars().all()

    contract_spec: dict[str, Any] = {
        "name": contract.name,
        "version": contract.version,
        "tenant_id": str(contract.tenant_id),
        "endpoints": [],
    }
    if contract.policies is not None:
        contract_spec["policies"] = contract.policies

    dispatch_errors: list[str] = []
    for gw in gateways:
        if not GatewayOverviewService.visible_to_tenant(gw, cast(str, contract.tenant_id)):
            continue
        try:
            adapter = await create_adapter_with_credentials(
                gw.gateway_type.value,
                gw.base_url,
                gw.auth_config,
                source=gw.source,
                gateway_name=gw.name,
            )
            if not contract_spec["endpoints"]:
                dispatch_errors.append(
                    f"{gw.name}: contract not sent, the control plane has no endpoint to publish for it"
                )
                continue
            await adapter.connect()
            result = await adapter.deploy_contract(contract_spec)
            if not result.success:
                dispatch_errors.append(f"{gw.name}: {result.error}")
        except AgentManagedGatewayError:
            logger.info("Skipping UAC dispatch for agent-managed gateway %s", gw.name)
        except Exception as exc:
            dispatch_errors.append(f"{gw.name}: {exc}")

    if dispatch_errors:
        binding.generation_error = "; ".join(dispatch_errors)
        logger.warning(
            "UAC gateway dispatch partial failure",
            contract_id=str(contract_id),
            errors=dispatch_errors,
        )
    # --- end gateway dispatch ---

    # --- Auto-generate MCP tools when MCP binding is enabled (CAB-605) ---
    if request.protocol == ProtocolType.MCP and contract.openapi_spec_url:
        try:
            uac_spec = await fetch_contract_spec(contract.openapi_spec_url, contract.tenant_id)
            generator = UacToolGenerator(db)
            await generator.generate_tools(contract, uac_spec)
        except Exception as exc:
            logger.warning(
                "MCP tool generation failed (non-blocking)",
                contract_id=str(contract_id),
                error=str(exc),
            )

    logger.info(
        "Protocol binding enabled",
        contract_id=str(contract_id),
        protocol=request.protocol.value,
        endpoint=binding.endpoint,
        user_id=user.id,
    )

    return EnableBindingResponse(
        protocol=request.protocol,
        endpoint=binding.endpoint or "",
        playground_url=binding.playground_url,
        tool_name=binding.tool_name,
        status="active",
        generated_at=binding.generated_at,
    )


@router.delete("/{contract_id}/bindings/{protocol}", response_model=DisableBindingResponse)
async def disable_binding(
    tenant_id: str,
    contract_id: uuid.UUID,
    protocol: ProtocolType,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """
    Disable a protocol binding for a contract.

    The binding is soft-disabled (keeps history). The endpoint becomes inactive.
    """
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalar_one_or_none()

    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    binding_result = await db.execute(
        select(ProtocolBinding).where(
            and_(
                ProtocolBinding.contract_id == contract_id,
                ProtocolBinding.protocol == protocol,
            )
        )
    )
    binding = binding_result.scalar_one_or_none()

    if not binding:
        raise HTTPException(status_code=404, detail=f"{protocol.value.upper()} binding not found")

    if not binding.enabled:
        raise HTTPException(
            status_code=409,
            detail=f"{protocol.value.upper()} binding is already disabled",
        )

    binding.enabled = False

    await db.flush()

    logger.info(
        "Protocol binding disabled",
        contract_id=str(contract_id),
        protocol=protocol.value,
        user_id=user.id,
    )

    return DisableBindingResponse(
        protocol=protocol,
        status="disabled",
        disabled_at=datetime.utcnow(),
    )


# ============ MCP Tool Endpoints (CAB-605) ============


def _tool_to_response(tool: McpGeneratedTool) -> McpToolDefinition:
    """Convert ORM tool to response schema."""
    import json as _json

    return McpToolDefinition(
        tool_name=tool.tool_name,
        description=tool.description,
        input_schema=_json.loads(tool.input_schema) if tool.input_schema else None,
        output_schema=_json.loads(tool.output_schema) if tool.output_schema else None,
        backend_url=tool.backend_url,
        http_method=tool.http_method,
        path_pattern=tool.path_pattern,
        version=tool.version,
        spec_hash=tool.spec_hash,
        enabled=tool.enabled,
    )


@router.post(
    "/{contract_id}/mcp-tools/generate",
    response_model=McpToolsGenerateResponse,
    summary="Generate MCP tools from UAC contract",
)
async def generate_mcp_tools(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(require_contract_writer),
    db: AsyncSession = Depends(get_db),
):
    """Trigger MCP tool generation from a UAC contract's endpoints."""
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalars().first()
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    from src.schemas.uac import UacContractSpec

    spec = UacContractSpec(
        name=contract.name,
        version=contract.version,
        tenant_id=contract.tenant_id,
        display_name=contract.display_name,
        description=contract.description,
        endpoints=[],
        spec_hash=contract.schema_hash,
    )

    if contract.openapi_spec_url:
        try:
            spec = await fetch_contract_spec(contract.openapi_spec_url, contract.tenant_id)
        except (ValueError, httpx.HTTPError, httpx.InvalidURL) as exc:
            raise HTTPException(status_code=422, detail="Invalid or inaccessible contract specification") from exc

    generator = UacToolGenerator(db)
    try:
        tools = await generator.generate_tools(contract, spec)
    except ToolNameError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return McpToolsGenerateResponse(
        generated=len(tools),
        contract_id=contract.id,
        tools=[_tool_to_response(t) for t in tools],
    )


@router.get(
    "/{contract_id}/mcp-tools",
    response_model=McpToolsListResponse,
    summary="List MCP tools for a contract",
)
async def list_mcp_tools(
    tenant_id: str,
    contract_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all generated MCP tools for a contract."""
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Access denied to this tenant")

    result = await db.execute(select(Contract).where(and_(Contract.id == contract_id, Contract.tenant_id == tenant_id)))
    contract = result.scalars().first()
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")

    generator = UacToolGenerator(db)
    tools = await generator.get_tools_for_contract(contract_id)

    return McpToolsListResponse(
        contract_id=contract.id,
        contract_name=contract.name,
        tools=[_tool_to_response(t) for t in tools],
        spec_hash=contract.schema_hash,
    )


# ============ MCP Discovery Router (CAB-605) ============

discovery_router = APIRouter(prefix="/v1/mcp", tags=["MCP Discovery"])


@discovery_router.get(
    "/generated-tools",
    response_model=TenantToolsResponse,
    summary="Gateway discovery — list all tools for a tenant",
)
async def get_tenant_tools(
    tenant_id: str = Query(..., description="Tenant ID"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Gateway discovery endpoint: list all enabled MCP tools for a tenant."""
    if not _has_tenant_access(user, tenant_id):
        raise HTTPException(status_code=403, detail="Not authorized for this tenant")

    generator = UacToolGenerator(db)
    tools = await generator.get_tools_for_tenant(tenant_id)

    return TenantToolsResponse(
        tenant_id=tenant_id,
        tools=[_tool_to_response(t) for t in tools],
        total=len(tools),
    )
