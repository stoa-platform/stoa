#!/usr/bin/env bash
# Run only on a fresh demo stack after the authenticated MCP smoke test.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
out="$RUNNER_TEMP/console-audit"
trap 'rm -f "$RUNNER_TEMP/console-users"' EXIT
mkdir -p "$out"
export STOA_CONSOLE_URL=http://localhost:3000 KEYCLOAK_URL=http://localhost:8080
export STOA_TEMPO_URL=http://localhost:3200 PARZIVAL_USER=demo-admin
export PLAYWRIGHT_HTML_OPEN=never PLAYWRIGHT_HTML_OUTPUT_DIR="$out/report"
export PLAYWRIGHT_JSON_OUTPUT_FILE="$out/results.json"
export PLAYWRIGHT_JSON_OUTPUT_NAME="$out/results.json"

# Find the successful tool call from this run's fresh Tempo store. No injected IDs.
for _ in {1..30}; do
  if curl -fsS --max-time 4 -G --data-urlencode 'tags=name=mcp.tools.call' \
      "$STOA_TEMPO_URL/api/search" -o "$out/search.json" 2>/dev/null; then
    trace=$(jq -r '.traces[:40][]?.traceID' "$out/search.json")
    for id in $trace; do
      [[ $id =~ ^[0-9a-f]{1,32}$ ]] || continue
      if curl -fsS --max-time 4 -H 'Accept: application/json' \
        "$STOA_TEMPO_URL/api/traces/$id" -o "$out/candidate.json" &&
        jq -e 'any(.batches[]?;
          any(.resource.attributes[]?; .key == "tenant.id" and .value.stringValue == "demo-tenant") and
          any((.scopeSpans // .instrumentationLibrarySpans)[]?.spans[]?;
            .name == "mcp.tools.call" and .status.code == "STATUS_CODE_OK" and
            any(.attributes[]?; .key == "tool_name" and .value.stringValue == "demo_httpbin_get")))' \
          "$out/candidate.json" >/dev/null; then
        printf -v STOA_AUDIT_TRACE_ID '%032s' "$id"
        export STOA_AUDIT_TRACE_ID="${STOA_AUDIT_TRACE_ID// /0}"
        break 2
      fi
    done
  fi
  sleep 2
done
: "${STOA_AUDIT_TRACE_ID:?No authenticated demo tool call found in Tempo}"
echo "Matched the authenticated MCP call in Tempo."
# Data Prepper buffers its writes. Wait for this exact trace via the tenant API,
# never accept a successful HTTP response with an empty backend.
python3 - <<'PY'
import json, os, time, urllib.request, urllib.error
trace = os.environ["STOA_AUDIT_TRACE_ID"]
request = urllib.request.Request(
    "http://localhost:8000/v1/monitoring/transactions?trace_id=" + trace,
    headers={"Authorization": "Bearer " + os.environ["DEMO_ADMIN_TOKEN"]},
)
deadline = time.monotonic() + 75
while True:
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"Tenant transactions API returned {error.code}") from None
    if (result.get("source") == "opensearch" and result.get("demo_mode") is False
            and any(row["trace_id"] == trace for row in result["transactions"])):
        print("OpenSearch returned the same trace via the tenant API.")
        break
    if time.monotonic() >= deadline:
        raise SystemExit("Trace unavailable via tenant API after ingestion deadline")
    time.sleep(3)
PY
PARZIVAL_PASSWORD=$(awk -F '\t' '$1=="demo-admin"{print $2; exit}' "$RUNNER_TEMP/console-users")
: "${PARZIVAL_PASSWORD:?Missing ephemeral user}"
rm -f "$RUNNER_TEMP/console-users"
export PARZIVAL_PASSWORD
node_modules/.bin/playwright test -c playwright.audit.config.ts --project audit-observability-live \
  --output "$out/artifacts" --reporter=list,json,html >"$out/playwright.log" 2>&1 || {
    jq -r '.suites[].specs[] | select(.ok == false) |
      .tests[].results[] | [.status, .error.location.line] | @tsv' "$out/results.json"
    exit 1
  }
jq -e '.stats | .expected == 2 and .skipped == 0 and .unexpected == 0 and .flaky == 0' "$out/results.json"
for name in live-calls trace-waterfall empty-calls; do
  find "$HOME/audit" -name "trace-console-$name.png" -size +0c | grep -q .
done
echo "2/2 Chromium scenarios passed, 3 masked screenshots verified."
