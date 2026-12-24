"""
STOA Control-Plane API
FastAPI backend with RBAC, GitOps, and Kafka integration
"""

import asyncio
import logging as _stdlib_logging
import os
from contextlib import asynccontextmanager, suppress

import httpx
import sqlalchemy.exc
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.responses import Response

from .auth.internal_hmac import ensure_internal_audit_hmac_secret
from .config import settings
from .consumers.deployment_consumer import deployment_consumer
from .consumers.promotion_deploy_consumer import promotion_deploy_consumer
from .core.secret_redactor import SecretRedactor
from .features.error_snapshots import (
    add_error_snapshot_middleware,
    connect_error_snapshots,
)
from .logging_config import configure_logging, get_logger
from .middleware.http_logging import HTTPLoggingMiddleware

# Note: These are now imported as instances, not modules
from .middleware.metrics import MetricsMiddleware, get_metrics
from .middleware.pii_masking import PIIMaskingMiddleware
from .middleware.rate_limit import limiter, rate_limit_exceeded_handler
from .middleware.security_headers import SecurityHeadersMiddleware
from .opensearch import search_router, setup_opensearch
from .opensearch.audit_middleware import AuditMiddleware
from .routers import (
    access_requests,
    admin_logs,
    admin_prospects,
    api_gateway_assignments,
    api_lifecycle,
    apis,
    applications,
    argocd_admin,
    audit,
    audit_internal,
    backend_apis,
    billing,
    billing_internal,
    business,
    catalog_admin,
    certificates,
    chat,
    consumers,
    contracts,
    credential_mappings,
    data_governance,
    demo,
    deployments,
    diagnostics,
    discovery,
    docs_search,
    environments,
    events,
    execution_logs,
    federation,
    gateway,
    gateway_deployments,
    gateway_instances,
    gateway_internal,
    gateway_observability,
    gateway_policies,
    git,
    health,
    llm_budget,
    llm_usage,
    mcp_connectors,
    mcp_gitops,
    mcp_policy_proxy,
    mcp_proxy,
    metrics_proxy,
    monitoring,
    onboarding,
    onboarding_admin,
    operations,
    pii_admin,
    plans,
    platform,
    portal,
    portal_applications,
    promotions,
    proxy_backends,
    quotas,
    reconciliation,
    roles,
    security_posture,
    self_service,
    self_service_logs,
    service_accounts,
    skills,
    subscriptions,
    system,
    tenant_ca,
    tenant_webhooks,
    tenants,
    traces,
    usage,
    usage_metering,
    users,
    webhooks,
    workflows,
)
from .routers.external_mcp_servers import (
    admin_router as external_mcp_servers_admin_router,
    internal_router as external_mcp_servers_internal_router,
)
from .routers.mcp import (
    servers_router as mcp_servers_router,
    subscriptions_router as mcp_subscriptions_router,
    validation_router as mcp_validation_router,
)
from .routers.mcp_admin import (
    admin_servers_router as mcp_admin_servers_router,
    admin_subscriptions_router as mcp_admin_subscriptions_router,
)
from .routers.oauth_clients import router as oauth_clients_router
from .routers.portal import internal_router as portal_internal_router
from .routers.telemetry import router as telemetry_router
from .routers.tenant_mcp_servers import router as tenant_mcp_servers_router
from .routers.tenant_tool_permissions import router as tenant_tool_permissions_router
from .services import (
    argocd_service,
    git_service,
    kafka_service,
    keycloak_service,
    metrics_service,
)
from .services.encryption_service import ensure_backend_encryption_key
from .services.gateway_service import gateway_service
from .tracing_config import configure_tracing, shutdown_tracing
from .workers.audit_trail_consumer import audit_trail_consumer
from .workers.billing_metering_consumer import billing_metering_consumer
from .workers.chat_metering_consumer import chat_metering_consumer
from .workers.error_snapshot_consumer import error_snapshot_consumer
from .workers.gateway_health_worker import gateway_health_worker
from .workers.gateway_reconciler import gateway_reconciler
from .workers.git_sync_worker import git_sync_worker
from .workers.sync_engine import sync_engine
from .workers.telemetry_worker import telemetry_worker


def custom_generate_unique_id(route):
    """Generate clean operationIds from route name instead of module path."""
    return route.name


# Configure structured logging (CAB-281)
configure_logging()

# CP-1 C.2 defense-in-depth: redact provider PATs from log records.
# Installed at the root logger so every handler (stdout, files, Sentry,
# OTLP) sees the redacted form regardless of where a token might leak in.
_stdlib_logging.getLogger().addFilter(SecretRedactor())

logger = get_logger(__name__)

