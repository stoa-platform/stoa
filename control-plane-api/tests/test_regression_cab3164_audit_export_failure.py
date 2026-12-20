"""CAB-3164: distinguish unavailable audit exports from successful empty exports."""

import csv
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from src.routers.audit import settings


@pytest.mark.parametrize("export_format", ["csv", "json"])
def test_regression_cab3164_audit_export_returns_503_on_database_failure(
    client_as_cpi_admin: TestClient, mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, export_format: str
) -> None:
    monkeypatch.setattr(settings, "STOA_AUDIT_DEMO_FALLBACK", False)
    mock_db_session.execute.side_effect = OperationalError("SELECT ...", {}, OSError("private database error"))

    response = client_as_cpi_admin.get(f"/v1/audit/oasis/export/{export_format}")

    assert response.status_code == 503
    assert response.json() == {"detail": "Audit export is temporarily unavailable"}


@pytest.mark.parametrize("export_format", ["csv", "json"])
def test_audit_export_empty_success(
    client_as_cpi_admin: TestClient, mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, export_format: str
) -> None:
    monkeypatch.setattr(settings, "STOA_AUDIT_DEMO_FALLBACK", False)
    mock_db_session.execute.return_value.scalars.return_value.all.return_value = []

    response = client_as_cpi_admin.get(f"/v1/audit/oasis/export/{export_format}")

    assert response.status_code == 200
    if export_format == "csv":
        rows = csv.DictReader(response.text.splitlines())
        assert rows.fieldnames and "ID" in rows.fieldnames
        assert list(rows) == []
    else:
        assert response.json()["total_entries"] == 0
        assert response.json()["entries"] == []


@pytest.mark.parametrize("export_format", ["csv", "json"])
@pytest.mark.parametrize("db_failure", [True, False], ids=["unavailable", "empty"])
def test_audit_export_demo_fallback(
    client_as_cpi_admin: TestClient,
    mock_db_session: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    export_format: str,
    db_failure: bool,
) -> None:
    monkeypatch.setattr(settings, "STOA_AUDIT_DEMO_FALLBACK", True)
    if db_failure:
        mock_db_session.execute.side_effect = OperationalError("SELECT ...", {}, OSError("database unavailable"))
    else:
        mock_db_session.execute.return_value.scalars.return_value.all.return_value = []

    response = client_as_cpi_admin.get(f"/v1/audit/oasis/export/{export_format}")

    assert response.status_code == 200
    if export_format == "csv":
        assert next(csv.DictReader(response.text.splitlines()))["Tenant"] == "oasis"
    else:
        assert response.json()["entries"][0]["tenant_id"] == "oasis"
