from src.services.catalog_api_definition import extract_deployment_targets


def test_regression_blank_deployment_env() -> None:
    targets = extract_deployment_targets({"deployments": {" ": ["bad"], "": True, "prod": ["ok"]}})

    assert [(target.instance, target.environment) for target in targets] == [("ok", "production")]
