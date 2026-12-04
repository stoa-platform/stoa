"""Deployments router — API deployment management (CAB-1353)"""

import logging
from contextlib import suppress
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import Permission, User, get_current_user, require_permission, require_tenant_access
from ..config import settings
from ..database import get_db
from ..schemas.deployment import (
    DeploymentCreate,
    DeploymentListResponse,
    DeploymentLogListResponse,
    DeploymentLogResponse,
    DeploymentResponse,
    DeploymentStatusUpdate,
    EnvironmentEnum,
    EnvironmentStatusResponse,
    RollbackCreate,
)
from ..services.deployment_service import DeploymentService, LifecycleDeploymentPathError
from ..services.git_provider import GitProvider, get_git_provider, git_provider_factory

logger = logging.getLogger(__name__)

# Backward-compat shim for test patching (see conftest.py _git_di_bridge)
git_service = git_provider_factory()

router = APIRouter(prefix="/v1/tenants/{tenant_id}/deployments", tags=["Deployments"])


def _demo_mode_enabled(request: Request | None) -> bool:
    """Demo/dev bypass is explicit and per-request."""
    if request is None:
        return False
    return settings.STOA_DISABLE_AUTH and request.headers.get("X-Demo-Mode", "").lower() == "true"


def _deprecation_headers(tenant_id: str, api_id: str) -> dict[str, str]:
    successor = f"/v1/tenants/{quote(tenant_id, safe='')}/apis/{quote(api_id, safe='')}/lifecycle/deployments"
    # Match the existing deprecation header used by subscription key validation.
    return {"Deprecation": "true", "Link": f'<{successor}>; rel="successor-version"'}


