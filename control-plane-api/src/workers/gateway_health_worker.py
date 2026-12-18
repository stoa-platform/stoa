"""
Gateway Health Worker - Universal health checking for all gateway types (ADR-028).

Two strategies:
1. **Heartbeat-based** (all STOA types): marks stale gateways as OFFLINE
   when heartbeat times out (default: 90 seconds).
2. **Active polling** (Kong, Gravitee, webMethods, Apigee, AWS, Azure): periodically
   calls adapter.health_check() with a per-check timeout (default: 10s) and updates
   status based on response. 3 consecutive failures → OFFLINE (only if gateway was
   previously confirmed healthy; never-reachable gateways keep their seeded status).

Both strategies run on the same interval (GATEWAY_HEALTH_CHECK_INTERVAL_SECONDS).
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import not_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..adapters.registry import AdapterRegistry
from ..config import settings
from ..database import _get_session_factory
from ..models.external_mcp_server import ExternalMCPServer, ExternalMCPServerTool
from ..models.gateway_instance import GatewayInstance, GatewayInstanceStatus, GatewayType
from ..schemas.external_mcp_server import TOOL_DISCOVERY_FAILED
from ..schemas.mcp_connector import mask_connector_url
from ..services.credential_resolver import (
    AgentManagedGatewayError,
    create_adapter_with_credentials,
)
from ..services.mcp_client import get_mcp_client_service

logger = logging.getLogger(__name__)

# STOA types use heartbeat-based health (auto-register + send heartbeats)
_HEARTBEAT_TYPES = frozenset(
    {
        GatewayType.STOA,
        GatewayType.STOA_EDGE_MCP,
        GatewayType.STOA_SIDECAR,
        GatewayType.STOA_PROXY,
        GatewayType.STOA_SHADOW,
    }
)

# Max consecutive failures before marking OFFLINE
_MAX_CONSECUTIVE_FAILURES = 3

# Per-check timeout in seconds
_HEALTH_CHECK_TIMEOUT = 10

# Sync platform MCP server tools every N health check cycles
_PLATFORM_TOOL_SYNC_EVERY_N_CYCLES = 10  # ~5 min at 30s interval


class GatewayHealthWorker:
    """
    Worker that periodically checks gateway health via two strategies:
    - Heartbeat timeout for STOA gateways
    - Active polling for external gateways (Kong, Gravitee, etc.)

    Also syncs platform MCP server tools periodically (every ~5 min).
    """

    def __init__(self):
        self._running = False
        self._check_interval = settings.GATEWAY_HEALTH_CHECK_INTERVAL_SECONDS
        self._heartbeat_timeout = settings.GATEWAY_HEARTBEAT_TIMEOUT_SECONDS
        self._cycle_count = 0

    async def start(self):
        """Start the health check worker."""
        logger.info(
            "Starting Gateway Health Worker: interval=%ds, timeout=%ds",
            self._check_interval,
            self._heartbeat_timeout,
        )
        self._running = True

        while self._running:
            try:
                await self._check_gateway_health()
            except Exception as e:
                logger.error("Error in gateway health check: %s", type(e).__name__)

            await asyncio.sleep(self._check_interval)

    async def stop(self):
        """Stop the health check worker."""
        logger.info("Stopping Gateway Health Worker...")
        self._running = False

    async def _check_gateway_health(self):
        """Check all gateways — heartbeat-based for STOA, active polling for external."""
        self._cycle_count += 1
        session_factory = _get_session_factory()
        async with session_factory() as session:
            await self._mark_stale_gateways_offline(session)
            await self._active_health_check_external_gateways(session)
            await self._purge_stale_gateways(session)

            # Sync platform MCP server tools every N cycles (first cycle + periodic)
            if self._cycle_count == 1 or self._cycle_count % _PLATFORM_TOOL_SYNC_EVERY_N_CYCLES == 0:
                await self._sync_platform_mcp_tools(session)

            await session.commit()

    async def _mark_stale_gateways_offline(self, session: AsyncSession):
        """Find and mark stale STOA gateways as OFFLINE (heartbeat-based)."""
        cutoff_time = datetime.now(UTC) - timedelta(seconds=self._heartbeat_timeout)

        stmt = select(GatewayInstance).where(
            GatewayInstance.gateway_type.in_(list(_HEARTBEAT_TYPES)),
            GatewayInstance.status.in_([GatewayInstanceStatus.ONLINE, GatewayInstanceStatus.DEGRADED]),
            GatewayInstance.last_health_check < cutoff_time,
            GatewayInstance.deleted_at.is_(None),
        )
        result = await session.execute(stmt)
        stale_gateways = result.scalars().all()

        if not stale_gateways:
            return

        for gateway in stale_gateways:
            logger.warning(
                "Gateway %s (%s) marked OFFLINE: no heartbeat since %s (cutoff: %s)",
                gateway.name,
                gateway.id,
                gateway.last_health_check.isoformat() if gateway.last_health_check else "never",
                cutoff_time.isoformat(),
            )

            gateway.status = GatewayInstanceStatus.OFFLINE
            gateway.health_details = {
                **(gateway.health_details or {}),
                "offline_reason": "heartbeat_timeout",
                "marked_offline_at": datetime.now(UTC).isoformat(),
                "last_heartbeat": (gateway.last_health_check.isoformat() if gateway.last_health_check else None),
            }

        logger.info("Marked %d gateways as OFFLINE due to heartbeat timeout", len(stale_gateways))

    async def _purge_stale_gateways(self, session: AsyncSession):
        """Soft-delete gateway instances that have been offline for longer than the purge TTL.

        Default: 7 days without any heartbeat → soft-deleted (CAB-1897).
        Protected instances are never purged.
        """
        purge_cutoff = datetime.now(UTC) - timedelta(days=settings.GATEWAY_PURGE_AFTER_DAYS)

        stmt = select(GatewayInstance).where(
            GatewayInstance.status == GatewayInstanceStatus.OFFLINE,
            GatewayInstance.last_health_check < purge_cutoff,
            GatewayInstance.deleted_at.is_(None),
            GatewayInstance.protected.is_(False),
        )
        result = await session.execute(stmt)
        stale_gateways = result.scalars().all()

        if not stale_gateways:
            return

        now = datetime.now(UTC)
        for gateway in stale_gateways:
            logger.info(
                "Purging stale gateway %s (%s): offline since %s (purge cutoff: %s)",
                gateway.name,
                gateway.id,
                gateway.last_health_check.isoformat() if gateway.last_health_check else "never",
                purge_cutoff.isoformat(),
            )
            gateway.deleted_at = now
            gateway.deleted_by = "system:auto-purge"

        logger.info(
            "Auto-purged %d stale gateway instances (offline > %d days)",
            len(stale_gateways),
            settings.GATEWAY_PURGE_AFTER_DAYS,
        )

    async def _active_health_check_external_gateways(self, session: AsyncSession):
        """Actively poll external gateways (non-STOA) via their adapter health_check().

        For each external gateway instance:
        1. Create adapter with base_url + auth_config from the instance record
        2. Call health_check() with a timeout
        3. On success: reset failure counter, mark ONLINE, update last_health_check
        4. On failure: increment counter. After 3 consecutive failures → OFFLINE
        """
        stmt = select(GatewayInstance).where(
            not_(GatewayInstance.gateway_type.in_(list(_HEARTBEAT_TYPES))),
            GatewayInstance.status != GatewayInstanceStatus.MAINTENANCE,
            GatewayInstance.deleted_at.is_(None),
        )
        result = await session.execute(stmt)
        external_gateways = result.scalars().all()

        if not external_gateways:
            return

        for gateway in external_gateways:
            await self._poll_single_gateway(session, gateway)

    async def _poll_single_gateway(self, session: AsyncSession, gateway: GatewayInstance):
        """Poll a single external gateway and update its status."""
        gw_type = gateway.gateway_type.value if hasattr(gateway.gateway_type, "value") else str(gateway.gateway_type)

        if not AdapterRegistry.has_type(gw_type):
            logger.debug("No adapter registered for gateway type %s, skipping %s", gw_type, gateway.name)
            return

        now = datetime.now(UTC)
        health_details = dict(gateway.health_details or {})
        consecutive_failures = health_details.get("consecutive_failures", 0)

        try:
            adapter = await create_adapter_with_credentials(
                gw_type,
                gateway.base_url,
                gateway.auth_config or {},
                source=gateway.source,
                gateway_name=gateway.name,
            )
            check_result = await asyncio.wait_for(adapter.health_check(), timeout=_HEALTH_CHECK_TIMEOUT)

            if check_result.success:
                gateway.status = GatewayInstanceStatus.ONLINE
                gateway.last_health_check = now
                gateway.health_details = {
                    **health_details,
                    "check_method": "active_poll",
                    "last_success_at": now.isoformat(),
                    "consecutive_failures": 0,
                    "last_check_data": check_result.data,
                }
                logger.debug("Gateway %s (%s) health check: ONLINE", gateway.name, gw_type)
            else:
                consecutive_failures += 1
                error_msg = "Gateway health check failed."
                self._handle_failure(gateway, health_details, consecutive_failures, error_msg, now)
                logger.warning(
                    "Gateway %s health check failed for %s", gateway.name, mask_connector_url(str(gateway.base_url))
                )

        except AgentManagedGatewayError:
            logger.debug("Skipping active health poll for agent-managed gateway %s", gateway.name)
            return

        except TimeoutError:
            consecutive_failures += 1
            self._handle_failure(
                gateway, health_details, consecutive_failures, f"timeout after {_HEALTH_CHECK_TIMEOUT}s", now
            )
            logger.warning("Gateway %s (%s) health check timed out", gateway.name, gw_type)

        except Exception as e:
            consecutive_failures += 1
            self._handle_failure(gateway, health_details, consecutive_failures, type(e).__name__, now)
            url = mask_connector_url(str(gateway.base_url))
            logger.warning("Gateway %s health check error for %s: %s", gateway.name, url, type(e).__name__)

    async def _sync_platform_mcp_tools(self, session: AsyncSession):
        """Discover and sync tools from platform MCP servers (is_platform=True).

        Uses standard MCP Streamable HTTP protocol (JSON-RPC to MCP_GATEWAY_URL)
        to discover tools, then persists them in external_mcp_server_tools
        so the Console UI shows an accurate count.
        """
        stmt = (
            select(ExternalMCPServer)
            .options(selectinload(ExternalMCPServer.tools))
            .where(
                ExternalMCPServer.is_platform.is_(True),
                ExternalMCPServer.enabled.is_(True),
            )
        )
        result = await session.execute(stmt)
        platform_servers = result.scalars().all()

        if not platform_servers:
            return

        mcp_client = get_mcp_client_service()

        for server in platform_servers:
            try:
                sync_url = settings.MCP_GATEWAY_URL.rstrip("/") + "/mcp"
                discovered = await mcp_client.list_tools(
                    base_url=sync_url,
                    transport=server.transport.value if hasattr(server.transport, "value") else str(server.transport),
                    auth_type=server.auth_type.value if hasattr(server.auth_type, "value") else str(server.auth_type),
                    credentials=None,
                )

                tool_prefix = server.tool_prefix or server.name
                existing_tool_names = {t.name for t in server.tools}
                incoming_tool_names = {t.name for t in discovered}
                now = datetime.utcnow()

                # Remove tools no longer present
                for tool in list(server.tools):
                    if tool.name not in incoming_tool_names:
                        await session.delete(tool)

                # Add or update tools
                for tool_data in discovered:
                    namespaced = f"{tool_prefix}__{tool_data.name}" if tool_prefix else tool_data.name
                    if tool_data.name in existing_tool_names:
                        existing = next(t for t in server.tools if t.name == tool_data.name)
                        existing.namespaced_name = namespaced
                        existing.description = tool_data.description
                        existing.input_schema = tool_data.input_schema
                        existing.synced_at = now
                    else:
                        session.add(
                            ExternalMCPServerTool(
                                id=uuid.uuid4(),
                                server_id=server.id,
                                name=tool_data.name,
                                namespaced_name=namespaced,
                                display_name=tool_data.name.replace("_", " ").title(),
                                description=tool_data.description,
                                input_schema=tool_data.input_schema,
                                enabled=True,
                                synced_at=now,
                            )
                        )

                server.last_sync_at = now
                server.sync_error = None
                logger.info(
                    "Platform MCP tool sync: %s — %d tools discovered",
                    server.name,
                    len(discovered),
                )

            except Exception as e:
                server.sync_error = TOOL_DISCOVERY_FAILED
                logger.warning("Platform MCP tool sync failed for %s: %s", server.name, type(e).__name__)

    def _handle_failure(
        self,
        gateway: GatewayInstance,
        health_details: dict,
        consecutive_failures: int,
        error_msg: str,
        now: datetime,
    ):
        """Update gateway health details on failure, mark OFFLINE after threshold."""
        gateway.health_details = {
            **health_details,
            "check_method": "active_poll",
            "consecutive_failures": consecutive_failures,
            "last_failure_at": now.isoformat(),
            "last_error": error_msg,
        }

        if consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
            # Only transition to OFFLINE if gateway was previously confirmed healthy.
            # Gateways that have never been reachable from this worker (e.g. external VPS
            # not accessible from K8s) keep their seeded status to avoid false negatives.
            if gateway.last_health_check is not None:
                gateway.status = GatewayInstanceStatus.OFFLINE
                gateway.health_details["offline_reason"] = "consecutive_failures"
                gateway.health_details["marked_offline_at"] = now.isoformat()
                logger.warning(
                    "Gateway %s marked OFFLINE after %d consecutive failures",
                    gateway.name,
                    consecutive_failures,
                )
            else:
                logger.info(
                    "Gateway %s has %d consecutive failures but was never reachable, keeping status %s",
                    gateway.name,
                    consecutive_failures,
                    gateway.status.value,
                )


# Global instance
gateway_health_worker = GatewayHealthWorker()
