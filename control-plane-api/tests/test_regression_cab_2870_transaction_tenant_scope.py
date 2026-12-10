# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from collections.abc import AsyncIterator
from functools import partial
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from src.auth import User
from src.routers import monitoring
from src.services import tempo_service
from src.services.monitoring_service import MonitoringService

TRANSACTIONS = "/v1/monitoring/transactions"
TENANT_FIELD = "resource.attributes.tenant@id"
NOT_FOUND = {"detail": "Transaction not found"}


@pytest.fixture
def user() -> User:
    return User(id="test", email="test@example.test", username="test", roles=["viewer"], tenant_id="acme")


@pytest.fixture
def opensearch(monkeypatch: pytest.MonkeyPatch) -> list[list[dict]]:
    queries: list[list[dict]] = []
    documents = [
        {"traceId": trace, "spanId": span, TENANT_FIELD: tenant, "name": span}
        for trace, span, tenant in (
            ("trace-acme", "span-acme", "acme"),
            ("trace-acme", "span-other-tenant", "globex"),
            ("trace-globex", "span-globex", "globex"),
        )
    ]

    async def search(*, index: str, body: dict) -> dict:
        assert index == "otel-v1-apm-span-*"
        query = body["query"]
        filters = query["bool"]["filter"] if "bool" in query else [query]
        queries.append(filters)
        terms = {key: value for clause in filters for key, value in clause["term"].items()}
        hits = [{"_source": doc} for doc in documents if all(doc.get(key) == value for key, value in terms.items())]
        return {"hits": {"hits": hits[: body["size"]]}}

    service = MonitoringService(SimpleNamespace(search=search))
    monkeypatch.setattr(monitoring.settings, "OPENSEARCH_TRACES_ENABLED", True)
    monkeypatch.setattr(monitoring, "_get_monitoring_service", lambda: service)
    return queries


def _attribute(key: str, tenant: str) -> dict:
    return {"key": key, "value": {"stringValue": tenant}}


@pytest.fixture
def tempo(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, dict], list[str]]:
    responses: dict[str, dict] = {}
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith("/api/traces/")
        trace_id = request.url.path.rsplit("/", 1)[-1]
        requests.append(trace_id)
        if trace_id in responses:
            return httpx.Response(200, json=responses[trace_id])
        return httpx.Response(404)

    monkeypatch.setattr(tempo_service, "_cb_failures", 0)
    monkeypatch.setattr(tempo_service, "_cb_open_since", 0.0)
    monkeypatch.setattr(tempo_service.settings, "TEMPO_ENABLED", True)
    monkeypatch.setattr(tempo_service.settings, "TEMPO_INTERNAL_URL", "http://tempo.test")
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
    monkeypatch.setattr(tempo_service, "httpx", SimpleNamespace(AsyncClient=client))
    return responses, requests


@pytest.fixture
async def client(
    user: User, opensearch: list[list[dict]], tempo: tuple[dict, list[str]]
) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(monitoring.router)
    app.dependency_overrides[monitoring.get_current_user] = lambda: user
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client


def _trace(resource_attributes: list[dict], span_attributes: list[dict]) -> dict:
    span = {"name": "gateway", "attributes": span_attributes, "startTimeUnixNano": "1", "endTimeUnixNano": "1000001"}
    return {
        "batches": [
            {
                "resource": {"attributes": resource_attributes},
                "scopeSpans": [{"spans": [span]}],
            }
        ]
    }


@pytest.mark.parametrize("suffix", ["/trace-acme", "", "/stats"])
async def test_missing_tenant_rejected_before_backend(
    client: httpx.AsyncClient, user: User, tempo: tuple[dict, list[str]], monkeypatch: pytest.MonkeyPatch, suffix: str
) -> None:
    user.tenant_id = None
    lookups = []
    monkeypatch.setattr(monitoring, "_get_monitoring_service", lambda: lookups.append("opensearch"))

    response = await client.get(f"{TRANSACTIONS}{suffix}")

    assert response.status_code == 403
    assert not lookups and not tempo[1]


@pytest.mark.parametrize("foreign_id", ["trace-globex", "span-globex", "span-other-tenant"])
async def test_foreign_ids_match_unknown_id(client: httpx.AsyncClient, foreign_id: str) -> None:
    unknown = await client.get(f"{TRANSACTIONS}/unknown")
    foreign = await client.get(f"{TRANSACTIONS}/{foreign_id}")

    assert (foreign.status_code, foreign.json()) == (unknown.status_code, unknown.json()) == (404, NOT_FOUND)


@pytest.mark.parametrize(
    ("resource", "span", "expected"),
    [
        ([("tenant.id", "acme")], [], 200),
        ([("stoa.tenant_id", "acme")], [], 200),
        ([], [("tenant.id", "acme")], 200),
        ([], [("stoa.tenant_id", "acme")], 200),
        ([("tenant.id", "globex")], [], 404),
        ([], [("stoa.tenant_id", "globex")], 404),
        ([("tenant.id", "acme")], [("stoa.tenant_id", "globex")], 404),
        ([], [], 404),
    ],
)
async def test_tempo_fallback_requires_tenant_after_scoped_miss(
    client: httpx.AsyncClient,
    tempo: tuple[dict, list[str]],
    opensearch: list[list[dict]],
    resource: list[tuple[str, str]],
    span: list[tuple[str, str]],
    expected: int,
) -> None:
    responses, requests = tempo
    responses["tempo-trace"] = _trace([_attribute(*attr) for attr in resource], [_attribute(*attr) for attr in span])

    response = await client.get(f"{TRANSACTIONS}/tempo-trace")

    assert response.status_code == expected
    if expected == 200:
        assert response.json()["source"] == "tempo"
    else:
        assert response.json() == NOT_FOUND
    assert requests == ["tempo-trace"]
    assert len(opensearch) == 2
    assert all({"term": {TENANT_FIELD: "acme"}} in query for query in opensearch)


async def test_span_resolution_keeps_tenant_on_both_queries(
    client: httpx.AsyncClient, opensearch: list[list[dict]], tempo: tuple[dict, list[str]]
) -> None:
    response = await client.get(f"{TRANSACTIONS}/span-acme")

    assert response.status_code == 200
    result = response.json()
    assert (result["source"], result["trace_id"]) == ("opensearch", "trace-acme")
    assert [span["name"] for span in result["spans"]] == ["span-acme"]
    for query, term in zip(
        opensearch, [{"traceId": "span-acme"}, {"spanId": "span-acme"}, {"traceId": "trace-acme"}], strict=True
    ):
        assert {"term": term} in query
        assert {"term": {TENANT_FIELD: "acme"}} in query
    assert not tempo[1]


async def test_cpi_admin_without_tenant_uses_unscoped_sources(
    client: httpx.AsyncClient, user: User, opensearch: list[list[dict]], tempo: tuple[dict, list[str]]
) -> None:
    user.roles = ["cpi-admin"]
    user.tenant_id = None
    responses, requests = tempo
    responses["trace-globex"] = responses["tempo-trace"] = _trace([], [])

    for trace_id, source in (("trace-globex", "opensearch"), ("tempo-trace", "tempo"), ("unknown", "none")):
        response = await client.get(f"{TRANSACTIONS}/{trace_id}")
        assert response.status_code == 200
        assert response.json()["source"] == source

    assert requests == ["tempo-trace", "unknown"]
    assert all(TENANT_FIELD not in clause["term"] for query in opensearch for clause in query)