# Flag to control worker startup (can be disabled for dev/testing)
# CAB-2085: master gate for Kafka-backed consumers. Default true so production
# behaviour is unchanged; tests flip it to false in conftest.py so the lifespan
# never spawns threads that try to reach `redpanda.stoa-system.svc.cluster.local`.
KAFKA_CONSUMERS_ENABLED = os.getenv("STOA_ENABLE_KAFKA_CONSUMERS", "true").lower() == "true"

ENABLE_DEPLOYMENT_NOTIFIER = (
    KAFKA_CONSUMERS_ENABLED and os.getenv("ENABLE_DEPLOYMENT_NOTIFIER", "true").lower() == "true"
)
ENABLE_SNAPSHOT_CONSUMER = KAFKA_CONSUMERS_ENABLED and os.getenv("ENABLE_SNAPSHOT_CONSUMER", "true").lower() == "true"
ENABLE_SYNC_ENGINE = KAFKA_CONSUMERS_ENABLED and os.getenv("ENABLE_SYNC_ENGINE", "true").lower() == "true"
ENABLE_GATEWAY_HEALTH_WORKER = os.getenv("ENABLE_GATEWAY_HEALTH_WORKER", "true").lower() == "true"
ENABLE_CHAT_METERING_CONSUMER = (
    KAFKA_CONSUMERS_ENABLED and os.getenv("ENABLE_CHAT_METERING_CONSUMER", "true").lower() == "true"
)
ENABLE_BILLING_METERING_CONSUMER = (
    KAFKA_CONSUMERS_ENABLED and os.getenv("ENABLE_BILLING_METERING_CONSUMER", "true").lower() == "true"
)
ENABLE_AUDIT_TRAIL_CONSUMER = (
    KAFKA_CONSUMERS_ENABLED and os.getenv("ENABLE_AUDIT_TRAIL_CONSUMER", "false").lower() == "true"
)
ENABLE_TELEMETRY_WORKER = os.getenv("ENABLE_TELEMETRY_WORKER", "true").lower() == "true"
ENABLE_GATEWAY_RECONCILER = os.getenv("ENABLE_GATEWAY_RECONCILER", "true").lower() == "true"
ENABLE_GIT_SYNC_WORKER = KAFKA_CONSUMERS_ENABLED and os.getenv("ENABLE_GIT_SYNC_WORKER", "true").lower() == "true"
# Phase 3 scaffold (spec §6.6 / CAB-2186 B-WORKER). The settings flag
# GITOPS_CREATE_API_ENABLED is the contract; this env override mirrors the
# pattern used by the other workers and lets tests force-disable the loop.
ENABLE_CATALOG_RECONCILER = os.getenv("ENABLE_CATALOG_RECONCILER", "true").lower() == "true"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info(
        "Starting STOA Control-Plane API",
        version=settings.VERSION,
        environment=settings.ENVIRONMENT,
    )
    # Refuses to start only when BACKEND_ENCRYPTION_KEY_REQUIRED is set.
    ensure_backend_encryption_key()
    ensure_internal_audit_hmac_secret()
    if not settings.audit_demo_fallback_enabled:
        logger.info(
            "Audit demo fallback disabled",
            environment=settings.ENVIRONMENT,
            configured_value=settings.STOA_AUDIT_DEMO_FALLBACK,
        )

    # Initialize services
    try:
        await kafka_service.connect()
        logger.info("Kafka connected")
    except Exception as e:
        logger.warning("Failed to connect Kafka", error=str(e))

    try:
        await git_service.connect()
        logger.info("GitLab connected")
    except Exception as e:
        logger.warning("Failed to connect GitLab", error=str(e))

    try:
        await keycloak_service.connect()
        logger.info("Keycloak connected")
    except Exception as e:
        logger.warning("Failed to connect Keycloak", error=str(e))

    try:
        await gateway_service.connect()
        logger.info("Gateway connected", oidc_proxy=settings.GATEWAY_USE_OIDC_PROXY)
    except Exception as e:
        logger.warning("Failed to connect Gateway", error=str(e))

    try:
        await argocd_service.connect()
        logger.info("ArgoCD connected")
    except Exception as e:
        logger.warning("Failed to connect ArgoCD", error=str(e))

    # Initialize Metrics Service (CAB-840) - Prometheus + Loki clients
    try:
        await metrics_service.connect()
        logger.info("Metrics service connected (Prometheus + Loki)")
    except Exception as e:
        logger.warning("Failed to connect metrics service", error=str(e))

    # Initialize OpenSearch (CAB-307)
    try:
        if await setup_opensearch(app):
            logger.info("OpenSearch connected")
        else:
            logger.warning("OpenSearch not connected; the PostgreSQL audit trail does not depend on it")
    except Exception as e:
        logger.warning("Failed to connect OpenSearch", error=str(e))

    # Connect error snapshots storage (CAB-397)
    # Note: Middleware is added at module level after app creation
    try:
        snapshot_service = await connect_error_snapshots()
        if snapshot_service:
            logger.info("Error snapshots connected")
    except Exception as e:
        logger.warning("Failed to connect error snapshots", error=str(e))

    # Start deployment event consumer → Slack notifications (CAB-1413)
    deployment_consumer_task = None
    if ENABLE_DEPLOYMENT_NOTIFIER:
        try:
            deployment_consumer_task = asyncio.create_task(deployment_consumer.start())
            logger.info("Deployment notification consumer started")
            asyncio.create_task(promotion_deploy_consumer.start())
            logger.info("Promotion auto-deploy consumer started")
        except Exception as e:
            logger.warning("Failed to start deployment notification consumer", error=str(e))

    # Start error snapshot consumer for gateway snapshots (CAB-485)
    snapshot_consumer_task = None
    if ENABLE_SNAPSHOT_CONSUMER:
        try:
            snapshot_consumer_task = asyncio.create_task(error_snapshot_consumer.start())
            logger.info("Error snapshot consumer started")
        except Exception as e:
            logger.warning("Failed to start error snapshot consumer", error=str(e))

    # Start gateway sync engine (Control Plane Agnostique)
    # ADR-059: gated by DEPLOY_MODE — disabled in sse_only mode
    sync_engine_task = None
    if ENABLE_SYNC_ENGINE and settings.SYNC_ENGINE_ENABLED and settings.is_sync_engine_enabled:
        try:
            sync_engine_task = asyncio.create_task(sync_engine.start())
            logger.info("Gateway sync engine started (DEPLOY_MODE=%s)", settings.DEPLOY_MODE)
        except Exception as e:
            logger.warning("Failed to start sync engine", error=str(e))

    # Start gateway health worker (ADR-028 auto-registration)
    gateway_health_task = None
    if ENABLE_GATEWAY_HEALTH_WORKER:
        try:
            gateway_health_task = asyncio.create_task(gateway_health_worker.start())
            logger.info("Gateway health worker started")
        except Exception as e:
            logger.warning("Failed to start gateway health worker", error=str(e))

    # Start gateway reconciler (ArgoCD → gateway_instances sync)
    gateway_reconciler_task = None
    if ENABLE_GATEWAY_RECONCILER:
        try:
            gateway_reconciler_task = asyncio.create_task(gateway_reconciler.start())
            logger.info("Gateway reconciler started")
        except Exception as e:
            logger.warning("Failed to start gateway reconciler", error=str(e))

    # Start chat metering consumer (CAB-288)
    chat_metering_task = None
    if ENABLE_CHAT_METERING_CONSUMER:
        try:
            chat_metering_task = asyncio.create_task(chat_metering_consumer.start())
            logger.info("Chat metering consumer started")
        except Exception as e:
            logger.warning("Failed to start chat metering consumer", error=str(e))

    # Start billing metering consumer (CAB-1458)
    billing_metering_task = None
    if ENABLE_BILLING_METERING_CONSUMER:
        try:
            billing_metering_task = asyncio.create_task(billing_metering_consumer.start())
            logger.info("Billing metering consumer started")
        except Exception as e:
            logger.warning("Failed to start billing metering consumer", error=str(e))

    # Start audit trail PostgreSQL sink consumer (PR-1A4)
    audit_trail_consumer_task = None
    if ENABLE_AUDIT_TRAIL_CONSUMER:
        try:
            audit_trail_consumer_task = asyncio.create_task(audit_trail_consumer.start())
            logger.info("Audit trail consumer started")
        except Exception as e:
            logger.warning("Failed to start audit trail consumer", error=str(e))

    # Start Git sync worker (CAB-2012 — async Git commits on API CRUD)
    git_sync_task = None
    if ENABLE_GIT_SYNC_WORKER and settings.GIT_SYNC_ON_WRITE:
        try:
            git_sync_task = asyncio.create_task(git_sync_worker.start())
            logger.info("Git sync worker started")
        except Exception as e:
            logger.warning("Failed to start git sync worker", error=str(e))

    # Start catalog reconciler (Phase 4-2 — spec §6.6, CAB-2186 B-WORKER).
    # Flag-gated: GITOPS_CREATE_API_ENABLED defaults to False, so the loop is
    # NOT started in production until a tenant is rolled into
    # GITOPS_ELIGIBLE_TENANTS (Phase 6 strangler).
    catalog_reconciler = None
    catalog_reconciler_task = None
    if ENABLE_CATALOG_RECONCILER and settings.GITOPS_CREATE_API_ENABLED:
        try:
            from .database import _get_session_factory
            from .services.catalog_git_client.github_contents import (
                GitHubContentsCatalogClient,
            )
            from .services.catalog_reconciler.worker import CatalogReconcilerWorker

            catalog_git_client = GitHubContentsCatalogClient(github_service=git_service)
            session_factory = _get_session_factory()
            catalog_reconciler = CatalogReconcilerWorker(
                catalog_git_client=catalog_git_client,
                db_session_factory=session_factory,
                interval_seconds=settings.CATALOG_RECONCILE_INTERVAL_SECONDS,
            )
            catalog_reconciler_task = asyncio.create_task(catalog_reconciler.start())
            logger.info(
                "Catalog reconciler started",
                interval_seconds=settings.CATALOG_RECONCILE_INTERVAL_SECONDS,
            )
        except Exception as e:
            logger.warning("Failed to start catalog reconciler", error=str(e))

    # Start telemetry worker (CAB-1682 — gateway observability)
    telemetry_worker_task = None
    if ENABLE_TELEMETRY_WORKER:
        try:
            from .opensearch.log_writer import log_writer
            from .opensearch.opensearch_integration import OpenSearchService

            os_service = OpenSearchService.get_instance()
            if os_service.client:
                log_writer.set_client(os_service.client)
            await log_writer.start()
            telemetry_worker_task = asyncio.create_task(telemetry_worker.start())
            logger.info("Telemetry worker started")
        except Exception as e:
            logger.warning("Failed to start telemetry worker", error=str(e))

    yield

    # Shutdown
    logger.info("Shutting down...")

    # Stop deployment notification consumer + promotion auto-deploy consumer
    if ENABLE_DEPLOYMENT_NOTIFIER and deployment_consumer_task:
        await deployment_consumer.stop()
        await promotion_deploy_consumer.stop()
        deployment_consumer_task.cancel()
        with suppress(asyncio.CancelledError):
            await deployment_consumer_task

    # Stop error snapshot consumer
    if ENABLE_SNAPSHOT_CONSUMER and snapshot_consumer_task:
        await error_snapshot_consumer.stop()
        snapshot_consumer_task.cancel()
        with suppress(asyncio.CancelledError):
            await snapshot_consumer_task

    # Stop gateway sync engine
    if ENABLE_SYNC_ENGINE and sync_engine_task:
        await sync_engine.stop()
        sync_engine_task.cancel()
        with suppress(asyncio.CancelledError):
            await sync_engine_task

    # Stop gateway health worker
    if ENABLE_GATEWAY_HEALTH_WORKER and gateway_health_task:
        await gateway_health_worker.stop()
        gateway_health_task.cancel()
        with suppress(asyncio.CancelledError):
            await gateway_health_task

    # Stop gateway reconciler
    if ENABLE_GATEWAY_RECONCILER and gateway_reconciler_task:
        await gateway_reconciler.stop()
        gateway_reconciler_task.cancel()
        with suppress(asyncio.CancelledError):
            await gateway_reconciler_task

    # Stop chat metering consumer (CAB-288)
    if ENABLE_CHAT_METERING_CONSUMER and chat_metering_task:
        await chat_metering_consumer.stop()
        chat_metering_task.cancel()
        with suppress(asyncio.CancelledError):
            await chat_metering_task

    # Stop billing metering consumer (CAB-1458)
    if ENABLE_BILLING_METERING_CONSUMER and billing_metering_task:
        await billing_metering_consumer.stop()
        billing_metering_task.cancel()
        with suppress(asyncio.CancelledError):
            await billing_metering_task

    # Stop audit trail PostgreSQL sink consumer (PR-1A4)
    if ENABLE_AUDIT_TRAIL_CONSUMER and audit_trail_consumer_task:
        await audit_trail_consumer.stop()
        audit_trail_consumer_task.cancel()
        with suppress(asyncio.CancelledError):
            await audit_trail_consumer_task

    # Stop git sync worker (CAB-2012)
    if ENABLE_GIT_SYNC_WORKER and git_sync_task:
        await git_sync_worker.stop()
        git_sync_task.cancel()
        with suppress(asyncio.CancelledError):
            await git_sync_task

    # Stop catalog reconciler (Phase 4-2 — CAB-2186)
    if catalog_reconciler_task:
        if catalog_reconciler is not None:
            await catalog_reconciler.stop()
        catalog_reconciler_task.cancel()
        with suppress(asyncio.CancelledError):
            await catalog_reconciler_task

    # Stop telemetry worker (CAB-1682)
    if ENABLE_TELEMETRY_WORKER and telemetry_worker_task:
        await telemetry_worker.stop()
        telemetry_worker_task.cancel()
        with suppress(asyncio.CancelledError):
            await telemetry_worker_task
        from .opensearch.log_writer import log_writer

        await log_writer.stop()

    await kafka_service.disconnect()
    await git_service.disconnect()
    await keycloak_service.disconnect()
    await gateway_service.disconnect()
    await argocd_service.disconnect()
    await metrics_service.disconnect()

    # Close MCP proxy httpx client (prevents "Unclosed client session" warnings)
    from .routers.mcp_proxy import close_http_client

    await close_http_client()

    # Dispose SQLAlchemy connection pool (prevents QueuePool exhaustion across restarts)
    from .database import close_db

    await close_db()

    # Flush remaining OTel spans before exit (CAB-1088)
    shutdown_tracing()


