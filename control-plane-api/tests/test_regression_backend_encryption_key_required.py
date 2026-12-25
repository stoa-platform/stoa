"""Production without a private BACKEND_ENCRYPTION_KEY: refuse to start by default, warn when opted out.

The key counts as missing when unset or set to the public development key.
A key that is not a valid Fernet key is refused too. Setting
BACKEND_ENCRYPTION_KEY_REQUIRED=false turns the refusal into an error log and
uses the development key, so a deployment can still read what it stored with it.
"""

import base64
import logging

import pytest
from cryptography.fernet import Fernet

import src.services.encryption_service as enc_mod
from src.config import Settings, settings

MESSAGE = "BACKEND_ENCRYPTION_KEY is not set"


@pytest.fixture(autouse=True)
def _reset_fernet():
    enc_mod._fernet = None
    yield
    enc_mod._fernet = None


@pytest.fixture
def production_without_key(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", "")


@pytest.fixture
def default_mode(monkeypatch):
    """The default of the setting, whatever the environment of the test run says."""
    name = "BACKEND_ENCRYPTION_KEY_REQUIRED"
    monkeypatch.setattr(settings, name, Settings.model_fields[name].default)


@pytest.mark.parametrize(
    ("key", "error"),
    [
        ("", enc_mod.BackendEncryptionKeyMissingError),
        (enc_mod._DEV_FERNET_KEY.decode(), enc_mod.BackendEncryptionKeyMissingError),
        ("synthetic-not-a-fernet-key", enc_mod.BackendEncryptionKeyInvalidError),
    ],
    ids=["unset", "public-dev-key", "malformed"],
)
async def test_regression_production_does_not_start_without_a_private_key_by_default(
    default_mode, monkeypatch, key, error
):
    from src import main

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", key)
    with pytest.raises(error):
        async with main.lifespan(main.app):
            pass


def test_regression_production_never_encrypts_with_the_dev_key_by_default(default_mode, production_without_key):
    with pytest.raises(enc_mod.BackendEncryptionKeyMissingError):
        enc_mod.encrypt_auth_config({"k": "v"})


@pytest.mark.parametrize("environment", ["dev", "test", "staging"])
def test_regression_other_environments_start_without_a_key_by_default(default_mode, monkeypatch, environment):
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", "")
    enc_mod.ensure_backend_encryption_key()
    assert enc_mod.decrypt_auth_config(enc_mod.encrypt_auth_config({"k": "v"})) == {"k": "v"}


def test_opt_out_warns_and_keeps_running(production_without_key, monkeypatch, caplog):
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", False)
    with caplog.at_level(logging.ERROR, logger=enc_mod.__name__):
        enc_mod.ensure_backend_encryption_key()
        token = enc_mod.encrypt_auth_config({"k": "v"})
    assert enc_mod.decrypt_auth_config(token) == {"k": "v"}
    assert sum(MESSAGE in r.getMessage() for r in caplog.records) == 2


def test_required_mode_refuses_startup(production_without_key, monkeypatch, caplog):
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    with (
        caplog.at_level(logging.ERROR, logger=enc_mod.__name__),
        pytest.raises(enc_mod.BackendEncryptionKeyMissingError),
    ):
        enc_mod.ensure_backend_encryption_key()
    assert any(MESSAGE in r.getMessage() for r in caplog.records)


def test_required_mode_never_uses_dev_key(production_without_key, monkeypatch):
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    with pytest.raises(enc_mod.BackendEncryptionKeyMissingError):
        enc_mod.encrypt_auth_config({"k": "v"})
    assert enc_mod._fernet is None


@pytest.mark.parametrize("required", [False, True])
def test_key_present_passes_in_both_modes(monkeypatch, required, caplog):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", required)
    with caplog.at_level(logging.ERROR, logger=enc_mod.__name__):
        enc_mod.ensure_backend_encryption_key()
        token = enc_mod.encrypt_auth_config({"k": "v"})
    assert enc_mod.decrypt_auth_config(token) == {"k": "v"}
    assert not any(MESSAGE in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("required", [False, True])
def test_outside_production_keeps_dev_key(monkeypatch, required):
    monkeypatch.setattr(settings, "ENVIRONMENT", "dev")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", "")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", required)
    enc_mod.ensure_backend_encryption_key()
    assert enc_mod.decrypt_auth_config(enc_mod.encrypt_auth_config({"k": "v"})) == {"k": "v"}


def test_setting_reads_environment(monkeypatch):
    monkeypatch.setenv("BACKEND_ENCRYPTION_KEY_REQUIRED", "false")
    assert Settings().BACKEND_ENCRYPTION_KEY_REQUIRED is False


@pytest.mark.asyncio
async def test_lifespan_stops_when_required(production_without_key, monkeypatch):
    from src import main

    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    with pytest.raises(enc_mod.BackendEncryptionKeyMissingError):
        async with main.lifespan(main.app):
            pass


@pytest.fixture
def production_with_public_dev_key(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", enc_mod._DEV_FERNET_KEY.decode())


@pytest.mark.parametrize("padding", ["", " ", "\n"])
def test_public_dev_key_counts_as_missing(production_with_public_dev_key, monkeypatch, padding):
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", enc_mod._DEV_FERNET_KEY.decode() + padding)
    assert enc_mod._key_missing_in_production() is True


def _reencoded_dev_keys() -> list[str]:
    decoded = base64.urlsafe_b64decode(enc_mod._DEV_FERNET_KEY)
    return [base64.urlsafe_b64encode(decoded).decode(), base64.b64encode(decoded).decode()]


@pytest.mark.parametrize("encoded", _reencoded_dev_keys())
def test_public_dev_key_compared_on_decoded_bytes(production_with_public_dev_key, monkeypatch, encoded):
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", encoded)
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    assert enc_mod._key_missing_in_production() is True
    with pytest.raises(enc_mod.BackendEncryptionKeyMissingError):
        enc_mod.ensure_backend_encryption_key()


@pytest.mark.parametrize("value", ["!!!!", "c2hvcnQ", ""])
def test_undecodable_key_is_not_the_dev_key(value):
    assert enc_mod._is_public_dev_key(value) is False


def test_public_dev_key_comparison_uses_compare_digest(monkeypatch):
    calls = []
    real = enc_mod.hmac.compare_digest

    def spy(a, b):
        calls.append(True)
        return real(a, b)

    monkeypatch.setattr(enc_mod.hmac, "compare_digest", spy)
    assert enc_mod._is_public_dev_key(Fernet.generate_key()) is False
    assert calls


def test_public_dev_key_warns_when_opted_out(production_with_public_dev_key, monkeypatch, caplog):
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", False)
    with caplog.at_level(logging.ERROR, logger=enc_mod.__name__):
        enc_mod.ensure_backend_encryption_key()
        token = enc_mod.encrypt_auth_config({"k": "v"})
    assert enc_mod.decrypt_auth_config(token) == {"k": "v"}
    assert sum(MESSAGE in r.getMessage() for r in caplog.records) == 2


def test_public_dev_key_refused_when_required(production_with_public_dev_key, monkeypatch):
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    with pytest.raises(enc_mod.BackendEncryptionKeyMissingError):
        enc_mod.ensure_backend_encryption_key()
    with pytest.raises(enc_mod.BackendEncryptionKeyMissingError):
        enc_mod.encrypt_auth_config({"k": "v"})
    assert enc_mod._fernet is None


def test_public_dev_key_allowed_outside_production(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "dev")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", enc_mod._DEV_FERNET_KEY.decode())
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    enc_mod.ensure_backend_encryption_key()
    assert enc_mod.decrypt_auth_config(enc_mod.encrypt_auth_config({"k": "v"})) == {"k": "v"}


MALFORMED = ["synthetic-not-a-fernet-key", "c2hvcnQ=", "!!!!"]


@pytest.mark.parametrize("environment", ["production", "dev"])
@pytest.mark.parametrize("malformed", MALFORMED)
def test_malformed_key_refused_at_startup_when_required(monkeypatch, environment, malformed):
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", malformed)
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    with pytest.raises(enc_mod.BackendEncryptionKeyInvalidError) as excinfo:
        enc_mod.ensure_backend_encryption_key()
    assert malformed not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


def test_malformed_key_not_checked_at_startup_when_opted_out(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", MALFORMED[0])
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", False)
    enc_mod.ensure_backend_encryption_key()


@pytest.mark.asyncio
async def test_lifespan_stops_on_malformed_key_when_required(monkeypatch):
    from src import main

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY", MALFORMED[0])
    monkeypatch.setattr(settings, "BACKEND_ENCRYPTION_KEY_REQUIRED", True)
    with pytest.raises(enc_mod.BackendEncryptionKeyInvalidError):
        async with main.lifespan(main.app):
            pass
