import pytest
from fastapi import HTTPException

from src.routers.apis import _validate_openapi_spec


def test_regression_openapi_major_version() -> None:
    for spec in ('{"openapi": "30.0.0"}', '{"swagger": "20.0"}'):
        with pytest.raises(HTTPException) as exc:
            _validate_openapi_spec(spec)
        assert exc.value.status_code == 400

    _validate_openapi_spec('{"openapi": "3.1.0"}')
    _validate_openapi_spec('{"swagger": "2.0"}')
