"""Regression coverage for tenant metric cardinality (CAB-3156)."""

from unittest.mock import call, patch

from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient

from src.middleware import metrics


def test_regression_cab3156_tenant_slugs_share_metric_labels() -> None:
    middleware = metrics.MetricsMiddleware(PlainTextResponse("ok"))
    normalize = middleware._normalize_path
    paths = ("/v1/tenants/acme-corp/usage", "/v1/tenants/globex-ltd/usage")
    endpoint = "/v1/tenants/{id}/usage"
    for path in paths:
        assert normalize(path) == endpoint
    assert normalize("/v1/tenants/acme-corp") == "/v1/tenants/{id}"
    assert normalize("/v1/tenants") == "/v1/tenants"
    assert normalize("/v1/tenants/") == "/v1/tenants/"
    assert normalize("/v1/apis/550e8400-e29b-41d4-a716-446655440000/versions/42") == "/v1/apis/{id}/versions/{id}"

    client = TestClient(middleware)
    with (
        patch.object(metrics, "HTTP_REQUESTS_TOTAL") as counter,
        patch.object(metrics, "HTTP_REQUEST_DURATION_SECONDS") as histogram,
        patch.object(metrics, "HTTP_REQUESTS_IN_PROGRESS") as gauge,
    ):
        for path in paths:
            assert client.get(path).status_code == 200

    labels = call(method="GET", endpoint=endpoint)
    assert counter.labels.call_args_list == [call(method="GET", endpoint=endpoint, status_code="200")] * 2
    assert histogram.labels.call_args_list == [labels] * 2
    assert gauge.labels.call_args_list == [labels] * 4
