#!/bin/bash
# Create Keycloak Admin Client for Control-Plane API Service Account Management
#
# Usage: KEYCLOAK_ADMIN_PASSWORD from the environment; no positional arguments.
#
# This script creates the 'control-plane-api-admin' client with:
# - Service account enabled (for client credentials flow)
# - realm-management roles for creating/managing clients
#
# The client secret is then stored in the control-plane-api-secrets

set -euo pipefail
set +x

if [ $# -ne 0 ]; then
  echo "Positional credentials are unsupported; use KEYCLOAK_ADMIN_PASSWORD." >&2
  exit 2
fi
: "${KEYCLOAK_ADMIN_PASSWORD:?An explicit admin password is required}"

if ! command -v jq >/dev/null; then
  echo "ERROR: jq is required but was not found in PATH"
  exit 1
fi

CLIENT_ID_NAME="control-plane-api-admin"

# Find Keycloak pod
KEYCLOAK_POD=$(kubectl get pods -n stoa-system -l app=keycloak -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)
if [ -z "$KEYCLOAK_POD" ]; then
  KEYCLOAK_POD=$(kubectl get pods -n stoa-system -l app.kubernetes.io/name=keycloak -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)
fi

if [ -z "$KEYCLOAK_POD" ]; then
  echo "ERROR: Keycloak pod not found"
  exit 1
fi

echo "=== Creating Keycloak Admin Client for Service Account Management ==="
echo "Using Keycloak pod: $KEYCLOAK_POD"

# Login to Keycloak
echo "Logging into Keycloak..."
printf '%s\n' "$KEYCLOAK_ADMIN_PASSWORD" | kubectl exec -i -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh config credentials \
  --server http://localhost:8080 \
  --realm master \
  --user admin

# Check if client already exists
echo "Checking if client '$CLIENT_ID_NAME' exists..."
EXISTING=$(kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh get clients -r stoa --fields clientId 2>/dev/null | grep -c "\"$CLIENT_ID_NAME\"" || true)

if [ "$EXISTING" != "0" ]; then
  echo "Client '$CLIENT_ID_NAME' already exists. Getting client ID..."
  CLIENT_UUID=$(kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh get clients -r stoa --fields id,clientId 2>/dev/null | grep -B1 "\"$CLIENT_ID_NAME\"" | grep '"id"' | cut -d'"' -f4)
else
  echo "Creating client '$CLIENT_ID_NAME'..."

  # Create the admin client with service account enabled
  kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh create clients -r stoa \
    -s clientId="$CLIENT_ID_NAME" \
    -s name="Control Plane API Admin" \
    -s description="Admin client for Service Account management" \
    -s enabled=true \
    -s protocol=openid-connect \
    -s publicClient=false \
    -s standardFlowEnabled=false \
    -s implicitFlowEnabled=false \
    -s directAccessGrantsEnabled=false \
    -s serviceAccountsEnabled=true \
    -s 'defaultClientScopes=["openid","profile","email","kc-admin-api"]'

  echo "Client created successfully"

  # Get the client UUID
  CLIENT_UUID=$(kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh get clients -r stoa --fields id,clientId 2>/dev/null | grep -B1 "\"$CLIENT_ID_NAME\"" | grep '"id"' | cut -d'"' -f4)
fi

echo "Client UUID: $CLIENT_UUID"

# Keycloak 26.8.2+ only accepts Admin REST API tokens that carry the built-in
# kc-admin-api client scope (audience check). Assign it idempotently so both a
# new and an existing client keep working after the upgrade.
echo "Ensuring client scope 'kc-admin-api' is a default scope..."
SCOPE_LIST=$(kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh get client-scopes -r stoa --fields id,name 2>&1) || {
  echo "ERROR: failed to list Keycloak client scopes (kubectl exec exit $?)"
  printf '%s\n' "$SCOPE_LIST"
  exit 1
}
KC_ADMIN_API_SCOPE_ID=$(printf '%s\n' "$SCOPE_LIST" | jq -r '.[] | select(.name == "kc-admin-api") | .id') || {
  echo "ERROR: failed to parse Keycloak client scopes as JSON"
  exit 1
}
if [ -z "$KC_ADMIN_API_SCOPE_ID" ]; then
  echo "ERROR: client scope 'kc-admin-api' not found (Keycloak older than 26.8.2?)"
  exit 1
fi
kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh update \
  "clients/$CLIENT_UUID/default-client-scopes/$KC_ADMIN_API_SCOPE_ID" -r stoa

# Get service account user ID
echo "Getting service account user..."
SA_USER_ID=$(kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh get "clients/$CLIENT_UUID/service-account-user" -r stoa --fields id 2>/dev/null | grep '"id"' | cut -d'"' -f4)
echo "Service account user ID: $SA_USER_ID"

# Get realm-management client ID
echo "Getting realm-management client..."
REALM_MGMT_CLIENT=$(kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh get clients -r stoa --fields id,clientId 2>/dev/null | grep -B1 '"realm-management"' | grep '"id"' | cut -d'"' -f4)
echo "realm-management client ID: $REALM_MGMT_CLIENT"

# Assign required client roles for managing clients
echo "Assigning realm-management roles to service account..."

# Roles needed for creating and managing clients
ROLES_TO_ASSIGN="manage-clients view-clients manage-users view-users"

for ROLE_NAME in $ROLES_TO_ASSIGN; do
  echo "  - Assigning role: $ROLE_NAME"
  kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh add-roles -r stoa \
    --uusername "service-account-$CLIENT_ID_NAME" \
    --cclientid realm-management \
    --rolename "$ROLE_NAME" 2>/dev/null || echo "    (role may already be assigned)"
done

# Get the client secret
echo ""
echo "Getting client secret..."
CLIENT_SECRET=$(kubectl exec -n stoa-system "$KEYCLOAK_POD" -- /opt/keycloak/bin/kcadm.sh get "clients/$CLIENT_UUID/client-secret" -r stoa --fields value 2>/dev/null | grep '"value"' | cut -d'"' -f4)

if [ -z "$CLIENT_SECRET" ]; then
  echo "ERROR: Could not retrieve client secret"
  exit 1
fi

echo ""
echo "=== Admin Client Created Successfully ==="
echo ""
echo "Client ID: $CLIENT_ID_NAME"
echo "See docs/runbooks/first-admin-bootstrap.md for stdin-based secret storage."
echo ""

# Update the Kubernetes secret
echo "Updating control-plane-api-secrets..."
SECRET_BASE64=$(echo -n "$CLIENT_SECRET" | base64)

printf '[{"op":"replace","path":"/data/KEYCLOAK_ADMIN_CLIENT_SECRET","value":"%s"}]' "$SECRET_BASE64" |
  kubectl patch secret control-plane-api-secrets -n stoa-system --type=json --patch-file=/dev/stdin

echo ""
echo "=== Secret Updated ==="
echo ""
echo "Now restart the control-plane-api to pick up the new secret:"
echo ""
echo "  kubectl rollout restart deployment/control-plane-api -n stoa-system"
echo ""
