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
cat > "$env_file" <<'EOF'
# Dummy values for required Compose interpolations.

DEMO_DEMO_ORG_ALPHA_DEMO_ALPHA_PASSWORD=unused
DEMO_DEMO_ORG_BETA_DEMO_BETA_PASSWORD=unused
DEMO_IDP_SOURCE_ALPHA_ALICE_ALPHA_PASSWORD=unused
DEMO_IDP_SOURCE_ALPHA_BOB_ALPHA_PASSWORD=unused
DEMO_IDP_SOURCE_BETA_CAROL_BETA_PASSWORD=unused
DEMO_IDP_SOURCE_BETA_DAVE_BETA_PASSWORD=unused
E2E_DPOP_CLIENT_SECRET=unused
FEDERATION_ALPHA_BROKER_SECRET=unused
FEDERATION_DEMO_CLIENT_SECRET=unused
GATEWAY_API_KEY=unused
GRAFANA_OIDC_CLIENT_SECRET=unused
GRAFANA_PASSWORD=unused
IDENTITY_GOVERNANCE_CLIENT_SECRET=unused
KEYCLOAK_ADMIN_PASSWORD=unused
KEYCLOAK_CLIENT_SECRET=unused
LDAP_ADMIN_PASSWORD=unused
MCP_KEYCLOAK_CLIENT_SECRET=unused
OAUTH2_PROXY_CLIENT_SECRET=unused
OAUTH2_PROXY_COOKIE_SECRET=unused
OPENSEARCH_ADMIN_PASSWORD=unused
OPENSEARCH_DASHBOARDS_PASSWORD=unused
OPENSEARCH_LOGWRITER_PASSWORD=unused
OPENSEARCH_OIDC_CLIENT_SECRET=unused
OPENSEARCH_PASSWORD=unused
POSTGRES_PASSWORD=unused
EOF

# Shell variables take precedence over the fixture and the Compose defaults.
while IFS='=' read -r name _; do
  [[ -z $name || $name == \#* ]] && continue
  unset "$name"
done < "$env_file"
unset COMPOSE_PROFILES STOA_GATEWAY_TAG STOA_API_TAG STOA_CONSOLE_TAG STOA_PORTAL_TAG
unset PORT_API PORT_KEYCLOAK PORT_CONSOLE PORT_GATEWAY

render_config() {
  docker compose --env-file "$env_file" -f docker-compose.yml -f docker-compose.demo.yml \
    --profile "$1" config --format json
}

namespace=ghcr.io/stoa-platform
render_config demo | jq -e --arg namespace "$namespace" '
  .services
  | {
      "db-migrate": "control-plane-api:1.17.7@sha256:6b0d5c881836775464cc2dda701b133f6352a64cee9a7fb4e9b982963c6dd2d1",
      "control-plane-api": "control-plane-api:1.17.7@sha256:6b0d5c881836775464cc2dda701b133f6352a64cee9a7fb4e9b982963c6dd2d1",
      "control-plane-ui": "control-plane-ui:1.13.8@sha256:0a87959d275a95203c0641e35cd3ea9b8c229c68585e894313b8375e1142c794",
      "portal": "portal:1.6.4@sha256:bdb7bbd1edabdb23e9f42610b701221bc99a762119d256c6ba6a3152723b355b",
      "stoa-gateway": "stoa-gateway:0.9.50@sha256:32ad56e4579c7daa1f9b742008ac4098656bb5ef40399c3c54b48f080f0dc234",
      "stoa-gateway-link": "stoa-gateway:0.9.50@sha256:32ad56e4579c7daa1f9b742008ac4098656bb5ef40399c3c54b48f080f0dc234",
      "stoa-gateway-connect": "stoa-gateway:0.9.50@sha256:32ad56e4579c7daa1f9b742008ac4098656bb5ef40399c3c54b48f080f0dc234"
    } as $expected
  | . as $services
  | ($expected | to_entries[]) as $image
  | if $services[$image.key].image == "\($namespace)/\($image.value)" then true
    else error("Unexpected image for \($image.key)") end
' >/dev/null

# Regression check for the published portal's startup configuration.
render_config demo | jq -e '
  .services.portal.environment as $environment
  | {
      VITE_BASE_DOMAIN: "localhost",
      VITE_ENVIRONMENT: "development",
      VITE_API_URL: "http://localhost:8000",
      VITE_KEYCLOAK_URL: "http://localhost:8080",
      VITE_CONSOLE_URL: "http://localhost:3000",
      VITE_MCP_URL: "http://localhost:8081"
    }
  | to_entries[] as $expected
  | if $environment[$expected.key] == $expected.value then true
    else error("Unexpected portal runtime value for \($expected.key)") end
' >/dev/null

render_config '*' | jq -e '
  .services
  | if any(.[]; has("build") or has("container_name")) then
      error("A service still has a build or container_name key")
    elif .["db-migrate"].entrypoint != ["alembic", "upgrade", "head"] then
      error("db-migrate lost its Alembic entrypoint")
    elif any(.["stoa-gateway", "stoa-gateway-link", "stoa-gateway-connect"]; .healthcheck.disable != true) then
      error("Published gateways must have their healthchecks disabled")
    elif .["traffic-seeder"].depends_on["stoa-gateway"].condition != "service_started"
      or .["link-proxy"].depends_on["stoa-gateway-link"].condition != "service_started"
      or .["connect-proxy"].depends_on["stoa-gateway-connect"].condition != "service_started" then
      error("A service still waits for a disabled gateway healthcheck")
    else true end
' >/dev/null

# Image tags are pinned by digest, so STOA_*_TAG interpolation is not used.
# A remapped PORT_API must still reach the published portal at runtime.
PORT_API=18000 render_config demo | jq -e '
  .services
  | if .portal.environment.VITE_API_URL != "http://localhost:18000" then
      error("The portal API URL ignored PORT_API")
    else true end
' >/dev/null

printf 'Demo Compose overlay checks passed.\n'
