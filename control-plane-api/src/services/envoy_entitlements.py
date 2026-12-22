"""Read-only, tenant-scoped subscription decisions for Envoy."""

from collections.abc import Awaitable
from datetime import UTC, date, datetime
from typing import TypeVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.consumer import Consumer, ConsumerStatus
from src.models.plan import Plan, PlanStatus
from src.models.subscription import Subscription, SubscriptionStatus
from src.models.tenant import TenantStatus
from src.repositories.catalog import CatalogRepository
from src.repositories.quota_usage import QuotaUsageRepository
from src.repositories.subscription import SubscriptionRepository
from src.repositories.tenant import TenantRepository
from src.schemas.subscription import (
    EnvoyEntitlementReason as Reason,
    EnvoyEntitlementsResponse,
    EnvoyQuotaState,
    EnvoySubscriptionEntitlement,
    SubscriptionStatusEnum,
)

T = TypeVar("T")


class EntitlementResolutionUnavailable(Exception):
    """A required repository read failed. No partial decision is usable."""


async def _read(operation: Awaitable[T]) -> T:
    try:
        return await operation
    except Exception as exc:
        raise EntitlementResolutionUnavailable from exc


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _plan_id(reference: str | None) -> UUID | None:
    if reference is None:
        return None
    try:
        return UUID(reference)
    except ValueError:
        return None


def _denial(sub: Subscription, plan: Plan | None, consumer: Consumer | None, now: datetime) -> Reason | None:
    if sub.revoked_at is not None or sub.status == SubscriptionStatus.REVOKED:
        return Reason.SUBSCRIPTION_REVOKED
    if sub.status != SubscriptionStatus.ACTIVE:
        return Reason(f"subscription_{sub.status}")
    if sub.expires_at is not None and _utc(sub.expires_at) <= now:
        return Reason.SUBSCRIPTION_EXPIRED
    if sub.plan_id is not None and (plan is None or plan.status != PlanStatus.ACTIVE):
        return Reason.PLAN_UNAVAILABLE
    if sub.consumer_id is not None:
        if consumer is None or consumer.status != ConsumerStatus.ACTIVE:
            return Reason.CONSUMER_UNAVAILABLE
    elif plan and ((plan.daily_request_limit or 0) > 0 or (plan.monthly_request_limit or 0) > 0):
        return Reason.CONSUMER_UNAVAILABLE
    return None


def _remaining(limit: int | None, count: int) -> int | None:
    return max(0, limit - count) if limit else None


def _quota(plan: Plan | None, counts: tuple[int, int] | None, day: date) -> tuple[Reason, EnvoyQuotaState | None]:
    daily_limit = plan.daily_request_limit if plan else None
    monthly_limit = plan.monthly_request_limit if plan else None
    if counts is None or (daily_limit or 0) < 0 or (monthly_limit or 0) < 0:
        return Reason.QUOTA_UNAVAILABLE, None
    daily, monthly = counts
    state = EnvoyQuotaState(
        daily_request_limit=daily_limit,
        monthly_request_limit=monthly_limit,
        request_count_daily=daily,
        request_count_monthly=monthly,
        remaining_daily=_remaining(daily_limit, daily),
        remaining_monthly=_remaining(monthly_limit, monthly),
        period_start_daily=day,
        period_start_monthly=day.replace(day=1),
    )
    if state.remaining_daily == 0:
        return Reason.DAILY_QUOTA_EXCEEDED, state
    if state.remaining_monthly == 0:
        return Reason.MONTHLY_QUOTA_EXCEEDED, state
    return Reason.ALLOWED, state


class EnvoyEntitlementsService:
    def __init__(self, session: AsyncSession) -> None:
        self.tenants = TenantRepository(session)
        self.catalog = CatalogRepository(session)
        self.subscriptions = SubscriptionRepository(session)
        self.quotas = QuotaUsageRepository(session)

    async def resolve(self, tenant_id: str, api_id: str, now: datetime | None = None) -> EnvoyEntitlementsResponse:
        """Resolve an authorized tenant/API pair at a single UTC instant."""
        instant = _utc(now) if now is not None else datetime.now(UTC)

        def empty(reason: Reason) -> EnvoyEntitlementsResponse:
            return EnvoyEntitlementsResponse(tenant_id=tenant_id, api_id=api_id, allowed=False, reason=reason)

        tenant = await _read(self.tenants.get_by_id(tenant_id))
        if tenant is None:
            return empty(Reason.RESOURCE_NOT_FOUND)
        if tenant.status != TenantStatus.ACTIVE:
            return empty(Reason.TENANT_INACTIVE)
        if await _read(self.catalog.get_api_by_id(tenant_id, api_id)) is None:
            return empty(Reason.RESOURCE_NOT_FOUND)

        rows = await _read(self.subscriptions.list_for_entitlements(tenant_id, api_id))
        if not rows:
            return empty(Reason.NO_SUBSCRIPTION)

        plan_ids = {ref: _plan_id(ref) for ref in {row.plan_id for row in rows}}
        valid_ids = {plan_id for plan_id in plan_ids.values() if plan_id is not None}
        plans = await _read(self.subscriptions.get_entitlement_plans(tenant_id, valid_ids))
        consumers = await _read(
            self.subscriptions.get_entitlement_consumers(
                tenant_id, {row.consumer_id for row in rows if row.consumer_id is not None}
            )
        )

        candidates = []
        usage_ids: set[UUID] = set()
        for row in sorted(rows, key=lambda sub: sub.id):
            plan_id = plan_ids[row.plan_id]
            plan = plans.get(plan_id) if plan_id is not None else None
            consumer = consumers.get(row.consumer_id) if row.consumer_id is not None else None
            denial = _denial(row, plan, consumer, instant)
            if denial is None and consumer is not None:
                usage_ids.add(consumer.id)
            candidates.append((row, plan, consumer, denial))

        day = instant.date()
        usage = await _read(self.quotas.get_entitlement_usage(tenant_id, usage_ids, day))
        items = []
        for row, plan, consumer, denial in candidates:
            state = None
            if denial is None:
                counts = usage.get(consumer.id, (0, 0)) if consumer else (0, 0)
                reason, state = _quota(plan, counts, day)
            else:
                reason = denial
            items.append(
                EnvoySubscriptionEntitlement(
                    subscription_id=row.id,
                    application_id=row.application_id,
                    environment=row.environment,
                    consumer_id=consumer.id if consumer else None,
                    status=SubscriptionStatusEnum(row.status),
                    expires_at=_utc(row.expires_at) if row.expires_at is not None else None,
                    plan_id=plan.id if plan else None,
                    plan_name=plan.name if plan else None,
                    allowed=reason == Reason.ALLOWED,
                    reason=reason,
                    quota=state,
                )
            )

        reasons = {item.reason for item in items}
        allowed = Reason.ALLOWED in reasons
        if allowed:
            overall = Reason.ALLOWED
        elif len(reasons) == 1:
            overall = items[0].reason
        else:
            overall = Reason.NO_ELIGIBLE_SUBSCRIPTION
        return EnvoyEntitlementsResponse(
            tenant_id=tenant_id, api_id=api_id, allowed=allowed, reason=overall, entitlements=items
        )
