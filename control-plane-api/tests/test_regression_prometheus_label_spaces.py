from src.adapters.stoa.telemetry import _parse_prometheus_text


def test_regression_prometheus_label_spaces() -> None:
    metric = 'requests_total{route="GET /users"}'
    assert _parse_prometheus_text(f"{metric} 42") == {metric: 42.0}