API_DESCRIPTION = """
## STOA Platform API

**The European Agent Gateway** — AI-Native API Gateway for modern enterprises.

### Key Features

- **MCP Server Subscriptions** — Subscribe to AI tools and manage API keys
- **Tools Catalog** — Browse and discover MCP tools with role-based visibility
- **Usage Tracking** — Monitor your API consumption in real-time
- **Multi-tenant Management** — Create and manage isolated API tenants
- **GitOps Integration** — Automatic sync with GitLab repositories
- **Event-Driven Architecture** — Kafka/Redpanda message bus for async operations
- **Pipeline Monitoring** — End-to-end tracing of deployments
- **RBAC** — Role-based access control via Keycloak

### Quick Start

1. **Get a token** from Keycloak (`POST /realms/stoa/protocol/openid-connect/token`)
2. **Browse MCP servers** (`GET /v1/mcp/servers`)
3. **Subscribe to a server** (`POST /v1/mcp/subscriptions`)
4. **Use your API key** with MCP Gateway (`https://mcp.gostoa.dev`)

### Authentication

All endpoints require a valid JWT token from Keycloak (realm: `stoa`).
Include the token in the `Authorization: Bearer <token>` header.

```
Authorization: Bearer eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9...
```

### Environments

| Environment | Base URL |
|-------------|----------|
| Production | `https://api.gostoa.dev` |
| Via Gateway | `https://apis.gostoa.dev/gateway/Control-Plane-API/2.0` |

### Changelog

#### v2.1.0 (Current)
- Added MCP Server Subscriptions with admin approval workflow
- Added API key rotation with grace period support
- Added Dashboard home page stats (`/v1/dashboard`)
- Added Service Accounts for M2M authentication

#### v2.0.0
- Added Pipeline Tracing (`/v1/traces`) for end-to-end monitoring
- Added GitLab Webhook integration (`/webhooks/gitlab`)
- Added Kafka integration for event-driven deployments
- Added Kafka integration for event-driven gateway orchestration

#### v1.0.0
- Initial release with tenant, API, and application management
"""

