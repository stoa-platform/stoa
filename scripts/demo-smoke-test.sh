#!/usr/bin/env bash
# =============================================================================
# STOA Demo Smoke Test — contrat minimal exécutable
# =============================================================================
# Canonical source: specs/demo-scope.md + specs/demo-acceptance-tests.md
#
# Usage:
#   ./scripts/demo-smoke-test.sh                      # verbose summary
#   ./scripts/demo-smoke-test.sh --quiet              # only exit code + 1-line verdict
#   ./scripts/demo-smoke-test.sh --dry-run-contract   # validate script/spec flow without a live stack
#   MOCK_MODE=all ./scripts/demo-smoke-test.sh        # run explicit mocks; verdict MOCK_PASS, not DEMO READY
#   AT=1,2,3 ./scripts/demo-smoke-test.sh             # run subset of AT steps
#   AT=MCP ./scripts/demo-smoke-test.sh               # attest only the deployed MCP tool
#   AT=1,2,3,4,4b ./scripts/demo-smoke-test.sh        # 4b requires 401 for missing and invalid credentials
#
# Env vars (with defaults):
#   API_URL              http://localhost:8000
#   GATEWAY_URL          http://localhost:8081
#   GATEWAY_METRICS_URL  ${GATEWAY_URL}/metrics
#   GATEWAY_LOG_CMD      Fixed selector only: compose (default) or compose-recent (last 200 lines)
#   MOCK_BACKEND_URL     http://localhost:9090
#   MOCK_BACKEND_UPSTREAM_URL http://mock-backend:9090
#   DEMO_UAC_CONTRACT    specs/uac/demo-httpbin.uac.json for real AT-MCP (empty uses legacy REST settings)
#   DEMO_GATEWAY_PATH    /apis/${DEMO_API_NAME}/get (derived from UAC when DEMO_UAC_CONTRACT is set)
#   TENANT_ID            demo
#   GATEWAY_ID           gateway-demo
#   DEMO_ADMIN_TOKEN     Admin JWT (optional with demo-mode auth bypass)
#   DEMO_MCP_TOKEN       MCP invoker bearer token (defaults to DEMO_ADMIN_TOKEN)
#   DEMO_GATEWAY_KEY     ${GATEWAY_API_KEY} (key listed in cp-api GATEWAY_API_KEYS; empty → internal endpoints answer 401/503)
#   DEMO_MODE_HEADER     false (set to true to send X-Demo-Mode: true)
#   ROUTE_SYNC_GRACE_SECS 30
#   DEMO_DEPLOY_ENV      dev
#   DEMO_API_NAME        demo-api-smoke
#   DEMO_APP_NAME        demo-app-smoke
#   OBS_VISIBILITY_CHECK auto (auto | off)
#   GRAFANA_URL          http://localhost:3001
#   GRAFANA_USER         admin
#   GRAFANA_PASSWORD     empty (skips the optional observability UI check)
#   CONSOLE_URL          http://localhost:3000
#   PORTAL_URL           http://localhost:3002
#
# Exit codes:
#   0 — REAL_PASS, CONTRACT_DRY_RUN, or MOCK_PASS (see verdict label)
#   1 — at least one AT FAIL (demo NOT ready)
#   2 — pre-conditions failed (cannot run)
#
# =============================================================================

set -uo pipefail
set +x

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# shellcheck source=scripts/lib/secret-input.sh
source "$SCRIPT_DIR/lib/secret-input.sh"
# shellcheck source=scripts/lib/request-id.sh
source "$SCRIPT_DIR/lib/request-id.sh"

# ── Config ───────────────────────────────────────────────────────────────────
API_URL="${API_URL:-http://localhost:8000}"
GATEWAY_URL="${GATEWAY_URL:-http://localhost:8081}"
GATEWAY_METRICS_URL="${GATEWAY_METRICS_URL:-${GATEWAY_URL}/metrics}"
MOCK_BACKEND_URL="${MOCK_BACKEND_URL:-http://localhost:9090}"
MOCK_BACKEND_UPSTREAM_URL="${MOCK_BACKEND_UPSTREAM_URL:-http://mock-backend:9090}"
DEMO_UAC_CONTRACT="${DEMO_UAC_CONTRACT:-}"
TENANT_ID="${TENANT_ID:-demo}"
GATEWAY_ID="${GATEWAY_ID:-gateway-demo}"
DEMO_ADMIN_TOKEN="${DEMO_ADMIN_TOKEN:-}"
DEMO_GATEWAY_KEY="${DEMO_GATEWAY_KEY:-${GATEWAY_API_KEY:-}}"
DEMO_MODE_HEADER="${DEMO_MODE_HEADER:-false}"
ROUTE_SYNC_GRACE_SECS="${ROUTE_SYNC_GRACE_SECS:-30}"
DEMO_DEPLOY_ENV="${DEMO_DEPLOY_ENV:-dev}"
DEMO_API_NAME="${DEMO_API_NAME:-demo-api-smoke}"
DEMO_APP_NAME="${DEMO_APP_NAME:-demo-app-smoke}"
DEMO_ENDPOINT_PATH="${DEMO_ENDPOINT_PATH:-/get}"
DEMO_ENDPOINT_METHOD="${DEMO_ENDPOINT_METHOD:-GET}"
DEMO_OPERATION_ID="${DEMO_OPERATION_ID:-}"
DEMO_GATEWAY_PATH="${DEMO_GATEWAY_PATH:-/apis/${DEMO_API_NAME}/get}"
MOCK_MODE="${MOCK_MODE:-none}"     # none | all | auto (auto is treated as none)
DRY_RUN_CONTRACT="${DRY_RUN_CONTRACT:-0}"
OBS_VISIBILITY_CHECK="${OBS_VISIBILITY_CHECK:-auto}" # auto | off
GRAFANA_URL="${GRAFANA_URL:-http://localhost:3001}"
GRAFANA_USER="${GRAFANA_USER:-admin}"
GRAFANA_PASSWORD="${GRAFANA_PASSWORD:-}"
CONSOLE_URL="${CONSOLE_URL:-http://localhost:3000}"
PORTAL_URL="${PORTAL_URL:-http://localhost:3002}"
QUIET="${QUIET:-0}"
AT_FILTER="${AT:-1,2,3,4,5,MCP}"   # comma-separated AT selectors to run

for arg in "$@"; do
    case "$arg" in
        --quiet) QUIET=1 ;;
        --dry-run-contract) DRY_RUN_CONTRACT=1; MOCK_MODE=all ;;
        --mock-all) MOCK_MODE=all ;;
        --mock-none) MOCK_MODE=none ;;
        --no-observability-ui) OBS_VISIBILITY_CHECK=off ;;
    esac
