# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Role and tenant rules of the deployment result and documentation reindex routes."""

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth import User, get_current_user
from src.routers.docs_search import settings
from src.routers.events import kafka_service
from src.services.docs_embedding_service import DocsEmbeddingService, get_docs_embedding_service

RESULT = "/v1/events/deployment-result"
REINDEX = "/v1/docs/admin/reindex"


@pytest.fixture
def publish() -> Iterator[AsyncMock]:
    with (
        patch.object(kafka_service, "_producer", MagicMock()),
        patch.object(kafka_service, "publish", new=AsyncMock()) as mock,
    ):
        yield mock


@pytest.fixture
def reindex(app: FastAPI) -> Iterator[AsyncMock]:
    stats = MagicMock(total_entries=1, total_chunks=1, indexed=1, errors=0, error_details=[])
    service = MagicMock(spec=DocsEmbeddingService, reindex=AsyncMock(return_value=stats))
    app.dependency_overrides[get_docs_embedding_service] = lambda: service
    with patch.object(settings, "DOCS_REINDEX_ENABLED", True):
        yield service.reindex
    app.dependency_overrides.clear()


def _post(app: FastAPI, path: str, role: str | None, tenant_id: str | None = "acme", target: str = "acme") -> int:
    if role:
        user = User(id="u1", email="u1@example.com", username="u1", roles=[role], tenant_id=tenant_id)
        app.dependency_overrides[get_current_user] = lambda: user
    try:
        body = {"api_name": "pets", "tenant_id": target, "status": "success"} if path == RESULT else None
        return TestClient(app).post(path, json=body).status_code
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize(
    ("role", "tenant_id", "target", "status"),
    [
        (None, None, "acme", 401),
        ("viewer", "acme", "acme", 403),
        ("devops", "globex", "acme", 403),
        ("tenant-admin", "globex", "acme", 403),
        ("tenant-admin", None, "acme", 403),
        ("cpi-admin", None, " ", 403),
        ("devops", "acme", "acme", 200),
        ("tenant-admin", "acme", "acme", 200),
        ("cpi-admin", None, "acme", 200),
    ],
)
def test_regression_deployment_result_access(app, publish, role, tenant_id, target, status) -> None:
    assert _post(app, RESULT, role, tenant_id, target) == status
    assert publish.called is (status == 200)


@pytest.mark.parametrize(
    ("role", "status"),
    [(None, 401), ("viewer", 403), ("devops", 403), ("tenant-admin", 403), ("cpi-admin", 200)],
)
def test_regression_reindex_access(app, reindex, role, status) -> None:
    assert _post(app, REINDEX, role) == status
    assert reindex.called is (status == 200)
