"""CAB-3172: validate AI session status before creating a trace."""

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models.traces_db import TraceStatusDB

INGEST_BODY = {"trigger_source": "hegemon-backend", "api_name": "CAB-3172"}
INGEST_HEADER = "X-STOA-API-KEY"


@pytest.fixture
def ingest_client(app_with_cpi_admin: FastAPI) -> Iterator[tuple[TestClient, AsyncMock]]:
    service = AsyncMock()
    trace = MagicMock(id="trace-001", status=TraceStatusDB.SUCCESS)
    service.create.return_value = trace
    service.get.return_value = trace
    service.check_cost_alert.return_value = None
    fixture_header_value = f"fixture-{id(service)}"

    with (
        patch("src.routers.traces.TraceService", return_value=service),
        patch("src.routers.traces.HEGEMON_INGEST_KEY", fixture_header_value),
        TestClient(app_with_cpi_admin, headers={INGEST_HEADER: fixture_header_value}) as client,
    ):
        yield client, service


@pytest.mark.parametrize("status", ["failure", "error"])
def test_regression_cab3172_ingest_rejects_unknown_status(
    ingest_client: tuple[TestClient, AsyncMock], status: str
) -> None:
    client, service = ingest_client
    response = client.post("/v1/traces/ingest", json={**INGEST_BODY, "status": status})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "status"]
    service.create.assert_not_called()


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"status": "success"}, TraceStatusDB.SUCCESS),
        ({"status": "failed"}, TraceStatusDB.FAILED),
        ({}, TraceStatusDB.SUCCESS),
    ],
)
def test_regression_cab3172_ingest_accepts_valid_or_omitted_status(
    ingest_client: tuple[TestClient, AsyncMock], fields: dict[str, str], expected: TraceStatusDB
) -> None:
    client, service = ingest_client
    service.get.return_value.status = expected
    response = client.post("/v1/traces/ingest", json={**INGEST_BODY, **fields})

    assert response.status_code == 200
    service.create.assert_awaited_once()
    service.complete.assert_awaited_once()
    assert service.complete.await_args.args[1] == expected
