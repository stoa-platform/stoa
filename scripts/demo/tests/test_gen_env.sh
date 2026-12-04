#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.."
compose_dir=deploy/docker-compose
generator=scripts/demo/gen-env.sh
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
first="$temporary/first.env"
second="$temporary/second.env"
original="$temporary/original.env"
log="$temporary/generator.log"

fail() {
    printf 'FAIL: %s\n' "$1" >&2
    exit 1
}

assert_mode() {
    local mode
    mode=$(stat -c '%a' "$1" 2>/dev/null) || mode=$(stat -f '%Lp' "$1")
    [[ $mode == 600 ]] || fail 'Generated file must have mode 600'
}

# Regression: Compose used to reject the template's empty required variables.
git check-ignore -q "$compose_dir/.env" || fail 'The default .env path must be ignored by Git'
bash "$generator" --output "$first" > "$log" 2>&1 || fail 'First generation failed'
bash "$generator" --output "$second" >> "$log" 2>&1 || fail 'Second generation failed'
assert_mode "$first"
assert_mode "$second"
cp -- "$first" "$original"
if bash "$generator" --output "$first" >> "$log" 2>&1; then
    fail 'Generation must refuse to overwrite an existing file without --force'
fi
cmp -s "$first" "$original" || fail 'Refusing to overwrite must leave the file unchanged'
bash "$generator" --force --output "$first" >> "$log" 2>&1 || fail 'Forced generation failed'
assert_mode "$first"

required=$(awk '!/^[[:space:]]*#/' "$compose_dir/docker-compose.yml" |
    { grep -oE '\$\{[A-Za-z_][A-Za-z_0-9]*:\?' || [[ $? == 1 ]]; } |
    cut -c3- | sed 's/:?$//' | LC_ALL=C sort -u) || fail 'Could not read required Compose variables'
diagnostics=$(< "$log")
for path in "$original" "$second" "$first"; do
    grep -qx 'COMPOSE_PROJECT_NAME=stoa-demo' "$path" || fail 'Wrong Compose project name'
    grep -qx 'LOG_LEVEL=info' "$path" || fail 'Wrong log level'
    cmp -s <(grep '^PORT_' "$compose_dir/.env.example") <(grep '^PORT_' "$path") ||
        fail 'Port defaults must match the template'
done

while IFS= read -r name; do
    [[ -n $name ]] || continue
    values=()
    for path in "$original" "$second" "$first"; do
        assignment=$(grep "^${name}=" "$path") || fail "Missing required variable $name"
        value=${assignment#*=}
        [[ $value =~ ^[[:xdigit:]]{48}$ ]] || fail "Invalid generated value for $name"
        [[ $diagnostics != *"$value"* ]] || fail "Generator output exposed the value for $name"
        values+=("$value")
    done
    [[ ${values[0]} != "${values[1]}" && ${values[0]} != "${values[2]}" &&
        ${values[1]} != "${values[2]}" ]] || fail "Generated value did not change for $name"
done <<< "$required"

# Regression: Data Prepper authenticates as the OpenSearch admin by default.
if grep -qx 'OPENSEARCH_ADMIN_PASSWORD' <<< "$required" && grep -qx 'OPENSEARCH_PASSWORD' <<< "$required"; then
    for path in "$original" "$second" "$first"; do
        admin_password=$(sed -n 's/^OPENSEARCH_ADMIN_PASSWORD=//p' "$path")
        data_prepper_password=$(sed -n 's/^OPENSEARCH_PASSWORD=//p' "$path")
        [[ $admin_password == "$data_prepper_password" ]] || fail 'Data Prepper must use the OpenSearch admin password'
    done
fi

if command -v docker >/dev/null 2>&1; then
    docker compose --env-file "$first" -f "$compose_dir/docker-compose.yml" --profile demo config -q \
        > /dev/null 2>&1 || fail 'docker compose config -q failed'
else
    printf 'SKIPPED: docker compose config -q (docker unavailable)\n'
fi

printf 'PASS: demo environment regression checks\n'
