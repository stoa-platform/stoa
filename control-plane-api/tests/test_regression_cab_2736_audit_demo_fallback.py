"""Regression tests for audit demo fallback settings and exports."""

import csv
from collections.abc import Iterator
from io import StringIO
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.config import Settings


def test_regression_cab_2736_audit_demo_fallback_defaults_false_in_production():
    settings = Settings(ENVIRONMENT="production")

    assert settings.audit_demo_fallback_enabled is False


def test_regression_cab_2736_audit_demo_fallback_defaults_true_in_test():
    settings = Settings(ENVIRONMENT="test")

    assert settings.audit_demo_fallback_enabled is True


def test_regression_cab_2736_audit_demo_fallback_explicit_env_wins():
    settings = Settings(ENVIRONMENT="test", STOA_AUDIT_DEMO_FALLBACK=False)

    assert settings.audit_demo_fallback_enabled is False


@pytest.fixture
def export_client(
    app_with_cpi_admin: FastAPI, mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    mock_db_session.execute.return_value.scalars.return_value.all.return_value = []
    monkeypatch.setattr("src.routers.audit.settings.STOA_AUDIT_DEMO_FALLBACK", True)
    monkeypatch.setattr(
        "src.routers.audit._demo_audit_entries",
        [
            {"id": "other", "tenant_id": "ioi", "timestamp": "2026-01-02T12:00:00Z"},
            {"id": "early", "tenant_id": "oasis", "timestamp": "2026-01-01T12:00:00Z"},
            {"id": "late", "tenant_id": "oasis", "timestamp": "2026-01-03T12:00:00Z"},
            {"id": "first", "tenant_id": "oasis", "timestamp": "2026-01-02T12:00:00Z"},
            {"id": "second", "tenant_id": "oasis", "timestamp": "2026-01-02T10:00:00Z"},
        ],
    )
    with TestClient(app_with_cpi_admin) as client:
        yield client


@pytest.mark.parametrize("export_format", ["csv", "json"])
def test_regression_audit_demo_export_limits_after_filtering(export_client: TestClient, export_format: str) -> None:
    response = export_client.get(
        f"/v1/audit/oasis/export/{export_format}",
        params={"limit": 1, "start_date": "2026-01-02T00:00:00Z", "end_date": "2026-01-03T00:00:00Z"},
    )

    assert response.status_code == 200
    if export_format == "csv":
        rows = csv.DictReader(StringIO(response.text))
        assert [row["ID"] for row in rows] == ["first"]
    else:
        data = response.json()
        assert [entry["id"] for entry in data["entries"]] == ["first"]
        assert data["total_entries"] == 1


@pytest.mark.parametrize("export_format", ["csv", "json"])
def test_regression_audit_demo_export_disabled(
    export_client: TestClient, export_format: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("src.routers.audit.settings.STOA_AUDIT_DEMO_FALLBACK", False)
    response = export_client.get(f"/v1/audit/oasis/export/{export_format}", params={"limit": 1})

    assert response.status_code == 200
    if export_format == "csv":
        rows = csv.DictReader(StringIO(response.text))
        assert rows.fieldnames and "ID" in rows.fieldnames
        assert list(rows) == []
    else:
        data = response.json()
        assert data["entries"] == []
        assert data["total_entries"] == 0


@pytest.mark.parametrize("export_format", ["csv", "json"])
@pytest.mark.parametrize("limit", [0, 50001])
def test_regression_audit_demo_export_invalid_limit(export_client: TestClient, export_format: str, limit: int) -> None:
    response = export_client.get(f"/v1/audit/oasis/export/{export_format}", params={"limit": limit})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "limit"]


@pytest.mark.parametrize("export_format", ["csv", "json"])
def test_regression_audit_demo_export_naive_dates(export_client: TestClient, export_format: str) -> None:
    response = export_client.get(
        f"/v1/audit/oasis/export/{export_format}",
        params={"start_date": "2026-01-02T00:00:00", "end_date": "2026-01-03T00:00:00"},
    )

    assert response.status_code == 200
    if export_format == "csv":
        ids = [row["ID"] for row in csv.DictReader(StringIO(response.text))]
    else:
        ids = [entry["id"] for entry in response.json()["entries"]]
    assert ids == ["first", "second"]
