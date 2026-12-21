# regression for CAB-3256
"""Regression tests for CAB-3256: Kong Admin API None periods in _map_rate_limit_plugin."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "migrate-kong.py"


def _load_migrate_kong():
    spec = importlib.util.spec_from_file_location("migrate_kong_cab_3256", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_mod = _load_migrate_kong()
_map_rate_limit_plugin = _mod._map_rate_limit_plugin


def test_regression_cab_3256_hour_only_with_other_periods_none() -> None:
    config: dict[str, Any] = {
        "second": None,
        "minute": None,
        "hour": 1000,
        "day": None,
        "month": None,
        "year": None,
    }
    assert _map_rate_limit_plugin(config) == {
        "by": "token",
        "requests": 1000,
        "window": 3600,
    }


def test_regression_cab_3256_minute_wins_over_hour() -> None:
    config: dict[str, Any] = {
        "second": None,
        "minute": 60,
        "hour": 1000,
        "day": None,
    }
    assert _map_rate_limit_plugin(config) == {
        "by": "token",
        "requests": 60,
        "window": 60,
    }


def test_regression_cab_3256_hour_wins_over_second() -> None:
    config: dict[str, Any] = {
        "second": 10,
        "minute": None,
        "hour": 1000,
        "day": None,
    }
    assert _map_rate_limit_plugin(config) == {
        "by": "token",
        "requests": 1000,
        "window": 3600,
    }


def test_regression_cab_3256_all_none_returns_only_by_token() -> None:
    config: dict[str, Any] = {
        "second": None,
        "minute": None,
        "hour": None,
        "day": None,
        "month": None,
        "year": None,
    }
    assert _map_rate_limit_plugin(config) == {"by": "token"}
