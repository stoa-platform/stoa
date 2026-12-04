#!/usr/bin/env bash
# =============================================================================
# STOA Platform - Keycloak issuer split check (render only, no container)
# =============================================================================
# Keycloak fixes its public address with KC_HOSTNAME
# (http://localhost:<PORT_KEYCLOAK>), so every token carries that public `iss`,
# whatever Host the request used. The control plane API and the gateway
# validate that public issuer while fetching discovery documents and signing
# keys from the in-network host (http://keycloak:8080), which stays reachable
# thanks to KC_HOSTNAME_BACKCHANNEL_DYNAMIC.
#
# This script renders the compose file with `docker compose config` and checks
# (default port and PORT_KEYCLOAK=18080):
#   - the API and gateway public issuer is http://localhost:<PORT_KEYCLOAK>;
#   - their internal URL is http://keycloak:8080;
#   - the public value never uses the internal host name;
#   - keycloak KC_HOSTNAME is the same public URL as the API and gateway
#     issuer, KC_HOSTNAME_BACKCHANNEL_DYNAMIC is "true", KEYCLOAK_PUBLIC_URL
#     (federation realm import) is the same public URL, and the hostname v1
#     options KC_HOSTNAME_URL and KC_HOSTNAME_PORT are absent;
#   - no other KEYCLOAK-related value changed compared with the compose file at
#     BASE_REF (skipped, with a SKIPPED line, outside a git checkout).
#     BASE_REF defaults to `git merge-base HEAD origin/main` (then `main`), so
#     the comparison stays meaningful once the change itself is committed.
#
# Live mode (STOA_ISSUER_LIVE=1, needs a running stack and curl) also checks
# Keycloak itself:
#   - the issuer announced through the browser address equals the public
#     issuer rendered for the backends;
#   - a discovery request made with the in-network Host (keycloak:8080, as the
#     gateway token proxy, the traffic-seeder and in-network scripts do) also
#     announces the public issuer;
#   - with that Host, the token_endpoint starts with http://keycloak:8080
#     (dynamic backchannel), so in-network callers stay inside the network.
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
KEYCLOAK_SERVICE="keycloak"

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

env_has() {
  jq -e --arg s "$2" --arg k "$3" '(.services[$s].environment // {}) | has($k)' "$1" >/dev/null
}

url_host() {
  printf '%s' "$1" | sed -E 's#^[A-Za-z][A-Za-z0-9+.-]*://([^/:?]+).*$#\1#'
}

# Every KEYCLOAK-related environment variable and build arg, except the keys
# this change is expected to touch (API and gateway issuer URLs, and the
# keycloak service hostname settings). Only exact keys are excluded so every
# other value is still compared.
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
        "stoa-gateway.environment.STOA_KEYCLOAK_INTERNAL_URL",
        "keycloak.environment.KC_HOSTNAME",
        "keycloak.environment.KC_HOSTNAME_BACKCHANNEL_DYNAMIC",
        "keycloak.environment.KEYCLOAK_PUBLIC_URL"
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

  # Keycloak side: fixed public hostname (hostname v2) matching the backends.
  local kc_hostname api_pub gw_pub backchannel public_url
  kc_hostname="$(env_value "$out" "$KEYCLOAK_SERVICE" "KC_HOSTNAME")"
  api_pub="$(env_value "$out" "$API_SERVICE" "KEYCLOAK_URL")"
  gw_pub="$(env_value "$out" "$GATEWAY_SERVICE" "STOA_KEYCLOAK_URL")"
  backchannel="$(env_value "$out" "$KEYCLOAK_SERVICE" "KC_HOSTNAME_BACKCHANNEL_DYNAMIC")"
  public_url="$(env_value "$out" "$KEYCLOAK_SERVICE" "KEYCLOAK_PUBLIC_URL")"

  if [ "$kc_hostname" = "$expected_public" ]; then
    pass "$label $KEYCLOAK_SERVICE KC_HOSTNAME = $kc_hostname"
  else
    fail "$label $KEYCLOAK_SERVICE KC_HOSTNAME = '$kc_hostname' (expected '$expected_public')"
  fi

  if [ -n "$kc_hostname" ] && [ "$kc_hostname" = "$api_pub" ] && [ "$kc_hostname" = "$gw_pub" ]; then
    pass "$label KC_HOSTNAME equals the API KEYCLOAK_URL and the gateway STOA_KEYCLOAK_URL"
  else
    fail "$label KC_HOSTNAME '$kc_hostname' differs from KEYCLOAK_URL '$api_pub' or STOA_KEYCLOAK_URL '$gw_pub'"
  fi

  if [ "$backchannel" = "true" ]; then
    pass "$label $KEYCLOAK_SERVICE KC_HOSTNAME_BACKCHANNEL_DYNAMIC = true"
  else
    fail "$label $KEYCLOAK_SERVICE KC_HOSTNAME_BACKCHANNEL_DYNAMIC = '$backchannel' (expected 'true')"
  fi

  if [ "$public_url" = "$expected_public" ]; then
    pass "$label $KEYCLOAK_SERVICE KEYCLOAK_PUBLIC_URL = $public_url"
  else
    fail "$label $KEYCLOAK_SERVICE KEYCLOAK_PUBLIC_URL = '$public_url' (expected '$expected_public')"
  fi

  local v1_key
  for v1_key in KC_HOSTNAME_URL KC_HOSTNAME_PORT; do
    if env_has "$out" "$KEYCLOAK_SERVICE" "$v1_key"; then
      fail "$label $KEYCLOAK_SERVICE sets the hostname v1 option $v1_key"
    else
      pass "$label $KEYCLOAK_SERVICE does not set the hostname v1 option $v1_key"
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
discovery_doc() {
  # discovery_doc <base-url> [host-header]
  local url="$1/realms/stoa/.well-known/openid-configuration"
  if [ -n "${2:-}" ]; then
    curl -fsS --max-time 10 -H "Host: $2" "$url"
  else
    curl -fsS --max-time 10 "$url"
  fi
}

doc_field() {
  # doc_field <json> <field>
  printf '%s' "$1" | jq -r --arg f "$2" '.[$f] // ""'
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

  local browser_doc browser_iss internal_doc internal_iss internal_token
  browser_doc="$(discovery_doc "$base")" \
    || die "cannot reach Keycloak at $base (is the stack running?)"
  browser_iss="$(doc_field "$browser_doc" issuer)"
  if [ "$browser_iss" = "$expected" ]; then
    pass "live browser-address issuer = $browser_iss"
  else
    fail "live browser-address issuer = '$browser_iss' (expected '$expected')"
  fi

  internal_doc="$(discovery_doc "$base" "keycloak:8080")" \
    || die "cannot query Keycloak with the in-network Host header"
  internal_iss="$(doc_field "$internal_doc" issuer)"
  if [ "$internal_iss" = "$expected" ]; then
    pass "live in-network Host announces the public issuer ($internal_iss)"
  else
    fail "live in-network Host announces issuer '$internal_iss' (expected '$expected')"
  fi

  internal_token="$(doc_field "$internal_doc" token_endpoint)"
  case "$internal_token" in
    "${INTERNAL_URL}"/*)
      pass "live in-network token_endpoint follows the request Host ($internal_token)"
      ;;
    *)
      fail "live in-network token_endpoint = '$internal_token' (expected a ${INTERNAL_URL}/ prefix)"
      ;;
  esac
}

check_port ""
check_port "18080"
check_live

echo ""
echo "Results: ${PASS} passed, ${FAIL} failed"
[ "$FAIL" -eq 0 ]
