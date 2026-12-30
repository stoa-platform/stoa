# 05 multi tool catalog

Goal: publish one contract with several endpoints so one contract yields several MCP tools.

Estimated time: 5 minutes.

## Steps

```bash
export STOA_REPO="$HOME/src/stoa"
bash 05-multi-tool-catalog/run.sh
```

## Expected output

- `POST /admin/contracts` succeeds.
- The raw `tools/list` response includes `qs_catalog_one`, `qs_catalog_two`, and `qs_catalog_three`.
- Exact response JSON is to verify.

## Cleanup

```bash
cd "$STOA_REPO/quickstart"
set -a
. ./.env
set +a
printf 'authorization: Bearer %s\n' "$STOA_ADMIN_API_TOKEN" | curl -fsS -X DELETE -H 'If-Match: *' http://127.0.0.1:8081/admin/contracts/quickstart:multi-tool-catalog -H @-
```
