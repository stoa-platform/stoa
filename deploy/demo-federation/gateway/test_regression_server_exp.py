# regression for CAB-3260
import base64
import json
import sys
import time
from pathlib import Path

GATEWAY_DIR = str(Path(__file__).resolve().parent)
if GATEWAY_DIR not in sys.path:
    sys.path.insert(0, GATEWAY_DIR)

import server  # noqa: E402


def _b64url(payload: dict) -> str:
    raw = json.dumps(payload).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _build_unsigned_jwt(claims: dict) -> str:
    header = _b64url({"alg": "none", "typ": "JWT"})
    body = _b64url(claims)
    return f"{header}.{body}.sig"


def _tenant_and_issuer() -> tuple[str, str]:
    tenant = next(iter(server.TENANT_ACCEPTED_ISSUERS))
    issuer = sorted(server.TENANT_ACCEPTED_ISSUERS[tenant])[0]
    return tenant, issuer


def _call_do_get(claims: dict) -> tuple[int, dict]:
    tenant, _ = _tenant_and_issuer()
    handler = object.__new__(server.GatewayHandler)
    handler.path = f"/api/{tenant}/whoami"
    handler.headers = {"Authorization": f"Bearer {_build_unsigned_jwt(claims)}"}
    captured: dict = {}

    def _capture_send_json(code: int, body: dict) -> None:
        captured["status"] = code
        captured["body"] = body

    handler._send_json = _capture_send_json
    handler.do_GET()
    return captured["status"], captured["body"]


def test_regression_cab_3260_expired_exp():
    _, issuer = _tenant_and_issuer()
    status, body = _call_do_get({"iss": issuer, "exp": time.time() - 60})
    assert status == 401
    assert body == {"error": "Token expired or missing exp"}


def test_regression_cab_3260_missing_exp():
    _, issuer = _tenant_and_issuer()
    status, body = _call_do_get({"iss": issuer})
    assert status == 401
    assert body == {"error": "Token expired or missing exp"}


def test_regression_cab_3260_bool_exp():
    _, issuer = _tenant_and_issuer()
    status, body = _call_do_get({"iss": issuer, "exp": True})
    assert status == 401
    assert body == {"error": "Token expired or missing exp"}


def test_regression_cab_3260_string_exp():
    _, issuer = _tenant_and_issuer()
    status, body = _call_do_get({"iss": issuer, "exp": str(int(time.time() + 300))})
    assert status == 401
    assert body == {"error": "Token expired or missing exp"}


def test_regression_cab_3260_valid_exp():
    tenant, issuer = _tenant_and_issuer()
    exp = int(time.time() + 300)
    status, body = _call_do_get({"iss": issuer, "exp": exp})
    assert status == 200
    assert body["status"] == "authorized"
    assert body["tenant"] == tenant
    assert body["issuer"] == issuer
    assert body["expires_at"] == exp
