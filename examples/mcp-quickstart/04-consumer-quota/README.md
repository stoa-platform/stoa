# 04 consumer quota

Goal: declare a `consumer_quota` policy on a JWT-protected contract.

Estimated time: 5 minutes.

## Steps

```bash
export STOA_REPO="$HOME/src/stoa"
bash 04-consumer-quota/run.sh
```

## Expected output

- `POST /admin/contracts` succeeds.
- Two authenticated REST calls are made to the generated route.
- If your gateway enforces consumer quota in this stack, observe quota effects or stats after repeated calls. In the official quickstart compose file, quota enforcement is not enabled, so `429` behavior is to verify.

## Cleanup

```bash
cd "$STOA_REPO/quickstart"
set -a
. ./.env
set +a
printf 'authorization: Bearer %s\n' "$STOA_ADMIN_API_TOKEN" | curl -fsS -X DELETE -H 'If-Match: *' http://127.0.0.1:8081/admin/contracts/quickstart:consumer-quota -H @-
```
