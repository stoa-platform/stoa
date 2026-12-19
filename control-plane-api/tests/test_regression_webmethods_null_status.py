from src.adapters.webmethods.telemetry import _normalize_wm_event


def test_regression_webmethods_null_status() -> None:
    assert _normalize_wm_event({"responseCode": None, "statusCode": 503})["status"] == 503
    assert _normalize_wm_event({"responseCode": 204, "statusCode": 500})["status"] == 204
    assert _normalize_wm_event({"responseCode": 0, "statusCode": 500})["status"] == 0
    assert _normalize_wm_event({"statusCode": None})["status"] == 0
