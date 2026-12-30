# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""The tool search belongs to a signed-in user and stays within their tenant."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth.dependencies import User, get_current_user
from src.opensearch import search_router
from src.opensearch.search_router import get_opensearch
from tests import test_regression_snapshot_tenant as recorder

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
REPOSITORY = Path(__file__).resolve().parents[2]
recorded, storage = recorder.client, recorder.storage


@pytest.fixture
def backend():
    """An OpenSearch client, handed out by a dependency that records its calls."""
    client = AsyncMock()
    client.search.return_value = ANSWER
    return AsyncMock(return_value=client)


def _client(backend, user: User | None = None) -> TestClient:
    async def open_backend():
        return await backend()

    app = FastAPI()
    app.include_router(search_router, prefix="/v1/search")
    app.dependency_overrides[get_opensearch] = open_backend
    if user:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _get(client: TestClient, route: str, **kwargs):
    return client.get(f"/v1/search{route}", **kwargs)


def _user(tenant: str | None, role: str) -> User:
    return User(id="u1", email="u1@example.com", username="u1", roles=[role], tenant_id=tenant)


@pytest.mark.parametrize("route", ROUTES)
def test_regression_search_refuses_anonymous_callers(backend, route):
    assert _get(_client(backend), route).status_code == 401
    backend.assert_not_called()


@pytest.mark.parametrize("route", ROUTES)
def test_regression_search_refuses_an_invalid_token(backend, route):
    with patch("src.auth.dependencies.get_keycloak_public_key", AsyncMock(return_value="unused")) as key:
        answer = _get(_client(backend), route, headers={"Authorization": "Bearer not-a-token"})
    key.assert_awaited_once()
    assert answer.status_code == 401
    backend.assert_not_called()


@pytest.mark.parametrize("route", ROUTES)
def test_regression_search_refusal_does_not_need_the_backend(route):
    """The API may start without OpenSearch: a refusal must stay a refusal."""
    broken = AsyncMock(side_effect=RuntimeError("OpenSearch not initialized"))
    assert _get(_client(broken), route).status_code == 401
    assert _get(_client(broken, _user(None, "cpi-admin")), route).status_code == 403
    broken.assert_not_called()


@pytest.mark.parametrize("route", ROUTES)
def test_regression_search_uses_the_tenant_of_the_token(backend, route):
    client = _client(backend, _user("acme", "tenant-admin"))
    separator = "&" if "?" in route else "?"
    answer = _get(client, f"{route}{separator}tenant_id=other", headers={"X-Tenant-ID": "other"})
    assert answer.status_code == 200
    body = backend.return_value.search.call_args.kwargs["body"]
    own_or_public = {
        "should": [{"term": {"tenant_id": "acme"}}, {"term": {"visibility": "public"}}],
        "minimum_should_match": 1,
    }
    if "suggest" in route:
        assert body["suggest"]["tool-suggest"]["completion"]["contexts"] == {"tenant": ["acme", "public"]}
    elif "facets" in route:
        assert body["query"]["bool"] == own_or_public
    elif "analytics" in route:
        assert body["query"]["bool"]["filter"][0] == {"term": {"tenant_id": "acme"}}
    else:
        assert body["query"]["bool"]["filter"] == [{"bool": own_or_public}]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("tenant", [None, ""])
def test_regression_search_refuses_a_user_without_tenant(backend, route, tenant):
    assert _get(_client(backend, _user(tenant, "cpi-admin")), route).status_code == 403
    backend.assert_not_called()


async def test_regression_search_results_stay_out_of_snapshots(recorded, storage, backend):
    """A slow search is recorded for its tenant alone, without the private tools it returned."""

    async def slow_search(**_kwargs):
        await asyncio.sleep(0.25)
        source = {"id": "t1", "name": "private-tool", "tenant_id": "acme", "visibility": "private"}
        return {**ANSWER, "hits": {"hits": [{"_id": "t1", "_score": 1.0, "_source": source}], "total": {"value": 1}}}

    async def open_backend():
        return await backend()

    backend.return_value.search.side_effect = slow_search
    app = recorded._transport.app
    app.include_router(search_router, prefix="/v1/search")
    app.dependency_overrides[get_opensearch] = open_backend
    headers = {**recorder._headers(tenant_id="acme"), "X-Tenant-ID": "other"}
    answer = await recorded.get("/v1/search/search/tools?q=private-tool", headers=headers)
    assert answer.status_code == 200
    assert "private-tool" in answer.text
    snapshot = await recorder._saved(storage)
    assert (snapshot.tenant_id, snapshot.response.status) == ("acme", 200)
    assert "private-tool" not in snapshot.model_dump_json()


@pytest.mark.parametrize(
    ("role", "status"), [("viewer", 403), ("devops", 403), ("tenant-admin", 200), ("cpi-admin", 200)]
)
def test_regression_search_analytics_is_for_admins(backend, role, status):
    assert _get(_client(backend, _user("acme", role)), "/search/analytics").status_code == status
    assert backend.called is (status == 200)


@pytest.mark.parametrize("copy", ["control-plane-api/openapi-snapshot.json", "apis/control-plane-api/openapi.json"])
def test_regression_search_contract_declares_the_token(copy):
    paths = json.loads((REPOSITORY / copy).read_text(encoding="utf-8"))["paths"]
    for route in ROUTES:
        operation = paths[f"/v1/search{route.partition('?')[0]}"]["get"]
        assert operation.get("security") == [{"HTTPBearer": []}], route
