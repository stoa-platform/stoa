#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set +x
set -euo pipefail
exec </dev/null

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT
trap 'printf "Demo regression failed at line %s\n" "$LINENO" >&2' ERR
fixture=$(cd -- "$fixture" && pwd -P)
compose_dir="$fixture/deploy/docker-compose"
env_file="$compose_dir/.env"
mkdir -p "$fixture/scripts/demo" "$compose_dir/scripts" "$fixture/bin" "$fixture/specs/uac"
cp "$repo_root/Makefile" "$fixture/"
cp "$repo_root/scripts/demo/"{gen-env,demo-up,demo-down}.sh "$fixture/scripts/demo/"
cp "$repo_root/deploy/docker-compose/"{docker-compose.yml,docker-compose.demo.yml,docker-compose.demo-ecr.yml} "$compose_dir/"
cp "$repo_root/specs/uac/demo-httpbin.uac.json" "$fixture/specs/uac/"

sed '/^KEYCLOAK_ADMIN=/d' "$repo_root/deploy/docker-compose/.env.example" > "$compose_dir/.env.example"
printf '\nKEYCLOAK_ADMIN=bootstrap-admin\nDEMO_TENANT_ID=custom-demo\n' >> "$compose_dir/.env.example"
export CALL_LOG="$fixture/calls"
bash_dir=$(dirname -- "$BASH")
export PATH="$fixture/bin:$bash_dir:$PATH"
unset VOLUMES PORT_CONSOLE PORT_PORTAL PORT_GATEWAY PORT_KEYCLOAK DEMO_TENANT_ID
unset KEYCLOAK_ADMIN KEYCLOAK_ADMIN_PASSWORD
cat > "$fixture/bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$PWD" "$@" >> "$CALL_LOG"
case "$*" in
    'compose version --short') printf '%s\n' "${STUB_COMPOSE_VERSION:-v2.24.4-desktop.1}" ;;
    *' -f docker-compose.demo-ecr.yml --parallel 8 pull --policy missing') exit "${STUB_RETRY_STATUS:-0}" ;;
    *' pull --policy missing') exit "${STUB_PULL_STATUS:-0}" ;;
    *' port control-plane-ui 8080') printf '0.0.0.0:%s\n' "${PORT_CONSOLE:-${STUB_CONSOLE_PORT:-3000}}" ;;
    *' port portal 8080') printf '[::]:%s\n' "${PORT_PORTAL:-${STUB_PORTAL_PORT:-3002}}" ;;
    *' port stoa-gateway 8080') printf '0.0.0.0:%s\n' "${PORT_GATEWAY:-${STUB_GATEWAY_PORT:-8081}}" ;;
    *' port keycloak 8080') printf '127.0.0.1:8180\n' ;;
    *' config --environment')
        printf 'unknown flag: --environment\n' >&2
        exit 1
        ;;
    *' config --format json')
        python3 - "$@" <<'PY'
import json
import os
import sys
from pathlib import Path

dotenv = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines() if "=" in line)

def setting(name, default=""):
    return os.environ.get(name, dotenv.get(name)) or default

tenant = "demo-tenant" if "docker-compose.demo.yml" in sys.argv[1:] else setting("DEMO_TENANT_ID", "demo-tenant")
print(json.dumps({"services": {
    "keycloak": {"environment": {
        "KC_BOOTSTRAP_ADMIN_USERNAME": setting("KEYCLOAK_ADMIN", "admin"),
        "KC_BOOTSTRAP_ADMIN_PASSWORD": setting("KEYCLOAK_ADMIN_PASSWORD"),
    }},
    "stoa-gateway": {"environment": {
        "STOA_POLICY_BOOT_TENANTS": tenant,
    }},
}}))
PY
        ;;
esac
EOF
chmod +x "$fixture/bin/docker"

cat > "$compose_dir/scripts/demo_users.py" <<'EOF'
import os
import re
import sys
from pathlib import Path

assert os.tcgetpgrp(sys.stdin.fileno()) == os.getpgrp()
assert sys.argv[1:] == ["--show-once"]
password = next(line.split("=", 1)[1] for line in Path(".env").read_text().splitlines()
                if line.startswith("KEYCLOAK_ADMIN_PASSWORD="))
