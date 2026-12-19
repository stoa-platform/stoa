from src.routers.portal import _count_endpoints


def test_regression_portal_counts_trace_operation() -> None:
    spec = {"paths": {"/items": {"get": {}, "trace": {}}}}
    assert _count_endpoints(spec) == 2


def test_regression_portal_trace_ignores_path_metadata() -> None:
    path = {"get": {}, "TRACE": {}, "parameters": [], "x-label": "items"}
    assert _count_endpoints({"paths": {"/items": path}}) == 2