@router.get("", response_model=DeploymentListResponse)
@require_tenant_access
async def list_deployments(
    tenant_id: str,
    api_id: str | None = None,
    environment: EnvironmentEnum | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List deployment history for a tenant"""
    service = DeploymentService(db)
    env_val = environment.value if environment else None
    items, total = await service.list_deployments(
        tenant_id,
        api_id=api_id,
        environment=env_val,
        status=status,
        page=page,
        page_size=page_size,
    )
    return DeploymentListResponse(
        items=[DeploymentResponse.model_validate(d) for d in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{deployment_id}", response_model=DeploymentResponse)
@require_tenant_access
async def get_deployment(
    tenant_id: str,
    deployment_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get deployment details"""
    service = DeploymentService(db)
    deployment = await service.get_deployment(tenant_id, deployment_id)
    if not deployment:
        raise HTTPException(status_code=404, detail="Deployment not found")
    return DeploymentResponse.model_validate(deployment)


@router.post("", response_model=DeploymentResponse, status_code=201, deprecated=True)
@require_permission(Permission.APIS_DEPLOY)
@require_tenant_access
async def create_deployment(
    tenant_id: str,
    request: DeploymentCreate,
    response: Response,
    http_request: Request = None,  # type: ignore[assignment]
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    git: GitProvider = Depends(get_git_provider),
):
    """Deploy an API to an environment.

    Creates a deployment record, emits a deploy-request Kafka event,
    and triggers webhook notifications.
    """
    # Git stores APIs by name (directory slug), not UUID.
    # Use api_name if provided, otherwise try api_id as the git lookup key.
    lookup_key = request.api_name or request.api_id
    api_name = lookup_key
    version = request.version or "1.0.0"
    api_info = None

    try:
        api_info = await git.get_api(tenant_id, lookup_key)
        if api_info:
            api_name = api_info.get("name", lookup_key)
            version = request.version or api_info.get("version", "1.0.0")
        else:
            logger.warning("API not found in git for tenant=%s key=%s", tenant_id, lookup_key)
    except Exception as e:
        logger.warning("Failed to lookup API in git for %s/%s: %s", tenant_id, lookup_key, e)

    service = DeploymentService(db)
    try:
        deployment = await service.create_deployment(
            tenant_id=tenant_id,
            api_id=request.api_id,
            api_name=api_name,
            environment=request.environment.value,
            version=version,
            deployed_by=user.username,
            user_id=user.id,
            gateway_id=request.gateway_id,
        )
    except LifecycleDeploymentPathError as e:
        headers = _deprecation_headers(tenant_id, request.api_id)
        raise HTTPException(status_code=409, detail=str(e), headers=headers) from e
    await db.commit()

    if _demo_mode_enabled(http_request) and request.gateway_id:
        await service.ensure_demo_gateway_deployment(
            tenant_id=tenant_id,
            api_id=request.api_id,
            api_name=api_name,
            gateway_name=request.gateway_id,
        )
        await db.commit()

    # Update deployment flag in git so the API appears in the environment view
    env = request.environment.value
    if env in ("dev", "staging"):
        try:
            current_api = api_info or await git.get_api(tenant_id, api_name)
            if current_api:
                deployments = dict(current_api.get("deployments", {}))
                deployments[env] = True
                await git.update_api(tenant_id, api_name, {"deployments": deployments})
        except Exception as e:
            logger.warning("Failed to update deployment flag in git for %s: %s", request.api_id, e)

    response.headers.update(_deprecation_headers(tenant_id, request.api_id))
    return DeploymentResponse.model_validate(deployment)


@router.post("/{deployment_id}/rollback", response_model=DeploymentResponse, status_code=201, deprecated=True)
@require_permission(Permission.APIS_DEPLOY)
@require_tenant_access
async def rollback_deployment(
    tenant_id: str,
    deployment_id: UUID,
    request: RollbackCreate,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Rollback a deployment to a previous version"""
    service = DeploymentService(db)
    try:
        rollback = await service.rollback_deployment(
            tenant_id=tenant_id,
            deployment_id=deployment_id,
            target_version=request.target_version,
            deployed_by=user.username,
            user_id=user.id,
        )
    except LifecycleDeploymentPathError as e:
        headers = {"Deprecation": "true"}
        with suppress(SQLAlchemyError):
            if source := await service.get_deployment(tenant_id, deployment_id):
                headers = _deprecation_headers(tenant_id, source.api_id)
        raise HTTPException(status_code=409, detail=str(e), headers=headers) from e
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e), headers={"Deprecation": "true"}) from e
    await db.commit()
    response.headers.update(_deprecation_headers(tenant_id, rollback.api_id))
    return DeploymentResponse.model_validate(rollback)


@router.patch("/{deployment_id}/status", response_model=DeploymentResponse)
@require_tenant_access
async def update_deployment_status(
    tenant_id: str,
    deployment_id: UUID,
    request: DeploymentStatusUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update deployment status (gateway callback endpoint)"""
    service = DeploymentService(db)
    try:
        deployment = await service.update_status(
            tenant_id=tenant_id,
            deployment_id=deployment_id,
            status=request.status.value,
            error_message=request.error_message,
            spec_hash=request.spec_hash,
            commit_sha=request.commit_sha,
            metadata=request.metadata,
        )
    except LifecycleDeploymentPathError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await db.commit()
    return DeploymentResponse.model_validate(deployment)


@router.get("/{deployment_id}/logs", response_model=DeploymentLogListResponse)
@require_tenant_access
async def get_deployment_logs(
    tenant_id: str,
    deployment_id: UUID,
    after_seq: int = 0,
    limit: int = 200,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get deployment logs with optional cursor-based pagination.

    Query params:
        after_seq: Return logs with seq > this value (for polling).
        limit: Max entries to return (default 200).
    """
    service = DeploymentService(db)
    deployment = await service.get_deployment(tenant_id, deployment_id)
    if not deployment:
        raise HTTPException(status_code=404, detail="Deployment not found")
    logs = await service.get_logs(deployment_id, tenant_id, after_seq=after_seq, limit=limit)
    return DeploymentLogListResponse(
        deployment_id=deployment_id,
        logs=[DeploymentLogResponse.model_validate(log) for log in logs],
        total=len(logs),
    )


@router.get("/environments/{environment}/status", response_model=EnvironmentStatusResponse)
@require_tenant_access
async def get_environment_status(
    tenant_id: str,
    environment: EnvironmentEnum,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get status of all APIs deployed in an environment"""
    service = DeploymentService(db)
    deployments, healthy = await service.get_environment_status(
        tenant_id,
        environment.value,
    )
    return EnvironmentStatusResponse(
        environment=environment.value,
        healthy=healthy,
        deployments=[
            {
                "api_id": d.api_id,
                "api_name": d.api_name,
                "version": d.version,
                "status": d.status,
                "deployed_at": d.completed_at or d.created_at,
            }
            for d in deployments
        ],
    )
