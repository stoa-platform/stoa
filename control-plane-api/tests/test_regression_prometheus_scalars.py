# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

import pytest

from src.services.prometheus_client import PrometheusClient


def _vector(value: str) -> dict:
    return {"resultType": "vector", "result": [{"value": [0, value]}]}


@pytest.mark.parametrize("value", ["-Inf", "+Inf", "NaN"])
def test_regression_prometheus_scalar_non_finite(value: str) -> None:
    assert PrometheusClient()._extract_scalar(_vector(value), default=7) == 7


@pytest.mark.parametrize("value", ["-Inf", "+Inf", "NaN"])
def test_regression_prometheus_float_non_finite(value: str) -> None:
    assert PrometheusClient()._extract_scalar_float(_vector(value), default=7.5) == 7.5


@pytest.mark.parametrize(("value", "expected_int", "expected_float"), [("0", 0, 0.0), ("12.75", 12, 12.75)])
def test_regression_prometheus_finite_values(value: str, expected_int: int, expected_float: float) -> None:
    client = PrometheusClient()
    result = _vector(value)
    assert client._extract_scalar(result, default=7) == expected_int
    assert client._extract_scalar_float(result, default=7.5) == expected_float
