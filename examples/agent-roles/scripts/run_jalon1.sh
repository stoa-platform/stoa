#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

if [[ -z "${STOA_POC_BOOTSTRAP_SECRET:-}" ]]; then
  STOA_POC_BOOTSTRAP_SECRET="$(openssl rand -hex 16)"
fi
if [[ -z "${STOA_POC_BOOTSTRAP_SECRET}" ]]; then
  echo "FAIL: unable to generate STOA_POC_BOOTSTRAP_SECRET" >&2
  exit 1
fi
if [[ -z "${STOA_POC_UPSTREAM_API_KEY:-}" ]]; then
  STOA_POC_UPSTREAM_API_KEY="$(openssl rand -hex 16)"
fi
if [[ -z "${STOA_POC_UPSTREAM_API_KEY}" ]]; then
  echo "FAIL: unable to generate STOA_POC_UPSTREAM_API_KEY" >&2
  exit 1
fi
export STOA_POC_BOOTSTRAP_SECRET
export STOA_POC_UPSTREAM_API_KEY

cleanup() {
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "=== [1/4] Generating ephemeral signed Jalon 1 fixtures ==="
python3 ./scripts/gen_fixtures.py ./.runtime

echo "=== [2/4] Starting isolated 4-container Docker Compose stack ==="
docker compose up -d --build --wait

MOCK_IP="$(docker compose exec -T upstream-mock python3 -c 'import socket; print(socket.gethostbyname(socket.gethostname()))' | tr -d '\r\n')"
echo "upstream-mock isolated IP on upstream-net: ${MOCK_IP}"

echo "=== [3/4] Running isolated agent-parent and agent-child checks ==="
python3 -B ./jalon12.py host jalon1 "${MOCK_IP}"

echo "=== [4/4] Verifying upstream-mock counters ==="
STATS="$(docker compose exec -T upstream-mock python3 -c 'import sys; sys.stdout.write(open(sys.argv[1], encoding="utf-8").read())' /tmp/upstream_stats.json)"
echo "$STATS"
echo "$STATS" | python3 -c '
import json, sys
s = json.load(sys.stdin)
assert s["upstream_calls"] == 1, f"expected exactly 1 upstream call, got {s}"
assert s["valid_api_key_calls"] == 1, f"expected 1 valid API key call, got {s}"
assert s["caller_auth_headers_seen"] == 0, f"caller Authorization header leaked upstream: {s}"
assert s["oauth2_calls"] == 0, f"unexpected oauth2 calls: {s}"
print("PASS: upstream-mock saw exactly 1 authorized vault-authenticated call and 0 caller tokens")
'

echo "=== JALON 1 DOCKER COMPOSE VERIFICATION PASSED ==="
