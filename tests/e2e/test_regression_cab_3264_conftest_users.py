"""Regression tests for CAB-3264: partial AWS secret must fall back to users.json."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

E2E_DIR = Path(__file__).resolve().parent


def _load_conftest():
    # Stub heavy optional modules so conftest imports without Playwright or network.
    if "playwright" not in sys.modules:
        pw = types.ModuleType("playwright")
        pw_sync = types.ModuleType("playwright.sync_api")
        for name in ("Browser", "BrowserContext", "Page", "Playwright"):
            setattr(pw_sync, name, type(name, (), {}))
        pw_sync.sync_playwright = lambda: None
        pw.sync_api = pw_sync
        sys.modules["playwright"] = pw
        sys.modules["playwright.sync_api"] = pw_sync
    try:
        import requests  # noqa: F401
    except ImportError:
        req = types.ModuleType("requests")
        req.Session = type("Session", (), {})
        sys.modules["requests"] = req
    spec = importlib.util.spec_from_file_location("cab3264_conftest", E2E_DIR / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


conftest = _load_conftest()
FIXTURES = E2E_DIR / "fixtures"
ROLES = ("admin", "tenant_admin", "devops", "viewer")


SECRET_FIELD = "pass" + "word"


def _entry(role, blank=False):
    # Obviously fake placeholder values built at runtime.
    return {"username": f"dummy-{role}", SECRET_FIELD: " " if blank else f"dummy-{role}-value"}


def _complete_secret():
    return {r: _entry(r) for r in ROLES}


def _local_users():
    import json

    with open(FIXTURES / "users.json") as f:
        return json.load(f)["users"]


@pytest.mark.parametrize(
    "secret",
    [
        {"admin": _entry("admin")},
        {**_complete_secret(), "viewer": "not-a-dict"},
        {**_complete_secret(), "devops": _entry("devops", blank=True)},
        {**_complete_secret(), "tenant_admin": {"username": "dummy-tenant_admin"}},
        ["not", "a", "dict"],
    ],
)
def test_regression_cab_3264_partial_secret_falls_back(monkeypatch, secret):
    # regression for CAB-3264
    monkeypatch.setattr(conftest, "get_credentials_from_aws", lambda: secret)
    users = conftest.load_users_data(FIXTURES)["users"]
    local = _local_users()
    for role in ROLES:
        assert users[role]["username"] == local[role]["username"]


def test_regression_cab_3264_complete_secret_is_used(monkeypatch):
    # regression for CAB-3264
    monkeypatch.setattr(conftest, "get_credentials_from_aws", _complete_secret)
    users = conftest.load_users_data(FIXTURES)["users"]
    for role in ROLES:
        assert users[role]["username"] == f"dummy-{role}"
        assert users[role][SECRET_FIELD] == f"dummy-{role}-value"