assert re.fullmatch(r"[0-9a-f]{48}", password)
if os.environ.get("STUB_HELPER_FAILURE"):
    password += "\n\\ $\n"
assert os.environ["KEYCLOAK_ADMIN_PASSWORD"] == password
with open(os.environ["CALL_LOG"], "a") as calls:
    print(os.getcwd(), Path(__file__).name, *sys.argv[1:],
          *(os.environ[name] for name in ("KEYCLOAK_ADMIN", "PORT_KEYCLOAK", "KEYCLOAK_URL", "DEMO_TENANT_ID")),
          sep="\n", file=calls)
if os.environ.get("STUB_HELPER_FAILURE"):
    sys.exit("Demo account helper failed")
accounts = Path("stub-accounts")
if not accounts.exists():
    accounts.write_text("demo-admin\ndemo-consumer\n")
    for account in accounts.read_text().splitlines():
        print(f"Presented {account}")
EOF

interactive_up() {
    python3 - make -C "$fixture" demo-up <<'PY' | tr -d '\r'
import os
import pty
import sys

sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))
PY
}

version_call() {
    printf '%s\n' "$compose_dir" compose version --short
}

compose_call() {
    printf '%s\n' "$compose_dir" compose -f docker-compose.yml -f docker-compose.demo.yml \
        --profile demo "$@"
}

assert_calls() {
    diff - "$CALL_LOG"
    : > "$CALL_LOG"
}

start_calls() {
    version_call
    compose_call --parallel 8 pull --policy missing
    compose_call up -d --no-build --pull never --wait --wait-timeout 300
}

provision_calls() {
    compose_call port keycloak 8080
    compose_call config --format json
    printf '%s\n' "$compose_dir" demo_users.py --show-once "${1:-bootstrap-admin}" 8180 http://localhost:8180 demo-tenant
}

summary_calls() {
    compose_call port control-plane-ui 8080
    compose_call port portal 8080
    compose_call port stoa-gateway 8080
}

assert_up() {
    { start_calls; summary_calls; } | assert_calls
}

generated_values() {
    awk -F= 'length($2) == 48 && $2 !~ /[^[:xdigit:]]/ { print $2 }' "$env_file"
}

assert_no_secret_leak() {
    if grep -Fqf <(generated_values) "$fixture/output"; then
        printf 'Demo output exposed a generated secret\n' >&2
        return 1
    fi
}

assert_addresses() {
    grep -Fxq "Console  http://localhost:$1" "$fixture/output"
    grep -Fxq "Portal   http://localhost:$2" "$fixture/output"
    grep -Fxq "Gateway  http://localhost:$3" "$fixture/output"
    assert_no_secret_leak
}

if STUB_COMPOSE_VERSION=2.24.3 make -C "$fixture" demo-up > "$fixture/output" 2>&1; then
    printf 'Demo startup accepted an unsupported Compose version\n' >&2
    exit 1
fi
version_call | assert_calls
grep -Fq 'Docker Compose 2.24.4 or newer is required' "$fixture/output"
[[ ! -e "$env_file" ]]

if ! KEYCLOAK_URL=http://ignored.invalid DEMO_TENANT_ID=override-demo interactive_up > "$fixture/output" 2>&1; then
    printf 'Interactive startup failed with the minimum supported Compose version\n' >&2
    grep -Fx 'Could not read the Compose settings for demo account provisioning.' "$fixture/output" >&2 || true
    exit 1
fi
{ start_calls; provision_calls; summary_calls; } | assert_calls
[[ -n $(generated_values) ]]
assert_addresses 3000 3002 8081
sed -n '/^Presented /p; /^Console  http:/p' "$fixture/output" |
    diff - <(printf '%s\n' 'Presented demo-admin' 'Presented demo-consumer' 'Console  http://localhost:3000')
[[ ! -e "$compose_dir/demo-users.txt" ]]
account_state=$(cksum < "$compose_dir/stub-accounts")

interactive_up > "$fixture/output" 2>&1
{ start_calls; provision_calls; summary_calls; } | assert_calls
assert_addresses 3000 3002 8081
if grep -q '^Presented ' "$fixture/output"; then
    printf 'Demo startup presented accounts again\n' >&2
    exit 1
