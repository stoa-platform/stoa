"""Repository for API catalog CRUD operations (CAB-682)

Provides fast database-backed queries for the Portal API catalog
instead of real-time GitLab API calls.
"""

from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from src.models.api_gateway_assignment import ApiGatewayAssignment
from src.models.catalog import APICatalog, AudienceEnum, MCPToolsCatalog

# Role -> allowed audiences ceiling (CAB-1323)
_AUDIENCE_BY_ROLE: dict[str, list[str]] = {
    "cpi-admin": [AudienceEnum.PUBLIC, AudienceEnum.INTERNAL, AudienceEnum.PARTNER],
    "tenant-admin": [AudienceEnum.PUBLIC, AudienceEnum.INTERNAL, AudienceEnum.PARTNER],
    "devops": [AudienceEnum.PUBLIC, AudienceEnum.INTERNAL],
    "viewer": [AudienceEnum.PUBLIC],
}


def get_allowed_audiences(roles: list[str]) -> list[str]:
    """Return the union of audiences allowed by the user's roles."""
    allowed: set[str] = set()
    for role in roles:
        allowed.update(_AUDIENCE_BY_ROLE.get(role, [AudienceEnum.PUBLIC]))
    return sorted(allowed) if allowed else [AudienceEnum.PUBLIC]


# Lifecycle publication keeps the catalog status at "ready" so that later deploy and
# promote transitions still apply. The Portal shows such an API as published.
portal_status_column = case(
    (and_(APICatalog.status == "ready", APICatalog.portal_published.is_(True)), "published"),
    else_=APICatalog.status,
)


def portal_status(api: APICatalog) -> str:
    """Return the status shown by the Portal, matching ``portal_status_column``."""
    status = str(api.status or "draft")
    return "published" if status == "ready" and api.portal_published else status


