"""Unit tests for the Azure API Management API mappers (issue #4669).

Covers ``map_api_spec_to_azure`` and ``map_azure_api_to_cp`` from
``src/adapters/azure/mappers.py``. Tests only: no network access, and the
policy, product and application mappers are out of scope.
"""

from src.adapters.azure.mappers import map_api_spec_to_azure, map_azure_api_to_cp

# ── map_api_spec_to_azure ──


class TestMapApiSpecToAzure:
    def test_fully_specified_api_maps_every_field_and_metadata(self) -> None:
        spec = {
            "id": "api-42",
            "name": "orders",
            "display_name": "Orders API",
            "description": "Handles customer orders",
            "path": "/orders/v1",
            "backend_url": "https://orders.internal.example",
            "protocols": ["https", "http"],
        }

        result = map_api_spec_to_azure(spec, tenant_id="acme")

        assert result["properties"] == {
            "displayName": "Orders API",
            "description": "Handles customer orders",
            "path": "/orders/v1",
            "protocols": ["https", "http"],
            "serviceUrl": "https://orders.internal.example",
        }
        assert result["_stoa_api_id"] == "stoa-acme-orders"
        assert result["_stoa_metadata"] == {
            "stoa-managed": "true",
            "stoa-tenant": "acme",
            "stoa-api-id": "api-42",
            "stoa-api-name": "orders",
        }

    def test_missing_fields_fall_back_to_default_name_path_protocols_and_description(self) -> None:
        result = map_api_spec_to_azure({}, tenant_id="acme")

        assert result["properties"] == {
            "displayName": "unnamed-api",
            "description": "",
            "path": "/unnamed-api",
            "protocols": ["https"],
            "serviceUrl": "https://httpbin.org",
        }
        assert result["_stoa_api_id"] == "stoa-acme-unnamed-api"
        assert result["_stoa_metadata"] == {
            "stoa-managed": "true",
            "stoa-tenant": "acme",
            "stoa-api-id": "",
            "stoa-api-name": "unnamed-api",
        }

    def test_name_alone_supplies_display_name_and_path(self) -> None:
        result = map_api_spec_to_azure({"name": "billing"}, tenant_id="acme")

        assert result["properties"]["displayName"] == "billing"
        assert result["properties"]["path"] == "/billing"
        assert result["properties"]["description"] == ""
        assert result["properties"]["protocols"] == ["https"]

    def test_generated_api_identifier_is_lowercased_with_spaces_as_hyphens(self) -> None:
        result = map_api_spec_to_azure({"name": "Customer Orders API"}, tenant_id="ACME")

        assert result["_stoa_api_id"] == "stoa-acme-customer-orders-api"

        again = map_api_spec_to_azure({"name": "Customer Orders API"}, tenant_id="ACME")
        assert again["_stoa_api_id"] == result["_stoa_api_id"]


# ── map_azure_api_to_cp ──


class TestMapAzureApiToCp:
    def test_azure_response_maps_every_field(self) -> None:
        azure_api = {
            "id": (
                "/subscriptions/sub-1/resourceGroups/rg/providers/Microsoft.ApiManagement"
                "/service/apim/apis/stoa-acme-orders"
            ),
            "name": "stoa-acme-orders",
            "properties": {
                "displayName": "Orders API",
                "description": "Handles customer orders",
                "path": "/orders/v1",
                "serviceUrl": "https://orders.internal.example",
                "protocols": ["https"],
            },
        }

        assert map_azure_api_to_cp(azure_api) == {
            "id": "stoa-acme-orders",
            "name": "Orders API",
            "display_name": "Orders API",
            "description": "Handles customer orders",
            "gateway_resource_id": azure_api["id"],
            "gateway_type": "azure_apim",
            "path": "/orders/v1",
            "service_url": "https://orders.internal.example",
        }

    def test_azure_response_without_properties_falls_back_to_the_api_name(self) -> None:
        azure_api = {
            "id": (
                "/subscriptions/sub-1/resourceGroups/rg/providers/Microsoft.ApiManagement"
                "/service/apim/apis/stoa-acme-orders"
            ),
            "name": "stoa-acme-orders",
        }

        assert map_azure_api_to_cp(azure_api) == {
            "id": "stoa-acme-orders",
            "name": "stoa-acme-orders",
            "display_name": "stoa-acme-orders",
            "description": "",
            "gateway_resource_id": azure_api["id"],
            "gateway_type": "azure_apim",
            "path": "",
            "service_url": "",
        }

    def test_azure_response_with_empty_properties_falls_back_the_same_way(self) -> None:
        azure_api = {"id": "/apis/stoa-acme-orders", "name": "stoa-acme-orders", "properties": {}}

        assert map_azure_api_to_cp(azure_api) == map_azure_api_to_cp(
            {"id": "/apis/stoa-acme-orders", "name": "stoa-acme-orders"}
        )

    def test_azure_response_without_display_name_uses_the_api_name(self) -> None:
        azure_api = {"id": "/apis/stoa-acme-orders", "name": "stoa-acme-orders", "properties": {"path": "/orders"}}

        mapped = map_azure_api_to_cp(azure_api)

        assert mapped["name"] == "stoa-acme-orders"
        assert mapped["display_name"] == "stoa-acme-orders"
        assert mapped["description"] == ""
        assert mapped["path"] == "/orders"
        assert mapped["service_url"] == ""

    def test_empty_azure_response_does_not_raise(self) -> None:
        assert map_azure_api_to_cp({}) == {
            "id": "",
            "name": "",
            "display_name": "",
            "description": "",
            "gateway_resource_id": "",
            "gateway_type": "azure_apim",
            "path": "",
            "service_url": "",
        }


class TestApiMappersRoundTrip:
    def test_spec_to_azure_payload_maps_back_to_the_same_api(self) -> None:
        spec = {
            "id": "api-42",
            "name": "orders",
            "display_name": "Orders API",
            "description": "Handles customer orders",
            "path": "/orders/v1",
            "backend_url": "https://orders.internal.example",
        }
        payload = map_api_spec_to_azure(spec, tenant_id="acme")
        azure_response = {
            "id": f"/subscriptions/sub-1/apis/{payload['_stoa_api_id']}",
            "name": payload["_stoa_api_id"],
            "properties": payload["properties"],
        }

        mapped = map_azure_api_to_cp(azure_response)

        assert mapped["id"] == payload["_stoa_api_id"]
        assert mapped["name"] == spec["display_name"]
        assert mapped["display_name"] == spec["display_name"]
        assert mapped["description"] == spec["description"]
        assert mapped["path"] == spec["path"]
        assert mapped["service_url"] == spec["backend_url"]
        assert mapped["gateway_type"] == "azure_apim"