fi
[[ $(cksum < "$compose_dir/stub-accounts") == "$account_state" ]]
[[ ! -e "$compose_dir/demo-users.txt" ]]

override_password=$(sed -n 's/^KEYCLOAK_ADMIN_PASSWORD=//p' "$env_file")$'\n\\ $\n'
if KEYCLOAK_ADMIN=override-admin KEYCLOAK_ADMIN_PASSWORD=$override_password DEMO_TENANT_ID=override-demo \
    STUB_HELPER_FAILURE=1 interactive_up > "$fixture/output" 2>&1; then
    printf 'Demo startup succeeded after account provisioning failed\n' >&2
    exit 1
fi
{ start_calls; provision_calls override-admin; } | assert_calls
grep -Fxq 'Demo account helper failed' "$fixture/output"
if grep -Eq '^(Console|Portal|Gateway) +http:' "$fixture/output"; then
    printf 'Demo startup printed its success summary after account provisioning failed\n' >&2
    exit 1
fi
assert_no_secret_leak

KEYCLOAK_ADMIN='' DEMO_TENANT_ID='' interactive_up > "$fixture/output" 2>&1
{ start_calls; provision_calls admin; summary_calls; } | assert_calls
assert_addresses 3000 3002 8081

cat >> "$env_file" <<'EOF'

PORT_CONSOLE=3300
PORT_PORTAL=${DEMO_PORTAL_PORT:-3302}
PORT_GATEWAY=8381 # custom port
EOF
saved_env=$(cksum < "$env_file")
STUB_CONSOLE_PORT=3300 STUB_PORTAL_PORT=3302 STUB_GATEWAY_PORT=8381 \
    make -C "$fixture" demo-up > "$fixture/output" 2>&1
[[ $(cksum < "$env_file") == "$saved_env" ]]
assert_up
grep -Fxq 'Demo account provisioning omitted (no interactive terminal).' "$fixture/output"
assert_addresses 3300 3302 8381

PORT_CONSOLE=4000 PORT_PORTAL=4002 PORT_GATEWAY=9081 STUB_COMPOSE_VERSION=5.3.0 \
    make -C "$fixture" demo-up > "$fixture/output" 2>&1
[[ $(cksum < "$env_file") == "$saved_env" ]]
assert_up
assert_addresses 4000 4002 9081

if STUB_CONSOLE_PORT=99999 make -C "$fixture" demo-up > "$fixture/output" 2>&1; then
    printf 'Demo startup accepted an invalid published port\n' >&2
    exit 1
fi
{
    version_call
    compose_call --parallel 8 pull --policy missing
    compose_call up -d --no-build --pull never --wait --wait-timeout 300
    compose_call port control-plane-ui 8080
} | assert_calls
grep -Fq 'Could not determine the published port for Console' "$fixture/output"

STUB_PULL_STATUS=1 make -C "$fixture" demo-up > "$fixture/output" 2>&1
{
    version_call
    compose_call --parallel 8 pull --policy missing
    compose_call -f docker-compose.demo-ecr.yml --parallel 8 pull --policy missing
    compose_call -f docker-compose.demo-ecr.yml up -d --no-build --pull never --wait --wait-timeout 300
    compose_call -f docker-compose.demo-ecr.yml port control-plane-ui 8080
    compose_call -f docker-compose.demo-ecr.yml port portal 8080
    compose_call -f docker-compose.demo-ecr.yml port stoa-gateway 8080
} | assert_calls
grep -Fq 'Retrying the demo pulls with the OpenSearch mirror at public.ecr.aws' "$fixture/output"

if STUB_PULL_STATUS=1 STUB_RETRY_STATUS=1 make -C "$fixture" demo-up > "$fixture/output" 2>&1; then
    printf 'Demo startup continued after a failed image pull\n' >&2
    exit 1
fi
{
    version_call
    compose_call --parallel 8 pull --policy missing
    compose_call -f docker-compose.demo-ecr.yml --parallel 8 pull --policy missing
} | assert_calls

make -C "$fixture" demo-down
compose_call down | assert_calls
make -C "$fixture" demo-down VOLUMES=1
compose_call down -v | assert_calls
printf 'Demo command regression passed\n'
