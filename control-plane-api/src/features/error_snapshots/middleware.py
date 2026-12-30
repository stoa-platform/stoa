"""FastAPI middleware for automatic error snapshot capture.

CAB-397: Intercepts HTTP responses and captures snapshots on errors.
Designed to be non-blocking and failure-tolerant.
"""

import asyncio
import logging
import re
import time
from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ...tenant_id import UNATTRIBUTED_TENANT_ID
from .models import SnapshotTrigger
from .service import SnapshotService

logger = logging.getLogger(__name__)


def _authenticated_tenant(scope: Scope) -> str:
    """Return the tenant that authentication stored for this request.

    A snapshot holds request and response bodies, so a client header must not
    choose its owner. Without a verified tenant, no tenant owns the snapshot.
    Nor does the tenant of a platform administrator, who may act on any other.
    """
    user = scope.get("state", {}).get("user")
    if not isinstance(user, dict) or "cpi-admin" in user.get("roles", []):
        return UNATTRIBUTED_TENANT_ID
    return user.get("tenant_id") or UNATTRIBUTED_TENANT_ID


# Also behind a path prefix, but not for a tenant that is named chat.
_CONVERSATION = re.compile(r"/tenants/[^/]+/chat(?:/|$)", re.IGNORECASE)


def _recordable(
    request: Request, status: int, headers: dict[str, str], sent: bytes, received: bytes
) -> tuple[bool, Request, dict[str, str], bytes, bytes]:
    """Return whether contents are withheld, then the request, response headers and both bodies to record.

    A slow success explains nothing with its contents, and may return more than the
    tenant's administrators can see. A conversation belongs to its author alone. Both
    keep the method, path, status and duration only, not even the caller's trace ID.
    """
    if status >= 400 and not _CONVERSATION.search(request.url.path):
        return False, request, headers, sent, received
    return True, Request({**request.scope, "headers": [], "query_string": b"", "client": None}), {}, b"", b""


class ErrorSnapshotMiddleware:
    """ASGI middleware for automatic error snapshot capture.

    Features:
    - Captures request/response on 4xx/5xx errors (configurable)
    - Non-blocking async capture via background tasks
    - Path exclusion for health checks, metrics, etc.
    - Failure-tolerant (never crashes the main app)
    - Files each snapshot under the authenticated tenant
    """

    def __init__(self, app: ASGIApp, service: SnapshotService):
        self.app = app
        self.service = service
        self.settings = service.settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Skip excluded paths
        path = scope.get("path", "")
        if self._should_skip_path(path):
            await self.app(scope, receive, send)
            return

        # Capture request body (need to buffer it)
        request_body_chunks: list[bytes] = []
        request_complete = False

        async def receive_wrapper() -> Message:
            nonlocal request_complete
            message = await receive()

            if message["type"] == "http.request":
                body = message.get("body", b"")
                if body and sum(len(c) for c in request_body_chunks) < self.settings.max_body_size:
                    request_body_chunks.append(body)

                if not message.get("more_body", False):
                    request_complete = True

            return message

        # Track response
        response_status = 200
        response_started = False
        response_headers: dict[str, str] = {}
        response_body_chunks: list[bytes] = []
        start_time = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal response_status, response_headers, response_started

            if message["type"] == "http.response.start":
                response_status = message["status"]
                # Parse headers from list of tuples
                headers = message.get("headers", [])
                response_headers = {
                    k.decode("latin-1") if isinstance(k, bytes) else k:
                    v.decode("latin-1") if isinstance(v, bytes) else v
                    for k, v in headers
                }

            elif message["type"] == "http.response.body":
                body = message.get("body", b"")
                if body and sum(len(c) for c in response_body_chunks) < self.settings.max_body_size:
                    response_body_chunks.append(body)

            await send(message)
            response_started = True  # Not before: a failed send delivered nothing.

        try:
            await self.app(scope, receive_wrapper, send_wrapper)
        except Exception as e:
            # Re-raise but still try to capture
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            await self._safe_capture(
                scope=scope,
                request_body=b"".join(request_body_chunks),
                # A background task may fail after a success: the caller did get that success.
                response_status=response_status if response_started else 500,
                response_headers={},
                response_body=type(e).__name__.encode(),  # The caller gets a generic answer. So does the tenant.
                duration_ms=duration_ms,
            )
            raise
        else:
            # Check if we should capture
            duration_ms = int((time.perf_counter() - start_time) * 1000)

            if self._should_capture(response_status, duration_ms):
                # Capture in background to not block response
                if self.settings.async_capture:
                    asyncio.create_task(
                        self._safe_capture(
                            scope=scope,
                            request_body=b"".join(request_body_chunks),
                            response_status=response_status,
                            response_headers=response_headers,
                            response_body=b"".join(response_body_chunks),
                            duration_ms=duration_ms,
                        )
                    )
                else:
                    await self._safe_capture(
                        scope=scope,
                        request_body=b"".join(request_body_chunks),
                        response_status=response_status,
                        response_headers=response_headers,
                        response_body=b"".join(response_body_chunks),
                        duration_ms=duration_ms,
                    )

    def _should_skip_path(self, path: str) -> bool:
        """Check if path should be excluded from capture."""
        return any(path.startswith(excluded) for excluded in self.settings.exclude_paths_list)

    def _should_capture(self, status: int, duration_ms: int) -> bool:
        """Determine if snapshot should be captured based on config."""
        # Check for timeout
        if duration_ms >= self.settings.timeout_threshold_ms:
            return self.settings.capture_on_timeout

        # Check for 4xx errors
        if 400 <= status < 500:
            return self.settings.capture_on_4xx

        # Check for 5xx errors
        if status >= 500:
            return self.settings.capture_on_5xx

        return False

    def _determine_trigger(self, status: int, duration_ms: int) -> SnapshotTrigger:
        """Determine what triggered the capture."""
        if duration_ms >= self.settings.timeout_threshold_ms:
            return SnapshotTrigger.TIMEOUT
        if status >= 500:
            return SnapshotTrigger.ERROR_5XX
        if 400 <= status < 500:
            return SnapshotTrigger.ERROR_4XX
        return SnapshotTrigger.MANUAL

    def _extract_trace_id(self, scope: Scope) -> str | None:
        """Extract trace ID from request headers."""
        headers = dict(scope.get("headers", []))

        # Common trace ID headers
        for header_name in [
            b"x-trace-id",
            b"x-request-id",
            b"traceparent",
            b"x-correlation-id",
        ]:
            value = headers.get(header_name)
            if value:
                return value.decode("utf-8")

        return None

    async def _safe_capture(
        self,
        scope: Scope,
        request_body: bytes,
        response_status: int,
        response_headers: dict[str, str],
        response_body: bytes,
        duration_ms: int,
    ) -> None:
        """Capture snapshot with error handling.

        Never raises exceptions - logs warnings on failure.
        """
        try:
            # Build a minimal Request object for the service
            withheld, request, response_headers, request_body, response_body = _recordable(
                Request(scope), response_status, response_headers, request_body, response_body
            )

            trace_id = self._extract_trace_id(request.scope)
            trigger = self._determine_trigger(response_status, duration_ms)

            await self.service.capture_error(
                request=request,
                response_status=response_status,
                response_headers=response_headers,
                request_body=request_body,
                response_body=response_body,
                duration_ms=duration_ms,
                tenant_id=_authenticated_tenant(scope),
                trigger=trigger,
                trace_id=trace_id,
                withheld=withheld,
            )

        except Exception as e:
            # Log but never crash
            logger.warning(
                f"snapshot_capture_failed: {e} path={scope.get('path')} status={response_status}"
            )


