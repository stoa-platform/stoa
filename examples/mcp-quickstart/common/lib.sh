#!/usr/bin/env bash
set -euo pipefail
set +x
# Files created by these examples (headers, secrets, response bodies) are private to the user.
umask 077

STACK_DIR="${STACK_DIR:-}"
GATEWAY_URL="${GATEWAY_URL:-http://127.0.0.1:8081}"
CONTROL_PLANE_URL="${CONTROL_PLANE_URL:-http://127.0.0.1:8000}"
KEYCLOAK_URL="${KEYCLOAK_URL:-http://127.0.0.1:8080}"
TENANT_ID="${TENANT_ID:-quickstart}"

# The examples delete and recreate a Keycloak client. That is only allowed on the
# demo realm and client created by quickstart/verify.sh, never on another one.
QS_DEMO_REALM="quickstart"
QS_DEMO_CLIENT_ID="quickstart-caller"
if [[ -n "${REALM:-}" && "$REALM" != "$QS_DEMO_REALM" ]] || [[ -n "${CLIENT_ID:-}" && "$CLIENT_ID" != "$QS_DEMO_CLIENT_ID" ]]; then
  echo "REALM and CLIENT_ID are fixed to $QS_DEMO_REALM / $QS_DEMO_CLIENT_ID for these examples. Unset them and retry." >&2
  exit 1
fi
REALM="$QS_DEMO_REALM"
CLIENT_ID="$QS_DEMO_CLIENT_ID"
readonly QS_DEMO_REALM QS_DEMO_CLIENT_ID REALM CLIENT_ID

# Private scratch directory for header and credential files, removed on exit.
QS_PRIVATE_DIR="$(mktemp -d)"
trap 'rm -rf "$QS_PRIVATE_DIR"' EXIT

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

# write_bearer_header FILE VALUE: store an authorization header in a 0600 file so
# that the bearer value never appears in a curl command line (visible in ps).
write_bearer_header() {
  printf 'authorization: Bearer %s\n' "$2" >"$1"
}

# Recreate the demo client and write its new credential to the file given as $1.
recreate_quickstart_caller() {
  local cred_file="$1" existing_id protocol_mappers
  [[ "$REALM" == "$QS_DEMO_REALM" && "$CLIENT_ID" == "$QS_DEMO_CLIENT_ID" ]] || { echo "Refusing to touch a non-demo Keycloak client." >&2; return 1; }
  kc_login
  existing_id="$(dc exec -T keycloak /opt/keycloak/bin/kcadm.sh get clients -r "$QS_DEMO_REALM" -q "clientId=$QS_DEMO_CLIENT_ID" --fields id --format csv --noquotes 2>/dev/null | tr -d '\r' | awk 'NF && $0 != "id" { print; exit }' || true)"
  if [[ -n "$existing_id" ]]; then
    dc exec -T keycloak /opt/keycloak/bin/kcadm.sh delete "clients/$existing_id" -r "$QS_DEMO_REALM" >/dev/null
  fi
  openssl rand -hex 24 >"$cred_file"
  protocol_mappers='[{"name":"quickstart-gateway-audience","protocol":"openid-connect","protocolMapper":"oidc-audience-mapper","config":{"included.custom.audience":"stoa-mcp-gateway","access.token.claim":"true","id.token.claim":"false"}},{"name":"quickstart-tenant","protocol":"openid-connect","protocolMapper":"oidc-hardcoded-claim-mapper","config":{"claim.name":"tenant_id","claim.value":"quickstart","jsonType.label":"String","access.token.claim":"true","id.token.claim":"false"}}]'
  # The credential reaches kcadm on stdin (-f -), not as an argument.
  printf '{"secret":"%s"}\n' "$(<"$cred_file")" | dc exec -T keycloak /opt/keycloak/bin/kcadm.sh create clients -r "$QS_DEMO_REALM" -f - -s "clientId=$QS_DEMO_CLIENT_ID" -s serviceAccountsEnabled=true -s publicClient=false -s standardFlowEnabled=false -s directAccessGrantsEnabled=false -s protocol=openid-connect -s "protocolMappers=$protocol_mappers" >/dev/null
}

