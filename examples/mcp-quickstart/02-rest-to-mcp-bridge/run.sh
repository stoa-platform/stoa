#!/usr/bin/env bash
set -euo pipefail
set +x
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=../common/lib.sh
source "$SCRIPT_DIR/../common/lib.sh"

setup_example
admin_contract_upsert "$SCRIPT_DIR/contract.json"
auth_header="$(fetch_client_credentials_token)"

rest_body="$(mktemp)"
rest_code="$(curl -sS --max-time 20 -o "$rest_body" -w '%{http_code}' "$GATEWAY_URL/apis/$TENANT_ID/rest-mcp-bridge/bridge" -H @"$auth_header" || true)"
echo "REST GET $rest_code"
cat "$rest_body"
echo
rm -f "$rest_body"

echo "initialize"
mcp_call "$auth_header" '{"jsonrpc":"2.0","id":"init-1","method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"stoa-quickstart","version":"0.1.0"}}}'
echo

echo "tools/call"
mcp_call "$auth_header" '{"jsonrpc":"2.0","id":"call-1","method":"tools/call","params":{"name":"qs_bridge_read","arguments":{}}}'
echo

echo "Optional source spec: $SCRIPT_DIR/openapi.yaml"