def escape_like(value: str) -> str:
    """Escape special SQL LIKE characters: %, _, \\"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class CatalogRepository:
    """Repository for cached API catalog database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_portal_apis(
        self,
        category: str | None = None,
        tags: list[str] | None = None,
        search: str | None = None,
        status: str | None = None,
        tenant_id: str | None = None,
        tenant_ids: list[str] | None = None,
        include_unpublished: bool = False,
        user_roles: list[str] | None = None,
        audience_filter: str | None = None,
        environment: str | None = None,
        sort_by: str | None = None,
        auth_type: str | None = None,
        gateway_id: UUID | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[APICatalog], int]:
        """
        Get APIs from the catalog cache.

        By default, only returns portal-published APIs.
        Set include_unpublished=True to see all APIs.

        Returns:
            Tuple of (list of APIs, total count)
        """
        # Base query - exclude soft-deleted
        query = select(APICatalog).where(APICatalog.deleted_at.is_(None))

        # Filter by portal_published unless including unpublished
        if not include_unpublished:
            query = query.where(APICatalog.portal_published)

        # Filter by category
        if category:
            query = query.where(APICatalog.category == category)

        # Filter by status
        if status:
            query = query.where(portal_status_column == status)

        # Filter by tenant_id (single) or tenant_ids (multiple)
        if tenant_ids:
            query = query.where(APICatalog.tenant_id.in_(tenant_ids))
        elif tenant_id:
            query = query.where(APICatalog.tenant_id == tenant_id)

        # Filter by gateway assignment (CAB-1940: scope APIs to a specific gateway)
        if gateway_id is not None:
            query = query.join(
                ApiGatewayAssignment,
                APICatalog.id == ApiGatewayAssignment.api_id,
            ).where(ApiGatewayAssignment.gateway_id == gateway_id)

        # Filter by tags (any tag match using JSONB contains)
        if tags:
            # Match if any of the provided tags are in the API's tags array
            tag_conditions = [APICatalog.tags.contains([tag]) for tag in tags]
            query = query.where(or_(*tag_conditions))

        # Search filter (name, description, api_id, version) - CAB-1044, CAB-1965
        if search and search.strip():
            search_term = escape_like(search.strip().lower())
            search_pattern = f"%{search_term}%"
            query = query.where(
                or_(
                    func.lower(func.coalesce(APICatalog.api_name, "")).like(search_pattern, escape="\\"),
                    func.lower(func.coalesce(APICatalog.api_metadata["description"].astext, "")).like(
                        search_pattern, escape="\\"
                    ),
                    func.lower(APICatalog.api_id).like(search_pattern, escape="\\"),
                    func.lower(func.coalesce(APICatalog.version, "")).like(search_pattern, escape="\\"),
                )
            )

        # Audience filter -- role-based ceiling intersected with optional explicit filter (CAB-1323)
        if user_roles is not None:
            allowed = get_allowed_audiences(user_roles)
            if audience_filter and audience_filter in allowed:
                query = query.where(APICatalog.audience == audience_filter)
            else:
                query = query.where(APICatalog.audience.in_(allowed))

        # Filter by auth_type (extracted from api_metadata JSONB)
        if auth_type:
            _AUTH_TAG_MAP: dict[str, list[str]] = {
                "oauth2": ["oauth2", "oidc"],
                "api_key": ["api-key", "apikey"],
                "mtls": ["mtls", "mutual-tls"],
                "basic": ["basic", "basic-auth"],
            }
            tag_values = _AUTH_TAG_MAP.get(auth_type.lower(), [auth_type.lower()])
            auth_conditions = [APICatalog.tags.contains([tv]) for tv in tag_values]
            query = query.where(or_(*auth_conditions))

        # Get total count before pagination
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # Apply ordering and pagination
        _SORT_COLUMNS = {
            "name": APICatalog.api_name,
            "updated_at": APICatalog.synced_at.desc(),
            "created_at": APICatalog.synced_at.desc(),
        }
        order_clause = _SORT_COLUMNS.get(sort_by or "name", APICatalog.api_name)
        query = query.order_by(order_clause)
        query = query.offset((page - 1) * page_size).limit(page_size)

        result = await self.session.execute(query)
        apis = result.scalars().all()

        return list(apis), total

    async def get_api_by_id(
        self,
        tenant_id: str,
        api_id: str,
    ) -> APICatalog | None:
        """Get a single API by tenant_id and api_id."""
        result = await self.session.execute(
            select(APICatalog)
            .where(APICatalog.tenant_id == tenant_id)
            .where(APICatalog.api_id == api_id)
            .where(APICatalog.deleted_at.is_(None))
        )
        return result.scalar_one_or_none()

    async def get_catalog_id(self, tenant_id: str, api_id: str) -> UUID | None:
        """Return the catalog UUID that identifies this API's gateway routes."""
        return await self.session.scalar(
            select(APICatalog.id).where(
                APICatalog.tenant_id == tenant_id,
                APICatalog.api_id == api_id,
                APICatalog.deleted_at.is_(None),
            )
        )

    async def get_route_owner(self, route_id: str) -> APICatalog | None:
        """Return the catalog entry whose UUID is this gateway route id, even when soft-deleted.

        Callers must check ``deleted_at``: a deleted entry is not the same as an unknown id.
        """
        try:
            catalog_id = UUID(route_id)
        except ValueError:
            return None
        result = await self.session.execute(
            select(APICatalog)
            .options(load_only(APICatalog.tenant_id, APICatalog.api_id, APICatalog.deleted_at))
            .where(APICatalog.id == catalog_id)
        )
        return result.scalar_one_or_none()

    async def find_api_by_name(
        self,
        api_name: str,
    ) -> APICatalog | None:
        """
        Find an API by name across all tenants.

        Useful when api_id doesn't include tenant prefix.
        Returns the first matching published API.
        """
        result = await self.session.execute(
            select(APICatalog)
            .where(APICatalog.api_id == api_name)
            .where(APICatalog.deleted_at.is_(None))
            .where(APICatalog.portal_published)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_api_openapi_spec(
        self,
        tenant_id: str,
        api_id: str,
    ) -> dict | None:
        """Get the OpenAPI spec for an API."""
        api = await self.get_api_by_id(tenant_id, api_id)
        return api.openapi_spec if api else None

    async def get_tenant_apis(
        self,
        tenant_id: str,
        include_unpublished: bool = False,
    ) -> list[APICatalog]:
        """Get all APIs for a specific tenant."""
        query = select(APICatalog).where(APICatalog.tenant_id == tenant_id).where(APICatalog.deleted_at.is_(None))

        if not include_unpublished:
            query = query.where(APICatalog.portal_published)

        query = query.order_by(APICatalog.api_name)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_categories(self) -> list[str]:
        """Get distinct categories from published APIs."""
        result = await self.session.execute(
            select(APICatalog.category)
            .where(APICatalog.portal_published)
            .where(APICatalog.deleted_at.is_(None))
            .where(APICatalog.category.isnot(None))
            .distinct()
            .order_by(APICatalog.category)
        )
        return [r[0] for r in result.fetchall() if r[0]]

    async def get_tags(self) -> list[str]:
        """Get distinct tags from published APIs."""
        # This query extracts unique tags from the JSONB array
        result = await self.session.execute(
            select(func.jsonb_array_elements_text(APICatalog.tags).label("tag"))
            .where(APICatalog.portal_published)
            .where(APICatalog.deleted_at.is_(None))
            .distinct()
        )
        return sorted([r[0] for r in result.fetchall() if r[0]])

    async def get_stats(self) -> dict:
        """Get catalog statistics."""
        # Total APIs
        total_result = await self.session.execute(
            select(func.count(APICatalog.id)).where(APICatalog.deleted_at.is_(None))
        )
        total = total_result.scalar_one()

        # Published APIs
        published_result = await self.session.execute(
            select(func.count(APICatalog.id)).where(APICatalog.deleted_at.is_(None)).where(APICatalog.portal_published)
        )
        published = published_result.scalar_one()

        # By tenant
        tenant_result = await self.session.execute(
            select(APICatalog.tenant_id, func.count(APICatalog.id))
            .where(APICatalog.deleted_at.is_(None))
            .group_by(APICatalog.tenant_id)
        )
        by_tenant = {r[0]: r[1] for r in tenant_result.fetchall()}

        # By category
        category_result = await self.session.execute(
            select(APICatalog.category, func.count(APICatalog.id))
            .where(APICatalog.deleted_at.is_(None))
            .where(APICatalog.category.isnot(None))
            .group_by(APICatalog.category)
        )
        by_category = {r[0]: r[1] for r in category_result.fetchall()}

        return {
            "total_apis": total,
            "published_apis": published,
            "unpublished_apis": total - published,
            "by_tenant": by_tenant,
            "by_category": by_category,
        }


class MCPToolsCatalogRepository:
    """Repository for cached MCP tools catalog database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_tools(
        self,
        category: str | None = None,
        tenant_id: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[MCPToolsCatalog], int]:
        """Get MCP tools from the catalog cache."""
        query = select(MCPToolsCatalog).where(MCPToolsCatalog.deleted_at.is_(None))

        if category:
            query = query.where(MCPToolsCatalog.category == category)

        if tenant_id:
            query = query.where(MCPToolsCatalog.tenant_id == tenant_id)

        # CAB-1044: escape LIKE wildcards
        if search and search.strip():
            search_term = escape_like(search.strip().lower())
            search_pattern = f"%{search_term}%"
            query = query.where(
                or_(
                    func.lower(MCPToolsCatalog.tool_name).like(search_pattern, escape="\\"),
                    func.lower(func.coalesce(MCPToolsCatalog.display_name, "")).like(search_pattern, escape="\\"),
                    func.lower(func.coalesce(MCPToolsCatalog.description, "")).like(search_pattern, escape="\\"),
                )
            )

        # Count total
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # Order and paginate
        query = query.order_by(MCPToolsCatalog.display_name)
        query = query.offset((page - 1) * page_size).limit(page_size)

        result = await self.session.execute(query)
        tools = result.scalars().all()

        return list(tools), total

    async def get_tool_by_name(
        self,
        tenant_id: str,
        tool_name: str,
    ) -> MCPToolsCatalog | None:
        """Get a single tool by tenant_id and tool_name."""
        result = await self.session.execute(
            select(MCPToolsCatalog)
            .where(MCPToolsCatalog.tenant_id == tenant_id)
            .where(MCPToolsCatalog.tool_name == tool_name)
            .where(MCPToolsCatalog.deleted_at.is_(None))
        )
        return result.scalar_one_or_none()

    async def get_categories(self) -> list[str]:
        """Get distinct tool categories."""
        result = await self.session.execute(
            select(MCPToolsCatalog.category)
            .where(MCPToolsCatalog.deleted_at.is_(None))
            .where(MCPToolsCatalog.category.isnot(None))
            .distinct()
            .order_by(MCPToolsCatalog.category)
        )
        return [r[0] for r in result.fetchall() if r[0]]
