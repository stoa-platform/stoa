from src.notifications.templates import deploy_completed


def test_regression_completed_api_label() -> None:
    assert "*api-1*" in deploy_completed({"api_name": "", "api_id": "api-1"})
    assert "*orders*" in deploy_completed({"api_name": "orders", "api_id": "api-1"})
    assert "*unknown*" in deploy_completed({})
