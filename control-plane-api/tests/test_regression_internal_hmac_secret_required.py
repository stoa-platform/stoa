"""INTERNAL_AUDIT_HMAC_SECRET must be a private value.

Production refuses to start while it is blank or still the default placeholder.
Elsewhere the API starts with a warning, and the routes that verify an internal
signature answer 503 until a private value is set.
"""

import hashlib
import hmac
import logging
import time

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

import src.auth.internal_hmac as hmac_mod
from src.config import Settings, settings
from src.main import app as real_app

PLACEHOLDER = "REPLACE_FROM_VAULT"
MISSING = [PLACEHOLDER, f" {PLACEHOLDER}\n", "", "   "]
PRIVATE = "private-value-for-this-test"


@pytest.fixture
def configure(monkeypatch):
    def _configure(environment: str, secret: str) -> None:
        monkeypatch.setattr(settings, "ENVIRONMENT", environment)
        monkeypatch.setattr(settings, "INTERNAL_AUDIT_HMAC_SECRET", SecretStr(secret))

    return _configure


def _post_signed_with(secret: str) -> int:
    app = FastAPI()

    @app.post("/signed", dependencies=[Depends(hmac_mod.verify_internal_hmac)])
    async def signed():
        return {"ok": True}

    timestamp = str(int(time.time()))
    message = f"{timestamp}\nPOST\n/signed\n{hashlib.sha256(b'{}').hexdigest()}"
    signature = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    headers = {"Authorization": f"HMAC-SHA256 {signature}", "X-Timestamp": timestamp}
    return TestClient(app).post("/signed", content=b"{}", headers=headers).status_code


def test_an_unset_variable_is_the_placeholder():
    assert Settings.model_fields["INTERNAL_AUDIT_HMAC_SECRET"].default.get_secret_value() == PLACEHOLDER


@pytest.mark.parametrize("secret", MISSING)
def test_production_refuses_to_start(configure, secret):
    configure("production", secret)
    with pytest.raises(hmac_mod.InternalHmacSecretMissingError, match="INTERNAL_AUDIT_HMAC_SECRET"):
        hmac_mod.ensure_internal_audit_hmac_secret()


def test_the_application_does_not_start_in_production_with_the_placeholder(configure):
    configure("production", PLACEHOLDER)
    with pytest.raises(hmac_mod.InternalHmacSecretMissingError), TestClient(real_app):
        pass


@pytest.mark.parametrize("environment", ["dev", "staging"])
def test_other_environments_start_with_a_warning(configure, caplog, environment):
    configure(environment, PLACEHOLDER)
    with caplog.at_level(logging.WARNING, logger=hmac_mod.__name__):
        hmac_mod.ensure_internal_audit_hmac_secret()
    assert "INTERNAL_AUDIT_HMAC_SECRET" in caplog.text


def test_production_starts_with_a_private_value(configure, caplog):
    configure("production", PRIVATE)
    with caplog.at_level(logging.WARNING, logger=hmac_mod.__name__):
        hmac_mod.ensure_internal_audit_hmac_secret()
    assert not caplog.records


@pytest.mark.parametrize("environment", ["dev", "staging", "production"])
@pytest.mark.parametrize("secret", MISSING)
def test_signatures_are_not_verified_without_a_private_value(configure, environment, secret):
    configure(environment, secret)
    assert _post_signed_with(secret) == 503


def test_signatures_are_verified_with_the_private_value(configure):
    configure("production", PRIVATE)
    assert _post_signed_with(PRIVATE) == 200
    assert _post_signed_with(PLACEHOLDER) == 401
