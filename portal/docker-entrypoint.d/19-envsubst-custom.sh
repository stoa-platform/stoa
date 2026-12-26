#!/bin/sh
set -ef # f: a * in an address is not a file pattern

# 1. Addresses the page may call, for the Content-Security-Policy. A script injected in the page can
#    send data to each of them: list exact hosts, never a whole domain. CSP_CONNECT_SRC adds others.
#    As in config.ts, an address set at startup replaces the one of the build (PORTAL_BUILD_*, see
#    the Dockerfile), a domain set at startup replaces them all, and the rest derives from it.
if [ -n "$VITE_BASE_DOMAIN" ]; then
  unset PORTAL_BUILD_API_URL PORTAL_BUILD_KEYCLOAK_URL PORTAL_BUILD_MCP_URL
fi
domain=${VITE_BASE_DOMAIN:-${PORTAL_BUILD_BASE_DOMAIN:-gostoa.dev}}

# The environments the API lists, unless its STOA_ENVIRONMENTS setting replaces them
environments="https://api.$domain https://staging-api.$domain https://dev-api.$domain"

# The gateways of the sandbox, as in APITestingSandbox.tsx
gateways=$VITE_TEST_GATEWAY_URL
if [ -z "$gateways" ]; then
  names=prod
  if [ "${VITE_PORTAL_MODE:-production}" != production ]; then
    names=$(printf '%s' "${VITE_AVAILABLE_ENVIRONMENTS:-prod}" | tr ',' ' ')
  fi
  for name in $names; do
    if [ "$name" = prod ]; then host=apis.$domain; else host=apis.$name.$domain; fi
    gateways="$gateways https://$host"
  done
fi

CONNECT_SRC="'self'"
for url in ${VITE_API_URL:-${PORTAL_BUILD_API_URL:-https://api.$domain}} \
  ${VITE_KEYCLOAK_URL:-${PORTAL_BUILD_KEYCLOAK_URL:-https://auth.$domain}} \
  ${VITE_MCP_URL:-${PORTAL_BUILD_MCP_URL:-https://mcp.$domain}} \
  $environments $gateways $VITE_ERROR_TRACKING_ENDPOINT $CSP_CONNECT_SRC; do
  origin=$(printf '%s' "$url" | cut -d/ -f1-3)
  case " $CONNECT_SRC " in *" $origin "*) continue ;; esac # listed already
  # Only this strict format may reach the nginx configuration
  if printf '%s' "$origin" | grep -Eixq 'https?://([*][.])?[a-z0-9_.-]+(:[0-9]+)?'; then
    CONNECT_SRC="$CONNECT_SRC $origin"
  else
    echo "Content-Security-Policy: ignored a value that is not http(s)://host[:port]" >&2
  fi
done
export CONNECT_SRC

# 2. Nginx config
envsubst '${API_BACKEND_URL} ${CONNECT_SRC} ${DNS_RESOLVER}' \
  < /etc/nginx/custom-templates/default.conf.template \
  > /etc/nginx/conf.d/default.conf

# 3. Runtime config for the SPA — overrides Vite build-time defaults.
#    Env vars come from K8s deployment.yaml, docker-compose.yml, or k3d configmap.
#    Empty values are ignored by config.ts (falls back to build-time or hardcoded default).
# Written to /tmp (not /usr/share/nginx/html) for readOnlyRootFilesystem compatibility.
# nginx.conf serves /runtime-config.js from /tmp/runtime-config.js.
# This file is public: only the names below are published, never a secret.
KEYS="
  VITE_API_TIMEOUT VITE_API_URL VITE_APP_TITLE VITE_AVAILABLE_ENVIRONMENTS VITE_BASE_DOMAIN
  VITE_CONSOLE_URL VITE_DOCS_URL VITE_ENABLE_API_CATALOG VITE_ENABLE_API_COMPARISON
  VITE_ENABLE_API_TESTING VITE_ENABLE_APPLICATIONS VITE_ENABLE_AUDIT_LOG VITE_ENABLE_DEBUG
  VITE_ENABLE_FAVORITES VITE_ENABLE_GATEWAYS VITE_ENABLE_I18N VITE_ENABLE_MARKETPLACE
  VITE_ENABLE_MCP_TOOLS VITE_ENABLE_NOTIFICATIONS VITE_ENABLE_RATE_LIMITS
  VITE_ENABLE_SUBSCRIPTIONS VITE_ENVIRONMENT VITE_ERROR_TRACKING_ENDPOINT VITE_GRAFANA_URL
  VITE_ITEMS_PER_PAGE VITE_KEYCLOAK_CLIENT_ID VITE_KEYCLOAK_REALM VITE_KEYCLOAK_URL
  VITE_MCP_TIMEOUT VITE_MCP_URL VITE_PORTAL_MODE VITE_REFRESH_INTERVAL
  VITE_REQUIRE_SANDBOX_CONFIRMATION VITE_TEST_GATEWAY_URL
"

# A value that cannot be escaped stops the container (set -e): published empty, it would
# silently send the portal to the default URLs. One command per step, so that none can fail
# unseen in the middle of a pipe.
{
  echo "window.__STOA_RUNTIME__ = {"
  for key in $KEYS; do
    value=$(printenv "$key") || value="" # not set
    # Escape for a double-quoted JS string (control characters are dropped)
    value=$(printf '%s' "$value" | tr -d '\000-\037')
    value=$(printf '%s' "$value" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/</\\u003c/g')
    printf '  %s: "%s",\n' "$key" "$value"
  done
  echo "};"
} > /tmp/runtime-config.js.tmp
mv /tmp/runtime-config.js.tmp /tmp/runtime-config.js
