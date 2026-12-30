"""The caller of the telemetry ingest cannot choose an arbitrary index name."""

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.config import settings
from src.models.gateway_instance import GatewayType
from src.opensearch.log_writer import LogWriter
from src.services.telemetry_collector import TelemetryCollector

INGEST = "/internal/telemetry/ingest"


@pytest.fixture
def ingest(app, monkeypatch):
    """Post one entry and return the response with the entries handed to the writer."""
    monkeypatch.setattr(settings, "TELEMETRY_INTERNAL_API_KEY", SecretStr("telemetry-key"))
    client = TestClient(app)

    def post(**entry):
        with patch("src.services.telemetry_collector.log_writer.add", new=AsyncMock(return_value=True)) as add:
            body = {"entries": [{"gateway_type": "kong", **entry}]}
            response = client.post(INGEST, json=body, headers={"X-Internal-Api-Key": "telemetry-key"})
        return response, add.await_args.args[0] if add.await_args else None

    return post


def _index(entries: list[dict]) -> str:
    return json.loads(LogWriter._build_bulk_body(entries).splitlines()[0])["index"]["_index"]


@pytest.mark.parametrize("field", ["tenant_id", "gateway_type"])
@pytest.mark.parametrize("value", ["", "acme,other", "*", "../x", "a b", "ACME", "-acme", "_all", "a" * 64, "acme\n"])
def test_regression_cab3324_malformed_identifier_is_refused(ingest, field, value) -> None:
    response, written = ingest(**{field: value})
    assert response.status_code == 422
    assert written is None


@pytest.mark.parametrize("gateway_type", [kind.value for kind in GatewayType])
def test_regression_cab3324_known_gateway_types_are_accepted(ingest, gateway_type) -> None:
    response, written = ingest(gateway_type=gateway_type, tenant_id="acme-2", timestamp="2026-12-30T08:00:00+00:00")
    assert response.status_code == 200
    assert _index(written) == f"stoa-gw-{gateway_type}-acme-2-2026.12.30"


@pytest.mark.parametrize("entry", [{}, {"tenant_id": None}])
def test_regression_cab3324_missing_tenant_goes_to_the_platform_index(ingest, entry) -> None:
    response, written = ingest(**entry)
    assert response.status_code == 200
    assert _index(written).startswith("stoa-gw-kong-platform-")


def test_regression_cab3324_pulled_entry_without_tenant_goes_to_the_platform_index() -> None:
    assert TelemetryCollector._normalize({"gateway_type": "kong", "tenant_id": None})["tenant_id"] == "platform"
