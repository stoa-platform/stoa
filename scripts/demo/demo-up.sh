#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd -- "$script_dir/../../deploy/docker-compose"

if [[ ! -e .env && ! -L .env ]]; then
    "$script_dir/gen-env.sh"
fi

docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile demo up -d --wait --wait-timeout 300

awk '
    /^[[:space:]]*(export[[:blank:]]+)?PORT_(CONSOLE|PORTAL|GATEWAY)[[:blank:]]*[=:]/ {
        sub(/^[[:space:]]*(export[[:blank:]]+)?/, "")
        split($0, assignment, /[=:]/)
        key = assignment[1]
        sub(/[[:blank:]]+$/, "", key)
        sub(/^[^=:]*[=:][[:blank:]]*/, "")
        sub(/[[:blank:]]+#.*$/, "")
        sub(/[[:space:]]+$/, "")
        if ($0 ~ /^("[0-9]+"|\047[0-9]+\047)$/) $0 = substr($0, 2, length($0) - 2)
        ports[key] = ($0 ~ /^[0-9]+$/ && length($0) <= 5) ? $0 : ""
    }
    END {
        print "Console  http://localhost:" (ports["PORT_CONSOLE"] ? ports["PORT_CONSOLE"] : 3000)
        print "Portal   http://localhost:" (ports["PORT_PORTAL"] ? ports["PORT_PORTAL"] : 3002)
        print "Gateway  http://localhost:" (ports["PORT_GATEWAY"] ? ports["PORT_GATEWAY"] : 8081)
    }
' .env
