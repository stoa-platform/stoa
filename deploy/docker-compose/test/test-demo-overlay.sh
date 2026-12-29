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
unset PORT_API PORT_KEYCLOAK PORT_CONSOLE PORT_GATEWAY PORT_GATEWAY_STAGING
unset VITE_TEST_GATEWAY_URL VITE_PORTAL_MODE
unset STOA_DISABLE_AUTH POSTGRES_USER POSTGRES_DB

render_config() {
  docker compose --env-file "$env_file" -f docker-compose.yml -f docker-compose.demo.yml \
    --profile "$1" "${@:2}" config --format json
}

gateway_image=ghcr.io/stoa-platform/stoa-gateway:sha-51d5bef@sha256:9c2beacceb299fe7f09a7cee55a474f09f53480df6d108e1d8f3c57f22b8f611
api_image=ghcr.io/stoa-platform/control-plane-api:sha-ff0f03a@sha256:07f4738e8f8920fe703407dd984edef052beab9b2bc715b43c83a0a91852b202
render_config demo | jq -e --arg api_image "$api_image" --arg gateway_image "$gateway_image" '
  .services as $services
  | if $services | has("stoa-seeder") then error("The seeder requires the seed profile") else . end
  | {
      "demo-policy-init": $api_image,
      "db-migrate": $api_image,
      "control-plane-api": $api_image,
      "control-plane-ui": "ghcr.io/stoa-platform/control-plane-ui:sha-ff0f03a@sha256:9d58bd79155bd5570a5ed4cd58b794aba438eb6400a049d58ecefa6c7347c2bb",
      "portal": "ghcr.io/stoa-platform/portal:sha-ff0f03a@sha256:929416951938513068dad7375b07753a758b8b2f5dc2b4d0e80cfe8ee1da5979",
      "stoa-gateway": $gateway_image,
      "stoa-gateway-staging": $gateway_image,
      "stoa-gateway-link": $gateway_image,
      "stoa-gateway-connect": $gateway_image
    }
  | to_entries[] as $image
  | if $services[$image.key].image == $image.value then true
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
      VITE_MCP_URL: "http://localhost:8081",
      VITE_TEST_GATEWAY_URL: "http://localhost:8081",
      VITE_PORTAL_MODE: "non-production"
    }
  | to_entries[] as $expected
  | if $environment[$expected.key] == $expected.value then true
    else error("Unexpected portal runtime value for \($expected.key)") end
' >/dev/null

PORT_GATEWAY=18081 render_config demo | jq -e '
  def published: [.ports[]? | select(.target == 8080) | .published | tostring];
  .services
  | if .portal.environment.VITE_TEST_GATEWAY_URL != "http://localhost:18081"
      or .portal.environment.VITE_MCP_URL != "http://localhost:18081"
      or .portal.environment.VITE_PORTAL_MODE != "non-production" then
      error("Portal sandbox and MCP must follow PORT_GATEWAY in non-production mode")
    elif (.["stoa-gateway"] | published) != ["18081"]
      or (.["stoa-gateway-staging"] | published) != ["8084"] then
      error("PORT_GATEWAY must remap only the development gateway")
    else true end
' >/dev/null

render_config '*' | jq -e --arg api_image "$api_image" '
  .services
  | if any(.[]; has("build") or has("container_name")) then
      error("A service still has a build or container_name key")
    elif .["stoa-seeder"].image != .["control-plane-api"].image
      or .["control-plane-api"].image != $api_image then
      error("The optional seeder must use the pinned API image")
    elif .["db-migrate"].entrypoint != ["alembic", "upgrade", "head"] then
      error("db-migrate lost its Alembic entrypoint")
    elif .["data-prepper"].image != "mirror.gcr.io/opensearchproject/data-prepper:2.14.0@sha256:d9f44eec35ae19d967eaa0baf7dd21b7e29afa573ea302aaf818fcb2b9a0424e" then
      error("Data Prepper must use the multi-platform demo index")
    elif any(.["stoa-gateway", "stoa-gateway-link", "stoa-gateway-connect"];
      .healthcheck.disable == true or .healthcheck.test != ["CMD", "/app/stoa-gateway", "healthcheck"]) then
      error("Published gateways must have an enabled /app/stoa-gateway healthcheck in exec form")
    elif .["traffic-seeder"].depends_on["stoa-gateway"].condition != "service_started"
      or .["link-proxy"].depends_on["stoa-gateway-link"].condition != "service_started"
      or .["connect-proxy"].depends_on["stoa-gateway-connect"].condition != "service_started" then
      error("A demo gateway dependency no longer uses service_started")
    else true end
