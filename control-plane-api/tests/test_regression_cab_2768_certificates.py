"""Regression tests for certificate endpoint access and request limits (CAB-2768)."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from httpx import AsyncClient

from src.auth import get_current_user

MAX_BYTES = 1024 * 1024


@pytest.mark.parametrize("endpoint", ["validate", "upload"])
def test_regression_cab_2768_requires_authentication(client: TestClient, endpoint: str) -> None:
    if endpoint == "validate":
        response = client.post("/v1/certificates/validate", json={"pem_data": "pem"})
    else:
        response = client.post("/v1/certificates/upload", files={"file": ("cert.pem", b"pem")})
    assert response.status_code == 401


@pytest.mark.usefixtures("app_with_viewer")
async def test_regression_cab_2768_bounds_entire_json_body(async_client: AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        # Each chunk fits on its own. Count even fields ignored by the model.
        yield b'{"pem_data":"pem","extra":"'
        yield b"x" * MAX_BYTES
        pytest.fail("The server kept reading after the JSON limit was exceeded")

    response = await async_client.post(
        "/v1/certificates/validate", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert "content-length" not in response.request.headers
    assert response.status_code == 413


@pytest.mark.parametrize(("size", "expected"), [(MAX_BYTES, 200), (MAX_BYTES + 1, 413)])
def test_regression_cab_2768_upload_size(client_as_viewer: TestClient, size: int, expected: int) -> None:
    response = client_as_viewer.post("/v1/certificates/upload", files={"file": ("cert.pem", b"x" * size)})
    assert response.status_code == expected


def test_regression_cab_2768_bounds_multipart_body(client_as_viewer: TestClient) -> None:
    response = client_as_viewer.post(
        "/v1/certificates/upload", files={"file": ("cert.pem", b"pem"), "extra": ("other.pem", b"x" * (2 * MAX_BYTES))}
    )
    assert response.status_code == 413


def test_regression_cab_2768_subscription_rate_limit(app_with_viewer: FastAPI) -> None:
    # Give this session a dedicated bucket, independent of other tests.
    async def session(request: Request) -> None:
        request.state.user = {"sub": "certificate-rate-test"}

    app_with_viewer.dependency_overrides[get_current_user] = session
    with TestClient(app_with_viewer) as client:
        for path, data in [
            ("validate", {"json": {"pem_data": "pem"}}),
            ("upload", {"files": {"file": ("cert.pem", b"pem")}}),
        ]:
            for _ in range(30):
                assert client.post(f"/v1/certificates/{path}", **data).status_code == 200
            assert client.post(f"/v1/certificates/{path}", **data).status_code == 429
