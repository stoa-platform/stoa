#!/bin/bash
# =============================================================================
# Register Application in webMethods Gateway
# =============================================================================
# This script registers an application in the Gateway with the correct
# OIDC identifier to match the JWT 'azp' claim.
#
# Usage:
#   ./register-gateway-application.sh
#
# Environment Variables:
#   GATEWAY_URL         - Gateway admin URL (default: internal K8s service)
#   GATEWAY_USER        - Admin username (default: Administrator)
#   GATEWAY_PASSWORD    - Admin password (default: manage)
#   APP_NAME            - Application name (default: control-plane-ui)
#   APP_CLIENT_ID       - Keycloak client ID (default: control-plane-ui)
#   API_ID              - API ID to associate (optional)
#
# =============================================================================

set -euo pipefail

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }
log_step() { echo -e "\n${BLUE}==>${NC} $1"; }

# Split a curl -w '\n%{http_code}' result into RESPONSE_BODY (trailing newlines
# trimmed, as plain $(curl ...) does) and RESPONSE_STATUS, the only value logged.
split_response() {
    RESPONSE_STATUS="${1##*$'\n'}"
    RESPONSE_BODY="$(printf '%s' "${1%$'\n'*}")"
}

# Configuration
GATEWAY_URL="${GATEWAY_URL:-http://apigateway.stoa-system.svc.cluster.local:5555}"
GATEWAY_USER="${GATEWAY_USER:-Administrator}"
GATEWAY_PASSWORD="${GATEWAY_PASSWORD:?Set GATEWAY_PASSWORD}"
APP_NAME="${APP_NAME:-control-plane-ui}"
APP_CLIENT_ID="${APP_CLIENT_ID:-control-plane-ui}"
APP_DESCRIPTION="${APP_DESCRIPTION:-STOA Console UI - API Consumer application}"
CONTACT_EMAIL="${CONTACT_EMAIL:-admin@gostoa.dev}"
API_ID="${API_ID:-}"

log_step "Registering Application: ${APP_NAME}"
log_info "Client ID (azp): ${APP_CLIENT_ID}"

# =============================================================================
# Check if application exists
# =============================================================================

log_step "Checking existing applications"

APPS_RAW=$(curl -s -w '\n%{http_code}' -u "${GATEWAY_USER}:${GATEWAY_PASSWORD}" \
    -H "Accept: application/json" \
    "${GATEWAY_URL}/rest/apigateway/applications" 2>/dev/null)
split_response "$APPS_RAW"
APPS_RESPONSE="$RESPONSE_BODY"

if [[ -z "$APPS_RESPONSE" ]]; then
    log_error "Listing gateway applications: failed (HTTP ${RESPONSE_STATUS})"
    exit 1
fi

# Find existing application
EXISTING_APP=$(echo "$APPS_RESPONSE" | jq -r --arg name "$APP_NAME" \
    '.applications[]? | select(.name == $name)')

if [[ -n "$EXISTING_APP" ]]; then
    APP_ID=$(echo "$EXISTING_APP" | jq -r '.id')
    log_warn "Application '${APP_NAME}' already exists (ID: ${APP_ID})"

    # Check identifiers
    IDENTIFIER_COUNT=$(echo "$EXISTING_APP" | jq '.identifiers | length')
    log_info "Current identifiers: ${IDENTIFIER_COUNT}"

    # Check if azp identifier exists
    HAS_AZP=$(echo "$EXISTING_APP" | jq -r \
        '.identifiers[]? | select(.key == "openIdClaims" and .name == "azp") | .value[]?' | grep -c "$APP_CLIENT_ID" || true)

    if [[ "$HAS_AZP" -gt 0 ]]; then
        log_success "Application already has correct 'azp' identifier"
    else
        log_warn "Application missing 'azp' identifier - updating..."

        # Update application with correct identifier
        UPDATE_BODY=$(cat <<EOF
{
    "name": "${APP_NAME}",
    "description": "${APP_DESCRIPTION}",
    "contactEmails": ["${CONTACT_EMAIL}"],
    "identifiers": [
        {
            "key": "openIdClaims",
            "name": "azp",
            "value": ["${APP_CLIENT_ID}"]
        }
    ]
}
EOF
)

        UPDATE_RESULT=$(curl -s -w '\n%{http_code}' -X PUT \
            -u "${GATEWAY_USER}:${GATEWAY_PASSWORD}" \
            -H "Content-Type: application/json" \
            -H "Accept: application/json" \
            "${GATEWAY_URL}/rest/apigateway/applications/${APP_ID}" \
            -d "$UPDATE_BODY" 2>/dev/null)
        split_response "$UPDATE_RESULT"

        if echo "$RESPONSE_BODY" | jq -e '.id' > /dev/null 2>&1; then
            log_success "Application updated with 'azp' identifier"
        else
            log_error "Updating gateway application: failed (HTTP ${RESPONSE_STATUS})"
            exit 1
        fi
    fi
