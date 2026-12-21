"""Regression tests for CAB-3215: SPDX deprecated '+' suffix handling in check-copyleft.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "check-copyleft.py"
_SPEC = importlib.util.spec_from_file_location("check_copyleft", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
check_copyleft = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check_copyleft)


def test_regression_cab_3215_copyleft_plus_suffix() -> None:
    assert check_copyleft.classify("GPL-2.0+") == "copyleft"
    assert check_copyleft.classify("GPL-3.0+") == "copyleft"
    assert check_copyleft.classify("LGPL-2.1+") == "copyleft"


def test_regression_cab_3215_or_expression_with_plus_suffix() -> None:
    assert check_copyleft.classify("MIT OR GPL-2.0+") == "allowed"


def test_regression_cab_3215_and_expression_with_plus_suffix() -> None:
    assert check_copyleft.classify("MIT AND GPL-2.0+") == "copyleft"


def test_regression_cab_3215_unknown_with_plus_suffix() -> None:
    assert check_copyleft.classify("FOO-1.0+") == "unknown"


def test_regression_cab_3215_or_later_fallback() -> None:
    node = check_copyleft.parse_expression("CUSTOM-1.0+")
    assert check_copyleft.is_acceptable(node, set(), {"CUSTOM-1.0-OR-LATER"}) is False
    assert check_copyleft.is_acceptable(node, {"CUSTOM-1.0-OR-LATER"}, set()) is True
