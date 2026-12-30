#!/usr/bin/env bash
# Run from the repository root. No running stack or credentials required.
set -euo pipefail
export STOA_REPO="$PWD" STOA_ADMIN_API_TOKEN=fixture
# shellcheck source=examples/mcp-quickstart/common/lib.sh
source examples/mcp-quickstart/common/lib.sh
STACK_DIR="$QS_PRIVATE_DIR"
calls="$QS_PRIVATE_DIR/calls"
file=examples/mcp-quickstart/01-hello-mcp/contract.json

curl() {
  case " $* " in
    *" -X DELETE "*) echo "DELETE $*" >>"$calls"; printf '%s' "$delete_status" ;;
    *" -X POST "*) echo "POST $*" >>"$calls"; printf '%s' "$post_status" ;;
    *) [[ "$lookup" != offline ]] || return 7
       printf 'HTTP/1.1 %s\r\n%s\r\n\r\n%s' "$lookup" "$tag" "$lookup" ;;
  esac
}

lookup=404 tag='' post_status=201
admin_contract_upsert "$file"
grep -qF 'If-None-Match: *' "$calls"
lookup=200 tag='eTaG: "revision-1"' post_status=200
admin_contract_upsert "$file"
grep -qF 'If-Match: "revision-1"' "$calls"

# Never issue a blind write or retry a stale replacement.
for tag in '' 'ETag: *'; do
  if admin_contract_upsert "$file" 2>/dev/null; then exit 1; fi
done
for lookup in 503 offline; do
  if admin_contract_upsert "$file" 2>/dev/null; then exit 1; fi
done
lookup=200 tag='etag: "revision-1"' post_status=412
if admin_contract_upsert "$file" 2>/dev/null; then exit 1; fi
[[ "$(grep -c '^POST ' "$calls")" == 3 ]]

for delete_status in 200 204 404; do delete_contract quickstart:hello-mcp; done
grep -qF 'If-Match: *' "$calls"
for delete_status in 401 412 428 500; do
  if delete_contract quickstart:hello-mcp 2>"$QS_PRIVATE_DIR/error"; then exit 1; fi
  grep -q "$delete_status" "$QS_PRIVATE_DIR/error"
done
