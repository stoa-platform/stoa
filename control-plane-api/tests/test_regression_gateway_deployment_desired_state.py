"""Regression tests for gateway deployment desired state (CAB-2850)."""

from uuid import uuid4

import pytest

from src.models.catalog import APICatalog
from src.services.gateway_deployment_service import GatewayDeploymentService


def _make_catalog(openapi_spec: dict[str, object], api_metadata: dict[str, str] | None = None) -> APICatalog:
    return APICatalog(
        id=uuid4(),
        api_id="pets",
        api_name="pets",
        tenant_id="tenant-a",
        version="1.0.0",
        openapi_spec=openapi_spec,
        api_metadata=api_metadata or {},
    )


def test_regression_cab_2850_accepts_uppercase_method_keys() -> None:
    catalog = _make_catalog({"paths": {"/pets": {"GET": {}}}})

    assert GatewayDeploymentService.build_desired_state(catalog)["methods"] == ["GET"]


def test_regression_cab_2850_ignores_path_item_metadata() -> None:
    catalog = _make_catalog(
        {
            "paths": {
                "/pets": {
                    "put": {},
                    "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer"}}],
                    "summary": "Manage pets",
                    "servers": [{"url": "https://pets.example.com"}],
                }
            }
        }
    )

    assert GatewayDeploymentService.build_desired_state(catalog)["methods"] == ["PUT"]


def test_regression_cab_2850_sorts_and_deduplicates_methods_across_paths() -> None:
    catalog = _make_catalog(
        {
            "paths": {
                "/pets": {"patch": {}, "options": {}},
                "/pets/{id}": {"head": {}, "PATCH": {}},
            }
        }
    )

    assert GatewayDeploymentService.build_desired_state(catalog)["methods"] == ["HEAD", "OPTIONS", "PATCH"]


@pytest.mark.parametrize(
    "paths",
    [
        pytest.param([{"/pets": {"get": {}}}], id="paths-list"),
        pytest.param({"/pets": None}, id="null-path-item"),
    ],
)
def test_regression_cab_2850_uses_default_methods_for_malformed_paths(paths: object) -> None:
    catalog = _make_catalog({"paths": paths})

    assert GatewayDeploymentService.build_desired_state(catalog)["methods"] == ["GET", "POST", "PUT", "DELETE"]


@pytest.mark.parametrize(
    ("metadata", "expected_url"),
    [
        pytest.param(
            {"backend_url": "https://backend.example.com", "url": "https://legacy.example.com"},
            "https://backend.example.com",
            id="metadata-backend-url",
        ),
        pytest.param({"url": "https://legacy.example.com"}, "https://legacy.example.com", id="metadata-url"),
        pytest.param({}, "https://primary.example.com", id="first-openapi-server"),
    ],
)
def test_regression_cab_2850_respects_backend_url_precedence(metadata: dict[str, str], expected_url: str) -> None:
    catalog = _make_catalog(
        {"servers": [{"url": "https://primary.example.com"}, {"url": "https://secondary.example.com"}]},
        api_metadata=metadata,
    )

    assert GatewayDeploymentService.build_desired_state(catalog)["backend_url"] == expected_url
