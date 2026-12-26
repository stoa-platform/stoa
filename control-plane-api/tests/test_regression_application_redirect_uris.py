# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Where a login may send the user of a Portal application back: a web address or a native application."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.routers.portal_applications import ApplicationCreateRequest, ApplicationUpdateRequest

WEB = "https://app.example.com/callback"


@pytest.mark.parametrize(
    "uri",
    [
        "javascript:alert(1)",
        " JavaScript:alert(1)",
        "java\nscript:alert(1)",
        "data:text/html,hello",
        "vbscript:msgbox(1)",
        "file:///tmp/callback.html",
        "https://",
        "//app.example.com/callback",
        "/callback",
        "*",
        "",
    ],
)
def test_regression_application_refuses_an_unsafe_redirect_uri(app_with_tenant_admin, uri: str) -> None:
    client = TestClient(app_with_tenant_admin)
    redirect_uris = [WEB, uri]
    created = client.post(
        "/v1/applications", json={"name": "shop", "display_name": "Shop", "redirect_uris": redirect_uris}
    )
    updated = client.patch(f"/v1/applications/{uuid4()}", json={"redirect_uris": redirect_uris})

    for response in (created, updated):
        assert response.status_code == 422
        assert [error["loc"] for error in response.json()["detail"]] == [["body", "redirect_uris", 1]]


@pytest.mark.parametrize(
    "uri",
    [
        WEB,
        "https://app.example.com/*",
        "http://localhost:3000/callback",
        "http://[::1]:8080/",
        "com.example.app:/callback",
        "myapp://callback",
    ],
)
def test_regression_application_keeps_web_and_native_redirect_uris(uri: str) -> None:
    created = ApplicationCreateRequest(name="shop", display_name="Shop", redirect_uris=[uri])
    assert created.redirect_uris == ApplicationUpdateRequest(redirect_uris=[uri]).redirect_uris == [uri]
