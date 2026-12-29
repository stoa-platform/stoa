# 03 jwt protected mcp

Goal: show the MCP endpoint rejecting missing or bad bearer tokens and accepting a valid one.

Estimated time: 5 minutes.

## Steps

```bash
export STOA_REPO="$HOME/src/stoa"
bash 03-jwt-protected-mcp/run.sh
```

## Expected output

- `POST /mcp` without `Authorization` returns `401`.
- `POST /mcp` with `Authorization: Bearer invalid` returns `401`.
- `POST /mcp` with a Keycloak client-credentials token returns `200`.
- The valid token comes from `quickstart-caller`, which `verify.sh` configures with `tenant_id=quickstart` and audience `stoa-mcp-gateway`.

## Cleanup

```bash
cd "$STOA_REPO/quickstart"
set -a
. ./.env
set +a
printf 'authorization: Bearer %s\n' "$STOA_ADMIN_API_TOKEN" | curl -fsS -X DELETE -H 'If-Match: *' http://127.0.0.1:8081/admin/contracts/quickstart:jwt-mcp -H @-
```
