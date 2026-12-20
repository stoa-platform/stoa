# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.services.api_lifecycle.errors import ApiLifecycleSpecValidationError
from src.services.api_lifecycle.openapi import validate_openapi_contract


def test_regression_openapi_rejects_non_string_method_key() -> None:
    spec = """
openapi: 3.0.3
info: {title: Pets, version: '1.0'}
paths:
  /pets:
    200: {}
"""

    with pytest.raises(ApiLifecycleSpecValidationError, match="Invalid operation key: /pets") as exc:
        validate_openapi_contract(spec)

    assert exc.value.code == "openapi_operation_invalid"