done

# ── State ────────────────────────────────────────────────────────────────────
declare -a RESULTS=()
declare -a NOTES=()
TOTAL=0
PASSED=0
FAILED=0
MOCK_USED=0

# Collected during steps, used by later steps
API_ID=""
CATALOG_ID=""
APP_ID=""
SUBSCRIPTION_ID=""
API_KEY=""
DEPLOYMENT_ID=""
LAST_REQUEST_ID=""
MCP_TOOL_NAME=""
HTTP_BODY=""
HTTP_STATUS=""

# ── Helpers ──────────────────────────────────────────────────────────────────

log() {
    if [[ "$QUIET" == "0" ]]; then echo "$@"; fi
}

die() {
    echo "ERROR: $*" >&2
    exit 2
}

check_deps() {
    local missing=0
    for cmd in curl jq; do
        if ! command -v "$cmd" >/dev/null 2>&1; then
            echo "missing: $cmd" >&2
            missing=1
        fi
    done
    [[ "$missing" == "1" ]] && die "install missing dependencies (curl, jq)"
}

at_filter_match() {
    local n="$1"
    [[ ",${AT_FILTER}," == *",${n},"* ]]
}

demo_compose() (
    cd -- "$REPO_ROOT/deploy/docker-compose" || return
    docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile demo "$@"
)

record() {
    # record ID STATUS DETAIL
    local id="$1" status="$2" detail="${3:-}"
    if [[ "$id" == "AT-4" ]]; then
        AT4_STATUS="$status"
    fi
    TOTAL=$((TOTAL + 1))
    if [[ "$status" == "PASS" ]]; then
        PASSED=$((PASSED + 1))
        RESULTS+=("[PASS] $id $detail")
    elif [[ "$status" == "MOCK" ]]; then
        MOCK_USED=1
        PASSED=$((PASSED + 1))
        RESULTS+=("[MOCK] $id $detail")
    else
        FAILED=$((FAILED + 1))
        RESULTS+=("[FAIL] $id $detail")
    fi
}

mock_allowed() {
    [[ "$MOCK_MODE" == "all" || "$DRY_RUN_CONTRACT" == "1" ]]
}

note() {
    # note LEVEL DETAIL
    local level="$1" detail="$2"
    NOTES+=("[${level}] ${detail}")
}

# HTTP with auth header injection and optional extra curl arguments.
# Sets $HTTP_BODY and $HTTP_STATUS.
http_call() {
    local method="$1" url="$2" body="${3:-}"
    local tmp
    tmp="$(mktemp)"
    local curl_args=(-sS -o "$tmp" -w '%{http_code}' --max-time 15 -X "$method" "$url" "${@:4}")
    if [[ -n "$DEMO_ADMIN_TOKEN" ]]; then
        curl_args+=(-H "Authorization: Bearer $DEMO_ADMIN_TOKEN")
    fi
    if [[ "$DEMO_MODE_HEADER" == "true" ]]; then
        curl_args+=(-H "X-Demo-Mode: true")
    fi
    if [[ -n "$DEMO_GATEWAY_KEY" && "$url" == *"/v1/internal/"* ]]; then
        curl_args+=(-H "X-Gateway-Key: $DEMO_GATEWAY_KEY")
    fi
    if [[ -n "$body" ]]; then
        curl_args+=(-H "Content-Type: application/json" --data "$body")
    fi

    HTTP_STATUS="$(
        curl "${curl_args[@]}" 2>/dev/null || echo 000
    )"
    HTTP_BODY="$(cat "$tmp")"
    rm -f "$tmp"
}

