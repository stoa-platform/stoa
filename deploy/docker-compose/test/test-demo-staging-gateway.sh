#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

registration_probe=regression-key
alternate_registration_probe=alternate-key

if ! docker compose version >/dev/null 2>&1; then
  printf 'Docker Compose 2.24.4 or newer is required.\n' >&2
  exit 1
fi
if ! command -v jq >/dev/null 2>&1; then
  printf 'jq is required.\n' >&2
  exit 1
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

# Only synthetic values reach Compose, even when a local .env exists.
required_env=()
while IFS= read -r name; do
  required_env+=("$name=unused")
done < <(awk '
  /^[[:space:]]*#/ { next }
  { while (match($0, /[$][{][A-Za-z_][A-Za-z_0-9]*:[?]/)) {
      print substr($0, RSTART + 2, RLENGTH - 4)
      $0 = substr($0, RSTART + RLENGTH)
    }
  }
' docker-compose.yml docker-compose.demo.yml | sort -u)

render_config() {
  env -i PATH="$PATH" HOME="$HOME" DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}" \
    DOCKER_HOST=unix:///dev/null GRAFANA_OIDC_CLIENT_SECRET=unused OAUTH2_PROXY_COOKIE_SECRET=unused \
    "${required_env[@]}" "$@" \
    docker compose --env-file /dev/null -f docker-compose.yml -f docker-compose.demo.yml \
    --profile demo config --no-env-resolution --format json
}

check_config() {
  jq -e --arg dev_port "$1" --arg staging_port "$2" --arg registration_key "$3" '
    def published: [.ports[]? | select(.target == 8080) | .published | tostring];
    def policy_volume: .volumes[] | select(.target == "/run/stoa-policy") | .source;
    def snapshot: .volumes[] | select(.target == "/run/stoa-uac-contracts.json");
    .services as $services
    | $services["stoa-gateway"] as $dev
    | $services["stoa-gateway-staging"] as $staging
    # The Connect showcase also uses edge-mcp but does not register with the API.
    | if ([$services | to_entries[] | select(.value.environment.STOA_GATEWAY_MODE == "edge-mcp"
                                            and .key != "stoa-gateway-connect") | .key]
          | sort) != ["stoa-gateway", "stoa-gateway-staging"]
        or [$dev.environment.STOA_ENVIRONMENT, $staging.environment.STOA_ENVIRONMENT] != ["dev", "staging"] then
        error("Expected exactly the dev and staging edge gateways")
      elif $staging.image != $dev.image or ($dev.image | test(":[^@]+@sha256:[0-9a-f]{64}$") | not) then
        error("Both gateways must use the same tag and digest")
      elif any($dev, $staging; has("build") or has("container_name") or has("hostname")
                               or has("extra_hosts") or any(.ports[]?; has("host_ip")))
        or $staging.environment.STOA_HOST != $dev.environment.STOA_HOST
        or ($staging.environment | has("STOA_ADVERTISE_URL")) then
        error("The gateways must not build locally, fix a container name, or bind to a fixed host")
      elif any($dev, $staging; (.ports | length) != 1)
        or ($dev | published) != [$dev_port] or ($staging | published) != [$staging_port]
        or $dev_port == $staging_port then
        error("The gateways must publish distinct, configurable ports")
      elif any($dev, $staging; (.volumes | length) != 2 or (any(.volumes[]?;
          .target == "/run/stoa-policy" and .type == "volume" and .read_only == true) | not))
        or any($dev, $staging; .environment.STOA_CONTRACT_STATE_PATH != "/run/stoa-uac-contracts.json"
          or (any(snapshot; .type == "bind" and .read_only == true and (.bind.create_host_path != true)) | not))
        or ($dev | snapshot.source) != ($staging | snapshot.source)
        or ($dev | policy_volume) == ($staging | policy_volume)
        or any($dev, $staging; policy_volume as $source
          | all($services["demo-policy-init"].volumes[]?; .source != $source or .read_only == true)) then
        error("Gateways need separate initialized policy volumes and the same UAC snapshot, all read-only")
      elif $staging.user != "1000:1000" or $staging.healthcheck.disable == true
        or $staging.healthcheck.test != ["CMD", "/app/stoa-gateway", "healthcheck"]
        or $staging.depends_on != $dev.depends_on then
        error("Staging must preserve the published gateway runtime settings and dependencies")
      elif $staging.environment.STOA_POLICY_PATH != "/etc/stoa/policies/default.rego"
        or (any($staging.configs[]?; .source == "demo-gateway-policy"
          and .target == $staging.environment.STOA_POLICY_PATH) | not) then
        error("Staging must mount the default Rego policy at STOA_POLICY_PATH")
      elif $services["control-plane-api"].environment.GATEWAY_API_KEYS != $registration_key
        or any($dev, $staging; .environment.STOA_AUTO_REGISTER != "true"
          or .environment.STOA_CONTROL_PLANE_API_KEY != $registration_key
          or .environment.STOA_CONTROL_PLANE_URL != $dev.environment.STOA_CONTROL_PLANE_URL)
        or $staging.environment.STOA_INSTANCE_NAME != "stoa-gateway-staging" then
        error("Both gateways must self-register with the API using the configured key")
      elif any($services["control-plane-api", "db-migrate"]; .environment.STOA_DB_SEED_PROFILE != "full") then
        error("The API and db-migrate must both receive the full seed profile")
      else true end
  ' >/dev/null
}

if ! grep -Fxq 'PORT_GATEWAY_STAGING=8084' .env.example ||
   [[ $(grep '^GATEWAY_API_KEY=' .env.example) != GATEWAY_API_KEY= ]]; then
  printf 'Declare the staging port and an empty registration key in .env.example.\n' >&2
  exit 1
fi

render_config GATEWAY_API_KEY="$registration_probe" | check_config 8081 8084 "$registration_probe"
# Host port overrides apply, but the demo always enables the 057 and 075 seeds.
render_config GATEWAY_API_KEY="$alternate_registration_probe" PORT_GATEWAY=18081 PORT_GATEWAY_STAGING=18084 \
  STOA_DB_SEED_PROFILE=none | check_config 18081 18084 "$alternate_registration_probe"

if missing_key=$(render_config GATEWAY_API_KEY= 2>&1) ||
   [[ $missing_key != *'GATEWAY_API_KEY is required'* ]]; then
  printf 'Compose must require an explicit gateway registration key.\n' >&2
  exit 1
fi

render_config GATEWAY_API_KEY="$registration_probe" | python3 ../../scripts/ci/demo_candidate_images.py |
  awk '$1 == "image" && $3 == "pinned" {count++} $2 == "stoa-gateway-staging" {staging++}
       END {exit !(count == 9 && staging == 1)}'

printf 'Demo staging gateway checks passed.\n'
