"""
Tests for Certificate Validation Router (CAB-313)
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from tests.certificate_helpers import make_cert_pem

# Invalid PEM data
INVALID_PEM = """-----BEGIN CERTIFICATE-----
This is not valid base64 certificate data!
-----END CERTIFICATE-----"""

# Not a certificate
NOT_A_CERT = """Just some random text that is not a certificate"""


class TestCertificateRouter:
    """Test certificate validation endpoints."""

    def test_health_check(self, client: TestClient):
        """Test certificate service health check."""
        response = client.get("/v1/certificates/health")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "cryptography_available" in data

    def test_validate_invalid_pem(self, client: TestClient):
        """Test validation with invalid PEM data."""
        response = client.post(
            "/v1/certificates/validate",
            json={"pem_data": INVALID_PEM}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False
        assert len(data["errors"]) > 0
        assert data["certificate"] is None

    def test_validate_not_a_certificate(self, client: TestClient):
        """Test validation with non-certificate data."""
        response = client.post(
            "/v1/certificates/validate",
            json={"pem_data": NOT_A_CERT}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False
        assert len(data["errors"]) > 0

    def test_validate_empty_pem(self, client: TestClient):
        """Test validation with empty PEM data."""
        response = client.post(
            "/v1/certificates/validate",
            json={"pem_data": ""}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False

    def test_validate_missing_pem_field(self, client: TestClient):
        """Test validation with missing pem_data field."""
        response = client.post(
            "/v1/certificates/validate",
            json={}
        )
        assert response.status_code == 422  # Validation error


class TestCertificateUpload:
    """Test certificate file upload."""

    def test_upload_invalid_extension(self, client: TestClient):
        """Test upload with invalid file extension."""
        # Create a mock file with wrong extension
        response = client.post(
            "/v1/certificates/upload",
            files={"file": ("test.txt", b"test content", "text/plain")}
        )
        assert response.status_code == 400
        assert "Invalid file extension" in response.json()["detail"]

    def test_upload_pem_file(self, client: TestClient):
        """Test upload of PEM file."""
        response = client.post(
            "/v1/certificates/upload",
            files={"file": ("test.pem", INVALID_PEM.encode(), "application/x-pem-file")}
        )
        assert response.status_code == 200
        data = response.json()
        # File should be processed but certificate invalid
        assert "valid" in data

    def test_upload_crt_file(self, client: TestClient):
        """Test upload of CRT file."""
        response = client.post(
            "/v1/certificates/upload",
            files={"file": ("test.crt", INVALID_PEM.encode(), "application/x-x509-ca-cert")}
        )
        assert response.status_code == 200


class TestCertificateParsing:
    """Test certificate parsing logic."""

    def test_parse_valid_certificate(self, client: TestClient) -> None:
        """Test parsing a valid self-signed certificate."""
        now = datetime.now(UTC).replace(microsecond=0)
        valid_from = now - timedelta(minutes=1)
        valid_to = now + timedelta(days=1)
        pem_data = make_cert_pem(not_before=valid_from, not_after=valid_to)

        response = client.post("/v1/certificates/validate", json={"pem_data": pem_data})

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is True, data["errors"]
        certificate = data["certificate"]
        assert certificate is not None
        assert certificate["subject"] == "commonName=test.example.com"
        assert datetime.fromisoformat(certificate["valid_from"]) == valid_from
        assert datetime.fromisoformat(certificate["valid_to"]) == valid_to

    def test_response_structure(self, client: TestClient):
        """Test that response has correct structure."""
        response = client.post(
            "/v1/certificates/validate",
            json={"pem_data": INVALID_PEM}
        )
        assert response.status_code == 200
        data = response.json()

        # Check required fields
        assert "valid" in data
        assert "certificate" in data
        assert "errors" in data
        assert "warnings" in data
        assert isinstance(data["errors"], list)
        assert isinstance(data["warnings"], list)


# Fixtures
@pytest.fixture
def client():
    """Create test client."""
    from src.main import app
    with TestClient(app) as c:
        yield c
