"""Run the SDK smoke with loopback OIDC and signed tool permissions."""

import asyncio
import base64
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from mcp_sdk_smoke import _format, run_smoke


def encoded(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def compact_jws(header, claims, sign):
    signed = f"{encoded(json.dumps(header).encode())}.{encoded(json.dumps(claims).encode())}"
    return f"{signed}.{encoded(sign(signed.encode()))}"


def redact(text, sensitive_values):
    for value in sensitive_values:
        text = text.replace(value, "[redacted]")
    # The gateway also generates its own signed client assertion.
    return re.sub(
        r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[redacted]", text
    )


def report_failure(log, message, sensitive_values, stages=()):
    print(message, file=sys.stderr)
    for stage in stages:
        print(redact(f"{stage.name}: {stage.detail}", sensitive_values), file=sys.stderr)
        if stage.data is not None:
            print(redact(str(stage.data), sensitive_values), file=sys.stderr)

    # Read complete lines without moving the running gateway's file offset.
    end = os.fstat(log.fileno()).st_size
    start = max(0, end - 32 * 1024)
    tail = os.pread(log.fileno(), end - start, start)
    if start:
        tail = tail.partition(b"\n")[2]
    tail = tail[: tail.rfind(b"\n") + 1]
    lines = redact(tail.decode("utf-8", errors="replace"), sensitive_values).splitlines()
    print("Gateway log tail", file=sys.stderr)
    print("\n".join(lines[-40:]) or "(empty)", file=sys.stderr)


def main():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_numbers()
    jwks = {
        "keys": [
            {
                "kty": "RSA",
                "kid": "smoke",
                "alg": "RS256",
                "use": "sig",
                "n": encoded(public.n.to_bytes(256, "big")),
                "e": "AQAB",
            }
        ]
    }
    tenant = "smoke-tenant"
    tool_name = "stoa_platform_info"
    service_access = "smoke-service-access"
    policy_key = ed25519.Ed25519PrivateKey.generate()
    policy_issuer = "stoa-control-plane"
    policy_audience = "stoa-gateway"
    issued_at = datetime.now(timezone.utc)
    policy_kid = f"cp-policy-{issued_at:%Y%m}-1"
    policy_jwks = {
        "keys": [
            {
                "kty": "OKP",
                "crv": "Ed25519",
                "kid": policy_kid,
                "alg": "EdDSA",
                "x": encoded(
                    policy_key.public_key().public_bytes(
                        serialization.Encoding.Raw, serialization.PublicFormat.Raw
                    )
                ),
            }
        ]
    }
    artifact = compact_jws(
        {"alg": "EdDSA", "typ": "stoa-tool-policy+jws", "kid": policy_kid},
        {
            "iss": policy_issuer,
            "aud": policy_audience,
            "tenant_id": tenant,
            "tenant_uuid": str(uuid4()),
            "version": 1,
            "issued_at": issued_at.isoformat(),
            "expires_at": (issued_at + timedelta(minutes=15)).isoformat(),
            "permissions": [{"mcp_server": "smoke", "tool": tool_name, "allowed": True}],
        },
        policy_key.sign,
    )

    class Peer(BaseHTTPRequestHandler):
        def send_body(self, payload, content_type="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/realms/stoa/.well-known/openid-configuration":
                body = {
                    "issuer": issuer,
                    "authorization_endpoint": issuer + "/auth",
                    "token_endpoint": issuer + "/protocol/openid-connect/token",
                    "jwks_uri": issuer + "/jwks",
                }
            elif path == "/realms/stoa/jwks":
                body = jwks
            elif path == f"/v1/tenants/{tenant}/tool-permissions/artifact":
                if self.headers.get("Authorization") != f"Bearer {service_access}":
                    self.send_error(401)
                    return
                self.send_body(artifact.encode(), "application/jose")
                return
            else:
                self.send_error(404)
                return
            self.send_body(json.dumps(body).encode())

        def do_POST(self):
            if self.path != "/realms/stoa/protocol/openid-connect/token":
                self.send_error(404)
                return
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            if not form.get("client_assertion"):
                self.send_error(401)
                return
            self.send_body(json.dumps({"access_token": service_access, "expires_in": 300}).encode())

        def log_message(self, *_):
            pass

    with tempfile.TemporaryDirectory() as credentials, ThreadingHTTPServer(
        ("127.0.0.1", 0), Peer
    ) as peer:
        service_key_path = Path(credentials) / "service-key.pem"
        service_key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        service_key_path.write_bytes(service_key_pem)
        policy_trust_path = Path(credentials) / "policy-trust.json"
        policy_trust_path.write_text(json.dumps(policy_jwks), encoding="utf-8")
        base = f"http://127.0.0.1:{peer.server_port}"
        issuer = base + "/realms/stoa"
        threading.Thread(target=peer.serve_forever, daemon=True).start()
        now = int(time.time())
        token = compact_jws(
            {"alg": "RS256", "kid": "smoke"},
            {
                "iss": issuer,
                "aud": "mcp-smoke",
                "sub": "smoke-user",
                "tenant_id": tenant,
                "iat": now,
                "exp": now + 300,
                "scope": "stoa:read",
            },
            lambda signed: key.sign(signed, padding.PKCS1v15(), hashes.SHA256()),
        )
        rejected_bearer = "dummy"
        sensitive_values = (
            token,
            rejected_bearer,
            service_access,
            artifact,
            jwks["keys"][0]["n"],
            policy_jwks["keys"][0]["x"],
            *service_key_pem.decode("ascii").splitlines(),
        )
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = {
            **os.environ,
            "STOA_HOST": "127.0.0.1",
            "STOA_PORT": str(port),
            "STOA_KEYCLOAK_URL": base,
            "STOA_KEYCLOAK_INTERNAL_URL": base,
            "STOA_KEYCLOAK_REALM": "stoa",
            "STOA_KEYCLOAK_CLIENT_ID": "mcp-smoke",
            "STOA_KEYCLOAK_CLIENT_KEY_PATH": str(service_key_path),
            "STOA_MCP_AUDIENCE": "mcp-smoke",
            "STOA_MCP_SERVER_ID": "smoke",
            "STOA_CONTROL_PLANE_URL": base,
            "STOA_POLICY_TRUST_JWKS_FILE": str(policy_trust_path),
            "STOA_POLICY_EXPECTED_ISSUER": policy_issuer,
            "STOA_POLICY_AUDIENCE": policy_audience,
            "STOA_OTEL_ENDPOINT": "",
        }
        binary = Path(sys.argv[1] if len(sys.argv) > 1 else "target/release/stoa-gateway").resolve()
        try:
            with tempfile.TemporaryFile() as log:
                with subprocess.Popen([str(binary)], env=env, stdout=log, stderr=log) as gateway:
                    try:
                        for _ in range(100):
                            if gateway.poll() is not None:
                                report_failure(
                                    log, "Gateway exited before readiness", sensitive_values
                                )
                                raise RuntimeError("local gateway exited before readiness")
                            try:
                                with urllib.request.urlopen(url + "/health", timeout=1):
                                    break
                            except (urllib.error.URLError, TimeoutError):
                                time.sleep(0.1)
                        else:
                            report_failure(log, "Gateway readiness timed out", sensitive_values)
                            raise RuntimeError("local gateway readiness timed out")
                        rejected = asyncio.run(run_smoke(url + "/mcp/sse", rejected_bearer, False))
                        rejected_ok = any(not result.ok for result in rejected)
                        if not rejected_ok:
                            report_failure(log, "Unsigned bearer accepted", sensitive_values, rejected)
                        assert rejected_ok, "unsigned bearer accepted"
                        print("Unsigned bearer rejected")
                        results = asyncio.run(run_smoke(url + "/mcp/sse", token, False))
                        ok, body = _format(results)
                        if not ok:
                            report_failure(
                                log,
                                "Authenticated MCP SDK smoke failed",
                                sensitive_values,
                                (result for result in results if not result.ok),
                            )
                        assert ok, "authenticated MCP SDK smoke failed"
                        catalog = next(
                            (result for result in results if result.name == "tools/list"), None
                        )
                        catalog_matches = (
                            catalog is not None
                            and [tool.name for tool in catalog.data.tools] == [tool_name]
                        )
                        if not catalog_matches:
                            report_failure(
                                log,
                                "Unexpected tool catalog",
                                sensitive_values,
                                (catalog,) if catalog is not None else (),
                            )
                        assert catalog_matches, "Unexpected tool catalog"
                        print(redact(body, sensitive_values))
                        print(f"Authenticated MCP SDK smoke PASS ({len(results)} stages)")
                    finally:
                        gateway.terminate()
                        try:
                            gateway.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            gateway.kill()
                            gateway.wait()
        finally:
            peer.shutdown()


if __name__ == "__main__":
    main()
