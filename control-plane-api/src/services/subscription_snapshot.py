# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""Versioned export of the OAuth2 subscriptions a gateway may accept (CAB-3221).

A gateway uses it to authorize known clients while the control plane is down. An
inconsistent subscription is left out alone: on a shared gateway, the data of one
tenant must not stop the others from getting their updates.
"""

import logging
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import BigInteger, Row, Sequence, String, cast, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import Base
from src.models.catalog import APICatalog
from src.models.gateway_deployment import DeploymentSyncStatus, GatewayDeployment
from src.models.gateway_instance import GatewayInstance
from src.models.plan import Plan
from src.models.portal_application import PortalApplication, PortalAppStatus, SecurityProfile
from src.models.subscription import Subscription, SubscriptionStatus
from src.repositories.api_gateway_assignment import gateway_usable_by_tenant
from src.schemas.subscription import SubscriptionSnapshot, SubscriptionSnapshotEntry

logger = logging.getLogger(__name__)

_UUID = re.compile(r"[0-9a-fA-F-]{36}")
GENERATION = Sequence("subscription_snapshot_generation_seq", data_type=BigInteger, metadata=Base.metadata)


class SnapshotUnavailable(Exception):
    """The snapshot cannot be produced. No partial content is usable."""


# One statement gives one consistent view of the five tables.
_ROWS = (
    select(
        Subscription.id,
        Subscription.tenant_id,
        Subscription.oauth_client_id,
        Subscription.expires_at,
        Subscription.application_id,
        Subscription.plan_id,
        APICatalog.id.label("catalog_id"),
        GatewayDeployment.desired_state["tenant_id"].astext.label("route_tenant"),
        PortalApplication.id.label("app_id"),
        PortalApplication.tenant_id.label("app_tenant"),
        PortalApplication.keycloak_client_id.label("app_client"),
        PortalApplication.status.label("app_status"),
        func.coalesce(PortalApplication.security_profile, SecurityProfile.OAUTH2_PUBLIC).label("profile"),
        Plan.id.label("found_plan"),
        Plan.rate_limit_per_second,
    )
    .select_from(GatewayDeployment)
    .join(APICatalog, APICatalog.id == GatewayDeployment.api_catalog_id)
    .join(
        Subscription,
        # Portal subscriptions store the catalog api_id. Others may hold the catalog UUID.
        (Subscription.tenant_id == APICatalog.tenant_id)
        & or_(Subscription.api_id == APICatalog.api_id, Subscription.api_id == cast(APICatalog.id, String)),
    )
    .outerjoin(PortalApplication, cast(PortalApplication.id, String) == Subscription.application_id)
    .outerjoin(Plan, (cast(Plan.id, String) == Subscription.plan_id) & (Plan.tenant_id == Subscription.tenant_id))
    .where(
        GatewayDeployment.sync_status.in_([DeploymentSyncStatus.SYNCED, DeploymentSyncStatus.PENDING]),
        APICatalog.deleted_at.is_(None),
        Subscription.status == SubscriptionStatus.ACTIVE,
        Subscription.oauth_client_id != "",
    )
)


class SubscriptionSnapshotService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def export(self, gateway_id: UUID) -> SubscriptionSnapshot | None:
        """Return the snapshot of a gateway, or None when the gateway does not exist.

        The row lock is held until the caller ends the transaction. It orders the
        exports of one gateway, so a higher generation never carries older data.
        """
        try:
            gateway = await self.session.scalar(
                select(GatewayInstance)
                .where(GatewayInstance.id == gateway_id, GatewayInstance.deleted_at.is_(None))
                .with_for_update(key_share=True)
                .execution_options(populate_existing=True)
            )
            if gateway is None:
                return None
            now = datetime.now(UTC)
            query = _ROWS.where(
                GatewayDeployment.gateway_instance_id == gateway_id,
                or_(Subscription.expires_at.is_(None), Subscription.expires_at > now.replace(tzinfo=None)),
            )
            entries = [entry for row in await self.session.execute(query) if (entry := _entry(gateway, row))]
            uses = Counter(map(_client, entries))
            for entry in entries:
                if uses[_client(entry)] > 1:
                    _log_left_out(entry.subscription_id, "its client has several for the same API")
            entries = sorted((entry for entry in entries if uses[_client(entry)] == 1), key=_client)
            generation = await self.session.scalar(select(GENERATION.next_value()))
            return SubscriptionSnapshot(
                gateway_id=gateway_id, generation=generation or 0, generated_at=now, subscriptions=entries
            )
        except (SQLAlchemyError, ValidationError) as exc:
            raise SnapshotUnavailable(f"snapshot production failed: {type(exc).__name__}") from exc


def _client(entry: SubscriptionSnapshotEntry) -> tuple[str, str, str]:
    return entry.tenant_id, entry.api_id, entry.oauth_client_id


def _log_left_out(subscription_id: UUID, reason: str) -> None:
    logger.warning("Subscription %s left out of the snapshot: %s", subscription_id, reason)


def _entry(gateway: GatewayInstance, row: Row[Any]) -> SubscriptionSnapshotEntry | None:
    """Build one entry. None leaves the client out, which the gateway answers with 403."""
    if row.profile == SecurityProfile.API_KEY or not gateway_usable_by_tenant(gateway, row.tenant_id):
        return None
    problem = _problem(row)
    if problem is None:
        if row.plan_id and row.found_plan is None:
            logger.warning("Subscription %s has no rate limit in the snapshot: its plan does not exist", row.id)
        try:
            return SubscriptionSnapshotEntry(
                tenant_id=row.tenant_id,
                api_id=str(row.catalog_id),
                oauth_client_id=row.oauth_client_id,
                subscription_id=row.id,
                security_profile=row.profile.value,
                rate_limit=row.rate_limit_per_second or None,
                expires_at=row.expires_at.replace(tzinfo=UTC) if row.expires_at else None,
                key_expires_at=None,
                using_previous_key=False,
            )
        except ValidationError:
            problem = "it has an invalid value"
    _log_left_out(row.id, problem)
    return None


def _problem(row: Row[Any]) -> str | None:
    if row.route_tenant != row.tenant_id or (row.app_id and row.app_tenant != row.tenant_id):
        return "it mixes tenants"
    if row.app_id is None:
        # Only a free-form reference predates portal applications. Otherwise the real profile is lost.
        return "its application does not exist" if _UUID.fullmatch(row.application_id) else None
    if row.app_status != PortalAppStatus.ACTIVE:
        return "its application is suspended"
    return None if row.app_client == row.oauth_client_id else "its application has another client"