app = FastAPI(
    title="STOA Control-Plane API",
    description=API_DESCRIPTION,
    version=settings.VERSION,
    lifespan=lifespan,
    generate_unique_id_function=custom_generate_unique_id,
    openapi_tags=[
        {"name": "Tenants", "description": "Tenant management operations"},
        {"name": "APIs", "description": "API lifecycle management"},
        {
            "name": "Applications",
            "description": "Application and subscription management",
        },
        {"name": "Deployments", "description": "Deployment operations and status"},
        {"name": "Advanced — GitOps", "description": "GitLab integration (commits, MRs, files, branches)"},
        {"name": "Events", "description": "Real-time event streaming (SSE)"},
        {"name": "Webhooks", "description": "GitLab webhook handlers for GitOps"},
        {"name": "Traces", "description": "Pipeline monitoring and tracing"},
        {
            "name": "Gateway",
            "description": "webMethods Gateway administration via OIDC proxy",
        },
        {
            "name": "Subscriptions",
            "description": "API subscription and API key management",
        },
        {
            "name": "Tenant Webhooks",
            "description": "Webhook notifications for subscription events (CAB-315)",
        },
        {
            "name": "certificates",
            "description": "Certificate validation for mTLS subscriptions (CAB-313)",
        },
        {
            "name": "Search",
            "description": "Full-text search across tools and APIs (CAB-307)",
        },
        {"name": "Usage", "description": "Usage dashboard for API consumers (CAB-280)"},
        {
            "name": "Dashboard",
            "description": "Home dashboard stats and activity (CAB-299)",
        },
        {
            "name": "Service Accounts",
            "description": "OAuth2 Service Accounts for MCP access (CAB-296)",
        },
        {
            "name": "Contracts",
            "description": "Universal API Contracts with multi-protocol bindings (UAC)",
        },
        {"name": "MCP Servers", "description": "Browse and discover MCP servers"},
        {
            "name": "MCP Subscriptions",
            "description": "Subscribe to MCP servers and manage API keys",
        },
        {
            "name": "MCP Validation",
            "description": "API key validation for MCP Gateway (internal)",
        },
        {
            "name": "MCP Admin - Subscriptions",
            "description": "Admin approval workflow for MCP subscriptions",
        },
        {"name": "MCP Admin - Servers", "description": "MCP server management (admin)"},
        {
            "name": "Portal",
            "description": "Developer Portal API catalog and MCP server browsing",
        },
        {"name": "MCP GitOps", "description": "GitOps synchronization for MCP servers"},
        {
            "name": "MCP Tools",
            "description": "MCP tools discovery and invocation (proxy to MCP Gateway)",
        },
        {
            "name": "Platform",
            "description": "Platform status and GitOps observability (CAB-654)",
        },
        {
            "name": "Gateways",
            "description": "Gateway instance management (multi-gateway orchestration)",
        },
        {
            "name": "Gateway Deployments",
            "description": "API deployment to gateways (sync engine)",
        },
        {
            "name": "Gateway Policies",
            "description": "Gateway-agnostic policy management",
        },
        {
            "name": "Gateway Observability",
            "description": "Multi-gateway health and sync metrics",
        },
        {
            "name": "Gateway Internal",
            "description": "Internal gateway auto-registration (ADR-028)",
        },
        {
            "name": "Consumers",
            "description": "Consumer onboarding and lifecycle management (CAB-1121)",
        },
        {
            "name": "Plans",
            "description": "Subscription plan management with quotas (CAB-1121)",
        },
        {
            "name": "Quotas",
            "description": "Quota enforcement and usage monitoring (CAB-1121 Phase 4)",
        },
        {
            "name": "MCP Discovery",
            "description": "Gateway discovery for UAC-generated MCP tools (CAB-605)",
        },
        {
            "name": "Data Governance",
            "description": "Source-of-truth classification, drift detection, reconciliation (CAB-1324)",
        },
    ],
    contact={
        "name": "CAB Ingénierie",
        "url": "https://gostoa.dev",
        "email": "support@gostoa.dev",
    },
    license_info={
        "name": "Apache 2.0",
        "url": "https://www.apache.org/licenses/LICENSE-2.0",
    },
    docs_url="/docs",
    redoc_url="/redoc",
)

