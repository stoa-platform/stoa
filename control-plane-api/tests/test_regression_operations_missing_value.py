from src.routers.operations import _extract_scalar


def test_regression_operations_missing_value() -> None:
    missing = {"resultType": "vector", "result": [{}]}
    zero = {"resultType": "vector", "result": [{"value": [1700000000, "0"]}]}

    assert _extract_scalar(missing, default=1.0) == 1.0
    assert _extract_scalar(zero, default=1.0) == 0.0
