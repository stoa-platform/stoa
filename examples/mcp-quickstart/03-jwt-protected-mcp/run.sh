#!/usr/bin/env bash
set -euo pipefail
set +x
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=../common/lib.sh
source "$SCRIPT_DIR/../common/lib.sh"

setup_example
admin_contract_upsert "$SCRIPT_DIR/contract.json"
payload='{"jsonrpc":"2.0","id":"list-1","method":"tools/list","params":{}}'

anon_body="$(mktemp)"
anon_code="$(curl -sS --max-time 20 -o "$anon_body" -w '%{http_code}' -X POST "$GATEWAY_URL/mcp" -H 'accept: application/json, text/event-stream' -H 'content-type: application/json' --data "$payload" || true)"
echo "POST /mcp without token $anon_code"
cat "$anon_body"
echo
rm -f "$anon_body"

bad_body="$(mktemp)"
bad_code="$(curl -sS --max-time 20 -o "$bad_body" -w '%{http_code}' -X POST "$GATEWAY_URL/mcp" -H 'accept: application/json, text/event-stream' -H 'content-type: application/json' -H 'authorization: Bearer invalid' --data "$payload" || true)"
echo "POST /mcp with invalid token $bad_code"
cat "$bad_body"
echo
rm -f "$bad_body"

token="$(fetch_client_credentials_token)"
good_body="$(mktemp)"
good_code="$(curl -sS --max-time 20 -o "$good_body" -w '%{http_code}' -X POST "$GATEWAY_URL/mcp" -H 'accept: application/json, text/event-stream' -H 'content-type: application/json' -H "authorization: Bearer $token" --data "$payload" || true)"
echo "POST /mcp with valid token $good_code"
cat "$good_body"
echo
rm -f "$good_body"
