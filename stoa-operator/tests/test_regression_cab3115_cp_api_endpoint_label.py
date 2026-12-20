"""CP API metrics use route templates for the endpoint label (CAB-3115)."""

import pytest
from prometheus_client import REGISTRY
from src.cp_client import ControlPlaneClient

GATEWAY = "/v1/admin/gateways/{gateway_id}"
DEPLOYMENT = "/v1/admin/deployments/{deployment_id}"
CP_API_METRICS = {"stoa_operator_cp_api_requests", "stoa_operator_cp_api_duration_seconds"}

CASES = [
    ("get_gateway", ("gw-sample-1",), "GET", GATEWAY, 200),
    ("update_gateway", ("gw-sample-2", {}), "PUT", GATEWAY, 200),
    ("delete_gateway", ("gw-sample-3",), "DELETE", GATEWAY, 200),
    ("health_check_gateway", ("gw-sample-4",), "POST", f"{GATEWAY}/health", 200),
    ("get_deployment", ("dep-sample-5",), "GET", DEPLOYMENT, 200),
    ("delete_deployment", ("dep-sample-6",), "DELETE", DEPLOYMENT, 404),
    ("force_sync_deployment", ("dep-sample-7",), "POST", f"{DEPLOYMENT}/sync", 200),
    ("get_catalog_entries", (), "GET", "/v1/admin/deployments/catalog-entries", 200),
]


def _request_count(method: str, endpoint: str, status: int) -> float:
    labels = {"method": method, "endpoint": endpoint, "status": str(status)}
    return REGISTRY.get_sample_value("stoa_operator_cp_api_requests_total", labels) or 0.0


def _recorded_endpoints() -> set[str]:
    return {
        sample.labels["endpoint"]
        for metric in REGISTRY.collect()
        if metric.name in CP_API_METRICS
        for sample in metric.samples
    }


@pytest.mark.parametrize("call,args,method,endpoint,status", CASES, ids=[c[0] for c in CASES])
async def test_regression_cab3115_cp_api_endpoint_label_uses_route_template(
    call, args, method, endpoint, status, httpx_mock
):
    httpx_mock.add_response(status_code=status, json=[])
    client = ControlPlaneClient("https://sample.invalid", "")
    await client.connect()
    before = _request_count(method, endpoint, status)
    try:
        await getattr(client, call)(*args)
    finally:
        await client.close()

    request = httpx_mock.get_request()
    assert request.method == method
    assert _request_count(method, endpoint, status) == before + 1
    recorded = _recorded_endpoints()
    for resource_id in args[:1]:
        assert resource_id in request.url.path
        assert not [value for value in recorded if resource_id in value]
