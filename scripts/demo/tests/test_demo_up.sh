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
mkdir -p "$fixture/scripts/demo" "$compose_dir" "$fixture/bin"
cp "$repo_root/Makefile" "$fixture/"
cp "$repo_root/scripts/demo/"{gen-env,demo-up,demo-down}.sh "$fixture/scripts/demo/"
cp "$repo_root/deploy/docker-compose/"{.env.example,docker-compose.yml,docker-compose.demo.yml} "$compose_dir/"

export DOCKER_CALL="$fixture/docker-call"
export PATH="$fixture/bin:$PATH"
unset VOLUMES PORT_CONSOLE PORT_PORTAL PORT_GATEWAY
cat > "$fixture/bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$PWD" "$@" >> "$DOCKER_CALL"
EOF
chmod +x "$fixture/bin/docker"

assert_compose() {
    printf '%s\n' "$compose_dir" compose -f docker-compose.yml -f docker-compose.demo.yml \
        --profile demo "$@" | diff - "$DOCKER_CALL"
    : > "$DOCKER_CALL"
}

assert_addresses() {
    grep -Fxq "Console  http://localhost:$1" "$fixture/output"
    grep -Fxq "Portal   http://localhost:$2" "$fixture/output"
    grep -Fxq "Gateway  http://localhost:$3" "$fixture/output"
    ! grep -Fqf "$fixture/generated-values" "$fixture/output"
}

make -C "$fixture" demo-up > "$fixture/output" 2>&1
assert_compose up -d --wait --wait-timeout 300
env_file="$compose_dir/.env"
awk -F= 'length($2) == 48 && $2 !~ /[^[:xdigit:]]/ { print $2 }' "$env_file" > "$fixture/generated-values"
[[ -s "$fixture/generated-values" ]]
assert_addresses 3000 3002 8081

printf '\n%s\n' 'PORT_CONSOLE=3300' 'PORT_PORTAL="3302"' 'PORT_GATEWAY=8381 # custom port' >> "$env_file"
cp "$env_file" "$fixture/saved-env"
make -C "$fixture" demo-up > "$fixture/output" 2>&1
cmp -s "$env_file" "$fixture/saved-env"
assert_compose up -d --wait --wait-timeout 300
assert_addresses 3300 3302 8381

make -C "$fixture" demo-down
assert_compose down
make -C "$fixture" demo-down VOLUMES=1
assert_compose down -v
printf 'Demo command regression passed\n'