# Write the demo client credential to the file given as $1.
load_quickstart_caller_credential() {
  local cred_file="$1"
  if [[ -n "${QUICKSTART_CALLER_CLIENT_SECRET:-}" ]]; then
    printf '%s' "$QUICKSTART_CALLER_CLIENT_SECRET" >"$cred_file"
    return 0
  fi
  recreate_quickstart_caller "$cred_file"
}

# Get a client-credentials token for the demo client and print the path of a
# 0600 header file that holds "authorization: Bearer <token>".
# Use it with: curl -H @"$auth_header" ...
fetch_client_credentials_token() {
  local cred_file="$QS_PRIVATE_DIR/caller.cred" header_file="$QS_PRIVATE_DIR/caller.header" token_json
  load_quickstart_caller_credential "$cred_file"
  # The form, credential included, is sent on stdin (--data-binary @-), not as an argument.
  token_json="$(printf 'grant_type=client_credentials&client_id=%s&client_secret=%s' "$QS_DEMO_CLIENT_ID" "$(<"$cred_file")" \
    | curl -sS --max-time 20 -X POST "$KEYCLOAK_URL/realms/$QS_DEMO_REALM/protocol/openid-connect/token" -H 'content-type: application/x-www-form-urlencoded' --data-binary @-)"
  rm -f "$cred_file"
  # Write the header file straight from the response: the token is never held in a variable.
  printf '%s' "$token_json" | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/authorization: Bearer \1/p' >"$header_file"
  if [[ ! -s "$header_file" ]]; then
    echo "Token request did not return an access token." >&2
    return 1
  fi
  printf '%s' "$header_file"
}

admin_header_file() {
  local header_file="$QS_PRIVATE_DIR/admin.header"
  require_admin_token || return 1
  write_bearer_header "$header_file" "$STOA_ADMIN_API_TOKEN"
  printf '%s' "$header_file"
}

# shellcheck source=scripts/lib/contract-precondition.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/../../../scripts/lib/contract-precondition.sh"

admin_contract_upsert() {
  local file="$1" code body admin_header key condition
  admin_header="$(admin_header_file)" || return 1
  key="$(python3 -c 'import json,sys,urllib.parse
c = json.load(sys.stdin)
print(urllib.parse.quote(c["tenant_id"] + ":" + c["name"], safe=":"))' <"$file")" || return 1
  condition="$(contract_precondition "$GATEWAY_URL" "$key" <"$admin_header")" || return 1
  body="$QS_PRIVATE_DIR/contract-response"
  code="$(curl -sS --max-time 20 -o "$body" -w '%{http_code}' -X POST "$GATEWAY_URL/admin/contracts" \
    -H @"$admin_header" -H "$condition" -H 'content-type: application/json' --data @"$file")" || return 1
  if [[ "$code" != "200" && "$code" != "201" ]]; then
    cat "$body" >&2
    rm -f "$body"
    echo "POST /admin/contracts returned $code." >&2
    return 1
  fi
  rm -f "$body"
}

delete_contract() {
  local key="$1" admin_header code
  admin_header="$(admin_header_file)" || return 1
  code="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' -X DELETE \
    "$GATEWAY_URL/admin/contracts/$key" -H @"$admin_header" -H 'If-Match: *')" || return 1
  case "$code" in
    2??|404) return 0 ;;
    *) echo "DELETE /admin/contracts/$key returned $code" >&2; return 1 ;;
  esac
}

# mcp_call HEADER_FILE PAYLOAD: HEADER_FILE comes from fetch_client_credentials_token
# (pass "" to call without a token).
mcp_call() {
  local header_file="$1" payload="$2"
  local -a auth
  auth=()
  if [[ -n "$header_file" ]]; then
    auth=(-H @"$header_file")
  fi
  curl -sS --max-time 20 -X POST "$GATEWAY_URL/mcp" -H 'accept: application/json, text/event-stream' -H 'content-type: application/json' "${auth[@]}" --data "$payload"
}
