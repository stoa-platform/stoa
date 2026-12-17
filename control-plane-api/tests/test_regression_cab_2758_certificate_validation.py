"""Regression coverage for validating self-signed certificates (CAB-2758)."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from tests.certificate_helpers import make_cert_pem


def test_regression_cab_2758_validate_self_signed_certificate(client_as_viewer: TestClient) -> None:
    now = datetime.now(UTC)
    common_name = "client.example.com"
    pem_data = make_cert_pem(
        not_before=now - timedelta(minutes=1),
        not_after=now + timedelta(hours=1),
        common_name=common_name,
    )

    response = client_as_viewer.post("/v1/certificates/validate", json={"pem_data": pem_data})

    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True, data["errors"]
    certificate = data["certificate"]
    assert certificate is not None
    assert certificate["subject"] == f"commonName={common_name}"
    assert certificate["issuer"] == certificate["subject"]