else
    log_info "Application not found - creating new one"

    # Create application with azp identifier
    CREATE_BODY=$(cat <<EOF
{
    "name": "${APP_NAME}",
    "description": "${APP_DESCRIPTION}",
    "contactEmails": ["${CONTACT_EMAIL}"],
    "identifiers": [
        {
            "key": "openIdClaims",
            "name": "azp",
            "value": ["${APP_CLIENT_ID}"]
        }
    ],
    "subscription": false
}
EOF
)

    log_info "Creating application with an 'azp' identifier"
    # Validate the request body locally (aborts on invalid JSON) without printing it.
    echo "$CREATE_BODY" | jq . > /dev/null

    CREATE_RESULT=$(curl -s -w '\n%{http_code}' -X POST \
        -u "${GATEWAY_USER}:${GATEWAY_PASSWORD}" \
        -H "Content-Type: application/json" \
        -H "Accept: application/json" \
        "${GATEWAY_URL}/rest/apigateway/applications" \
        -d "$CREATE_BODY" 2>/dev/null)
    split_response "$CREATE_RESULT"

    if echo "$RESPONSE_BODY" | jq -e '.id' > /dev/null 2>&1; then
        APP_ID=$(echo "$RESPONSE_BODY" | jq -r '.id')
        log_success "Application created (ID: ${APP_ID})"
    else
        log_error "Creating gateway application: failed (HTTP ${RESPONSE_STATUS})"
        exit 1
    fi
fi

# =============================================================================
# Associate with API (if specified)
# =============================================================================

if [[ -n "$API_ID" ]]; then
    log_step "Associating application with API: ${API_ID}"

    ASSOC_BODY=$(cat <<EOF
{
    "apiIDs": ["${API_ID}"]
}
EOF
)

    ASSOC_RESULT=$(curl -s -w '\n%{http_code}' -X PUT \
        -u "${GATEWAY_USER}:${GATEWAY_PASSWORD}" \
        -H "Content-Type: application/json" \
        -H "Accept: application/json" \
        "${GATEWAY_URL}/rest/apigateway/applications/${APP_ID}/apis" \
        -d "$ASSOC_BODY" 2>/dev/null)
    split_response "$ASSOC_RESULT"

    log_success "Application associated with API (HTTP ${RESPONSE_STATUS})"
fi

# =============================================================================
# Summary
# =============================================================================

log_step "Summary"
echo -e "Application: ${GREEN}${APP_NAME}${NC}"
echo -e "ID: ${GREEN}${APP_ID}${NC}"
echo -e "Client ID (azp): ${GREEN}${APP_CLIENT_ID}${NC}"

log_step "Verification"
echo -e "
To test, get a token and make a request:

${BLUE}# The JWT token should have:${NC}
{
  \"azp\": \"${APP_CLIENT_ID}\",    ${GREEN}<-- Gateway will match this${NC}
  \"aud\": \"control-plane-api\"
}

${BLUE}# Test API call:${NC}
curl -H 'Authorization: Bearer \$TOKEN' \\
    https://apis.gostoa.dev/gateway/Control-Plane-API/2.0/health/live
"

exit 0
