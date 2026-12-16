# Run the STOA demo locally

Start the platform from published images, generate demo accounts, and make an authenticated call through STOA Gateway.

Use Bash, Git, Make, Docker with Compose 2.24.4 or newer, Python 3, curl, and OpenSSL with Ed25519 support.
Put a compatible `openssl` on `PATH` or export `OPENSSL` before starting. On macOS with Homebrew's OpenSSL 3,
run `export OPENSSL="$(brew --prefix openssl@3)/bin/openssl"` so startup and the call use the same binary.
This procedure uses the [default Compose ports](../../deploy/docker-compose/.env.example).

1. Clone the repository and enter it.

   ```bash
   git clone https://github.com/stoa-platform/stoa.git && cd stoa
   ```

   **Expected output** Git prints `Cloning into 'stoa'...` and the working directory becomes `stoa`.

2. Start the demo from the repository root.

   ```bash
   make demo-up
   ```

   **Expected output** Compose reports service status. The script prints Console `http://localhost:3000`,
   Portal `http://localhost:3002`, and Gateway `http://localhost:8081`.

3. Generate accounts for browser sign-in.

   ```bash
   (
     set +x
     set -ea
     cd deploy/docker-compose
     . ./.env
     python3 scripts/demo_users.py
   )
   ```

   **Expected output** The script prints `demo-admin: created with role tenant-admin` and `demo-consumer: created with role viewer`,
   followed by the path to `demo-users.txt`. Keep that file private. Use `demo-admin` for the Console and `demo-consumer` for the Portal.

   For terminal-only display, replace the Python command above with `python3 scripts/demo_users.py --show-once`.
   It requires an interactive controlling terminal, displays each new password there once, and leaves `demo-users.txt` untouched.
   After an interruption, rerun with `--show-once` to create remaining accounts. Reruns skip existing accounts.
   If a password was lost or setup is incomplete, use `--rotate` instead to replace passwords, save them to `demo-users.txt`,
   and restore any missing demo role.

4. Call `stoa_tools` through the gateway using the service identity generated at startup.

   ```bash
   (
     set +x
     set -euo pipefail
     openssl_bin=${OPENSSL:-openssl}
     client=stoa-demo-mcp-invoker
     token_url=http://localhost:8080/realms/stoa/protocol/openid-connect/token
     key=deploy/docker-compose/.demo-runtime/mcp-invoker.pem
     base64url() { "$openssl_bin" base64 -A | tr '+/' '-_' | tr -d '='; }
     now=$(date +%s)
     nonce=$("$openssl_bin" rand -hex 16)
     header=$(printf '%s' '{"alg":"RS256","typ":"JWT"}' | base64url)
     claims=$(printf '{"iss":"%s","sub":"%s","aud":"%s","iat":%s,"exp":%s,"jti":"%s"}' \
       "$client" "$client" "$token_url" "$now" "$((now + 60))" "$nonce" | base64url)
     signature=$(printf '%s' "$header.$claims" | "$openssl_bin" dgst -sha256 -sign "$key" | base64url)
     token=$(printf '%s' "$header.$claims.$signature" | curl -q -fsS --noproxy localhost --max-time 15 \
       "$token_url" --data-urlencode 'grant_type=client_credentials' \
       --data-urlencode "client_id=$client" --data-urlencode 'scope=stoa:read' \
       --data-urlencode 'client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer' \
       --data-urlencode 'client_assertion@-' \
       | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')
     printf 'Authorization: Bearer %s\n' "$token" | curl -q -fsS --noproxy localhost --max-time 15 \
       http://localhost:8081/mcp -H @- -H 'Content-Type: application/json' \
       -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"stoa_tools","arguments":{"action":"list"}}}' \
       | python3 -c '
   import json, sys
   response = json.load(sys.stdin)
   result = response.get("result", {})
   if result.get("isError") or not result.get("content"):
       sys.exit("MCP tools/call failed")
   catalog = json.loads(result["content"][0]["text"])
   if not any(tool["name"] == "stoa_tools" for tool in catalog["tools"]):
       sys.exit("stoa_tools is missing from the catalog")
   print(json.dumps(catalog, indent=2))'
   )
   ```

   **Expected output** The command prints a JSON catalog with a `count` and a `stoa_tools` entry in `tools`.

5. Stop the demo when you are finished.

   ```bash
   make demo-down
   ```

   **Expected output** Compose removes the demo containers and network and preserves named volumes.
