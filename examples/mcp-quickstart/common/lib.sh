#!/usr/bin/env bash
set -euo pipefail
set +x

STACK_DIR="${STACK_DIR:-}"
GATEWAY_URL="${GATEWAY_URL:-http://127.0.0.1:8081}"
CONTROL_PLANE_URL="${CONTROL_PLANE_URL:-http://127.0.0.1:8000}"
KEYCLOAK_URL="${KEYCLOAK_URL:-http://127.0.0.1:8080}"
REALM="${REALM:-quickstart}"
CLIENT_ID="${CLIENT_ID:-quickstart-caller}"
TENANT_ID="${TENANT_ID:-quickstart}"

require_stoa_repo() {
  if [[ -z "${STOA_REPO:-}" ]]; then
    echo "Set STOA_REPO to your local stoa checkout." >&2
    return 1
  fi
  if [[ -z "$STACK_DIR" ]]; then
    STACK_DIR="$STOA_REPO/quickstart"
  fi
  if [[ ! -d "$STACK_DIR" ]]; then
    echo "Quickstart directory not found: $STACK_DIR" >&2
    return 1
  fi
}

load_stack_env() {
  require_stoa_repo
  if [[ -f "$STACK_DIR/.env" ]]; then
    set -a
    # shellcheck disable=SC1090
    . "$STACK_DIR/.env"
    set +a
  fi
}

dc() {
  require_stoa_repo
  (cd "$STACK_DIR" && docker compose "$@")
}

wait_http() {
  local url="$1" want="${2:-200}" timeout_secs="${3:-60}" started now code
  started="$(date +%s)"
  while :; do
    code="$(curl -sS -o /dev/null -w '%{http_code}' "$url" || true)"
    if [[ "$code" == "$want" ]]; then
      return 0
    fi
    now="$(date +%s)"
    if (( now - started >= timeout_secs )); then
      echo "Timed out waiting for $url (last status $code, wanted $want)." >&2
      return 1
    fi
    sleep 2
  done
}

wait_for_stack() {
  wait_http "$CONTROL_PLANE_URL/health" 200 120
  wait_http "$GATEWAY_URL/health" 200 120
  wait_http "$KEYCLOAK_URL/realms/master" 200 120
}

require_verify_ran() {
  local code
  code="$(curl -sS -o /dev/null -w '%{http_code}' "$KEYCLOAK_URL/realms/$REALM" || true)"
  if [[ "$code" != "200" ]]; then
    echo "Run $STACK_DIR/verify.sh first to create the quickstart realm and client." >&2
    return 1
  fi
}

require_admin_token() {
  load_stack_env
  if [[ -z "${STOA_ADMIN_API_TOKEN:-}" ]]; then
    echo "STOA_ADMIN_API_TOKEN is not set. Put it in $STACK_DIR/.env or export it." >&2
    return 1
  fi
}

setup_example() {
  require_stoa_repo
  load_stack_env
  wait_for_stack
  require_verify_ran
  require_admin_token
}

kc_login() {
  dc exec -T keycloak sh -eu -c 'set +x; export KC_CLI_PASSWORD="${KC_BOOTSTRAP_ADMIN_PASSWORD:?missing bootstrap credential}"; exec /opt/keycloak/bin/kcadm.sh config credentials --server http://127.0.0.1:8080 --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME"' >/dev/null
}

recreate_quickstart_caller() {
  local existing_id client_secret protocol_mappers
  kc_login
  existing_id="$(dc exec -T keycloak /opt/keycloak/bin/kcadm.sh get clients -r "$REALM" -q "clientId=$CLIENT_ID" --fields id --format csv --noquotes 2>/dev/null | tr -d '\r' | awk 'NF && $0 != "id" { print; exit }' || true)"
  if [[ -n "$existing_id" ]]; then
    dc exec -T keycloak /opt/keycloak/bin/kcadm.sh delete "clients/$existing_id" -r "$REALM" >/dev/null
  fi
  client_secret="$(openssl rand -hex 24)"
  protocol_mappers='[{"name":"quickstart-gateway-audience","protocol":"openid-connect","protocolMapper":"oidc-audience-mapper","config":{"included.custom.audience":"stoa-mcp-gateway","access.token.claim":"true","id.token.claim":"false"}},{"name":"quickstart-tenant","protocol":"openid-connect","protocolMapper":"oidc-hardcoded-claim-mapper","config":{"claim.name":"tenant_id","claim.value":"quickstart","jsonType.label":"String","access.token.claim":"true","id.token.claim":"false"}}]'
  printf '{"secret":"%s"}\n' "$client_secret" | dc exec -T keycloak /opt/keycloak/bin/kcadm.sh create clients -r "$REALM" -f - -s "clientId=$CLIENT_ID" -s serviceAccountsEnabled=true -s publicClient=false -s standardFlowEnabled=false -s directAccessGrantsEnabled=false -s protocol=openid-connect -s "protocolMappers=$protocol_mappers" >/dev/null
  printf '%s' "$client_secret"
}

get_quickstart_caller_secret() {
  if [[ -n "${QUICKSTART_CALLER_CLIENT_SECRET:-}" ]]; then
    printf '%s' "$QUICKSTART_CALLER_CLIENT_SECRET"
    return 0
  fi
  recreate_quickstart_caller
}

fetch_client_credentials_token() {
  local client_secret token_json access_token
  client_secret="$(get_quickstart_caller_secret)"
  token_json="$(curl -sS --max-time 20 -X POST "$KEYCLOAK_URL/realms/$REALM/protocol/openid-connect/token" -H 'content-type: application/x-www-form-urlencoded' --data-urlencode 'grant_type=client_credentials' --data-urlencode "client_id=$CLIENT_ID" --data-urlencode "client_secret=$client_secret")"
  access_token="$(printf '%s' "$token_json" | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')"
  if [[ -z "$access_token" ]]; then
    echo "Token request did not return an access token." >&2
    return 1
  fi
  printf '%s' "$access_token"
}

admin_contract_upsert() {
  local file="$1" code body
  require_admin_token
  body="$(mktemp)"
  code="$(curl -sS --max-time 20 -o "$body" -w '%{http_code}' -X POST "$GATEWAY_URL/admin/contracts" -H "authorization: Bearer $STOA_ADMIN_API_TOKEN" -H 'content-type: application/json' --data @"$file")"
  if [[ "$code" != "200" && "$code" != "201" ]]; then
    cat "$body" >&2
    rm -f "$body"
    echo "POST /admin/contracts returned $code." >&2
    return 1
  fi
  rm -f "$body"
}

delete_contract() {
  local key="$1"
  require_admin_token
  curl -sS --max-time 20 -X DELETE "$GATEWAY_URL/admin/contracts/$key" -H "authorization: Bearer $STOA_ADMIN_API_TOKEN" >/dev/null
}

mcp_call() {
  local token="$1" payload="$2"
  local -a auth
  auth=()
  if [[ -n "$token" ]]; then
    auth=(-H "authorization: Bearer $token")
  fi
  curl -sS --max-time 20 -X POST "$GATEWAY_URL/mcp" -H 'accept: application/json, text/event-stream' -H 'content-type: application/json' "${auth[@]}" --data "$payload"
}