# OpenTelemetry distributed tracing (CAB-1088)
# Must be configured before middleware so FastAPI auto-instrumentation works
configure_tracing(app, settings)

# Rate limiting (CAB-298)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)


# === CAB-1122: Global exception handlers — structured error taxonomy ===
@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    route_path = getattr(request.scope.get("route"), "path", "")
    if not route_path.startswith((external_mcp_servers_admin_router.prefix, tenant_mcp_servers_router.prefix)):
        return await request_validation_exception_handler(request, exc)

    # A missing field can attach the entire unvalidated body, including credentials.
    detail = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(sqlalchemy.exc.IntegrityError)
async def integrity_error_handler(request: Request, exc: sqlalchemy.exc.IntegrityError) -> JSONResponse:
    detail = str(exc.orig) if exc.orig else str(exc)
    logger.warning("Database integrity error", path=str(request.url.path), detail=detail)
    return JSONResponse(
        status_code=409,
        content={"detail": "Conflict: a resource with this identifier already exists."},
    )


@app.exception_handler(sqlalchemy.exc.OperationalError)
async def operational_error_handler(request: Request, exc: sqlalchemy.exc.OperationalError) -> JSONResponse:
    logger.error("Database operational error", path=str(request.url.path), error=str(exc))
    return JSONResponse(
        status_code=503,
        content={"detail": "Database service unavailable. Please retry later."},
    )


