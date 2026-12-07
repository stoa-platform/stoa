#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT
trap 'printf "Demo regression failed at line %s\n" "$LINENO" >&2' ERR
fixture=$(cd -- "$fixture" && pwd -P)
compose_dir="$fixture/deploy/docker-compose"
env_file="$compose_dir/.env"
mkdir -p "$fixture/scripts/demo" "$compose_dir" "$fixture/bin"
cp "$repo_root/Makefile" "$fixture/"
cp "$repo_root/scripts/demo/"{gen-env,demo-up,demo-down}.sh "$fixture/scripts/demo/"
cp "$repo_root/deploy/docker-compose/"{.env.example,docker-compose.yml,docker-compose.demo.yml,docker-compose.demo-ecr.yml} "$compose_dir/"

export DOCKER_CALL="$fixture/docker-call"
export PATH="$fixture/bin:$PATH"
unset VOLUMES PORT_CONSOLE PORT_PORTAL PORT_GATEWAY
cat > "$fixture/bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$PWD" "$@" >> "$DOCKER_CALL"
case "$*" in
    'compose version --short') printf '%s\n' "${STUB_COMPOSE_VERSION:-v2.24.4-desktop.1}" ;;
    *' -f docker-compose.demo-ecr.yml --parallel 8 pull --policy missing') exit "${STUB_RETRY_STATUS:-0}" ;;
    *' pull --policy missing') exit "${STUB_PULL_STATUS:-0}" ;;
    *' port control-plane-ui 8080') printf '0.0.0.0:%s\n' "${PORT_CONSOLE:-${STUB_CONSOLE_PORT:-3000}}" ;;
    *' port portal 8080') printf '[::]:%s\n' "${PORT_PORTAL:-${STUB_PORTAL_PORT:-3002}}" ;;
    *' port stoa-gateway 8080') printf '0.0.0.0:%s\n' "${PORT_GATEWAY:-${STUB_GATEWAY_PORT:-8081}}" ;;
esac
EOF
chmod +x "$fixture/bin/docker"

version_call() {
    printf '%s\n' "$compose_dir" compose version --short
}

compose_call() {
    printf '%s\n' "$compose_dir" compose -f docker-compose.yml -f docker-compose.demo.yml \
        --profile demo "$@"
}

assert_calls() {
    diff - "$DOCKER_CALL"
    : > "$DOCKER_CALL"
}

assert_up() {
    {
        version_call
        compose_call --parallel 8 pull --policy missing
        compose_call up -d --no-build --pull never --wait --wait-timeout 300
        compose_call port control-plane-ui 8080
        compose_call port portal 8080
        compose_call port stoa-gateway 8080
    } | assert_calls
}

assert_addresses() {
    grep -Fxq "Console  http://localhost:$1" "$fixture/output"
    grep -Fxq "Portal   http://localhost:$2" "$fixture/output"
    grep -Fxq "Gateway  http://localhost:$3" "$fixture/output"
    if grep -Fqf "$fixture/generated-values" "$fixture/output"; then
        printf 'Demo output exposed a generated secret\n' >&2
        return 1
    fi
}

if STUB_COMPOSE_VERSION=2.24.3 make -C "$fixture" demo-up > "$fixture/output" 2>&1; then
    printf 'Demo startup accepted an unsupported Compose version\n' >&2
    exit 1
fi
version_call | assert_calls
grep -Fq 'Docker Compose 2.24.4 or newer is required' "$fixture/output"
[[ ! -e "$env_file" ]]

make -C "$fixture" demo-up > "$fixture/output" 2>&1
assert_up
awk -F= 'length($2) == 48 && $2 !~ /[^[:xdigit:]]/ { print $2 }' "$env_file" > "$fixture/generated-values"
[[ -s "$fixture/generated-values" ]]
assert_addresses 3000 3002 8081

cat >> "$env_file" <<'EOF'

PORT_CONSOLE=3300
PORT_PORTAL=${DEMO_PORTAL_PORT:-3302}
PORT_GATEWAY=8381 # custom port
EOF
cp "$env_file" "$fixture/saved-env"
STUB_CONSOLE_PORT=3300 STUB_PORTAL_PORT=3302 STUB_GATEWAY_PORT=8381 \
    make -C "$fixture" demo-up > "$fixture/output" 2>&1
cmp -s "$env_file" "$fixture/saved-env"
assert_up
assert_addresses 3300 3302 8381

PORT_CONSOLE=4000 PORT_PORTAL=4002 PORT_GATEWAY=9081 STUB_COMPOSE_VERSION=5.3.0 \
    make -C "$fixture" demo-up > "$fixture/output" 2>&1
cmp -s "$env_file" "$fixture/saved-env"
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
