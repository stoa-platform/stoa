# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The tool search belongs to a signed-in user and stays within their tenant."""

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth.dependencies import User, get_current_user
from src.opensearch import search_router
from src.opensearch.search_router import get_opensearch

ROUTES = ["/search/tools?q=a", "/search/tools/suggest?q=a", "/search/tools/facets", "/search/analytics"]
ANSWER = {
    "hits": {"hits": [], "total": {"value": 0}},
    "took": 1,
    "suggest": {"tool-suggest": [{"options": []}]},
    "aggregations": {
        **{name: {"buckets": []} for name in ("categories", "tags", "visibility", "top_tools", "calls_over_time")},
        "total_calls": {"value": 0},
    },
}


@pytest.fixture
def backend():
    client = AsyncMock()
    client.search.return_value = ANSWER
    return client


def _client(backend, user: User | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(search_router)
    app.dependency_overrides[get_opensearch] = lambda: backend
    if user:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _user(tenant: str | None, role: str) -> User:
    return User(id="u1", email="u1@example.com", username="u1", roles=[role], tenant_id=tenant)


@pytest.mark.parametrize("route", ROUTES)
def test_regression_search_refuses_anonymous_callers(backend, route):
    assert _client(backend).get(route).status_code == 401
    backend.search.assert_not_called()


@pytest.mark.parametrize("route", ROUTES)
def test_regression_search_uses_the_tenant_of_the_token(backend, route):
    assert _client(backend, _user("acme", "tenant-admin")).get(route).status_code == 200
    body = str(backend.search.call_args.kwargs["body"])
    assert "acme" in body
    assert "default" not in body


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("tenant", [None, ""])
def test_regression_search_refuses_a_token_without_tenant(backend, route, tenant):
    assert _client(backend, _user(tenant, "cpi-admin")).get(route).status_code == 403
    backend.search.assert_not_called()


@pytest.mark.parametrize(
    ("role", "status"), [("viewer", 403), ("devops", 403), ("tenant-admin", 200), ("cpi-admin", 200)]
)
def test_regression_search_analytics_is_for_admins(backend, role, status):
    assert _client(backend, _user("acme", role)).get("/search/analytics").status_code == status
    assert backend.search.called is (status == 200)