load_uac_contract() {
    if [[ -z "$DEMO_UAC_CONTRACT" ]]; then
        log "WARN — smoke not UAC-driven"
        note "WARN" "smoke not UAC-driven; using legacy fallback DEMO_API_NAME=${DEMO_API_NAME}, path=${DEMO_ENDPOINT_PATH}"
        return 0
    fi

    local contract_path="$DEMO_UAC_CONTRACT"
    if [[ "$contract_path" != /* ]]; then
        contract_path="${REPO_ROOT}/${contract_path}"
    fi

    if [[ ! -f "$contract_path" ]]; then
        record "UAC" "FAIL" "contract not found: ${DEMO_UAC_CONTRACT}"
        return 1
    fi

    if ! jq -e . "$contract_path" >/dev/null 2>&1; then
        record "UAC" "FAIL" "contract is not valid JSON: ${DEMO_UAC_CONTRACT}"
        return 1
    fi

    local endpoint_count contract_status contract_name contract_version contract_tenant
    local endpoint_path endpoint_method endpoint_backend operation_id
    endpoint_count="$(jq -r '.endpoints | if type == "array" then length else 0 end' "$contract_path")"
    contract_status="$(jq -r '.status // empty' "$contract_path")"
    contract_name="$(jq -r '.name // empty' "$contract_path")"
    contract_version="$(jq -r '.version // empty' "$contract_path")"
    contract_tenant="$(jq -r '.tenant_id // empty' "$contract_path")"
    endpoint_path="$(jq -r '.endpoints[0].path // empty' "$contract_path")"
    endpoint_method="$(jq -r '.endpoints[0].methods[0] // empty' "$contract_path")"
    endpoint_backend="$(jq -r '.endpoints[0].backend_url // empty' "$contract_path")"
    operation_id="$(jq -r '.endpoints[0].operation_id // empty' "$contract_path")"

    if [[ "$endpoint_count" -lt 1 ]]; then
        record "UAC" "FAIL" "contract has no endpoints: ${DEMO_UAC_CONTRACT}"
        return 1
    fi
    if [[ "$contract_status" != "published" ]]; then
        record "UAC" "FAIL" "contract status=${contract_status:-empty}; expected published for real smoke"
        return 1
    fi
    if [[ -z "$contract_name" || -z "$contract_version" || -z "$contract_tenant" ]]; then
        record "UAC" "FAIL" "contract name/version/tenant_id must be non-empty"
        return 1
    fi
    if [[ -z "$endpoint_method" || -z "$endpoint_path" || -z "$endpoint_backend" ]]; then
        record "UAC" "FAIL" "endpoint method/path/backend_url must be non-empty"
        return 1
    fi
    if [[ "$endpoint_path" != /* ]]; then
        record "UAC" "FAIL" "endpoint path must start with / (got ${endpoint_path})"
        return 1
    fi

    DEMO_API_NAME="$contract_name"
    TENANT_ID="$contract_tenant"
    DEMO_ENDPOINT_PATH="$endpoint_path"
    DEMO_ENDPOINT_METHOD="$endpoint_method"
    DEMO_OPERATION_ID="$operation_id"
    MCP_TOOL_NAME="$(jq -r '.endpoints[0].llm.tool_name | strings | select(length > 0)' "$contract_path")"
    if [[ "$endpoint_backend" == *"$endpoint_path" ]]; then
        endpoint_backend="${endpoint_backend%"$endpoint_path"}"
        endpoint_backend="${endpoint_backend%/}"
    fi
    MOCK_BACKEND_UPSTREAM_URL="$endpoint_backend"
    DEMO_GATEWAY_PATH="/apis/${DEMO_API_NAME}${DEMO_ENDPOINT_PATH}"

    record "UAC" "PASS" "contract loaded ${DEMO_API_NAME} v${contract_version}"
    record "UAC" "PASS" "endpoint ${DEMO_ENDPOINT_METHOD} ${DEMO_ENDPOINT_PATH} selected operation_id=${DEMO_OPERATION_ID:-n/a}"
    record "UAC" "PASS" "Gateway call derived from UAC ${DEMO_GATEWAY_PATH}"
    return 0
}

# ── AT-0 pré-conditions ─────────────────────────────────────────────────────

at0_preconditions() {
    log ""
    log "=== AT-0  Pre-conditions ==="
    local ok=1
    local detail=""

    # cp-api health
    local code
    code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "${API_URL}/health" 2>/dev/null || echo 000)"
    if [[ "$code" != "200" ]]; then
        ok=0; detail="${detail}cp-api=${code} "
    fi

    # gateway health
    code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "${GATEWAY_URL}/health" 2>/dev/null || echo 000)"
    if [[ "$code" != "200" ]]; then
        ok=0; detail="${detail}gateway=${code} "
    fi

    # mock backend
    code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "${MOCK_BACKEND_URL}/ping" 2>/dev/null || echo 000)"
    if [[ "$code" != "200" ]]; then
        ok=0; detail="${detail}mock=${code} "
    fi

    if [[ "$ok" == "1" ]]; then
        record "AT-0" "PASS" "cp-api+gateway+mock reachable"
        return 0
    elif mock_allowed; then
        record "AT-0" "MOCK" "preconditions mocked for explicit non-real mode (${detail})"
        return 0
    else
        record "AT-0" "FAIL" "$detail"
        return 1
    fi
}

# ── AT-1 Declare API ────────────────────────────────────────────────────────

at1_declare_api() {
    log ""
    log "=== AT-1  Declare API ==="
    at_filter_match 1 || { log "  (skipped by AT filter)"; return 0; }

    local body
    local api_id="" stage=draft version="1.0.0" api_url="${API_URL}/v1/tenants/${TENANT_ID}/apis"
    body="$(
        jq -n \
            --arg name "$DEMO_API_NAME" \
            --arg backend_url "$MOCK_BACKEND_UPSTREAM_URL" \
            --arg path "$DEMO_ENDPOINT_PATH" \
            --arg method "$DEMO_ENDPOINT_METHOD" \
            --arg version "$version" --arg operation_id "$DEMO_OPERATION_ID" \
            '{
              name: $name,
              display_name: $name,
              version: $version,
              backend_url: $backend_url,
              openapi_spec: {
                openapi: "3.0.3",
                info: {title: $name, version: $version},
                paths: {($path): {($method | ascii_downcase): {
                  operationId: (if $operation_id == "" then "demo_\($method | ascii_downcase)" else $operation_id end),
                  responses: {"200": {description: "OK"}}
                }}}
              }
            }'
    )"

    http_call POST "${api_url}/lifecycle/drafts" "$body"
    if [[ "$HTTP_STATUS" == "409" ]]; then
        local slug
        # Match the lifecycle service's lowercase and Unicode whitespace rules.
        slug="$(jq -nr --arg name "$DEMO_API_NAME" '
            $name | gsub("K"; "k") | gsub("İ"; "i") | ascii_downcase
            | gsub("[^a-z0-9\\p{Space}\u001c-\u001f-]"; "")
            | gsub("[\\p{Space}\u001c-\u001f-]+"; "-") | gsub("^-|-$"; "")
            | if . == "" then "api" else . end')"
        stage="lifecycle lookup for ${slug}"
        http_call GET "${api_url}/${slug}/lifecycle"
        if [[ "$HTTP_STATUS" == "200" ]]; then
            api_id="$(jq -r --arg name "$DEMO_API_NAME" --arg version "$version" --arg slug "$slug" '
                select(.api_id == $slug and .version == $version and
                    .api_name == ($name | gsub("^[\\p{Space}\u001c-\u001f]+|[\\p{Space}\u001c-\u001f]+$"; "")))
                | .api_id' 2>/dev/null <<< "$HTTP_BODY")"
            [[ -n "$api_id" ]] || stage+=" returned an unexpected ID, name or version"
        fi
    elif [[ "$HTTP_STATUS" == "200" || "$HTTP_STATUS" == "201" ]]; then
        api_id="$(jq -r '.api_id | strings' 2>/dev/null <<< "$HTTP_BODY")"
    fi

    if [[ -n "$api_id" ]]; then
        stage=validate
        http_call POST "${api_url}/${api_id}/lifecycle/validate"
    fi
    if [[ "$stage" == "validate" && "$HTTP_STATUS" == "200" ]]; then
        API_ID="$api_id"
    elif mock_allowed; then
        API_ID="mock-api-id-00000000"
        record "AT-1" "MOCK" "${stage} HTTP=${HTTP_STATUS}, mocked API_ID=${API_ID}"
        return 0
    else
        if [[ "$HTTP_STATUS" == "401" && -z "$DEMO_ADMIN_TOKEN" && "$DEMO_MODE_HEADER" != "true" ]]; then
            note "WARN" "Set DEMO_ADMIN_TOKEN for real mode or explicitly set DEMO_MODE_HEADER=true on a demo stack with STOA_DISABLE_AUTH=true."
        elif [[ "$stage" == "validate" && "$HTTP_STATUS" == "409" ]]; then
            note "WARN" "API ${api_id} could not be validated. Check its lifecycle state and return it to draft if its spec changed."
        elif [[ "$stage" == "validate" && "$HTTP_STATUS" == "422" ]] && jq -e '.detail.code == "openapi_spec_missing"' >/dev/null 2>&1 <<< "$HTTP_BODY"; then
            note "WARN" "API ${api_id} has no OpenAPI spec. Recreate the legacy smoke API as a lifecycle draft before retrying."
        fi
        record "AT-1" "FAIL" "${stage} HTTP=${HTTP_STATUS}, body=${HTTP_BODY:0:200}"
        return 1
    fi

    record "AT-1" "PASS" "API_ID=${API_ID}"
    return 0
}

# ── AT-2 Provision route ────────────────────────────────────────────────────

at2_provision_route() {
    log ""
    log "=== AT-2  Provision gateway route ==="
    at_filter_match 2 || { log "  (skipped by AT filter)"; return 0; }

    if [[ -z "$API_ID" ]]; then
        record "AT-2" "FAIL" "API_ID empty (AT-1 skipped?)"
        return 1
    fi

    local body filters gateway_instance_id="" gateway_name page=1 target_count=0 page_targets page_match
    filters="$(jq -nr --arg env "$DEMO_DEPLOY_ENV" --arg tenant "$TENANT_ID" \
        '"environment=\($env | @uri)&tenant_id=\($tenant | @uri)"')"
    while :; do
        http_call GET "${API_URL}/v1/admin/gateways?${filters}&page_size=100&page=${page}"
        # Without inventory access, let lifecycle resolve the environment. Never use a partial match.
        if [[ "$HTTP_STATUS" != "200" ]]; then
            [[ "$page" == 1 ]] && break
            record "AT-2" "FAIL" "incomplete gateway inventory for ${DEMO_DEPLOY_ENV} (page ${page}, HTTP=${HTTP_STATUS})"
            return 1
        fi
        if ! page_match="$(jq -er --arg name "$GATEWAY_ID" --argjson page "$page" '
            select($page == 1 or (.page == $page and (.items | type) == "array"))
            | [.items[]? | select(.name == $name and .enabled != false) | .id | strings]
            | join("\n")' <<< "$HTTP_BODY")"; then
            record "AT-2" "FAIL" "invalid gateway inventory on page ${page}"
            return 1
        fi
        if [[ -n "$page_match" ]]; then
            if [[ -n "$gateway_instance_id" || "$page_match" == *$'\n'* ]]; then
                record "AT-2" "FAIL" "multiple enabled gateways named ${GATEWAY_ID} in ${DEMO_DEPLOY_ENV}"
                return 1
            fi
            gateway_instance_id="$page_match"
        fi
        page_targets="$(jq -r '[.items[]? | select(.enabled != false)] | length' <<< "$HTTP_BODY")" || break
        target_count=$((target_count + page_targets))
        jq -e --argjson page "$page" '.page == $page and .total > (.page * .page_size)' <<< "$HTTP_BODY" >/dev/null || break
        page=$((page + 1))
    done
    if [[ -z "$gateway_instance_id" && "$target_count" -gt 1 ]]; then
        record "AT-2" "FAIL" "multiple gateways in ${DEMO_DEPLOY_ENV}; set GATEWAY_ID to a matching name"
        return 1
    fi
    body="$(jq -n --arg env "$DEMO_DEPLOY_ENV" --arg gateway "$gateway_instance_id" \
        '{environment: $env} + (if $gateway == "" then {} else {gateway_instance_id: $gateway} end)')"
    http_call POST "${API_URL}/v1/tenants/${TENANT_ID}/apis/${API_ID}/lifecycle/deployments" "$body"

    if [[ "$HTTP_STATUS" != "201" && "$HTTP_STATUS" != "200" ]]; then
        if mock_allowed; then
            DEPLOYMENT_ID="mock-deploy-id"
            record "AT-2" "MOCK" "HTTP=${HTTP_STATUS}, mocked deployment"
            return 0
        fi
        record "AT-2" "FAIL" "deploy HTTP=${HTTP_STATUS}, body=${HTTP_BODY:0:200}"
        return 1
    fi

    if ! DEPLOYMENT_ID="$(jq -er '.deployment_id | strings | select(length > 0)' 2>/dev/null <<< "$HTTP_BODY")"; then
        record "AT-2" "FAIL" "no deployment id in lifecycle response"
        return 1
    fi
    if ! gateway_name="$(jq -er --arg id "$DEPLOYMENT_ID" '
        .lifecycle.deployments[]? | select(.id == $id) | .gateway_name | strings | select(length > 0) | @uri
    ' 2>/dev/null <<< "$HTTP_BODY")"; then
        record "AT-2" "FAIL" "no gateway name for deployment ${DEPLOYMENT_ID} in lifecycle response"
        return 1
    fi

    # Wait for route to appear in gateway route table (polling via cp-api internal)
    local elapsed=0
    local route="" id
    while [[ $elapsed -lt $ROUTE_SYNC_GRACE_SECS ]]; do
        http_call GET "${API_URL}/v1/internal/gateways/routes?gateway_name=${gateway_name}"
        if [[ "$HTTP_STATUS" == "200" ]] && route="$(jq -ec --arg api "$API_ID" --arg deployment "$DEPLOYMENT_ID" \
            --arg tenant "$TENANT_ID" '.[]? | select(.tenant_id == $tenant and .api_id == $api and .deployment_id == $deployment)' \
            2>/dev/null <<< "$HTTP_BODY")"; then
            if ! jq -e '.require_auth == true' >/dev/null <<< "$route"; then
                record "AT-2" "FAIL" "expected require_auth=true for deployment ${DEPLOYMENT_ID}"
                return 1
            fi
            id="$(jq -r '.id // empty' <<< "$route")"
            if [[ ! "$id" =~ ^[[:xdigit:]]{8}(-[[:xdigit:]]{4}){3}-[[:xdigit:]]{12}$ ]]; then
                record "AT-2" "FAIL" "invalid catalog UUID for deployment ${DEPLOYMENT_ID}"
                return 1
            fi
            CATALOG_ID="$id"
            break
        fi
        sleep 2
        elapsed=$((elapsed + 2))
    done

    if [[ -z "$CATALOG_ID" ]]; then
        if mock_allowed; then
            record "AT-2" "MOCK" "route not synced in ${ROUTE_SYNC_GRACE_SECS}s (accepted in mock_mode=${MOCK_MODE})"
            return 0
        fi
        record "AT-2" "FAIL" "route not synced in ${ROUTE_SYNC_GRACE_SECS}s"
        return 1
    fi

    record "AT-2" "PASS" "DEPLOYMENT_ID=${DEPLOYMENT_ID}, CATALOG_ID=${CATALOG_ID}, require_auth=true, route synced in ~${elapsed}s"
    return 0
}

# ── AT-3 Subscription ───────────────────────────────────────────────────────

at3_subscription() {
    log ""
    log "=== AT-3  Create subscription ==="
    at_filter_match 3 || { log "  (skipped by AT filter)"; return 0; }

    if [[ -z "$API_ID" ]]; then
        record "AT-3" "FAIL" "API_ID empty"
        return 1
    fi

    local -r mock_key="stoa_mock_demokey"
    # The gateway checks subscriptions against route.id, not the REST slug.
    local subscription_api_id="$CATALOG_ID"
    if ! at_filter_match 2; then
        subscription_api_id="$API_ID"  # Standalone AT-3 has no deployment to look up.
    elif [[ -z "$subscription_api_id" ]]; then
        if mock_allowed; then
            API_KEY="$mock_key"
            record "AT-3" "MOCK" "no catalog route, mocked key"
            return 0
        fi
        record "AT-3" "FAIL" "no catalog route from AT-2"
        return 1
    fi

    # Step 1: application
    local resp body
    body="$(cat <<JSON
{
  "name": "${DEMO_APP_NAME}",
  "display_name": "${DEMO_APP_NAME}"
}
JSON
)"
    http_call POST "${API_URL}/v1/tenants/${TENANT_ID}/applications" "$body"
    resp="$HTTP_BODY"
    if [[ "$HTTP_STATUS" != "201" && "$HTTP_STATUS" != "200" && "$HTTP_STATUS" != "409" ]]; then
        if mock_allowed; then
            APP_ID="mock-app-id"
            SUBSCRIPTION_ID="mock-sub-id"
            API_KEY="$mock_key"
            record "AT-3" "MOCK" "HTTP=${HTTP_STATUS}, mocked app+sub+key"
            return 0
        fi
        record "AT-3" "FAIL" "applications HTTP=${HTTP_STATUS}, body=${resp:0:200}"
        return 1
    fi
    APP_ID="$(echo "$resp" | jq -r '.id // empty' 2>/dev/null)"
    if [[ -z "$APP_ID" && "$HTTP_STATUS" == "409" ]]; then
        http_call GET "${API_URL}/v1/tenants/${TENANT_ID}/applications?name=${DEMO_APP_NAME}" ""
        resp="$HTTP_BODY"
        APP_ID="$(
            echo "$resp" \
                | jq -r --arg name "$DEMO_APP_NAME" \
                    '(.items // .applications // [])[] | select(.name == $name or .id == $name or .client_id == $name) | .id' \
                    2>/dev/null \
                | head -n 1
        )"
    fi
    if [[ -z "$APP_ID" ]]; then
        record "AT-3" "FAIL" "no application id"
        return 1
    fi

    # Step 2: subscribe (single-shot endpoint)
    http_call POST "${API_URL}/v1/tenants/${TENANT_ID}/applications/${APP_ID}/subscribe/${subscription_api_id}" ""
    resp="$HTTP_BODY"
    if [[ "$HTTP_STATUS" != "201" && "$HTTP_STATUS" != "200" ]]; then
        # fallback to /v1/subscriptions
        body="{\"application_id\":\"${APP_ID}\",\"api_id\":\"${subscription_api_id}\",\"plan\":\"free\"}"
        http_call POST "${API_URL}/v1/subscriptions" "$body"
        resp="$HTTP_BODY"
    fi

    if [[ "$HTTP_STATUS" != "201" && "$HTTP_STATUS" != "200" ]]; then
        if mock_allowed; then
            SUBSCRIPTION_ID="mock-sub-id"
            API_KEY="$mock_key"
            record "AT-3" "MOCK" "HTTP=${HTTP_STATUS}, mocked sub+key"
            return 0
        fi
        record "AT-3" "FAIL" "subscribe HTTP=${HTTP_STATUS}, body=${resp:0:200}"
        return 1
    fi

    SUBSCRIPTION_ID="$(echo "$resp" | jq -r '.id // .subscription_id // empty' 2>/dev/null)"
    API_KEY="$(echo "$resp" | jq -r '.api_key // .new_api_key // empty' 2>/dev/null)"
    local prefix
    prefix="$(echo "$resp" | jq -r '.api_key_prefix // empty' 2>/dev/null)"

    if [[ -z "$API_KEY" ]]; then
        # prefix-only response: accept with mock warning
        if [[ -n "$prefix" ]]; then
            record "AT-3" "MOCK" "only api_key_prefix returned (${prefix}), cleartext unavailable. Demo must surface full key."
            API_KEY="__NO_CLEARTEXT_AVAILABLE__"
            return 0
        fi
        record "AT-3" "FAIL" "no api_key/prefix in response"
        return 1
    fi

    record "AT-3" "PASS" "SUBSCRIPTION_ID=${SUBSCRIPTION_ID}, API_KEY acquired"
    return 0
}

# ── AT-4 Gateway call ───────────────────────────────────────────────────────

at4_gateway_call() {
    AT4_STATUS="SKIP"
    log ""
    log "=== AT-4  Call API via gateway ==="
    at_filter_match 4 || { log "  (skipped by AT filter)"; return 0; }

    if [[ "$DRY_RUN_CONTRACT" == "1" || ( "$MOCK_MODE" == "all" && "$API_KEY" == stoa_mock* ) ]]; then
        record "AT-4" "MOCK" "gateway call skipped for explicit non-real mode"
        return 0
    fi

    if [[ -z "$API_KEY" || "$API_KEY" == "__NO_CLEARTEXT_AVAILABLE__" ]]; then
        if mock_allowed; then
            record "AT-4" "MOCK" "no real API_KEY, call skipped (mock_mode=all)"
            return 0
        fi
        record "AT-4" "FAIL" "no usable API_KEY"
        return 1
    fi

    # Canonical demo gateway mapping (B3): one official path, no shape probing.
    local hdr_file body_file
    hdr_file="$(mktemp)"; body_file="$(mktemp)"
    local attempt=0 status=""
    while [[ $attempt -lt 5 ]]; do
        status="$(
            curl -sS -o "$body_file" -D "$hdr_file" -w '%{http_code}' --max-time 10 \
                 -X "$DEMO_ENDPOINT_METHOD" \
                 -H "X-Api-Key: ${API_KEY}" \
                 "${GATEWAY_URL}${DEMO_GATEWAY_PATH}" 2>/dev/null || echo 000
        )"
        if [[ "$status" == "200" ]]; then break; fi
        attempt=$((attempt + 1))
        sleep 2
    done

    if [[ "$status" == "200" ]]; then
        if ! LAST_REQUEST_ID="$(read_request_id "$hdr_file")"; then
            LAST_REQUEST_ID=""
            record "AT-4" "FAIL" "${DEMO_ENDPOINT_METHOD} ${DEMO_GATEWAY_PATH} HTTP 200, no request ID header or invalid ID"
            rm -f "$hdr_file" "$body_file"
            return 1
        fi
        record "AT-4" "PASS" "${DEMO_ENDPOINT_METHOD} ${DEMO_GATEWAY_PATH} HTTP 200, request_id=${LAST_REQUEST_ID}"
        rm -f "$hdr_file" "$body_file"
        return 0
    fi

    if mock_allowed; then
        record "AT-4" "MOCK" "canonical gateway path ${DEMO_GATEWAY_PATH} returned ${status}"
        rm -f "$hdr_file" "$body_file"
        return 0
    fi

    record "AT-4" "FAIL" "canonical gateway path ${DEMO_GATEWAY_PATH} returned ${status}"
    rm -f "$hdr_file" "$body_file"
    return 1
}

gateway_status() {
    # Ignore local curl settings and keep the optional test header out of argv.
    command curl -q -sS -o /dev/null -w '%{http_code}' --max-time 10 -X "$DEMO_ENDPOINT_METHOD" \
        -H @- "${GATEWAY_URL}${DEMO_GATEWAY_PATH}" <<<"${1:-}" 2>/dev/null
}

at4b_negative_calls() {
    # Check routes provisioned and called in this run, or explicitly selected with 4b.
    at_filter_match 4b || { at_filter_match 2 && at_filter_match 4; } || return 0
    log ""
    log "=== AT-4b  Reject missing or invalid credentials ==="
    if [[ "${AT4_STATUS:-SKIP}" == "PASS" ]]; then
        local anonymous key bearer status=FAIL invalid_key="stoa_invalid_smoke_$$"
        anonymous="$(gateway_status)" || anonymous=000
        key="$(gateway_status "X-Api-Key: $invalid_key")" || key=000
        bearer="$(gateway_status 'Authorization: Bearer invalid-smoke-token')" || bearer=000
        [[ "$anonymous" == 401 && "$key" == 401 && "$bearer" == 401 ]] && status=PASS
        record "AT-4b" "$status" "no-credential=$anonymous invalid-api-key=$key invalid-bearer=$bearer"
        [[ "$status" == PASS ]]
    elif mock_allowed; then
        record "AT-4b" "MOCK" "no-credential invalid-api-key invalid-bearer"
    else
        record "AT-4b" "FAIL" "depends on AT-4"
        return 1
    fi
}

# ── AT-5 Observable proof ───────────────────────────────────────────────────

at5_observable() {
    log ""
    log "=== AT-5  Observable proof ==="
    at_filter_match 5 || { log "  (skipped by AT filter)"; return 0; }

    if [[ "${AT4_STATUS:-}" == "FAIL" ]] ||
        { ! mock_allowed && [[ "${AT4_STATUS:-}" != "PASS" ]]; }; then
        record "AT-5" "FAIL" "depends on AT-4"
        return 1
    fi

    local metrics="" counter="" value=""
    for _ in 1 2 3; do
        metrics="$(curl -sS --max-time 5 "${GATEWAY_METRICS_URL}" 2>/dev/null || true)"
        counter="$(echo "$metrics" | grep -E '^proxy_requests_total\{' | head -1 || true)"
        if [[ -n "$counter" ]]; then
            value="$(echo "$counter" | awk '{print $NF}')"
            if echo "$value" | grep -Eq '^[0-9]+(\.[0-9]+)?$' && [[ "${value%.*}" != "0" ]]; then
                break
            fi
        fi
        sleep 1
    done
    if [[ -z "$metrics" ]]; then
        if mock_allowed; then
            record "AT-5" "MOCK" "no /metrics body; observable proof skipped in mock/contract mode"
            return 0
        fi
        record "AT-5" "FAIL" "no /metrics body"
        return 1
    fi

    if [[ -z "$counter" ]]; then
        if mock_allowed; then
            record "AT-5" "MOCK" "no proxy_requests_total counter. Either names diverged or no traffic. Spec requires it."
            return 0
        fi
        record "AT-5" "FAIL" "no counter proxy_requests_total"
        return 1
    fi

    # Extract value (last field on the line)
    if ! echo "$value" | grep -Eq '^[0-9]+(\.[0-9]+)?$' || [[ "${value%.*}" == "0" ]]; then
        if mock_allowed; then
            record "AT-5" "MOCK" "counter found but value=${value} (likely no traffic in AT-4). Spec expects >0."
            return 0
        fi
        record "AT-5" "FAIL" "counter value=${value} (expected >0)"
        return 1
    fi

    local log_proof="no-log-check"
    if mock_allowed; then
        # Simulated mode keeps the optional compose correlation; no-log-check may pass.
        if command -v docker >/dev/null 2>&1 && [[ -n "$LAST_REQUEST_ID" ]]; then
            # Drain prefixed Compose output after a match to avoid SIGPIPE under pipefail.
            if demo_compose logs stoa-gateway 2>/dev/null | {
                grep -Fq -- "$LAST_REQUEST_ID" && cat >/dev/null
            }; then
                log_proof="request_id matched in docker logs"
            fi
        fi
    else
        local -a log_args=(logs --no-log-prefix) log_status
        # The selector names a fixed collector. Never interpret it as shell code.
        case "${GATEWAY_LOG_CMD:-}" in
            ""|compose)
                log_proof="request_id matched in docker logs"
                ;;
            compose-recent)
                log_proof="request_id matched in gateway logs"
                log_args+=(--tail 200)
                ;;
            *)
                record "AT-5" "FAIL" "unsupported gateway log source"
                return 1
                ;;
        esac
        demo_compose "${log_args[@]}" stoa-gateway 2>/dev/null | logs_contain_request_id "$LAST_REQUEST_ID"
        log_status=("${PIPESTATUS[@]}")
        if (( log_status[0] != 0 )); then
            record "AT-5" "FAIL" "gateway log source unavailable"
            return 1
        fi
        if (( log_status[1] != 0 )); then
            record "AT-5" "FAIL" "request id not found in gateway logs"
            return 1
        fi
    fi

    record "AT-5" "PASS" "counter=${counter%%\{*}, value=${value}, log=${log_proof}"
    return 0
}

# ── AT-5b Optional observability visibility ─────────────────────────────────

at5b_observability_visibility() {
    log ""
    log "=== AT-5b Observability visibility (nice-to-have) ==="

    if [[ "$OBS_VISIBILITY_CHECK" == "off" ]]; then
        note "INFO" "AT-5b skipped (OBS_VISIBILITY_CHECK=off)"
        return 0
    elif [[ -z "$GRAFANA_PASSWORD" ]]; then
        note "INFO" "AT-5b skipped (GRAFANA_PASSWORD is empty)"
        return 0
    fi

    local grafana_code
    grafana_code="$(
        curl -sS -o /dev/null -w '%{http_code}' --max-time 5 \
             -u "${GRAFANA_USER}:${GRAFANA_PASSWORD}" \
             "${GRAFANA_URL}/api/health" 2>/dev/null || echo 000
    )"
    if [[ "$grafana_code" != "200" ]]; then
        note "WARN" "AT-5b Grafana not reachable at ${GRAFANA_URL} (HTTP=${grafana_code}); UI visibility not proven"
        return 0
    fi

    local prom_code traces_code tempo_code
    prom_code="$(
        curl -sS -o /dev/null -w '%{http_code}' --max-time 5 \
             -u "${GRAFANA_USER}:${GRAFANA_PASSWORD}" \
             "${GRAFANA_URL}/api/datasources/uid/prometheus" 2>/dev/null || echo 000
    )"
    traces_code="$(
        curl -sS -o /dev/null -w '%{http_code}' --max-time 5 \
             -u "${GRAFANA_USER}:${GRAFANA_PASSWORD}" \
             "${GRAFANA_URL}/api/datasources/uid/opensearch-traces" 2>/dev/null || echo 000
    )"
    tempo_code="$(
        curl -sS -o /dev/null -w '%{http_code}' --max-time 5 \
             -u "${GRAFANA_USER}:${GRAFANA_PASSWORD}" \
             "${GRAFANA_URL}/api/datasources/uid/tempo" 2>/dev/null || echo 000
    )"

    local console_code portal_code
    console_code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "${CONSOLE_URL}/monitoring" 2>/dev/null || echo 000)"
    portal_code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "${PORTAL_URL}/usage" 2>/dev/null || echo 000)"

    local detail
    detail="Grafana=${grafana_code}, prometheus-ds=${prom_code}, opensearch-traces-ds=${traces_code}, tempo-ds=${tempo_code}, console=/monitoring:${console_code}, portal=/usage:${portal_code}"

    if [[ "$prom_code" == "200" && ( "$traces_code" == "200" || "$tempo_code" == "200" ) ]]; then
        note "PASS" "AT-5b observability UI reachable (${detail})"
    else
        note "WARN" "AT-5b observability UI partial (${detail}); OTEL visibility remains nice-to-have"
    fi
    return 0
}

# ── AT-LLM LLM-readiness ────────────────────────────────────────────────────

at_llm_readiness() {
    log ""
    log "=== AT-LLM  LLM-readiness ==="

    if [[ -z "$DEMO_UAC_CONTRACT" ]]; then
        note "INFO" "AT-LLM skipped (no DEMO_UAC_CONTRACT)"
        return 0
    fi

    local contract_path="$DEMO_UAC_CONTRACT"
    if [[ "$contract_path" != /* ]]; then
        contract_path="${REPO_ROOT}/${contract_path}"
    fi

    # Static check: contract carries endpoint.llm with intent + side_effects
    local llm_intent llm_side
    llm_intent="$(jq -r '.endpoints[0].llm.intent // empty' "$contract_path")"
    llm_side="$(jq -r '.endpoints[0].llm.side_effects // empty' "$contract_path")"

    if [[ -z "$llm_intent" || -z "$llm_side" ]]; then
        if mock_allowed; then
            record "AT-LLM" "MOCK" "contract has no endpoint.llm metadata (V1 warning)"
            return 0
        fi
        record "AT-LLM" "FAIL" "contract has no endpoint.llm.intent or .side_effects"
        return 1
    fi
    record "AT-LLM" "PASS" "contract.endpoints[0].llm declares intent + side_effects=${llm_side}"

    # Optional runtime check: cp-api projects Intent + Side effects in tools/generated description
    if [[ -z "${GATEWAY_INTERNAL_KEY:-}" ]]; then
        note "INFO" "AT-LLM runtime projection check skipped (set GATEWAY_INTERNAL_KEY to enable)"
        return 0
    fi

    local tools_resp
    tools_resp="$(curl -sS --max-time 5 \
        -H "X-Gateway-Key: ${GATEWAY_INTERNAL_KEY}" \
        "${API_URL}/v1/internal/gateways/tools/generated?tenant_id=${TENANT_ID}" 2>/dev/null || echo '')"

    if [[ -z "$tools_resp" ]]; then
        if mock_allowed; then
            record "AT-LLM" "MOCK" "cp-api unreachable for tools/generated"
            return 0
        fi
        record "AT-LLM" "FAIL" "cp-api unreachable for /v1/internal/gateways/tools/generated"
        return 1
    fi

    local enriched
    enriched="$(echo "$tools_resp" | jq -r --arg api "$DEMO_API_NAME" '
        .tools[]?
        | select(.tool_name | contains($api))
        | .description
        | select(contains("Intent:") and contains("Side effects:"))
    ' | head -1)"

    if [[ -n "$enriched" ]]; then
        record "AT-LLM" "PASS" "tools/generated description carries Intent + Side effects (runtime projection live)"
        return 0
    fi

    if mock_allowed; then
        record "AT-LLM" "MOCK" "runtime projection not found (contract not synced or legacy generator)"
        return 0
    fi
    record "AT-LLM" "FAIL" "tools/generated description missing Intent/Side effects (legacy projection?)"
    return 1
}

# Extract a single successful JSON-RPC result without reporting its contents.
mcp_result() {
    [[ "$HTTP_STATUS" == "200" ]] && jq -ces --argjson id "$1" '
        select(length == 1) | .[0] |
        select(.jsonrpc == "2.0" and .id == $id and (has("error") | not)) |
        .result | objects
    ' <<<"$HTTP_BODY" 2>/dev/null
}

at_mcp_attestation() {
    at_filter_match MCP || return 0
    log ""
    log "=== AT-MCP  Attest deployed MCP tool ==="

    if mock_allowed; then
        record "AT-MCP" "MOCK" "live MCP attestation skipped for explicit non-real mode"
        return 0
    fi
    if [[ -z "$MCP_TOOL_NAME" ]]; then
        record "AT-MCP" "FAIL" "published UAC contract with endpoint.llm.tool_name required"
        return 1
    fi

    local MCP_BEARER="$DEMO_ADMIN_TOKEN" DEMO_MODE_HEADER=false
    if [[ -n "${DEMO_MCP_TOKEN:-}" ]]; then
        MCP_BEARER="$DEMO_MCP_TOKEN"
    fi
    if [[ -z "$MCP_BEARER" ]]; then
        record "AT-MCP" "FAIL" "MCP bearer credential required (set DEMO_MCP_TOKEN)"
        return 1
    fi

    DEMO_ADMIN_TOKEN='' http_call GET "${GATEWAY_URL}/ready"
    if [[ "$HTTP_STATUS" != "200" ]]; then
        record "AT-MCP" "FAIL" "gateway readiness HTTP=${HTTP_STATUS}; expected 200 with tool policy loaded"
        return 1
    fi

    local url="${GATEWAY_URL}/mcp" headers session result call_body
    local accept="Accept: application/json"
    if ! headers="$(mktemp)"; then
        record "AT-MCP" "FAIL" "could not capture initialize response headers"
        return 1
    fi
    local initialize='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"stoa-demo-smoke","version":"1"}}}'
    DEMO_ADMIN_TOKEN="$MCP_BEARER" http_call POST "$url" "$initialize" -H "$accept" -D "$headers"
    session="$(awk 'tolower($0) ~ /^mcp-session-id:/ {
        sub(/^[^:]*:[ \t]*/, ""); sub(/[ \t\r]+$/, ""); print
    }' "$headers")"
    rm -f "$headers"
    if ! result="$(mcp_result 1)" || [[ -z "$session" || "$session" == *[[:space:]]* ]] ||
        ! jq -e '.protocolVersion | strings | length > 0' <<<"$result" >/dev/null 2>&1; then
        record "AT-MCP" "FAIL" "initialize HTTP=${HTTP_STATUS}; expected successful JSON-RPC and a session header"
        return 1
    fi

    local session_header="Mcp-Session-Id: ${session}"
    DEMO_ADMIN_TOKEN="$MCP_BEARER" http_call POST "$url" '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' -H "$accept" -H "$session_header"
    if ! result="$(mcp_result 2)" || ! jq -e --arg tool "$MCP_TOOL_NAME" \
        'any(.tools[]; .name == $tool)' <<<"$result" >/dev/null 2>&1; then
        record "AT-MCP" "FAIL" "tools/list HTTP=${HTTP_STATUS}; expected successful JSON-RPC containing the UAC tool"
        return 1
    fi

    call_body="$(jq -cn --arg tool "$MCP_TOOL_NAME" \
        '{jsonrpc:"2.0", id:3, method:"tools/call", params:{name:$tool, arguments:{}}}')"
    DEMO_ADMIN_TOKEN="$MCP_BEARER" http_call POST "$url" "$call_body" -H "$accept" -H "$session_header"
    if ! result="$(mcp_result 3)"; then
        record "AT-MCP" "FAIL" "tools/call HTTP=${HTTP_STATUS}; expected successful JSON-RPC"
        return 1
    fi
    if ! jq -e --arg path "$DEMO_ENDPOINT_PATH" '
        (.isError == null or .isError == false) and
        any(.content[]; .type == "text" and
            (.text | fromjson? | .ok == true and .path == $path and .service == "mock-backend"))
    ' <<<"$result" >/dev/null 2>&1; then
        record "AT-MCP" "FAIL" "tools/call reported a tool error or an unexpected backend payload"
        return 1
    fi

    # Anonymous initialize is allowed by the gateway. Repeat the protected call without the bearer.
    DEMO_ADMIN_TOKEN='' http_call POST "$url" "$call_body" -H "$accept" -H "$session_header"
    if [[ "$HTTP_STATUS" != "401" ]]; then
        record "AT-MCP" "FAIL" "unauthenticated tools/call HTTP=${HTTP_STATUS}; expected 401"
        return 1
    fi

    DEMO_ADMIN_TOKEN='' http_call POST "$url" '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' -H "$accept" -H "$session_header"
    if [[ "$HTTP_STATUS" != "401" ]]; then
        record "AT-MCP" "FAIL" "unauthenticated tools/list HTTP=${HTTP_STATUS}; expected 401"
        return 1
    fi

    record "AT-MCP" "PASS" "initialize 200; ${MCP_TOOL_NAME} discovered; tools/call 200 with backend payload; unauthenticated tools/call 401; unauthenticated tools/list 401"
}