class SimpleErrorSnapshotMiddleware(BaseHTTPMiddleware):
    """Simpler middleware using Starlette's BaseHTTPMiddleware.

    Alternative implementation that's easier to understand
    but may have slightly different behavior for streaming responses.
    """

    def __init__(self, app: ASGIApp, service: SnapshotService):
        super().__init__(app)
        self.service = service
        self.settings = service.settings

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Skip excluded paths
        if any(
            request.url.path.startswith(p) for p in self.settings.exclude_paths_list
        ):
            return await call_next(request)

        start_time = time.perf_counter()

        # Read request body
        request_body = await request.body()

        try:
            response = await call_next(request)
        except Exception as e:
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            await self._safe_capture(
                request=request,
                request_body=request_body,
                response_status=500,
                response_headers={},
                response_body=type(e).__name__.encode(),
                duration_ms=duration_ms,
            )
            raise

        duration_ms = int((time.perf_counter() - start_time) * 1000)

        # Check if should capture
        if self._should_capture(response.status_code, duration_ms):
            # Read response body (requires consuming the streaming response)
            response_body = b""
            async for chunk in response.body_iterator:
                response_body += chunk

            # Recreate response with body
            response = Response(
                content=response_body,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.media_type,
            )

            if self.settings.async_capture:
                asyncio.create_task(
                    self._safe_capture(
                        request=request,
                        request_body=request_body,
                        response_status=response.status_code,
                        response_headers=dict(response.headers),
                        response_body=response_body,
                        duration_ms=duration_ms,
                    )
                )
            else:
                await self._safe_capture(
                    request=request,
                    request_body=request_body,
                    response_status=response.status_code,
                    response_headers=dict(response.headers),
                    response_body=response_body,
                    duration_ms=duration_ms,
                )

        return response

    def _should_capture(self, status: int, duration_ms: int) -> bool:
        if duration_ms >= self.settings.timeout_threshold_ms:
            return self.settings.capture_on_timeout
        if 400 <= status < 500:
            return self.settings.capture_on_4xx
        if status >= 500:
            return self.settings.capture_on_5xx
        return False

    def _determine_trigger(self, status: int, duration_ms: int) -> SnapshotTrigger:
        if duration_ms >= self.settings.timeout_threshold_ms:
            return SnapshotTrigger.TIMEOUT
        if status >= 500:
            return SnapshotTrigger.ERROR_5XX
        if 400 <= status < 500:
            return SnapshotTrigger.ERROR_4XX
        return SnapshotTrigger.MANUAL

    async def _safe_capture(
        self,
        request: Request,
        request_body: bytes,
        response_status: int,
        response_headers: dict[str, str],
        response_body: bytes,
        duration_ms: int,
    ) -> None:
        try:
            withheld, request, response_headers, request_body, response_body = _recordable(
                request, response_status, response_headers, request_body, response_body
            )
            trace_id = (
                request.headers.get("x-trace-id")
                or request.headers.get("x-request-id")
            )

            trigger = self._determine_trigger(response_status, duration_ms)

            await self.service.capture_error(
                request=request,
                response_status=response_status,
                response_headers=response_headers,
                request_body=request_body,
                response_body=response_body,
                duration_ms=duration_ms,
                tenant_id=_authenticated_tenant(request.scope),
                trigger=trigger,
                trace_id=trace_id,
                withheld=withheld,
            )
        except Exception as e:
            logger.warning(
                f"snapshot_capture_failed: {e} path={request.url.path} status={response_status}"
            )
