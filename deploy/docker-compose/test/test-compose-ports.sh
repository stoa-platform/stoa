#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

if ! docker compose version >/dev/null 2>&1; then
  printf 'Docker Compose is required.\n' >&2
  exit 1
fi
if ! command -v jq >/dev/null 2>&1; then
  printf 'jq is required.\n' >&2
  exit 1
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

env_file=$(mktemp)
trap 'rm -f -- "$env_file"' EXIT
{
  grep -oE '\$\{[A-Za-z_][A-Za-z0-9_]*:\?' docker-compose.yml |
    sed -E 's/^\$\{//; s/:\?$/=unused/' | sort -u
  printf '%s\n' GRAFANA_OIDC_CLIENT_SECRET=unused OAUTH2_PROXY_COOKIE_SECRET=unused
} > "$env_file"

render_config() {
  # Isolate test inputs from the local .env and exported Compose overrides.
  env -i PATH="$PATH" HOME="$HOME" DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}" "$@" \
    docker compose --env-file "$env_file" -f docker-compose.yml config --format json
}

check_config() {
  local api="http://localhost:$1" keycloak="http://localhost:$2" gateway="http://localhost:$3"
  local console="http://localhost:$4" portal="http://localhost:$5" tenant="$6"

  jq -e --arg api "$api" --arg keycloak "$keycloak" --arg gateway "$gateway" \
    --arg console "$console" --arg portal "$portal" --arg tenant "$tenant" '
    .services as $services
    | $services["control-plane-api"].environment as $control_api
    | ($control_api.STOA_ENVIRONMENTS | fromjson | map(select(.is_current)) | .[0].endpoints) as $endpoints
    | $services.portal.environment as $portal_env
    | $services["control-plane-ui"].environment as $console_env
    | if ($control_api.CORS_ORIGINS | split(",")) !=
         [$console, $portal, "http://console.stoa.local", "http://portal.stoa.local"] then
        error("CORS_ORIGINS does not match the Console and Portal origins")
      elif $endpoints.api_url != $api or $endpoints.keycloak_url != $keycloak or $endpoints.mcp_url != $gateway then
        error("STOA_ENVIRONMENTS does not match the local API, Keycloak, and gateway URLs")
      elif $services["stoa-gateway"].environment.STOA_POLICY_BOOT_TENANTS != $tenant then
        error("STOA_POLICY_BOOT_TENANTS does not match the demo tenant")
      elif $portal_env.VITE_API_URL != $api or $portal_env.VITE_KEYCLOAK_URL != $keycloak
        or $portal_env.VITE_MCP_URL != $gateway or $portal_env.VITE_CONSOLE_URL != $console then
        error("Portal runtime URLs do not match the local stack")
      elif any($services.portal.build.args | to_entries[]; $portal_env[.key] != .value) then
        error("Portal build arguments and runtime settings differ")
      elif $console_env.VITE_API_URL != $api or $console_env.VITE_KEYCLOAK_URL != $keycloak
        or $console_env.VITE_MCP_GATEWAY_URL != $gateway or $console_env.VITE_PORTAL_URL != $portal then
        error("Console runtime URLs do not match the local stack")
      else true end
  ' >/dev/null
}

render_config | check_config 8000 8080 8081 3000 3002 demo-tenant
printf 'Default ports and boot tenant passed.\n'

render_config PORT_API=18000 PORT_KEYCLOAK=18080 PORT_GATEWAY=18081 \
  PORT_CONSOLE=13000 PORT_PORTAL=13002 DEMO_TENANT_ID=custom-demo |
  check_config 18000 18080 18081 13000 13002 custom-demo
printf 'Remapped ports and custom boot tenant passed.\n'
