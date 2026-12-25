# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""A UAC endpoint path starts with '/'. The gateway quarantines the whole contract otherwise."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.models.contract import Contract
from src.schemas.uac import UacContractSpec
from src.services import outbound_url, uac_transformer
from src.services.uac_validator import validate_uac_contract_strict
from tests.test_regression_discovery_ssrf import PUBLIC_IP


def _document(*paths: str, status: str = "draft") -> dict:
    return {
        "name": "shop",
        "version": "1.0.0",
        "tenant_id": "acme",
        "classification": "H",
        "status": status,
        "endpoints": [
            {"path": path, "methods": ["GET"], "backend_url": "https://backend.example.com/v1"} for path in paths
        ],
    }


@pytest.mark.parametrize("path", ["orders", "orders/{id}", "{tenant}/orders", " /orders", "https://x.example/orders"])
def test_regression_uac_path_without_leading_slash_is_refused(path: str) -> None:
    with pytest.raises(ValidationError) as refused:
        UacContractSpec(**_document("/health", path))
    (error,) = refused.value.errors()
    assert error["loc"] == ("endpoints", 1, "path")
    assert error["msg"] == "Value error, path must start with '/'"


@pytest.mark.parametrize("path", ["/", "/orders", "/orders/{id}"])
def test_regression_uac_path_with_leading_slash_is_kept(path: str) -> None:
    contract = UacContractSpec(**_document(path))
    assert [endpoint.path for endpoint in contract.endpoints] == [path]
    assert contract.validate_for_publish() == []
    assert validate_uac_contract_strict(_document(path, status="published")) == []


def test_regression_uac_path_changed_after_parsing_is_refused_at_publication() -> None:
    contract = UacContractSpec(**_document("/health", "/orders"))
    contract.endpoints[1].path = "orders"
    assert contract.validate_for_publish() == ["endpoints[1].path must start with '/'"]


@pytest.mark.parametrize("status", ["draft", "published"])
def test_regression_uac_validator_refuses_path_without_leading_slash(status: str) -> None:
    errors = validate_uac_contract_strict(_document("/health", "orders", status=status))
    assert errors == ["endpoints[1].path must start with '/'"]


def test_regression_uac_openapi_path_without_leading_slash_generates_no_tool(
    client_as_tenant_admin, mock_db_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = {
        "info": {"title": "Shop", "version": "1.0.0"},
        "servers": [{"url": "https://backend.example.com"}],
        "paths": {"/health": {"get": {}}, "orders": {"get": {}}},
    }
    monkeypatch.setattr(uac_transformer, "fetch_openapi_spec", AsyncMock(return_value=document))
    monkeypatch.setattr(outbound_url, "_resolve", AsyncMock(return_value=[PUBLIC_IP]))
    contract = Contract(
        id=uuid4(), tenant_id="acme", name="shop", version="1.0.0", openapi_spec_url="https://s.example"
    )
    mock_db_session.execute.return_value.scalars.return_value.first.return_value = contract
    response = client_as_tenant_admin.post(f"/v1/tenants/acme/contracts/{contract.id}/mcp-tools/generate")
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid or inaccessible contract specification"}
    mock_db_session.add.assert_not_called()
