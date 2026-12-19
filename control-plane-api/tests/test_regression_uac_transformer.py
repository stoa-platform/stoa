"""Regression tests for the UAC transformer."""

from src.services.uac_transformer import _extract_base_url, transform_openapi_to_uac


def test_regression_cab_2634_point_9_known_limit_templated_backend_url() -> None:
    """Known limit for CAB-2634 point 9: backend_url includes the literal path template."""
    base_url = "https://backend.example.com"
    path = "/pets/{petId}"
    spec = {
        "openapi": "3.0.3",
        "info": {"title": "Petstore API", "version": "1.0.0"},
        "servers": [{"url": base_url}],
        "paths": {
            path: {
                "get": {
                    "operationId": "getPet",
                    "parameters": [{"name": "petId", "in": "path", "required": True, "schema": {"type": "string"}}],
                    "responses": {"200": {"description": "Pet found"}},
                }
            }
        },
    }

    contract = transform_openapi_to_uac(spec, tenant_id="acme")
    endpoint = next(endpoint for endpoint in contract.endpoints if endpoint.path == path)

    assert endpoint.backend_url == "https://backend.example.com/pets/{petId}"
    assert _extract_base_url(endpoint.backend_url, endpoint.path) == base_url


def test_regression_uac_accented_title() -> None:
    contract = transform_openapi_to_uac({"info": {"title": "Café API"}}, tenant_id="acme")
    assert contract.name == "cafe-api"
    assert contract.display_name == "Café API"


def test_regression_uac_decomposed_title() -> None:
    title = "Re\u0301sume\u0301 API"
    contract = transform_openapi_to_uac({"info": {"title": title}}, tenant_id="acme")
    assert contract.name == "resume-api"
    assert contract.display_name == title


def test_regression_uac_ascii_title_unchanged() -> None:
    contract = transform_openapi_to_uac({"info": {"title": "Payment Service (v2)"}}, tenant_id="acme")
    assert contract.name == "payment-service-v2"


def test_regression_uac_non_latin_titles_have_distinct_names() -> None:
    tokyo = transform_openapi_to_uac({"info": {"title": "東京"}}, tenant_id="acme")
    beijing = transform_openapi_to_uac({"info": {"title": "北京"}}, tenant_id="acme")

    assert tokyo.name != beijing.name
    assert tokyo.name == "unnamed-api-130016b2599b"
    assert tokyo.name == transform_openapi_to_uac({"info": {"title": "東京"}}, tenant_id="acme").name
    assert tokyo.display_name == "東京"
    assert beijing.display_name == "北京"


def test_regression_uac_single_non_latin_character_keeps_fallback() -> None:
    assert transform_openapi_to_uac({"info": {"title": "한"}}, tenant_id="acme").name == "unnamed-api"
