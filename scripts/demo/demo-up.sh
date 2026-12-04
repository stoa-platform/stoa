#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd -- "$script_dir/../../deploy/docker-compose"

if ! version=$(docker compose version --short 2>/dev/null) ||
    [[ ! $version =~ ^v?([0-9]+)\.([0-9]+)\.([0-9]+)($|[+-]) ]] ||
    (( 10#${BASH_REMATCH[1]} < 2 || (10#${BASH_REMATCH[1]} == 2 &&
        (10#${BASH_REMATCH[2]} < 24 || (10#${BASH_REMATCH[2]} == 24 && 10#${BASH_REMATCH[3]} < 4))) )); then
    printf 'Docker Compose 2.24.4 or newer is required to start the demo.\n' >&2
    exit 1
fi

if [[ ! -e .env && ! -L .env ]]; then
    "$script_dir/gen-env.sh"
fi

compose=(docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile demo)
"${compose[@]}" up -d --wait --wait-timeout 300

print_address() {
    local label=$1 service=$2 binding
    if binding=$("${compose[@]}" port "$service" 8080 2>/dev/null) &&
        [[ ${binding%%$'\n'*} =~ :([0-9]{1,5})$ ]] &&
        (( 10#${BASH_REMATCH[1]} > 0 && 10#${BASH_REMATCH[1]} <= 65535 )); then
        printf '%-8s http://localhost:%d\n' "$label" "$((10#${BASH_REMATCH[1]}))"
    else
        printf 'Could not determine the published port for %s.\n' "$label" >&2
        return 1
    fi
}

print_address Console control-plane-ui
print_address Portal portal
print_address Gateway stoa-gateway
