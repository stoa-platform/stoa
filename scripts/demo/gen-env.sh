#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
compose_dir="$repo_root/deploy/docker-compose"
output="$compose_dir/.env"
force=false

fail() {
    printf 'gen-env: %s\n' "$1" >&2
    exit 1
}

while [[ $# -gt 0 ]]; do
    case $1 in
        --force) force=true; shift ;;
        --output)
            [[ $# -ge 2 && -n $2 ]] || fail '--output requires a path'
            output=$2
            shift 2
            ;;
        *) fail 'Usage: gen-env.sh [--force] [--output PATH]' ;;
    esac
done

[[ $output == /* ]] || output="$PWD/$output"
[[ ! -d $output && $output != */ ]] || fail 'Output must be a file path'
if [[ $force == false && ( -e $output || -L $output ) ]]; then
    fail 'Output already exists. Use --force to replace it.'
fi

required=$(awk '
    /^[[:space:]]*#/ { next }
    {
        while (match($0, /[$][{][A-Za-z_][A-Za-z_0-9]*:[?]/)) {
            print substr($0, RSTART + 2, RLENGTH - 4)
            $0 = substr($0, RSTART + RLENGTH)
        }
    }
' "$compose_dir/docker-compose.yml" | LC_ALL=C sort -u)

generate_secret() {
    local secret
    secret=$(
        if command -v openssl >/dev/null 2>&1; then
            openssl rand -hex 24
        else
            LC_ALL=C od -An -v -tx1 -N 24 /dev/urandom | tr -d '[:space:]'
        fi 2>/dev/null
    ) || fail 'Could not generate a random value'
    [[ $secret =~ ^[[:xdigit:]]{48}$ ]] || fail 'Random source returned an invalid value'
    printf '%s\n' "$secret"
}

# Prepare the complete file with private permissions before publishing it.
temporary=$(mktemp "${output%/*}/.stoa-demo-env.XXXXXXXX")
trap 'rm -f -- "$temporary"' EXIT
trap 'exit 1' HUP INT TERM
{
    REQUIRED_NAMES="$required" awk '
        BEGIN {
            count = split(ENVIRON["REQUIRED_NAMES"], names, "\n")
            for (i = 1; i <= count; i++) generated[names[i]] = 1
            generated["COMPOSE_PROJECT_NAME"] = generated["LOG_LEVEL"] = 1
        }
        /^[A-Za-z_][A-Za-z_0-9]*=/ {
            key = substr($0, 1, index($0, "=") - 1)
            if (!(key in generated)) print
        }
    ' "$compose_dir/.env.example"
    printf 'COMPOSE_PROJECT_NAME=stoa-demo\nLOG_LEVEL=info\n'

    opensearch_admin_password=
    while IFS= read -r name; do
        [[ -n $name ]] || continue
        case $name in
            OPENSEARCH_ADMIN_PASSWORD|OPENSEARCH_PASSWORD)
                # Data Prepper connects as the OpenSearch admin by default.
                if [[ -z $opensearch_admin_password ]]; then
                    opensearch_admin_password=$(generate_secret)
                fi
                secret=$opensearch_admin_password
                ;;
            *) secret=$(generate_secret) ;;
        esac
        printf '%s=%s\n' "$name" "$secret"
    done <<< "$required"
} > "$temporary"

if [[ $force == true ]]; then
    mv -f -- "$temporary" "$output"
else
    # link fails if another invocation has already created the destination.
    link "$temporary" "$output" || fail 'Could not create the output file'
fi
