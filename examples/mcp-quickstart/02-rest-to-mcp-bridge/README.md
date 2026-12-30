# 02 rest to mcp bridge

Goal: expose the same contract both as REST and as an MCP tool.

Estimated time: 5 minutes.

## Steps

```bash
export STOA_REPO="$HOME/src/stoa"
bash 02-rest-to-mcp-bridge/run.sh
```

## Expected output

- Authenticated `GET /apis/quickstart/rest-mcp-bridge/bridge` returns `200`.
- The MCP `tools/call` request reaches the same contract through `POST /mcp`.
- Exact MCP response JSON is to verify.

## Optional

A tiny `openapi.yaml` is included for offline `stoactl bridge` experiments. This command shape uses documented command and flag names, but the generated output is to verify:

```bash
stoactl bridge 02-rest-to-mcp-bridge/openapi.yaml --server-name quickstart-demo --namespace stoa-demo --dry-run
```

## Cleanup

```bash
cd "$STOA_REPO/quickstart"
set -a
. ./.env
set +a
printf 'authorization: Bearer %s\n' "$STOA_ADMIN_API_TOKEN" | curl -fsS -X DELETE -H 'If-Match: *' http://127.0.0.1:8081/admin/contracts/quickstart:rest-mcp-bridge -H @-
```