@app.exception_handler(httpx.HTTPError)
async def httpx_error_handler(request: Request, exc: httpx.HTTPError) -> JSONResponse:
    logger.error("External service error", path=str(request.url.path), error=str(exc))
    return JSONResponse(status_code=502, content={"detail": "An upstream service is unavailable."})


@app.exception_handler(Exception)
async def catch_all_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled exception",
        path=str(request.url.path),
        error_type=type(exc).__name__,
        error=str(exc),
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


# GZip compression for responses > 1KB (reduces JSON payload size by ~70%)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# CORS (CAB-2142) — explicit allow-lists instead of wildcards.
# `allow_credentials=True` combined with `*` was blocked by the CORS spec
# anyway, but the middleware silently coerced it. Listing methods/headers
# here bounds the attack surface to what the Console and Portal actually use.
ALLOWED_CORS_METHODS: list[str] = [
    "GET",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "OPTIONS",
]
ALLOWED_CORS_HEADERS: list[str] = [
    "Authorization",
    "Content-Type",
    "X-Tenant-Id",
    "X-Operator-Key",
    "X-Request-Id",
    "X-API-Key",
    "Traceparent",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=ALLOWED_CORS_METHODS,
    allow_headers=ALLOWED_CORS_HEADERS,
)

# Prometheus metrics middleware
app.add_middleware(MetricsMiddleware)

