#!/usr/bin/env bash
# =============================================================================
# STOA Platform - Keycloak issuer split check (render only, no container)
# =============================================================================
# Browser tokens carry the public Keycloak address as `iss`
# (http://localhost:<PORT_KEYCLOAK>). The control plane API and the gateway must
# validate that public issuer while fetching discovery documents and signing
# keys from the in-network host (http://keycloak:8080).
#
# This script renders the compose file with `docker compose config` and checks:
#   - the API and gateway public issuer is http://localhost:<PORT_KEYCLOAK>
#     (default port and PORT_KEYCLOAK=18080);
#   - their internal URL is http://keycloak:8080;
#   - the public value never uses the internal host name;
#   - no other KEYCLOAK-related value changed compared with the compose file at
#     BASE_REF (skipped, with a SKIPPED line, outside a git checkout).
#     BASE_REF defaults to `git merge-base HEAD origin/main` (then `main`), so
#     the comparison stays meaningful once the change itself is committed.
#
# Live mode (STOA_ISSUER_LIVE=1, needs a running stack and curl) also checks
# Keycloak itself:
#   - the issuer announced through the browser address equals the public
#     issuer rendered for the backends;
#   - known limitation: Keycloak has no fixed hostname, so a request made with
#     the in-network Host (keycloak:8080, as the gateway token proxy, the
#     traffic-seeder and in-network scripts do) gets the in-network issuer,
#     which the backends reject. The check reports it
#     with a KNOWN-LIMITATION line and fails if the behaviour is anything else,
#     so the documentation gets updated once it is fixed.
#
# Required secrets are filled with throwaway dummy values in a temporary env
# file that is deleted on exit.
#
# This script is run manually; no CI workflow calls it yet.
#
# Usage:
#   bash deploy/docker-compose/test/test-compose-issuer.sh
#   BASE_REF=<git-ref> bash deploy/docker-compose/test/test-compose-issuer.sh
#   STOA_ISSUER_LIVE=1 bash deploy/docker-compose/test/test-compose-issuer.sh
# Requires: Docker Compose v2 and jq (plus curl in live mode).
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$COMPOSE_DIR/docker-compose.yml"
INTERNAL_URL="http://keycloak:8080"
INTERNAL_HOST="keycloak"
API_SERVICE="control-plane-api"
GATEWAY_SERVICE="stoa-gateway"

PASS=0
FAIL=0

pass() { PASS=$((PASS + 1)); echo "[PASS] $1"; }
fail() { FAIL=$((FAIL + 1)); echo "[FAIL] $1"; }
die()  { echo "[FAIL] $1" >&2; exit 1; }

command -v jq >/dev/null 2>&1 || die "jq is required but was not found"
command -v docker >/dev/null 2>&1 || die "docker is required but was not found"
docker compose version >/dev/null 2>&1 || die "docker compose (v2) is required but was not found"
[ -f "$COMPOSE_FILE" ] || die "compose file not found: $COMPOSE_FILE"

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT
ENV_FILE="$WORK_DIR/dummy.env"

# -----------------------------------------------------------------------------
# Baseline compose file from BASE_REF (optional)
# -----------------------------------------------------------------------------
HEAD_FILE=""
if command -v git >/dev/null 2>&1 \
  && git -C "$COMPOSE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  if [ -z "${BASE_REF:-}" ]; then
    BASE_REF="$(git -C "$COMPOSE_DIR" merge-base HEAD origin/main 2>/dev/null \
      || git -C "$COMPOSE_DIR" merge-base HEAD main 2>/dev/null || true)"
    [ -n "$BASE_REF" ] \
      || die "cannot find a base commit (origin/main or main); set BASE_REF"
  fi
  REL_PATH="$(git -C "$COMPOSE_DIR" rev-parse --show-prefix)docker-compose.yml"
  HEAD_FILE="$WORK_DIR/docker-compose.base.yml"
  git -C "$COMPOSE_DIR" show "$BASE_REF:$REL_PATH" > "$HEAD_FILE" \
    || die "cannot read $BASE_REF:$REL_PATH"
  echo "[INFO] comparing with $BASE_REF"
fi

# -----------------------------------------------------------------------------
# Throwaway env file: every ${VAR:?...} gets a dummy value
# -----------------------------------------------------------------------------
required_vars() {
  grep -hoE '\$\{[A-Za-z_][A-Za-z0-9_]*:\?' "$@" \
    | sed -E 's/^\$\{//; s/:\?$//' \
    | sort -u
}