' >/dev/null

# The OpenSearch registry fallback changes only the registry hostname.
diff -u \
  <(render_config demo | jq -S '.services | map_values(.image)') \
  <(render_config demo -f docker-compose.demo-ecr.yml | jq -S '
    .services | map_values(.image | sub("^public[.]ecr[.]aws/opensearchproject/"; "mirror.gcr.io/opensearchproject/"))
  ')
render_config demo -f docker-compose.demo-ecr.yml | jq -e '
  [.services[] | select(.image | startswith("public.ecr.aws/opensearchproject/"))] | length == 5
' >/dev/null

# Signed tool policy wiring: one private key per runtime, no bypass.
server_id=6e2f8c1a-4d3b-4f7e-9a15-0c8b7d6e5f42
render_config demo | jq -e --arg api_image "$api_image" --arg server_id "$server_id" \
  --arg contract_source "$(pwd -P)/.demo-runtime/uac-contracts.json" '
  def mounts($service): [$service.volumes[]? | {type, source, target, read_only: (.read_only // false)}];
  def users_of($volume): [to_entries[] | select(any(.value.volumes[]?; .source == $volume)) | .key] | sort;
  .services
  | .["control-plane-api"] as $api
  | .["stoa-gateway"] as $gateway
  | .["demo-policy-init"] as $init
  | .["demo-policy-seed"] as $seed
  | .keycloak as $keycloak
  | if $api.user != "1000:1000" or $gateway.user != "1000:1000" then
      error("API and gateway must run as UID 1000")
    elif mounts($api) != [{type: "volume", source: "demo-policy-signer", target: "/run/stoa-policy", read_only: true}] then
      error("The API must only mount the signer volume, read-only")
    elif mounts($gateway) != [
        {type: "volume", source: "demo-policy-gateway", target: "/run/stoa-policy", read_only: true},
        {type: "bind", source: $contract_source, target: "/run/stoa-uac-contracts.json", read_only: true}
      ] then
      error("The gateway must mount its policy volume and contract snapshot read-only")
    elif $gateway.environment.STOA_CONTRACT_STATE_PATH != "/run/stoa-uac-contracts.json"
      or any($gateway.volumes[] | select(.source == $contract_source); (.bind.create_host_path // false)) then
      error("The gateway must restore contracts from the prepared snapshot")
    elif any(.["stoa-gateway", "stoa-gateway-staging"];
      .environment.STOA_POC_OUTBOUND_ALLOWED_ORIGINS != "http://mock-backend:9090") then
      error("Demo gateways must allow only the mock-backend origin for private outbound requests")
    elif users_of("demo-policy-signer") != ["control-plane-api", "demo-policy-init"]
      or users_of("demo-policy-gateway") != ["demo-policy-init", "stoa-gateway"]
      or users_of("demo-keycloak-import") != ["demo-policy-init", "keycloak"] then
      error("A staged policy volume is shared with an unexpected service")
    elif any(.[]; any(.volumes[]?; (.source // "") | test("mcp-invoker\\.pem$"))) then
      error("The MCP invoker private key must stay on the host")
    elif $api.environment.STOA_POLICY_SIGNING_KEY_FILE != "/run/stoa-policy/signing.pem"
      or $api.environment.STOA_POLICY_ISSUER != $gateway.environment.STOA_POLICY_EXPECTED_ISSUER
      or $api.environment.STOA_POLICY_AUDIENCE != $gateway.environment.STOA_POLICY_AUDIENCE
      or $api.environment.STOA_DISABLE_AUTH != "false" then
      error("API signing settings are not coherent with the gateway")
    elif $gateway.environment != ($gateway.environment + {
        STOA_KEYCLOAK_URL: "http://localhost:8080",
        STOA_KEYCLOAK_INTERNAL_URL: "http://keycloak:8080",
        STOA_KEYCLOAK_REALM: "stoa",
        STOA_KEYCLOAK_CLIENT_ID: "stoa-demo-policy-reader",
        STOA_KEYCLOAK_CLIENT_KEY_PATH: "/run/stoa-policy/client.pem",
        STOA_KEYCLOAK_CLIENT_ASSERTION_AUDIENCE: "http://localhost:8080/realms/stoa/protocol/openid-connect/token",
        STOA_MCP_AUDIENCE: "stoa-demo-mcp",
        STOA_MCP_SERVER_ID: $server_id,
        STOA_POLICY_ENABLED: "true",
        STOA_POLICY_BOOT_TENANTS: "demo-tenant",
        STOA_POLICY_TRUST_JWKS_FILE: "/run/stoa-policy/trust.jwks.json"
      }) then
      error("Unexpected gateway policy settings")
    elif any($gateway.environment | keys[]; test("CLIENT_SECRET|SIGNING_KEY")) then
      error("The gateway must not receive a client secret or the signer")
    elif any(.[]; .environment.STOA_POLICY_SIGNING_KEY_FILE != null and . != $api) then
      error("Only the API may be configured with the signer")
    elif [.["stoa-gateway-link"], .["stoa-gateway-connect"]] | any(.environment.STOA_KEYCLOAK_CLIENT_KEY_PATH != null) then
      error("Policy reader settings leaked to another gateway")
    elif $init.image != $api_image or $init.network_mode != "none" or ($init.ports // []) != []
      or $init.entrypoint != ["python", "-I", "-c"] then
      error("The policy init must be an offline one-shot of the pinned API image")
    elif any($init.volumes[] | select(.type == "bind"); .read_only != true or (.bind.create_host_path // false)) then
      error("Policy init inputs must be read-only and must already exist")
    elif $keycloak.depends_on["demo-policy-init"].condition != "service_completed_successfully"
      or $api.depends_on["demo-policy-init"].condition != "service_completed_successfully"
      or $api.depends_on["demo-policy-seed"].condition != "service_completed_successfully" then
      error("Keycloak and the API must wait for the policy one-shots")
    elif [mounts($keycloak)[] | select(.target | startswith("/opt/keycloak/data/import"))]
      != [{type: "volume", source: "demo-keycloak-import", target: "/opt/keycloak/data/import", read_only: true}] then
      error("Keycloak must import only the staged realm directory")
    elif $keycloak.environment.KC_HOSTNAME != "http://localhost:8080" then
      error("The public Keycloak issuer changed")
    elif $seed.depends_on["db-migrate"].condition != "service_completed_successfully" then
      error("The policy seed must wait for migrations")
    elif ($seed.command | join(" ") | ascii_upcase | test("\\b(UPDATE|DELETE|TRUNCATE|DROP|ALTER|GRANT)\\b"))
      or ($seed.command | join(" ") | test($server_id) | not) then
      error("The policy seed must be insert-only for the fixed server ID")
    elif ($seed.command | join(" ") | test("demo_httpbin_get") | not) then
      error("The policy seed must include demo_httpbin_get")
    else true end
' >/dev/null

# The staged import directory must keep every other stock Keycloak import.
docker compose --env-file "$env_file" -f docker-compose.yml --profile '*' config --format json |
  jq -e --argjson overlay "$(render_config '*')" '
    [.services.keycloak.volumes[]
      | select(.target | startswith("/opt/keycloak/data/import/"))
      | .target | ltrimstr("/opt/keycloak/data/import/") | rtrimstr("-realm.json")
      | select(. != "stoa")] as $imports
    | ($overlay.services["demo-policy-init"].command | join("\n")) as $script
    | if ($imports | length) > 0 and all($imports[]; . as $name | $script | contains("\"\($name)\""))
      then true else error("The policy init no longer reproduces every stock Keycloak import") end
' >/dev/null

# The client assertion audience follows the public Keycloak port.
PORT_KEYCLOAK=18080 render_config demo | jq -e '
  .services
  | if .["stoa-gateway"].environment.STOA_KEYCLOAK_CLIENT_ASSERTION_AUDIENCE
      != "http://localhost:18080/realms/stoa/protocol/openid-connect/token"
      or .keycloak.environment.KC_HOSTNAME != "http://localhost:18080" then
      error("The client assertion audience ignored PORT_KEYCLOAK")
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