# PII masking middleware — masks PII in ASGI scope before logging (CAB-430)
app.add_middleware(PIIMaskingMiddleware)

# HTTP request/response logging middleware (CAB-330)
if settings.LOG_HTTP_MIDDLEWARE_ENABLED:
    app.add_middleware(HTTPLoggingMiddleware)

# Error Snapshots middleware (CAB-397) - captures request/response on errors
# Must be added before app startup, connects to storage in lifespan
add_error_snapshot_middleware(app)

# Audit middleware (CAB-307) - mutations go to PostgreSQL; OpenSearch is best-effort, looked up at request time
app.add_middleware(AuditMiddleware)

# Security headers (CAB-2587). Added last so this is the outermost user
# middleware and every response — including errors — carries exactly one CSP:
# strict for the API, and the Swagger/ReDoc policy only on /docs and /redoc.
app.add_middleware(SecurityHeadersMiddleware)

# Routers
app.include_router(tenants.router)
# Canonical API lifecycle routes must be registered before apis.router because
# both share /v1/tenants/{tenant_id}/apis/{api_id}.
app.include_router(api_lifecycle.router)
# api_gateway_assignments MUST be before apis — both share /v1/tenants/{tenant_id}/apis/{api_id}
# prefix, and FastAPI resolves in registration order. Without this, /deploy and
# /deployable-environments are swallowed by the apis router's /{api_id} catch-all.
app.include_router(api_gateway_assignments.router)
app.include_router(apis.router)
app.include_router(applications.router)
app.include_router(deployments.router)
app.include_router(promotions.router)
app.include_router(git.router)
app.include_router(events.router)
app.include_router(webhooks.router)
app.include_router(workflows.router)
app.include_router(traces.router)
app.include_router(gateway.router)
app.include_router(subscriptions.router)
app.include_router(tenant_webhooks.router)
# The Console, stoactl and the gateway configuration call these routes under /v1.
app.include_router(tenant_webhooks.router, prefix="/v1", include_in_schema=False)
app.include_router(certificates.router)
app.include_router(search_router, prefix="/v1/search", tags=["Search"])
app.include_router(usage.router)
app.include_router(usage.dashboard_router)
app.include_router(usage_metering.router)
app.include_router(service_accounts.router)
app.include_router(health.router)

# Contracts router (UAC Protocol Switcher)
app.include_router(contracts.router)
app.include_router(contracts.discovery_router)

# MCP Server Subscription routers
app.include_router(mcp_servers_router)
app.include_router(mcp_subscriptions_router)
app.include_router(mcp_validation_router)
app.include_router(mcp_admin_subscriptions_router)
app.include_router(mcp_admin_servers_router)

# External MCP Servers (Linear, GitHub, etc.)
app.include_router(external_mcp_servers_admin_router)
app.include_router(external_mcp_servers_internal_router)

# MCP Connector Catalog — App Store pattern (pre-configured OAuth connectors)
app.include_router(mcp_connectors.router)

# API/MCP Discovery — Smart Connector Catalog (CAB-1637)
app.include_router(discovery.router)

# Tenant-scoped MCP Servers — developer self-service (CAB-1319)
app.include_router(tenant_mcp_servers_router)

# Tenant Tool Permissions — fine-grained tool access control (CAB-1980)
app.include_router(tenant_tool_permissions_router)

# Portal and GitOps routers
app.include_router(portal.router)
app.include_router(portal_internal_router)
app.include_router(portal_applications.router)
app.include_router(mcp_gitops.router)

# MCP Tools proxy router (proxies to MCP Gateway)
app.include_router(mcp_proxy.router)

# MCP Policy proxy router (CAB-875 - proxies policy management to MCP Gateway)
app.include_router(mcp_policy_proxy.router)

# API Monitoring
app.include_router(monitoring.router)
app.include_router(metrics_proxy.router)

# Onboarding (Zero-Touch Trial - CAB-1325)
app.include_router(onboarding.router)
app.include_router(onboarding_admin.router)

# Platform Status (GitOps Observability - CAB-654)
app.include_router(platform.router)

# System Info (Edition, License, Features - CAB-1311)
app.include_router(system.router)

# ArgoCD Admin — sync, diff, platform status (CAB-1706 W3)
app.include_router(argocd_admin.router)

# Catalog Admin (CAB-682 - Catalog Cache Sync)
app.include_router(catalog_admin.router)

# Admin Prospects Dashboard (CAB-911 - Conversion Cockpit)
app.include_router(admin_prospects.router)

# Demo Tenant Management (CAB-1304)
app.include_router(demo.router)

# PII Admin — scan, mask, config (CAB-430)
app.include_router(pii_admin.router)

# Operations and Business Analytics (CAB-Observability)
app.include_router(operations.router)
app.include_router(business.router)

