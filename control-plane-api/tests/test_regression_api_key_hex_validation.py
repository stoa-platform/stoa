"""Regression tests for CAB-3240: strict hex validation in APIKeyService.validate_format."""

import pytest

from src.services.api_key import APIKeyService

P = APIKeyService.KEY_PREFIX


@pytest.mark.parametrize(
    "candidate",
    [
        P + "+" + "a" * 31,
        P + "-" + "a" * 31,
        P + "0x" + "a" * 30,
        P + "a_" + "a" * 30,
        P + " " + "a" * 31,
    ],
)
def test_regression_cab_3240_rejects_non_hex_random_part(candidate):
    assert APIKeyService.validate_format(candidate) is False


def test_regression_cab_3240_accepts_generated_key():
    key = APIKeyService.generate_key()[0]
    assert APIKeyService.validate_format(key) is True


def test_regression_cab_3240_accepts_mixed_case_hex():
    assert APIKeyService.validate_format(P + "aB" * 16) is True
