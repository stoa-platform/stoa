# MCP quickstart examples

5-minute MCP examples for the official local quickstart stack in [`quickstart/`](../../quickstart/README.md).

## Status

- These examples only use surfaces confirmed in the official quickstart: `POST /admin/contracts`, generated REST routes under `/apis/{tenant_id}/{name}{path}`, and MCP Streamable HTTP at `POST /mcp`.
- They reuse your local checkout at `$STOA_REPO/quickstart`; they do not start a second stack.
- Run `./verify.sh` in the official quickstart first. That creates realm `quickstart` and client `quickstart-caller` with the `tenant_id` claim and audience `stoa-mcp-gateway`.
- Exact MCP response body shapes for `initialize`, `tools/list`, and `tools/call` are to verify against the running gateway version.

## Prerequisites

- A local checkout of `https://github.com/stoa-platform/stoa`
- Bash
- Python 3 (to read the contract key)
- curl
- openssl
- Docker Engine
- Docker Compose 2.1.1 or newer
- `timeout`, `gtimeout`, or Perl, matching the official quickstart notes

The official quickstart binds these services to loopback:

- Control plane: `http://127.0.0.1:8000`
- Keycloak: `http://127.0.0.1:8080`
- STOA Gateway: `http://127.0.0.1:8081`

## 5-minute setup

`common/env.example` is a checklist only. Create the real file as `$STOA_REPO/quickstart/.env`, generate fresh secrets locally, and never commit that file.

```bash
export STOA_REPO="$HOME/src/stoa"

umask 077   # .env is created readable by you only
cat > "$STOA_REPO/quickstart/.env" <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
KC_BOOTSTRAP_ADMIN_PASSWORD=$(openssl rand -hex 24)
KEYCLOAK_CLIENT_SECRET=$(openssl rand -hex 24)
KEYCLOAK_ADMIN_CLIENT_SECRET=$(openssl rand -hex 24)
STOA_ADMIN_API_TOKEN=$(openssl rand -hex 24)
EOF
```

Start the official quickstart and run its verifier:

```bash
cd "$STOA_REPO/quickstart"
timeout 300 docker compose up --wait
./verify.sh
```

On macOS, use the same substitutions documented by the official quickstart:

```bash
gtimeout 300 docker compose up --wait
# or
perl -e 'alarm shift; exec @ARGV' 300 docker compose up --wait
```

Then enable MCP on the gateway. The official quickstart does not set `STOA_MCP_AUDIENCE`, and without it the gateway rejects authenticated `POST /mcp` calls. `common/docker-compose.mcp.yml` is a Compose override that sets `STOA_MCP_AUDIENCE=stoa-mcp-gateway`, the audience that `verify.sh` puts in the `quickstart-caller` tokens. Set `QS_DIR` to this library:

```bash
export QS_DIR="$STOA_REPO/examples/mcp-quickstart"   # directory that contains this README
cd "$STOA_REPO/quickstart"
docker compose -f docker-compose.yml -f "$QS_DIR/common/docker-compose.mcp.yml" up -d --wait gateway
```

## Run an example

From this library:

```bash
export STOA_REPO="$HOME/src/stoa"
bash 01-hello-mcp/run.sh
```

`common/lib.sh` waits for health, loads `$STOA_REPO/quickstart/.env`, and gets a bearer token for `quickstart-caller`. If you do not export `QUICKSTART_CALLER_CLIENT_SECRET`, it recreates that client in Keycloak like `quickstart/verify.sh` and keeps the new secret out of stdout.

## Examples

| Folder | Goal | Time | Notes |
| --- | --- | --- | --- |
| `01-hello-mcp` | Declare one MCP-projected contract, then `initialize`, `tools/list`, and `tools/call`. | 5 min | Smallest end-to-end MCP path. |
| `02-rest-to-mcp-bridge` | Reach the same contract as REST and as an MCP tool. | 5 min | Includes a tiny `openapi.yaml` for optional `stoactl bridge` experiments; command output is to verify. |
| `03-jwt-protected-mcp` | Show `401` without a token, `401` with an invalid token, and `200` with a valid token. | 5 min | Uses the Keycloak audience and `tenant_id` claims created by `verify.sh`. |
| `04-consumer-quota` | Declare a `consumer_quota` policy on a JWT-protected contract. | 5 min | The official quickstart compose file does not enable quota enforcement, so `429` behavior is to verify. |
| `05-multi-tool-catalog` | Publish one contract with several endpoints and inspect the MCP catalog. | 5 min | One contract, several tools. |

## Troubleshooting

- `docker compose` says an env var is required: create `$STOA_REPO/quickstart/.env` first. The official quickstart requires `POSTGRES_PASSWORD`, `KC_BOOTSTRAP_ADMIN_PASSWORD`, `KEYCLOAK_CLIENT_SECRET`, `KEYCLOAK_ADMIN_CLIENT_SECRET`, and `STOA_ADMIN_API_TOKEN`.
- `verify.sh` fails: check `http://127.0.0.1:8000/health`, `http://127.0.0.1:8081/health`, and `docker compose logs`.
- `POST /admin/contracts` returns `403`: the gateway admin API uses `Bearer $STOA_ADMIN_API_TOKEN` under `/admin`.
- `POST /mcp` returns `401`: check, in this order:
  - The gateway was not started with the MCP override: run the `docker compose ... -f "$QS_DIR/common/docker-compose.mcp.yml" up -d --wait gateway` command from the setup.
  - The quickstart realm or client does not exist yet: run `$STOA_REPO/quickstart/verify.sh` first.
  - You exported an old `QUICKSTART_CALLER_CLIENT_SECRET`: unset it and retry.
- A tool is missing from `tools/list`: the contract must be `published`, and the endpoint needs `llm.tool_name`.
- Old tools are still present: contracts are additive until you delete them or reset the stack with `docker compose down -v`.

## Honest notes

- These examples declare APIs directly on the gateway with `POST /admin/contracts`. They do not use `POST /v1/tenants/{tenant_id}/apis`.
- `tools/list` and `tools/call` response JSON can evolve; the scripts print raw bodies instead of asserting a specific shape.
- Example 04 is intentionally conservative: the contract declaration is real, but quota enforcement in the official quickstart stack is to verify.
- Cleanup is simple: delete the contract key shown in each example README, or stop the stack with `cd "$STOA_REPO/quickstart" && docker compose down -v`.
