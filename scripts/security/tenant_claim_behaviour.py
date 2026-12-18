#!/usr/bin/env python3
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Check tenant claims using only a disposable local Keycloak 26.5.3 container."""

import base64
import json
import os
import secrets
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlencode

from tenant_claim_preapply import GroupAssignment, check_profile, inspect_realm

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "quay.io/keycloak/keycloak:26.5.3@sha256:5a236ae4dd8ece77490115bace15a11a4d15e9cbcf58a490b95a7da2cd71d32a"
REALM = "tenant-claim-check"
PROFILE_PROVIDER = "org.keycloak.userprofile.UserProfileProvider"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def docker(*args, context=None, env=None):
    command = ["docker"] + (["--context", context] if context else []) + list(args)
    result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=180)
    require(result.returncode == 0, "Docker operation failed")
    return result.stdout.strip()


def request(port, path, *, token=None, form=None, body=None, allowed=(200,)):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if form is not None:
        data = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    # Connect directly to loopback. Never follow redirects or use ambient proxies.
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET" if data is None else "POST", path, data, headers)
        response = conn.getresponse()
        require(response.status in allowed, f"Unexpected HTTP status {response.status}")
        raw = response.read()
        return response.status, json.loads(raw) if raw else None
    finally:
        conn.close()


def profile_config(realm):
    return json.loads(
        realm["components"][PROFILE_PROVIDER][0]["config"]["kc.user.profile.config"][0]
    )


def fixture(password):
    source = json.loads((ROOT / "deploy/docker-compose/init/keycloak-realm.json").read_text())
    mapper = json.loads((ROOT / "deploy/keycloak/tenant-id-mapper.json").read_text())
    check_profile(profile_config(source))
    users = []
    for name in ("assigned", "unassigned", "inherited"):
        users.append(
            {
                "username": name,
                "enabled": True,
                "email": name + "@example.test",
                "emailVerified": True,
                "firstName": "Fixture",
                "lastName": "User",
                "credentials": [{"type": "password", "value": password, "temporary": False}],
                "attributes": {"tenant_id": ["direct-value"]} if name == "assigned" else {},
                "groups": ["/parent/guarded-group"] if name == "inherited" else [],
                "clientRoles": {"account": ["manage-account", "view-profile"]},
            }
        )
    return {
        "realm": REALM,
        "enabled": True,
        "sslRequired": "none",
        "users": users,
        "components": {PROFILE_PROVIDER: source["components"][PROFILE_PROVIDER]},
        # Only the disposable realm deliberately carries a group assignment.
        "groups": [
            {
                "name": "parent",
                "subGroups": [
                    {"name": "guarded-group", "attributes": {"tenant_id": ["group-value"]}}
                ],
            }
        ],
        "clients": [
            {
                "clientId": "claim-check",
                "enabled": True,
                "publicClient": True,
                "directAccessGrantsEnabled": True,
                "defaultClientScopes": ["profile", "roles"],
                "protocol": "openid-connect",
                "protocolMappers": [mapper],
            }
        ],
    }


def claims(port, username, password):
    path = f"/realms/{REALM}/protocol/openid-connect"
    _, tokens = request(
        port,
        path + "/token",
        form={
            "grant_type": "password",
            "client_id": "claim-check",
            "username": username,
            "password": password,
            "scope": "openid",
        },
    )
    decoded = []
    for name in ("access_token", "id_token"):
        payload = tokens[name].split(".")[1]
        decoded.append(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))))
    _, userinfo = request(port, path + "/userinfo", token=tokens["access_token"])
    return tokens["access_token"], [*decoded, userinfo]


def check_claims(outputs, expected):
    require(len(outputs) == 3, "Missing claim output")
    for output in outputs:
        require(isinstance(output, dict), "Invalid claim output")
        if expected is None:
            require("tenant_id" not in output, "Absent claim expected")
        else:
            require(output.get("tenant_id") == expected, "Unexpected tenant claim value")


def verify(port, password, admin_password):
    _, admin = request(
        port,
        "/realms/master/protocol/openid-connect/token",
        form={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": "fixture-admin",
            "password": admin_password,
        },
    )
    admin_token = admin["access_token"]
    _, server = request(port, "/admin/serverinfo", token=admin_token)
    require(server["systemInfo"]["version"] == "26.5.3", "Keycloak version mismatch")
    realm = fixture(password)
    request(port, "/admin/realms", token=admin_token, body=realm, allowed=(201,))

    def get(path):
        return request(port, f"/admin/realms/{REALM}/" + path, token=admin_token)[1]

    profile = get("users/profile")
    require(
        profile.get("unmanagedAttributePolicy")
        == profile_config(realm).get("unmanagedAttributePolicy"),
        "Imported profile policy mismatch",
    )
    try:
        inspect_realm(get, 2)
    except GroupAssignment:
        print("PASS imported profile and nested group detection")
    else:
        raise RuntimeError("Expected group assignment to block apply")

    token, outputs = claims(port, "assigned", password)
    check_claims(outputs, "direct-value")
    print("PASS assigned: access token, ID token and userinfo")
    for name, expected in (
        ("unassigned", None),
        ("inherited", "group-value"),
    ):
        _, outputs = claims(port, name, password)
        check_claims(outputs, expected)
        label = "known guarded limitation" if name == "inherited" else "verified"
        print(f"PASS {name}: access token, ID token and userinfo ({label})")

    account = f"/realms/{REALM}/account/"
    _, user = request(port, account, token=token)
    user.pop("userProfileMetadata", None)
    user["firstName"] = "AllowedChange"
    request(port, account, token=token, body=user, allowed=(204,))
    matches = get("users?username=assigned&exact=true")
    require(len(matches) == 1, "Expected one assigned user")
    user_path = "users/" + matches[0]["id"]
    persisted = get(user_path)
    require(persisted["firstName"] == "AllowedChange", "Account write control failed")
    user.setdefault("attributes", {})["tenant_id"] = ["attempted-value"]
    status, _ = request(port, account, token=token, body=user, allowed=(204, 400))
    persisted = get(user_path)
    require(
        persisted.get("attributes", {}).get("tenant_id") == ["direct-value"],
        "Account API changed tenant_id",
    )
    print(
        f"PASS account API: allowed write verified; tenant_id unchanged via admin reread (HTTP {status})"
    )


def main():
    require(not os.environ.get("DOCKER_HOST"), "Use a local Docker context")
    context = docker("context", "show")
    endpoint = json.loads(docker("context", "inspect", context))[0]["Endpoints"]["docker"]["Host"]
    require(
        endpoint.startswith(("unix:///", "npipe:////./pipe/")),
        "Only a local Docker context is allowed",
    )
    password, admin_password = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    name = "tenant-claim-check-" + secrets.token_hex(6)
    env = {
        **os.environ,
        "KC_BOOTSTRAP_ADMIN_USERNAME": "fixture-admin",
        "KC_BOOTSTRAP_ADMIN_PASSWORD": admin_password,
    }
    container = docker(
        "run",
        "--detach",
        "--pull=never",
        "--rm",
        "--name",
        name,
        "--publish",
        "127.0.0.1::8080",
        "--env",
        "KC_BOOTSTRAP_ADMIN_USERNAME",
        "--env",
        "KC_BOOTSTRAP_ADMIN_PASSWORD",
        IMAGE,
        "start-dev",
        context=context,
        env=env,
    )
    try:
        bindings = json.loads(
            docker(
                "inspect", "--format", "{{json .NetworkSettings.Ports}}", container, context=context
            )
        )["8080/tcp"]
        require(
            len(bindings) == 1 and bindings[0]["HostIp"] == "127.0.0.1",
            "Container must be bound only to loopback",
        )
        port = int(bindings[0]["HostPort"])
        deadline = time.monotonic() + 120
        while True:
            try:
                request(port, "/realms/master/.well-known/openid-configuration")
                break
            except (RuntimeError, OSError, HTTPException):
                require(time.monotonic() < deadline, "Disposable Keycloak startup timed out")
                time.sleep(1)
        verify(port, password, admin_password)
    finally:
        docker("rm", "--force", container, context=context)
    print("PASS cleanup: disposable container removed")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Never emit HTTP bodies, Docker logs, credentials, tokens or local endpoints.
        print(f"FAIL tenant claim behaviour ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
