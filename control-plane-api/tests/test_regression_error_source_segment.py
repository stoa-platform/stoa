# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.services.monitoring_service import _error_source


def test_regression_error_source_segment() -> None:
    assert _error_source("/v1/apis-old", 404) == "api"
    assert _error_source("/v1/apis", 404) == "api-catalog"
    assert _error_source("/v1/apis/42", 404) == "api-catalog"
    assert _error_source("/v1/apis?q=x", 404) == "api-catalog"
