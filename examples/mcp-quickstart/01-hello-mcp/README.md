# 01 hello mcp

Goal: declare one UAC contract whose endpoint has `llm` metadata, then use it through MCP.

Estimated time: 5 minutes.

## Steps

```bash
export STOA_REPO="$HOME/src/stoa"
bash 01-hello-mcp/run.sh
```

## Expected output

- `POST /admin/contracts` succeeds with `200` or `201`.
- The raw `tools/list` response includes `qs_hello_ping`.
- The raw `tools/call` response comes back from the gateway; exact JSON shape is to verify.

## Cleanup

```bash
cd "$STOA_REPO/quickstart"
set -a
. ./.env
set +a
printf 'authorization: Bearer %s\n' "$STOA_ADMIN_API_TOKEN" | curl -fsS -X DELETE -H 'If-Match: *' http://127.0.0.1:8081/admin/contracts/quickstart:hello-mcp -H @-
```
