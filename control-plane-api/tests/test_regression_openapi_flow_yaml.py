# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.services.api_lifecycle.errors import ApiLifecycleValidationError
from src.services.api_lifecycle.openapi import parse_openapi_contract, validate_openapi_contract


def test_regression_openapi_flow_yaml() -> None:
    spec = (
        "{openapi: '3.0.3', info: {title: Pets, version: '1.0'}, "
        "paths: {/pets: {get: {responses: {'200': {description: OK}}}}}}"
    )

    result = validate_openapi_contract(spec)

    assert result.valid
    assert result.operation_count == 1


def test_regression_openapi_unclosed_mapping() -> None:
    with pytest.raises(ApiLifecycleValidationError, match="unable to parse"):
        parse_openapi_contract("{openapi: '3.0.3'")
