#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
# Checks the demo realm JSON, default client scopes, and access-token mappers
# for sub and tenant_id. Compares other clients' scopes with BASE_REF, which
# defaults to the merge base with origin/main or, if unavailable, with main.
# This script is run manually. No CI workflow calls it yet.
#
# Usage:
#   bash deploy/docker-compose/test/test-realm-demo-identity.sh
#   BASE_REF=<git-ref> bash deploy/docker-compose/test/test-realm-demo-identity.sh
set -euo pipefail

python3 - "$(dirname "${BASH_SOURCE[0]}")/../init/keycloak-realm.json" <<'PY'
import json
import os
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


def git_run(*args):
    return subprocess.run(
        [git, "-C", str(realm_path.parent), *args], capture_output=True, text=True,
    )


checkout = git and git_run("rev-parse", "--show-toplevel")
if checkout and checkout.returncode == 0:
    root = Path(checkout.stdout.strip())
    base_ref = os.environ.get("BASE_REF")
    if not base_ref:
        for branch in ("origin/main", "main"):
            merge_base = git_run("merge-base", "HEAD", branch)
            if merge_base.returncode == 0:
                base_ref = merge_base.stdout.strip()
                break
        check(base_ref, "Cannot find a merge base with origin/main or main. Set BASE_REF.")

    baseline_path = f"{base_ref}:{realm_path.relative_to(root).as_posix()}"
    baseline_file = git_run("show", baseline_path)
    check(baseline_file.returncode == 0, f"Cannot read {baseline_path}")
    baseline = json.loads(baseline_file.stdout)
    check(
        other_client_scopes(realm) == other_client_scopes(baseline),
        f"Other client scopes differ from {base_ref}",
    )
else:
    print("[SKIPPED] Other client scope comparison requires a Git checkout and Git")

print("[PASS] Demo realm identity checks")
PY