# ── Report ──────────────────────────────────────────────────────────────────

print_report() {
    echo ""
    echo "================================================================"
    echo "  STOA Demo Smoke Test — Results"
    echo "  Generated: $(date -u '+%Y-%m-%d %H:%M:%S UTC')"
    echo "  API_URL=${API_URL}"
    echo "  GATEWAY_URL=${GATEWAY_URL}"
    echo "  DEMO_UAC_CONTRACT=${DEMO_UAC_CONTRACT:-<none>}"
    echo "  DEMO_GATEWAY_PATH=${DEMO_GATEWAY_PATH}"
    echo "  MOCK_MODE=${MOCK_MODE}"
    echo "  DRY_RUN_CONTRACT=${DRY_RUN_CONTRACT}"
    echo "================================================================"
    for line in "${RESULTS[@]}"; do
        echo "  $line"
    done
    if [[ ${#NOTES[@]} -gt 0 ]]; then
        echo "----------------------------------------------------------------"
        for line in "${NOTES[@]}"; do
            echo "  $line"
        done
    fi
    echo "----------------------------------------------------------------"
    echo "  Score: ${PASSED}/${TOTAL}"
    if [[ $FAILED -ne 0 ]]; then
        echo "  Verdict: FAIL — DEMO NOT READY (${FAILED} fail)"
    elif [[ "$DRY_RUN_CONTRACT" == "1" ]]; then
        echo "  Verdict: CONTRACT_DRY_RUN — contract validated, demo not proven"
    elif [[ "$MOCK_USED" == "1" ]]; then
        echo "  Verdict: MOCK_PASS — script coherent, demo not proven"
    else
        echo "  Verdict: REAL_PASS — DEMO READY"
    fi
    echo "================================================================"
}

# ── Main ────────────────────────────────────────────────────────────────────

main() {
    check_deps

    if [[ "$MOCK_MODE" == "auto" ]]; then
        note "INFO" "MOCK_MODE=auto is treated as strict real mode; blockers will FAIL, not mock-pass"
        MOCK_MODE="none"
    fi

    if ! load_uac_contract; then
        if at_filter_match MCP && ! mock_allowed; then
            record "AT-MCP" "FAIL" "published UAC contract required"
        fi
        print_report
        exit 2
    fi

    if [[ "$AT_FILTER" != "MCP" ]]; then
        if ! at0_preconditions; then
            print_report
            exit 2
        fi

        at1_declare_api      || true
        at2_provision_route  || true
        at3_subscription     || true
        at4_gateway_call     || true
        at4b_negative_calls  || true
        at5_observable       || true
        at5b_observability_visibility || true
        at_llm_readiness     || true
    fi
    at_mcp_attestation || true

    print_report

    if [[ $FAILED -eq 0 ]]; then
        exit 0
    else
        exit 1
    fi
}

main "$@"
