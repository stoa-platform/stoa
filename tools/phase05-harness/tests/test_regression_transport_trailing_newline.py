"""Regression tests for CAB-3210: reject trailing newlines in transport tool names."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import test_transport_contract  # noqa: E402


def test_regression_cab_3210_rejects_trailing_newline() -> None:
    """Trailing LF in a transport name must be rejected by regex and contract test."""
    assert test_transport_contract.ANTHROPIC_NAME_RE.fullmatch("demo__pay\n") is None
    assert test_transport_contract.ANTHROPIC_NAME_RE.match("demo__pay\n") is None

    with patch.object(
        test_transport_contract,
        "_tools_for_condition",
        return_value=[{"name": "demo:pay\n"}],
    ):
        with pytest.raises(AssertionError):
            test_transport_contract.test_transport_names_match_anthropic_regex(
                "payment-api.yaml", "coarse", None
            )


def test_regression_cab_3210_accepts_valid_128_char_name() -> None:
    """Valid 128-char names pass; 128-char + LF and 129-char names fail."""
    valid_canonical_128 = "demo:" + "a" * 122
    valid_transport_128 = valid_canonical_128.replace(":", "__")
    assert len(valid_transport_128) == 128

    assert test_transport_contract.ANTHROPIC_NAME_RE.fullmatch(valid_transport_128) is not None
    assert test_transport_contract.ANTHROPIC_NAME_RE.match(valid_transport_128) is not None

    with patch.object(
        test_transport_contract,
        "_tools_for_condition",
        return_value=[{"name": valid_canonical_128}],
    ):
        test_transport_contract.test_transport_names_match_anthropic_regex(
            "payment-api.yaml", "coarse", None
        )

    trailing_nl_canonical = valid_canonical_128 + "\n"
    trailing_nl_transport = valid_transport_128 + "\n"
    assert test_transport_contract.ANTHROPIC_NAME_RE.fullmatch(trailing_nl_transport) is None
    assert test_transport_contract.ANTHROPIC_NAME_RE.match(trailing_nl_transport) is None

    with patch.object(
        test_transport_contract,
        "_tools_for_condition",
        return_value=[{"name": trailing_nl_canonical}],
    ):
        with pytest.raises(AssertionError):
            test_transport_contract.test_transport_names_match_anthropic_regex(
                "payment-api.yaml", "coarse", None
            )

    too_long_canonical = "demo:" + "a" * 123
    too_long_transport = too_long_canonical.replace(":", "__")
    assert len(too_long_transport) == 129
    assert test_transport_contract.ANTHROPIC_NAME_RE.fullmatch(too_long_transport) is None
    assert test_transport_contract.ANTHROPIC_NAME_RE.match(too_long_transport) is None

    with patch.object(
        test_transport_contract,
        "_tools_for_condition",
        return_value=[{"name": too_long_canonical}],
    ):
        with pytest.raises(AssertionError):
            test_transport_contract.test_transport_names_match_anthropic_regex(
                "payment-api.yaml", "coarse", None
            )
