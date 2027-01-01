#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set +x
set -euo pipefail
umask 077

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd -- "$script_dir/../../deploy/docker-compose"

if ! version=$(docker compose version --short 2>/dev/null) ||
    [[ ! $version =~ ^v?([0-9]+)\.([0-9]+)\.([0-9]+)($|[+-]) ]] ||
    (( 10#${BASH_REMATCH[1]} < 2 || (10#${BASH_REMATCH[1]} == 2 &&
        (10#${BASH_REMATCH[2]} < 24 || (10#${BASH_REMATCH[2]} == 24 && 10#${BASH_REMATCH[3]} < 4))) )); then
    printf 'Docker Compose 2.24.4 or newer is required to start the demo.\n' >&2
    exit 1
fi
if ! command -v jq >/dev/null 2>&1; then
    printf 'jq is required to prepare the demo UAC contract snapshot.\n' >&2
    exit 1
fi

if [[ ! -e .env && ! -L .env ]]; then
    "$script_dir/gen-env.sh"
fi

# Local signed tool policy material, kept on the host and reused across runs.
# docker-compose.demo.yml stages each private key only into the runtime that needs it.
runtime_dir=$PWD/.demo-runtime
contract_snapshot=$runtime_dir/uac-contracts.json
runtime_files=(
    mcp-invoker.crt mcp-invoker.pem policy-reader.crt policy-reader.pem
    policy-signing.env policy-signing.pem policy-trust.jwks.json
)
# RFC 8410 SubjectPublicKeyInfo prefix for a raw 32-byte Ed25519 public key.
ed25519_spki=302a300506032b6570032100
rsa_encryption_oid=2a864886f70d010101
kid_pattern='^cp-policy-[0-9]{4}(0[1-9]|1[0-2])-[1-9][0-9]*$'
pkcs8_header='^-----BEGIN[ ]PRIVATE[ ]KEY-----$'
openssl_bin=

policy_fail() {
    printf 'Demo policy material: %s\n' "$1" >&2
    exit 1
}

policy_state_fail() {
    printf 'Demo policy material in %s is invalid: %s\n' "$runtime_dir" "$1" >&2
    printf 'Restore the policy files for this installation or use a fresh checkout and Compose project.\n' >&2
    exit 1
}

select_openssl() {
    local candidate candidates probe
    if [[ -n ${OPENSSL:-} ]]; then
        candidates=("$OPENSSL")
    else
        candidates=(openssl /opt/homebrew/opt/openssl@3/bin/openssl /usr/local/opt/openssl@3/bin/openssl)
    fi
    for candidate in "${candidates[@]}"; do
        command -v -- "$candidate" >/dev/null 2>&1 || continue
        probe=$("$candidate" genpkey -algorithm ED25519 </dev/null 2>/dev/null) || continue
        if [[ ${probe%%$'\n'*} =~ $pkcs8_header ]]; then
            openssl_bin=$candidate
            return 0
        fi
    done
    policy_fail 'OpenSSL with Ed25519 support is required. Install OpenSSL 3 or set OPENSSL to its binary.'
}

file_meta() {
    stat -c '%a %u %h' "$1" 2>/dev/null || stat -f '%Lp %u %l' "$1"
}

public_der_hex() {
    "$openssl_bin" pkey -in "$1" -passin pass: -pubout -outform DER </dev/null 2>/dev/null |
        od -An -v -tx1 | tr -d ' \n'
}

ed25519_x() {
    "$openssl_bin" pkey -in "$1" -passin pass: -pubout -outform DER </dev/null 2>/dev/null |
        tail -c 32 | "$openssl_bin" base64 -A | tr '+/' '-_' | tr -d '='
}

trust_document() {
    printf '{"keys":[{"kty":"OKP","crv":"Ed25519","alg":"EdDSA","kid":"%s","x":"%s"}]}\n' "$1" "$2"
}

check_rsa_identity() {
    local key=$runtime_dir/$1.pem certificate=$runtime_dir/$1.crt key_der certificate_der
    [[ $(head -n 1 "$key") =~ $pkcs8_header ]] ||
        policy_state_fail "$1.pem must be an unencrypted PKCS#8 key"
    key_der=$(public_der_hex "$key") || policy_state_fail "cannot read $1.pem"
    certificate_der=$("$openssl_bin" x509 -in "$certificate" -noout -pubkey 2>/dev/null |
        "$openssl_bin" pkey -pubin -outform DER 2>/dev/null | od -An -v -tx1 | tr -d ' \n') ||
        policy_state_fail "cannot read $1.crt"
    [[ -n $key_der && $key_der == "$certificate_der" && $key_der == *"$rsa_encryption_oid"* ]] ||
        policy_state_fail "$1.pem and $1.crt must be a matching RSA key pair"
    "$openssl_bin" x509 -in "$certificate" -noout -checkend 86400 >/dev/null 2>&1 ||
        policy_state_fail "$1.crt expires within a day"
}

validate_policy_material() {
    local meta mode owner links name path der x line kid entries expected
    [[ -d $runtime_dir && ! -L $runtime_dir ]] || policy_state_fail 'it must be a directory'
    meta=$(file_meta "$runtime_dir") || policy_state_fail 'cannot read its permissions'
    read -r mode owner links <<< "$meta"
    [[ $owner == "$(id -u)" && $mode == 700 ]] ||
        policy_state_fail 'the directory must be owned by the current user with mode 700'

    # The gateway contract snapshot is generated separately from the policy files.
    entries=$(cd -- "$runtime_dir" && find . -mindepth 1 -maxdepth 1 ! -name "${contract_snapshot##*/}" |
        sed 's|^\./||' | LC_ALL=C sort)
    expected=$(printf '%s\n' "${runtime_files[@]}" | LC_ALL=C sort)
    [[ $entries == "$expected" ]] || policy_state_fail 'files are missing or unexpected'
    for name in "${runtime_files[@]}"; do
        path=$runtime_dir/$name
        [[ -f $path && ! -L $path ]] || policy_state_fail "$name must be a regular file"
        meta=$(file_meta "$path") || policy_state_fail "cannot read the permissions of $name"
        read -r mode owner links <<< "$meta"
        if [[ $owner != "$(id -u)" || $links != 1 || ! $mode =~ ^[0-7]{3}$ ]] ||
            (( (8#$mode & 8#077) != 0 || (8#$mode & 8#400) == 0 )); then
            policy_state_fail "$name must be an owned, unlinked file with mode 600 or stricter"
        fi
    done

    path=$runtime_dir/policy-signing.pem
    [[ $(head -n 1 "$path") =~ $pkcs8_header ]] ||
        policy_state_fail 'the signer must be an unencrypted PKCS#8 key'
    der=$(public_der_hex "$path") || policy_state_fail 'cannot read the signer'
    [[ $der =~ ^${ed25519_spki}[0-9a-f]{64}$ ]] || policy_state_fail 'the signer must be an Ed25519 key'
    x=$(ed25519_x "$path") || policy_state_fail 'cannot read the signer public key'
    [[ $x =~ ^[A-Za-z0-9_-]{43}$ ]] || policy_state_fail 'cannot encode the signer public key'

    line=$(< "$runtime_dir/policy-signing.env")
    kid=${line#STOA_POLICY_SIGNING_KID=}
    if [[ $line != STOA_POLICY_SIGNING_KID=* || ! $kid =~ $kid_pattern ]] ||
        ! cmp -s "$runtime_dir/policy-signing.env" <(printf 'STOA_POLICY_SIGNING_KID=%s\n' "$kid"); then
        policy_state_fail 'policy-signing.env must only set a valid STOA_POLICY_SIGNING_KID'
    fi
    cmp -s "$runtime_dir/policy-trust.jwks.json" <(trust_document "$kid" "$x") ||
        policy_state_fail 'the JWKS must contain only the signer public key and its kid'

    check_rsa_identity policy-reader
    check_rsa_identity mcp-invoker
}

generate_policy_material() {
    local x kid identity
    mkdir -m 700 -- "$runtime_dir" 2>/dev/null ||
        policy_state_fail 'another run created it concurrently'
    # Never leave partial material behind: remove the directory created above on failure.
    trap 'rm -rf -- "$runtime_dir"' EXIT
    trap 'exit 1' HUP INT TERM

    "$openssl_bin" genpkey -algorithm ED25519 -out "$runtime_dir/policy-signing.pem" </dev/null 2>/dev/null ||
        policy_fail 'cannot generate the signer'
    x=$(ed25519_x "$runtime_dir/policy-signing.pem") || policy_fail 'cannot read the new signer'
    kid=cp-policy-$(date -u +%Y%m)-1
    printf 'STOA_POLICY_SIGNING_KID=%s\n' "$kid" > "$runtime_dir/policy-signing.env"
    trust_document "$kid" "$x" > "$runtime_dir/policy-trust.jwks.json"

    for identity in policy-reader:stoa-demo-policy-reader mcp-invoker:stoa-demo-mcp-invoker; do
        "$openssl_bin" genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
            -out "$runtime_dir/${identity%%:*}.pem" </dev/null 2>/dev/null ||
            policy_fail "cannot generate the ${identity#*:} key"
        "$openssl_bin" req -new -x509 -key "$runtime_dir/${identity%%:*}.pem" -subj "/CN=${identity#*:}" \
            -days 3650 -sha256 -out "$runtime_dir/${identity%%:*}.crt" </dev/null 2>/dev/null ||
            policy_fail "cannot create the ${identity#*:} certificate"
    done
    chmod 600 "$runtime_dir"/*

    validate_policy_material
    trap - EXIT HUP INT TERM
    printf 'Generated local demo policy keys in %s.\n' "$runtime_dir"
}

select_openssl
if [[ -e $runtime_dir || -L $runtime_dir ]]; then
    validate_policy_material
else
    generate_policy_material
fi

prepare_opensearch_tls() (
    umask 077
    local parent=config/opensearch
    local certs=$parent/certs
    local stage name subject profile serial

    check_tls_files() {
        local file
        for file in root-ca.pem esnode.pem esnode-key.pem kirk.pem kirk-key.pem; do
            if [[ ! -s $certs/$file || ! -f $certs/$file || -L $certs/$file ]]; then
                printf 'Incomplete OpenSearch demo TLS at %s.\n' "$certs" >&2
                return 1
            fi
        done
    }

    if [[ -e $certs || -L $certs ]]; then
        [[ -d $certs && ! -L $certs ]] && check_tls_files
        exit $?
    fi

    mkdir -p -- "$parent"
    stage=$(mktemp -d "$parent/.stoa-demo-tls.XXXXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    mkdir -- "$stage/certs"
    cat > "$stage/extensions.cnf" <<'EOF'
[req]
distinguished_name = dn
[dn]
[ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
[node]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth,clientAuth
subjectAltName = DNS:opensearch,DNS:localhost,DNS:node.example.com,IP:127.0.0.1
[admin]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = clientAuth
EOF
    if ! (
        "$openssl_bin" req -new -x509 -newkey rsa:2048 -nodes -sha256 -days 366 \
            -config "$stage/extensions.cnf" -extensions ca -subj '/CN=STOA Demo OpenSearch CA' \
            -keyout "$stage/ca-key.pem" -out "$stage/certs/root-ca.pem" || exit 1
        for name in esnode kirk; do
            if [[ $name == esnode ]]; then
                subject='/C=DE/L=Test/O=Test/OU=SSL/CN=node.example.com'
                profile=node
                serial=1
            else
                subject='/C=de/L=test/O=client/OU=client/CN=kirk'
                profile='admin'
                serial=2
            fi
            "$openssl_bin" genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
                -out "$stage/certs/$name-key.pem" || exit 1
            "$openssl_bin" req -new -sha256 -config "$stage/extensions.cnf" -subj "$subject" \
                 -key "$stage/certs/$name-key.pem" -out "$stage/request.pem" || exit 1
            "$openssl_bin" x509 -req -sha256 -days 365 -in "$stage/request.pem" \
                -CA "$stage/certs/root-ca.pem" -CAkey "$stage/ca-key.pem" -set_serial "$serial" \
                -extfile "$stage/extensions.cnf" -extensions "$profile" \
                -out "$stage/certs/$name.pem" || exit 1
        done
    ) >/dev/null 2>&1; then
        printf 'OpenSSL could not prepare the OpenSearch demo TLS certificates.\n' >&2
        exit 1
    fi
    # The directory is private on the host. Read-only single-file mounts are
    # shared by the OpenSearch and its one-shot init images at different UIDs.
    chmod 0644 "$stage/certs/"*.pem
    mv -n -- "$stage/certs" "$parent"
    check_tls_files
)

prepare_opensearch_tls

prepare_contract_snapshot() (
    local stage
    if [[ -L $contract_snapshot || ( -e $contract_snapshot && ! -f $contract_snapshot ) ]]; then
        printf 'The demo UAC snapshot must be a regular file at %s.\n' "$contract_snapshot" >&2
        exit 1
    fi
    stage=$(mktemp "$PWD/.uac-contracts.XXXXXXXX")
    trap 'rm -f -- "$stage"' EXIT
    trap 'exit 1' HUP INT TERM
    jq -es 'select(length == 1 and (.[0] | type == "object"))' \
        "$script_dir/../../specs/uac/demo-httpbin.uac.json" > "$stage"
    chmod 0644 "$stage"
    mv -f -- "$stage" "$contract_snapshot"
)

prepare_contract_snapshot

compose=(docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile demo)
if [[ ${STOA_CONSOLE_AUDIT:-0} == 1 ]]; then
    compose+=(-f docker-compose.console-audit.yml)
fi
printf 'Downloading missing demo images (up to 8 in parallel).\n'
pull_started=$SECONDS
if ! "${compose[@]}" --parallel 8 pull --policy missing; then
    printf 'Retrying the demo pulls with the OpenSearch mirror at public.ecr.aws.\n' >&2
    compose+=(-f docker-compose.demo-ecr.yml)
    "${compose[@]}" --parallel 8 pull --policy missing
fi
printf 'Demo image downloads completed in %d seconds.\n' "$((SECONDS - pull_started))"
"${compose[@]}" up -d --no-build --pull never --wait --wait-timeout 300

published_port() {
    local label=$1 service=$2 binding
    if binding=$("${compose[@]}" port "$service" 8080 2>/dev/null) &&
        [[ ${binding%%$'\n'*} =~ :([0-9]{1,5})$ ]] &&
        (( 10#${BASH_REMATCH[1]} > 0 && 10#${BASH_REMATCH[1]} <= 65535 )); then
        printf '%d\n' "$((10#${BASH_REMATCH[1]}))"
    else
        printf 'Could not determine the published port for %s.\n' "$label" >&2
        return 1
    fi
}

provision_demo_users() {
    local port admin_user admin_password tenant
    port=$(published_port Keycloak keycloak) || return
    # Resolve settings from the running stack's Compose model, including its pinned demo tenant.
    # NUL delimiters preserve newlines, and the final one confirms both commands succeeded.
    if ! {
        IFS= read -r -d '' admin_user &&
        IFS= read -r -d '' admin_password &&
        IFS= read -r -d '' tenant &&
        IFS= read -r -d '' _
    } < <(
        "${compose[@]}" config --format json 2>/dev/null |
            jq -ej '[
                .services.keycloak.environment.KC_BOOTSTRAP_ADMIN_USERNAME,
                .services.keycloak.environment.KC_BOOTSTRAP_ADMIN_PASSWORD,
                .services["stoa-gateway"].environment.STOA_POLICY_BOOT_TENANTS
            ] | select(all(.[]; type == "string" and length > 0 and index("\u0000") == null))
              | .[] | ., "\u0000"' 2>/dev/null &&
            printf '\0'
    ); then
        printf 'Could not read the Compose settings for demo account provisioning.\n' >&2
        return 1
    fi
    KEYCLOAK_ADMIN=$admin_user KEYCLOAK_ADMIN_PASSWORD=$admin_password \
        KEYCLOAK_URL="http://localhost:$port" PORT_KEYCLOAK=$port DEMO_TENANT_ID=$tenant \
        python3 scripts/demo_users.py --show-once
}

if [[ -t 0 ]]; then
    provision_demo_users
else
    printf 'Demo account provisioning omitted (no interactive terminal).\n'
fi

print_address() {
    local port
    port=$(published_port "$1" "$2") || return
    printf '%-8s http://localhost:%d\n' "$1" "$port"
}

print_address Console control-plane-ui
print_address Portal portal
print_address Gateway stoa-gateway