# User profile and permissions (Single Source of Truth for RBAC)
app.include_router(users.router)

# Role taxonomy and metadata (CAB-1634)
app.include_router(roles.router)

# Self-Service Logs (CAB-793 - Consumer log access with PII masking)
app.include_router(self_service_logs.router)

# Admin Logs (CAB-2004 - Structured gateway/API/auth logs via Loki)
app.include_router(admin_logs.router)

# Gateway Orchestration (Control Plane Agnostique)
# IMPORTANT: observability router BEFORE gateway_instances (path ordering for /metrics vs /{gateway_id})
app.include_router(gateway_observability.router)
app.include_router(gateway_instances.router)
app.include_router(gateway_deployments.router)
app.include_router(gateway_policies.router)
# Internal gateway registration API (ADR-028 auto-registration)
app.include_router(gateway_internal.router)

# Telemetry ingest (CAB-1682 — gateway observability)
app.include_router(telemetry_router)
# Internal billing API for gateway budget enforcement (CAB-1457)
app.include_router(billing_internal.router)
# Internal gateway audit emit API (CAB-2227)
app.include_router(audit_internal.router)
# Billing CRUD API for tenant admins (CAB-1458)
app.include_router(billing.router)

# LLM Budget & Provider Config (CAB-1491)
app.include_router(llm_budget.router)

# LLM Usage & Cost Monitoring (CAB-1487)
app.include_router(llm_usage.router)

# Environments (ADR-040 — Born GitOps)
app.include_router(environments.router)

# Tenant CA — per-tenant CA keypair management (CAB-1787)
app.include_router(tenant_ca.router)

# Consumer Onboarding (CAB-1121)
app.include_router(consumers.router)
app.include_router(plans.router)

# Credential Mappings — per-consumer backend credential injection (CAB-1432)
app.include_router(credential_mappings.router)

# Quota Enforcement (CAB-1121 Phase 4)
app.include_router(quotas.router)

# Audit Trail (CAB-307)
app.include_router(audit.router)

# Backend APIs — SaaS self-service (CAB-1188)
app.include_router(backend_apis.router)
app.include_router(backend_apis.keys_router)

# Federation — enterprise MCP multi-account (CAB-1313)
app.include_router(federation.router)

# Skills — CSS cascade context injection for AI agents (CAB-1314)
app.include_router(skills.router)

# Execution Logs — Consumer execution view + error taxonomy (CAB-1318)
app.include_router(execution_logs.router)

# Diagnostics — Self-diagnostic engine with auto-RCA (CAB-1316)
app.include_router(diagnostics.router)

# Data Governance — Source-of-truth matrix + drift detection (CAB-1324)
app.include_router(data_governance.router)

# Security Posture Dashboard — score, findings, drift, compliance (CAB-1461)
app.include_router(security_posture.router)

# SCIM↔Gateway Reconciliation — drift detection + sync (CAB-1484)
app.include_router(reconciliation.router)

# OAuth Client DCR — SCIM→Roles protocol mapper + identity governance (CAB-1483)
app.include_router(oauth_clients_router)

# Self-service tenant signup (CAB-1315) — public, rate-limited
app.include_router(self_service.router)

# Docs Search — Algolia + llms.txt (CAB-1327)
if settings.DOCS_SEARCH_ENABLED:
    app.include_router(docs_search.router)

# Chat Agent — Anthropic integration (CAB-286)
if settings.CHAT_ENABLED:
    app.include_router(chat.router)

# Proxy Backends — internal API backend registry for STOA Gateway (CAB-1725)
app.include_router(proxy_backends.router)

# Public — Portal email capture (no auth)
app.include_router(access_requests.router)
# Admin — Access request management (cpi-admin)
app.include_router(access_requests.admin_router)


# Legacy health endpoint - redirect to new /health/live
@app.get("/health", include_in_schema=False)
async def health_legacy():
    """Legacy health endpoint for backward compatibility."""
    return {"status": "healthy", "version": settings.VERSION}


@app.get("/")
async def root():
    return {
        "name": "STOA Control-Plane API",
        "version": settings.VERSION,
        "docs": "/docs",
    }


@app.get("/metrics", include_in_schema=False)
async def metrics():
    """Prometheus metrics endpoint."""
    return get_metrics()


@app.get("/favicon.ico", include_in_schema=False)
@app.get("/favicon.svg", include_in_schema=False)
async def favicon():
    """Serve STOA favicon."""
    static_dir = os.path.join(os.path.dirname(__file__), "..", "static")
    favicon_path = os.path.join(static_dir, "favicon.svg")
    if os.path.exists(favicon_path):
        return FileResponse(favicon_path, media_type="image/svg+xml")
    return Response(status_code=204)
