#!/usr/bin/env bash
# E2E: OAuth discovery endpoint tests
# Scenarios 13-15: well-known endpoints (RFC 9728, 8414, OIDC)
set -euo pipefail

GATEWAY_URL="${GATEWAY_URL:-http://localhost:18080}"
PASS=0
FAIL=0

pass() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
fail() { FAIL=$((FAIL + 1)); echo "  FAIL: $1 — $2"; }

echo "=== OAuth E2E Tests ==="

# Scenario 13: the E2E gateway has no Keycloak URL, so no issuer can be published
body_file=$(mktemp)
trap 'rm -f "$body_file"' EXIT
status=$(curl -s -o "$body_file" -w '%{http_code}' "$GATEWAY_URL/.well-known/oauth-protected-resource")
if [ "$status" = "503" ] && [ ! -s "$body_file" ]; then
  pass "GET /.well-known/oauth-protected-resource → 503 without a document (no Keycloak)"
else
  fail "GET /.well-known/oauth-protected-resource" "expected empty 503, got status=$status body=$(cat "$body_file")"
fi

# Scenarios 14-15: the gateway is not an authorization server
for document in oauth-authorization-server openid-configuration; do
  status=$(curl -s -o /dev/null -w '%{http_code}' "$GATEWAY_URL/.well-known/$document")
  if [ "$status" = "404" ]; then
    pass "GET /.well-known/$document → 404"
  else
    fail "GET /.well-known/$document" "expected 404, got $status"
  fi
done

echo ""
echo "OAuth: $PASS passed, $FAIL failed"
exit "$FAIL"
