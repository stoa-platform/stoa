#!/usr/bin/env bash
# Read the authorization header from stdin. Only a genuine 404 permits creation.
contract_precondition() {
  local base="$1" key="$2" response status etag
  response="$(curl -sS --max-time 20 -H @- -D - -o /dev/null -w '%{http_code}' \
    "$base/admin/contracts/$key")" || return 1
  status="${response##*$'\n'}"
  case "$status" in
    404) echo 'If-None-Match: *' ;;
    200)
      etag="$(awk 'tolower($1) == "etag:" {sub(/\r$/, "", $2); print $2}' <<<"$response")"
      if [[ ! "$etag" =~ ^\"[a-zA-Z0-9._-]+\"$ ]]; then
        echo 'Missing or invalid contract ETag' >&2
        return 1
      fi
      printf 'If-Match: %s\n' "$etag" ;;
    *) echo "GET /admin/contracts/$key returned $status" >&2; return 1 ;;
  esac
}

# Post a small fixture and return the HTTP status. Keep authorization off argv.
post_fixture_contract() {
  local base="$1" key="$2" token="$3" data="$4" output="$5" condition
  condition="$(printf 'authorization: Bearer %s\n' "$token" | contract_precondition "$base" "$key")" || return 1
  printf 'authorization: Bearer %s\n' "$token" |
    curl -sS --max-time 20 -o "$output" -w '%{http_code}' -X POST "$base/admin/contracts" \
      -H @- -H "$condition" -H 'content-type: application/json' -d "$data"
}
