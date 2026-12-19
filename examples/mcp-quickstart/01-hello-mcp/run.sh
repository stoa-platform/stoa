#!/usr/bin/env bash
set -euo pipefail
set +x
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=../common/lib.sh
source "$SCRIPT_DIR/../common/lib.sh"

setup_example
admin_contract_upsert "$SCRIPT_DIR/contract.json"
auth_header="$(fetch_client_credentials_token)"

echo "initialize"
mcp_call "$auth_header" '{"jsonrpc":"2.0","id":"init-1","method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"stoa-quickstart","version":"0.1.0"}}}'
echo

echo "tools/list"
mcp_call "$auth_header" '{"jsonrpc":"2.0","id":"list-1","method":"tools/list","params":{}}'
echo

echo "tools/call"
mcp_call "$auth_header" '{"jsonrpc":"2.0","id":"call-1","method":"tools/call","params":{"name":"qs_hello_ping","arguments":{}}}'
echo

echo "REST path: $GATEWAY_URL/apis/$TENANT_ID/hello-mcp/hello"
