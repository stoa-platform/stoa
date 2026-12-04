#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../deploy/docker-compose"
set --
if [[ ${VOLUMES:-0} == 1 ]]; then
    set -- -v
fi

exec docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile demo down "$@"
