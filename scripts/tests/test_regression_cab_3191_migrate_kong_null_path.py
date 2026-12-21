"""Regression tests for CAB-3191: null service path in Kong -> STOA migration."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

import yaml

# Allow importing the script (hyphenated filename) from parent dir
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_mod = importlib.import_module("migrate-kong")
KongToStoaMigrator = _mod.KongToStoaMigrator


def _migrate_backend_url(service: dict[str, Any]) -> str:
    migrator = KongToStoaMigrator({"_format_version": "3.0", "services": [service]})
    migrator.migrate()
    exported = yaml.safe_load(migrator.to_stoa_yaml())
    return exported["spec"]["apis"][0]["backend_url"]


def test_regression_cab_3191_path_absent() -> None:
    svc = {
        "name": "orders-service",
        "protocol": "https",
        "host": "orders.example.test",
        "port": 8443,
    }
    assert _migrate_backend_url(svc) == "https://orders.example.test:8443"


def test_regression_cab_3191_path_none() -> None:
    svc = {
        "name": "orders-service",
        "protocol": "https",
        "host": "orders.example.test",
        "port": 8443,
        "path": None,
    }
    assert _migrate_backend_url(svc) == "https://orders.example.test:8443"


def test_regression_cab_3191_path_empty_string() -> None:
    svc = {
        "name": "orders-service",
        "protocol": "https",
        "host": "orders.example.test",
        "port": 8443,
        "path": "",
    }
    assert _migrate_backend_url(svc) == "https://orders.example.test:8443"


def test_regression_cab_3191_path_non_empty() -> None:
    svc = {
        "name": "orders-service",
        "protocol": "https",
        "host": "orders.example.test",
        "port": 8443,
        "path": "/v2",
    }
    assert _migrate_backend_url(svc) == "https://orders.example.test:8443/v2"


def test_regression_cab_3191_explicit_url_with_path_none() -> None:
    svc = {
        "name": "orders-service",
        "url": "https://orders.example.test:8443/custom",
        "path": None,
    }
    assert _migrate_backend_url(svc) == "https://orders.example.test:8443/custom"
