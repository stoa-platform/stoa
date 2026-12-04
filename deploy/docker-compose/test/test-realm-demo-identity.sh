#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

python3 - "$(dirname "${BASH_SOURCE[0]}")/../init/keycloak-realm.json" <<'PY'
import json
import shutil
import subprocess
import sys
from pathlib import Path


def check(condition, message):
    if not condition:
        sys.exit(f"[FAIL] {message}")


realm_path = Path(sys.argv[1]).resolve()
realm = json.loads(realm_path.read_text(encoding="utf-8"))
demo_clients = {"control-plane-ui", "stoa-portal", "stoa-mcp-gateway", "control-plane-api"}
required_scopes = {"basic", "web-origins", "acr", "profile", "roles", "email", "stoa-identity"}
clients = {client["clientId"]: client for client in realm["clients"]}
for client_id in sorted(demo_clients):
    missing = required_scopes.difference(clients.get(client_id, {}).get("defaultClientScopes", []))
    check(not missing, f"{client_id} is missing default scopes: {', '.join(sorted(missing))}")

mappers = {scope["name"]: scope.get("protocolMappers", []) for scope in realm["clientScopes"]}
check(any(
    mapper.get("name") == "sub"
    and mapper.get("protocolMapper") == "oidc-sub-mapper"
    and mapper.get("config", {}).get("access.token.claim") == "true"
    for mapper in mappers.get("basic", [])
), "basic must map sub into access tokens")
check(any(
    mapper.get("protocolMapper") == "oidc-usermodel-attribute-mapper"
    and all(mapper.get("config", {}).get(key) == value for key, value in {
        "user.attribute": "tenant_id", "claim.name": "tenant_id", "access.token.claim": "true",
    }.items())
    for mapper in mappers.get("stoa-identity", [])
), "stoa-identity must map the tenant_id user attribute into access tokens")


def other_client_scopes(realm):
    return {
        client["clientId"]: (client.get("defaultClientScopes"), client.get("optionalClientScopes"))
        for client in realm["clients"] if client["clientId"] not in demo_clients
    }


git = shutil.which("git")
checkout = git and subprocess.run(
    [git, "-C", str(realm_path.parent), "rev-parse", "--show-toplevel"],
    capture_output=True, text=True,
)
if checkout and checkout.returncode == 0:
    root = Path(checkout.stdout.strip())
    baseline = json.loads(subprocess.check_output(
        [git, "-C", str(root), "show", f"HEAD:{realm_path.relative_to(root).as_posix()}"],
    ))
    check(other_client_scopes(realm) == other_client_scopes(baseline), "Other client scopes differ from HEAD")
else:
    print("[SKIPPED] Other client scope comparison requires a Git checkout and Git")

print("[PASS] Demo realm identity checks")
PY
