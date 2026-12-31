"""Repository for subscription CRUD operations"""

from contextlib import suppress
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from src.models.catalog import APICatalog
from src.models.consumer import Consumer
from src.models.plan import Plan
from src.models.portal_application import PortalApplication
from src.models.subscription import Subscription, SubscriptionStatus


class SubscriptionConflict(ValueError):
    """The API or subscription changed while the caller was authorizing access."""


class SubscriptionRepository:
    """Repository for subscription database operations"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_api(self, tenant_id: str, api_id: str) -> None:
        """Serialize entitlement writes with deletion, including UUID references.

        External APIs can have no catalog row. A soft-deleted row must still
        be selected so a writer waiting behind DELETE sees the tombstone.
        """
        identifiers = [APICatalog.api_id == api_id]
        with suppress(ValueError):
            identifiers.append(APICatalog.id == UUID(api_id))
        live = await self.session.scalar(
            select(APICatalog.deleted_at.is_(None))
            .where(APICatalog.tenant_id == tenant_id, or_(*identifiers))
            .order_by(APICatalog.deleted_at.is_(None).desc())
            .limit(1)
            .with_for_update()
        )
        if live is False:
            raise SubscriptionConflict("API has been deleted")

    async def create(self, subscription: Subscription) -> Subscription:
        """Create a new subscription"""
        await self.lock_api(str(subscription.tenant_id), str(subscription.api_id))
        self.session.add(subscription)
        await self.session.flush()
        await self.session.refresh(subscription)
        return subscription

    async def get_by_id(self, subscription_id: UUID) -> Subscription | None:
        """Get subscription by ID"""
        result = await self.session.execute(select(Subscription).where(Subscription.id == subscription_id))
        return result.scalar_one_or_none()

    async def get_by_api_key_hash(self, api_key_hash: str) -> Subscription | None:
        """Get subscription by API key hash (for validation)"""
        result = await self.session.execute(select(Subscription).where(Subscription.api_key_hash == api_key_hash))
        return result.scalar_one_or_none()

    async def usage_ids(self, tenant_id: str, subscriber_id: str | None) -> list[UUID]:
        """Keep historical attribution after revocation. None denotes tenant-wide admin scope."""
        query = select(Subscription.id).where(Subscription.tenant_id == tenant_id)
        if subscriber_id is not None:
            query = query.where(Subscription.subscriber_id == subscriber_id)
        return list(await self.session.scalars(query))

    async def list_live_by_application(self, app: PortalApplication, limit: int) -> list[Subscription]:
        """List active, unexpired subscriptions of the application owner in its tenant."""
        result = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.application_id == str(app.id),
                Subscription.tenant_id == app.tenant_id,
                Subscription.subscriber_id == app.owner_id,
                Subscription.status == SubscriptionStatus.ACTIVE,
                or_(Subscription.expires_at.is_(None), Subscription.expires_at > datetime.utcnow()),
            )
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_application_and_api(self, application_id: str, api_id: str) -> Subscription | None:
        """Check if subscription already exists for app+api combo"""
        result = await self.session.execute(
            select(Subscription).where(
                and_(
                    Subscription.application_id == application_id,
                    Subscription.api_id == api_id,
                    Subscription.status.in_([SubscriptionStatus.PENDING, SubscriptionStatus.ACTIVE]),
                )
            )
        )
        return result.scalar_one_or_none()

    async def get_by_oauth_client_and_api(self, oauth_client_id: str, api_id: str) -> Subscription | None:
        """Get active subscription by OAuth2 client_id + API (for gateway validation)."""
        result = await self.session.execute(
            select(Subscription).where(
                and_(
                    Subscription.oauth_client_id == oauth_client_id,
                    Subscription.api_id == api_id,
                    Subscription.status == SubscriptionStatus.ACTIVE,
                )
            )
        )
        return result.scalar_one_or_none()

    async def get_by_oauth_client_and_catalog_entry(
        self, oauth_client_id: str, entry: APICatalog, route_id: str
    ) -> Subscription | None:
        """Get the active subscription of an OAuth2 client to one catalog entry, in the tenant of that entry.

        A subscription stores either the slug or the UUID of the entry, so a client can hold
        both. An expired row must not hide a live one.
        """
        # Soft-deleted APIs can still have outstanding subscriptions.
        others = select(APICatalog.id).where(APICatalog.tenant_id == entry.tenant_id, APICatalog.id != entry.id)
        catalog_id = str(entry.id)
        # UUID parsing normalizes the route, but a slug can use either spelling.
        ambiguous_route = others.where(APICatalog.api_id.in_([route_id, catalog_id])).exists()

        slug_match = Subscription.api_id == entry.api_id
        try:
            slug_uuid = UUID(str(entry.api_id))
        except ValueError:
            pass
        else:
            # A slug that names another API by UUID cannot prove access to this one.
            slug_match = and_(slug_match, ~others.where(APICatalog.id == slug_uuid).exists())

        result = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.oauth_client_id == oauth_client_id,
                Subscription.tenant_id == entry.tenant_id,
                ~ambiguous_route,
                or_(Subscription.api_id == catalog_id, slug_match),
                Subscription.status == SubscriptionStatus.ACTIVE,
            )
            .order_by(Subscription.expires_at.desc().nulls_first(), Subscription.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_by_subscriber(
        self,
        subscriber_id: str,
        status: SubscriptionStatus | None = None,
        page: int = 1,
        page_size: int = 20,
        environment: str | None = None,
        is_admin: bool = False,
        tenant_id: str | None = None,
    ) -> tuple[list[Subscription], int]:
        """List subscriptions for a subscriber with pagination.

        Admins bypass subscriber filtering; tenant scope still applies when supplied.
        """
        query = select(Subscription)
        if tenant_id is not None:
            query = query.where(Subscription.tenant_id == tenant_id)
        if not is_admin:
            query = query.where(Subscription.subscriber_id == subscriber_id)

        if status:
            query = query.where(Subscription.status == status)

        if environment is not None:
            query = query.where(Subscription.environment == environment)

        # Count total
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # Paginate
        query = query.order_by(Subscription.created_at.desc())
        query = query.offset((page - 1) * page_size).limit(page_size)

        result = await self.session.execute(query)
        subscriptions = result.scalars().all()

        return list(subscriptions), total

    async def list_by_tenant(
        self,
        tenant_id: str,
        status: SubscriptionStatus | None = None,
        page: int = 1,
        page_size: int = 20,
        environment: str | None = None,
    ) -> tuple[list[Subscription], int]:
        """List subscriptions for a tenant with pagination"""
        query = select(Subscription).where(Subscription.tenant_id == tenant_id)

        if status:
            query = query.where(Subscription.status == status)

        if environment is not None:
            query = query.where(Subscription.environment == environment)

        # Count total
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # Paginate
        query = query.order_by(Subscription.created_at.desc())
        query = query.offset((page - 1) * page_size).limit(page_size)

        result = await self.session.execute(query)
        subscriptions = result.scalars().all()

        return list(subscriptions), total

    async def list_for_entitlements(self, tenant_id: str, api_id: str) -> list[Subscription]:
        """Include every status and application, without the list endpoint's page limit."""
        query = (
            select(Subscription)
            .options(
                load_only(
                    Subscription.id,
                    Subscription.application_id,
                    Subscription.environment,
                    Subscription.status,
                    Subscription.expires_at,
                    Subscription.revoked_at,
                    Subscription.plan_id,
                    Subscription.consumer_id,
                )
            )
            .where(Subscription.tenant_id == tenant_id, Subscription.api_id == api_id)
            .order_by(Subscription.id)
        )
        return list(await self.session.scalars(query))

    async def get_entitlement_plans(self, tenant_id: str, plan_ids: set[UUID]) -> dict[UUID, Plan]:
        if not plan_ids:
            return {}
        query = (
            select(Plan)
            .options(load_only(Plan.id, Plan.name, Plan.status, Plan.daily_request_limit, Plan.monthly_request_limit))
            .where(Plan.tenant_id == tenant_id, Plan.id.in_(plan_ids))
        )
        return {plan.id: plan for plan in await self.session.scalars(query)}

    async def get_entitlement_consumers(self, tenant_id: str, consumer_ids: set[UUID]) -> dict[UUID, Consumer]:
        if not consumer_ids:
            return {}
        query = (
            select(Consumer)
            .options(load_only(Consumer.id, Consumer.status))
            .where(Consumer.tenant_id == tenant_id, Consumer.id.in_(consumer_ids))
        )
        return {consumer.id: consumer for consumer in await self.session.scalars(query)}

    async def list_by_api(
        self, api_id: str, tenant_id: str, status: SubscriptionStatus | None = None, page: int = 1, page_size: int = 20
    ) -> tuple[list[Subscription], int]:
        """List subscriptions for an API with pagination"""
        query = select(Subscription).where(and_(Subscription.api_id == api_id, Subscription.tenant_id == tenant_id))

        if status:
            query = query.where(Subscription.status == status)

        # Count total
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # Paginate
        query = query.order_by(Subscription.created_at.desc())
        query = query.offset((page - 1) * page_size).limit(page_size)

        result = await self.session.execute(query)
        subscriptions = result.scalars().all()

        return list(subscriptions), total

    async def list_pending(
        self, tenant_id: str | None = None, page: int = 1, page_size: int = 20
    ) -> tuple[list[Subscription], int]:
        """List pending subscriptions for approval"""
        query = select(Subscription).where(Subscription.status == SubscriptionStatus.PENDING)

        if tenant_id:
            query = query.where(Subscription.tenant_id == tenant_id)

        # Count total
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # Paginate
        query = query.order_by(Subscription.created_at.asc())  # Oldest first
        query = query.offset((page - 1) * page_size).limit(page_size)

        result = await self.session.execute(query)
        subscriptions = result.scalars().all()

        return list(subscriptions), total

    async def list_open_for_api(self, tenant_id: str, api_ids: list[str]) -> list[Subscription]:
        """List the subscriptions of an API that are active, or that can still become active."""
        open_statuses = (SubscriptionStatus.PENDING, SubscriptionStatus.ACTIVE, SubscriptionStatus.SUSPENDED)
        result = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.tenant_id == tenant_id,
                Subscription.api_id.in_(api_ids),
                Subscription.status.in_(open_statuses),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(result.scalars().all())

    async def update_status(
        self,
        subscription: Subscription,
        new_status: SubscriptionStatus,
        reason: str | None = None,
        actor_id: str | None = None,
    ) -> Subscription:
        """Update subscription status"""
        if new_status == SubscriptionStatus.ACTIVE:
            await self.lock_api(str(subscription.tenant_id), str(subscription.api_id))
            expected = subscription.status
            await self.session.refresh(subscription, with_for_update=True)
            if subscription.status != expected or expected not in (
                SubscriptionStatus.PENDING,
                SubscriptionStatus.SUSPENDED,
            ):
                raise SubscriptionConflict("Subscription is no longer eligible for activation")
        subscription.status = new_status
        subscription.updated_at = datetime.utcnow()

        if reason:
            subscription.status_reason = reason

        if new_status == SubscriptionStatus.ACTIVE:
            subscription.approved_at = datetime.utcnow()
            subscription.approved_by = actor_id
        elif new_status == SubscriptionStatus.REVOKED:
            subscription.revoked_at = datetime.utcnow()
            subscription.revoked_by = actor_id
        elif new_status == SubscriptionStatus.REJECTED:
            subscription.rejected_at = datetime.utcnow()
            subscription.rejected_by = actor_id

        await self.session.flush()
        await self.session.refresh(subscription)
        return subscription

    async def set_expiration(self, subscription: Subscription, expires_at: datetime | None) -> Subscription:
        """Set subscription expiration date"""
        subscription.expires_at = expires_at
        subscription.updated_at = datetime.utcnow()
        await self.session.flush()
        await self.session.refresh(subscription)
        return subscription

    async def get_stats(self, tenant_id: str | None = None) -> dict:
        """Get subscription statistics"""
        base_query = select(Subscription)
        if tenant_id:
            base_query = base_query.where(Subscription.tenant_id == tenant_id)

        # Total count
        total_result = await self.session.execute(select(func.count()).select_from(base_query.subquery()))
        total = total_result.scalar_one()

        # Count by status
        by_status = {}
        for status in SubscriptionStatus:
            status_query = select(func.count()).where(Subscription.status == status)
            if tenant_id:
                status_query = status_query.where(Subscription.tenant_id == tenant_id)
            result = await self.session.execute(status_query)
            by_status[status.value] = result.scalar_one()

        # Recent 24h
        yesterday = datetime.utcnow() - timedelta(hours=24)
        recent_query = select(func.count()).where(Subscription.created_at >= yesterday)
        if tenant_id:
            recent_query = recent_query.where(Subscription.tenant_id == tenant_id)
        recent_result = await self.session.execute(recent_query)
        recent_24h = recent_result.scalar_one()

        # Average approval time (hours)
        avg_time_query = select(
            func.avg(func.extract("epoch", Subscription.approved_at) - func.extract("epoch", Subscription.created_at))
            / 3600.0
        ).where(Subscription.approved_at.isnot(None))
        if tenant_id:
            avg_time_query = avg_time_query.where(Subscription.tenant_id == tenant_id)
        avg_result = await self.session.execute(avg_time_query)
        avg_hours = avg_result.scalar_one_or_none()

        return {
            "total": total,
            "by_status": by_status,
            "recent_24h": recent_24h,
            "avg_approval_time_hours": round(avg_hours, 2) if avg_hours is not None else None,
        }

    async def delete(self, subscription: Subscription) -> None:
        """Delete a subscription (hard delete - use with caution)"""
        await self.session.delete(subscription)
        await self.session.flush()

    async def rotate_key(
        self, subscription: Subscription, new_api_key_hash: str, new_api_key_prefix: str, grace_period_hours: int = 24
    ) -> Subscription:
        """
        Rotate API key with grace period support.

        The old key is stored and remains valid for the specified grace period.
        After the grace period expires, only the new key is valid.
        """
        now = datetime.utcnow()

        # Store the current key as previous (for grace period)
        subscription.previous_api_key_hash = subscription.api_key_hash
        subscription.previous_key_expires_at = now + timedelta(hours=grace_period_hours)

        # Set the new key
        subscription.api_key_hash = new_api_key_hash
        subscription.api_key_prefix = new_api_key_prefix

        # Update rotation metadata
        subscription.last_rotated_at = now
        subscription.rotation_count = (subscription.rotation_count or 0) + 1
        subscription.updated_at = now

        await self.session.flush()
        await self.session.refresh(subscription)
        return subscription

    async def get_by_previous_key_hash(self, api_key_hash: str) -> Subscription | None:
        """
        Get subscription by previous API key hash (for grace period validation).

        Only returns subscriptions where the previous key is still within grace period.
        """
        now = datetime.utcnow()
        result = await self.session.execute(
            select(Subscription).where(
                and_(Subscription.previous_api_key_hash == api_key_hash, Subscription.previous_key_expires_at > now)
            )
        )
        return result.scalar_one_or_none()

    async def cleanup_expired_previous_keys(self) -> int:
        """
        Clean up expired previous keys (remove grace period data after expiry).

        Returns the number of subscriptions cleaned up.
        """
        from sqlalchemy import update

        now = datetime.utcnow()
        result = await self.session.execute(
            update(Subscription)
            .where(and_(Subscription.previous_key_expires_at.isnot(None), Subscription.previous_key_expires_at < now))
            .values(previous_api_key_hash=None, previous_key_expires_at=None)
        )
        await self.session.flush()
        return result.rowcount
