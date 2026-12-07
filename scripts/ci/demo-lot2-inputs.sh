#!/usr/bin/env bash
set -euo pipefail
umask 077

revision=61012615a75b59eb18884b393077ebea5b357398
base=999362b37687ebe1d174ce2f0402def257de4c2c
checksum_digest=c5d066155bffcf51775ad57faf924a17bbbe13e61c83a15fcc3a048e54c207b7
components=(control-plane-api control-plane-ui portal stoa-gateway)

validate_input_files() {
    (cd inputs; printf '%s  SHA256SUMS\n' "$checksum_digest" | sha256sum --strict -c; sha256sum --strict -c SHA256SUMS)
}

case "${1:-}" in
    download)
        mkdir -p inputs
        for file in SHA256SUMS replay-inputs.zip "${components[@]/%/.oci.tar}"; do
            curl --fail --silent --show-error --retry 3 --connect-timeout 15 --max-time 240 "${PACKET_ENDPOINT:?}/$file" -o "inputs/$file"
        done
        validate_input_files
        ;;
    prepare)
        validate_input_files
        unzip -q inputs/replay-inputs.zip
        mkdir -p lot2/images
        for component in "${components[@]}"; do ln "inputs/$component.oci.tar" "lot2/images/$component.oci.tar"; done
        ;;
    verify)
        arch=${2:?}
        case "$arch/$RUNNER_ENVIRONMENT/$RUNNER_ARCH/$(uname -m)/$(docker info --format '{{.Architecture}}')" in
            amd64/github-hosted/X64/x86_64/x86_64|amd64/github-hosted/X64/x86_64/amd64|arm64/github-hosted/ARM64/aarch64/aarch64|arm64/github-hosted/ARM64/aarch64/arm64) ;;
            *) echo 'The selected runner and the Docker engine must use the requested native architecture.' >&2; exit 1 ;;
        esac
        bash "$0" prepare
        git init -q candidate
        git -C candidate remote add origin https://github.com/stoa-platform/stoa.git
        git -C candidate -c remote.origin.promisor=true -c remote.origin.partialclonefilter=blob:none fetch --filter=blob:none --no-tags origin "$base:refs/heads/proof-base"
        git -C candidate config remote.origin.promisor true
        git -C candidate config remote.origin.partialclonefilter blob:none
        git -C candidate fetch --quiet "$PWD/lot2/fix-demo-stabilization.bundle" fix/demo-stabilization:refs/heads/fix/demo-stabilization
        git -C candidate switch --quiet fix/demo-stabilization
        test "$(git -C candidate rev-parse HEAD)" = "$revision"
        chmod +x lot2/version-bin/docker
        mkdir -p "verified-$arch"
        cp inputs/SHA256SUMS "verified-$arch/"
        printf 'revision=%s runner=%s engine=%s\n' "$revision" "$RUNNER_ARCH" "$(docker info --format '{{.Architecture}}')" > "verified-$arch/runner.txt"
        for component in "${components[@]}"; do
            STOA_LOT2_DOCKER_CONTEXT=default bash lot2/load-verify.sh "$component" "$arch" | tee "verified-$arch/$component.version.txt"
            receipt="lot2/images/$component-$arch.receipt.json"
            jq -e --arg service "$component" --slurpfile chain lot2/image-chain.json \
                '($chain[0].components[] | select(.service == $service)) as $expected | .index_digest == $expected.proposed_local_oci_index and .children == $expected.children' "$receipt" >/dev/null
            cp "$receipt" "verified-$arch/$component.json"
        done
        ;;
    *) exit 2 ;;
esac
