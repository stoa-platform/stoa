# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Error responses never carry the submitted values or the text of an unexpected exception."""

import ast
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROUTERS = sorted((Path(__file__).parent.parent / "src" / "routers").glob("*.py"))
MARKER = "submitted-value-marker"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/v1/tenants/acme/llm/providers", {"api_key": MARKER}),
        ("POST", "/v1/tenants/acme/webhooks", {"secret": MARKER}),
        ("POST", "/v1/consumers/acme", {"email": MARKER}),
        ("GET", f"/v1/consumers/acme/{MARKER}", None),
    ],
)
def test_regression_validation_error_has_no_input(app_with_tenant_admin: FastAPI, method, path, body) -> None:
    response = TestClient(app_with_tenant_admin).request(method, path, json=body)
    assert response.status_code == 422
    assert MARKER not in response.text
    assert all(set(error) == {"loc", "msg", "type"} for error in response.json()["detail"])


def test_regression_unexpected_error_text_stays_in_the_logs(app_with_tenant_admin: FastAPI, caplog) -> None:
    with patch("src.routers.service_accounts.keycloak_service") as keycloak:
        keycloak.list_user_service_accounts = AsyncMock(side_effect=RuntimeError(MARKER))
        response = TestClient(app_with_tenant_admin).get("/v1/service-accounts")
    assert (response.status_code, response.json()) == (500, {"detail": "Failed to list service accounts"})
    assert MARKER in caplog.text


@pytest.mark.parametrize("path", ROUTERS, ids=lambda path: path.stem)
def test_regression_no_catch_all_puts_its_exception_in_a_response(path: Path) -> None:
    for handler in ast.walk(ast.parse(path.read_text())):
        if not (isinstance(handler, ast.ExceptHandler) and handler.name and isinstance(handler.type, ast.Name)):
            continue
        if handler.type.id != "Exception":
            continue
        details = [
            keyword.value
            for call in ast.walk(handler)
            if isinstance(call, ast.Call) and ast.unparse(call.func) == "HTTPException"
            for keyword in call.keywords
            if keyword.arg == "detail"
        ]
        for detail in details:
            names = {node.id for node in ast.walk(detail) if isinstance(node, ast.Name)}
            assert handler.name not in names, f"{path.name}:{detail.lineno}"
