from src.adapters.kong.telemetry import normalize_kong_log


def test_regression_kong_service_shape() -> None:
    for service in (None, "bad", []):
        assert normalize_kong_log({"service": service})["tenant_id"] == "platform"

    assert normalize_kong_log({"service": {"name": "demo"}})["tenant_id"] == "demo"