if [ -n "$HEAD_FILE" ]; then
  REQUIRED="$(required_vars "$COMPOSE_FILE" "$HEAD_FILE")"
else
  REQUIRED="$(required_vars "$COMPOSE_FILE")"
fi
: > "$ENV_FILE"
for var in $REQUIRED; do
  printf '%s=dummy-%s\n' "$var" "$(printf '%s' "$var" | tr 'A-Z_' 'a-z-')" >> "$ENV_FILE"
done

# -----------------------------------------------------------------------------
# Render helpers
# -----------------------------------------------------------------------------
# Enable every profile declared in the file so optional services are compared too.
profiles_of() {
  awk '
    /^[[:space:]]*profiles:[[:space:]]*\[/ {
      line = $0; sub(/.*\[/, "", line); sub(/\].*/, "", line)
      n = split(line, parts, ",")
      for (i = 1; i <= n; i++) { p = parts[i]; gsub(/[[:space:]"]/, "", p); if (p != "") print p }
      inblock = 0; next
    }
    /^[[:space:]]*profiles:[[:space:]]*$/ { inblock = 1; next }
    inblock && /^[[:space:]]*-[[:space:]]*/ {
      p = $0; sub(/^[[:space:]]*-[[:space:]]*/, "", p); gsub(/[[:space:]"]/, "", p)
      if (p != "") print p
      next
    }
    { inblock = 0 }
  ' "$@" | sort -u
}

if [ -n "$HEAD_FILE" ]; then
  PROFILES="$(profiles_of "$COMPOSE_FILE" "$HEAD_FILE")"
else
  PROFILES="$(profiles_of "$COMPOSE_FILE")"
fi

# render <compose-file> <output-json> [port]
# Runs with a clean environment so the caller's shell and local .env cannot
# change the result.
render() {
  local file="$1" out="$2" port="${3:-}"
  local args=(-p issuer-check --project-directory "$COMPOSE_DIR" --env-file "$ENV_FILE" -f "$file")
  local p
  for p in $PROFILES; do
    args+=(--profile "$p")
  done
  env -i PATH="$PATH" HOME="$HOME" \
    ${DOCKER_CONFIG:+DOCKER_CONFIG="$DOCKER_CONFIG"} \
    ${port:+PORT_KEYCLOAK="$port"} \
    docker compose "${args[@]}" config --format json > "$out" 2> "$out.err" \
    || { cat "$out.err" >&2; die "docker compose config failed for $file (port=${port:-default})"; }
}

env_value() {
  jq -r --arg s "$2" --arg k "$3" '.services[$s].environment[$k] // ""' "$1"
}

url_host() {
  printf '%s' "$1" | sed -E 's#^[A-Za-z][A-Za-z0-9+.-]*://([^/:?]+).*$#\1#'
}

# Every KEYCLOAK-related environment variable and build arg, except the four
# keys this change is expected to touch.
KC_FILTER='
  [ .services | to_entries[] | .key as $svc
    | ((.value.environment // {}) | to_entries[]
        | {k: ($svc + ".environment." + .key), v: .value}),
      ((.value.build.args // {}) | to_entries[]
        | {k: ($svc + ".build.args." + .key), v: .value})
    | select(.k | test("KEYCLOAK"))
    | select(.k as $k | [
        "control-plane-api.environment.KEYCLOAK_URL",
        "control-plane-api.environment.KEYCLOAK_INTERNAL_URL",
        "stoa-gateway.environment.STOA_KEYCLOAK_URL",
        "stoa-gateway.environment.STOA_KEYCLOAK_INTERNAL_URL"
      ] | index([$k]) | not)
  ] | map({(.k): .v}) | add // {}
'

# -----------------------------------------------------------------------------
# Checks
# -----------------------------------------------------------------------------
check_port() {
  local port_arg="$1"
  local port="${port_arg:-8080}"
  local label="PORT_KEYCLOAK=${port_arg:-<default>}"
  local out="$WORK_DIR/current-${port}.json"
  local expected_public="http://localhost:${port}"

  echo "[TEST] $label"
  render "$COMPOSE_FILE" "$out" "$port_arg"

  local svc pub_key int_key pub int
  for svc in "$API_SERVICE" "$GATEWAY_SERVICE"; do
    if [ "$svc" = "$API_SERVICE" ]; then
      pub_key="KEYCLOAK_URL"; int_key="KEYCLOAK_INTERNAL_URL"
    else
      pub_key="STOA_KEYCLOAK_URL"; int_key="STOA_KEYCLOAK_INTERNAL_URL"
    fi
    pub="$(env_value "$out" "$svc" "$pub_key")"
    int="$(env_value "$out" "$svc" "$int_key")"

    if [ "$pub" = "$expected_public" ]; then
      pass "$label $svc $pub_key = $pub"
    else
      fail "$label $svc $pub_key = '$pub' (expected '$expected_public')"
    fi

    if [ "$int" = "$INTERNAL_URL" ]; then
      pass "$label $svc $int_key = $int"
    else
      fail "$label $svc $int_key = '$int' (expected '$INTERNAL_URL')"
    fi

    if [ -n "$pub" ] && [ "$(url_host "$pub")" != "$INTERNAL_HOST" ]; then
      pass "$label $svc $pub_key does not use the internal host name"
    else
      fail "$label $svc $pub_key uses the internal host name or is empty ('$pub')"
    fi
  done

  if [ -z "$HEAD_FILE" ]; then
    echo "[SKIPPED] $label comparison with base: not inside a git checkout"
    return 0
  fi

  local head_out="$WORK_DIR/base-${port}.json"
  render "$HEAD_FILE" "$head_out" "$port_arg"
  jq -S "$KC_FILTER" "$out" > "$WORK_DIR/kc-current-${port}.json"
  jq -S "$KC_FILTER" "$head_out" > "$WORK_DIR/kc-base-${port}.json"
  if diff -u "$WORK_DIR/kc-base-${port}.json" "$WORK_DIR/kc-current-${port}.json"; then
    pass "$label no other KEYCLOAK value changed compared with $BASE_REF"
  else
    fail "$label other KEYCLOAK values changed compared with $BASE_REF (diff above)"
  fi
}

# -----------------------------------------------------------------------------
# Live checks against a running stack (opt-in)
# -----------------------------------------------------------------------------
discovery_issuer() {
  # discovery_issuer <base-url> [host-header]
  local url="$1/realms/stoa/.well-known/openid-configuration"
  if [ -n "${2:-}" ]; then
    curl -fsS --max-time 10 -H "Host: $2" "$url" | jq -r '.issuer // ""'
  else
    curl -fsS --max-time 10 "$url" | jq -r '.issuer // ""'
  fi
}

check_live() {
  if [ "${STOA_ISSUER_LIVE:-0}" != "1" ]; then
    echo "[SKIPPED] live issuer checks: set STOA_ISSUER_LIVE=1 with the stack running"
    return 0
  fi
  command -v curl >/dev/null 2>&1 || die "curl is required in live mode"

  local port="${PORT_KEYCLOAK:-8080}"
  local base="http://localhost:${port}"
  local out="$WORK_DIR/live-${port}.json"
  render "$COMPOSE_FILE" "$out" "${PORT_KEYCLOAK:-}"

  local expected
  expected="$(env_value "$out" "$API_SERVICE" "KEYCLOAK_URL")/realms/stoa"

  local browser_iss internal_iss
  browser_iss="$(discovery_issuer "$base")" \
    || die "cannot reach Keycloak at $base (is the stack running?)"
  if [ "$browser_iss" = "$expected" ]; then
    pass "live browser-address issuer = $browser_iss"
  else
    fail "live browser-address issuer = '$browser_iss' (expected '$expected')"
  fi

  internal_iss="$(discovery_issuer "$base" "keycloak:8080")" \
    || die "cannot query Keycloak with the in-network Host header"
  if [ "$internal_iss" = "$expected" ]; then
    pass "live in-network issuer matches the public issuer (limitation resolved; update the docs)"
  elif [ "$internal_iss" = "${INTERNAL_URL}/realms/stoa" ]; then
    echo "[KNOWN-LIMITATION] in-network tokens carry iss=$internal_iss;" \
      "the API and gateway accept only $expected"
    pass "live in-network issuer behaves as documented"
  else
    fail "live in-network issuer = '$internal_iss' (unexpected)"
  fi
}

check_port ""
check_port "18080"
check_live

echo ""
echo "Results: ${PASS} passed, ${FAIL} failed"
[ "$FAIL" -eq 0 ]
