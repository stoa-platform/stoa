# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

from src.routers.business import _extract_scalar


def test_regression_business_negative_infinity() -> None:
    result = {"resultType": "vector", "result": [{"value": [0, "-Inf"]}]}

    assert int(_extract_scalar(result, 0)) == 0
    assert _extract_scalar(result, 0.92) == 0.92
