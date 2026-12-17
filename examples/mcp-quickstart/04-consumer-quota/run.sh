#!/usr/bin/env bash
set -euo pipefail
set +x
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=../common/lib.sh
source "$SCRIPT_DIR/../common/lib.sh"

setup_example
admin_contract_upsert "$SCRIPT_DIR/contract.json"
token="$(fetch_client_credentials_token)"

for n in 1 2; do
  body="$(mktemp)"
  code="$(curl -sS --max-time 20 -o "$body" -w '%{http_code}' "$GATEWAY_URL/apis/$TENANT_ID/consumer-quota/quota" -H "authorization: Bearer $token" || true)"
  echo "REST GET #$n $code"
  cat "$body"
  echo
  rm -f "$body"
done

echo "Quota enforcement in the official quickstart stack is to verify."
