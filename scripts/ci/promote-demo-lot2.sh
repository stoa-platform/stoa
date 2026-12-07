#!/usr/bin/env bash
set -euo pipefail

revision=61012615a75b59eb18884b393077ebea5b357398
tag="candidate-$revision"
branch=refs/heads/ci/demo-lot2-promotion-61012615
workflow=.github/workflows/lot2-promotion.yml
issuer=https://token.actions.githubusercontent.com
identity="https://github.com/stoa-platform/stoa/$workflow@$branch"
skopeo_image=quay.io/skopeo/stable@sha256:06dd47ee861e143268f0b811cdf1f9d6509b097945de447dbcdfb668ca15364c
components=(control-plane-api control-plane-ui portal stoa-gateway)
platforms=(amd64 arm64)

[[ ${GITHUB_REPOSITORY:?} == stoa-platform/stoa && ${GITHUB_REF:?} == "$branch" ]]
mkdir -p evidence/manifests evidence/sbom
cp lot2/image-chain.json lot2/buildkit-provenance.json evidence/

skopeo() {
    docker run --rm --volume "$PWD:/workspace:ro" --workdir /workspace \
        --volume "${DOCKER_CONFIG:-$HOME/.docker}/config.json:/registry-auth.json:ro" \
        --env REGISTRY_AUTH_FILE=/registry-auth.json "$skopeo_image" "$@"
}

component_digest() {
    local component=$1 variant=$2
    jq -er --arg service "$component" --arg variant "$variant" '
        .components[] | select(.service == $service)
        | if $variant == "index" then .proposed_local_oci_index else .children[$variant].manifest end
        | select(test("^sha256:[a-f0-9]{64}$"))' lot2/image-chain.json
}

check_native_receipts() {
    local arch component
    grep -Eq "^revision=$revision runner=X64 engine=(x86_64|amd64)$" native/verified-amd64/runner.txt
    grep -Eq "^revision=$revision runner=ARM64 engine=(aarch64|arm64)$" native/verified-arm64/runner.txt
    for arch in "${platforms[@]}"; do cmp -s inputs/SHA256SUMS "native/verified-$arch/SHA256SUMS"; done
    for component in "${components[@]}"; do
        for arch in "${platforms[@]}"; do
            local receipt="native/verified-$arch/$component.json"
            local expected
            expected=$(component_digest "$component" "$arch")
            test "$(jq -er --arg arch "$arch" '.children[$arch].manifest' "$receipt")" = "$expected"
            test "$(jq -er '.index_digest' "$receipt")" = "$(component_digest "$component" index)"
            grep -q "^Image version check passed for $component:" "native/verified-$arch/$component.version.txt"
            cp "$receipt" "evidence/$component-$arch.verified.json"
        done
    done
}

observe_reference() {
    local ref=$1 output=$2 error
    error=$(mktemp)
    if skopeo inspect --raw "docker://$ref" > "$output" 2> "$error"; then
        printf 'sha256:%s\n' "$(sha256sum "$output" | cut -d' ' -f1)"
    elif grep -Eiq 'manifest unknown|manifest_unknown' "$error" && ! grep -Eiq 'unauthorized|denied|rate limit|timeout' "$error"; then
        printf 'absent\n'
    else
        cat "$error" >&2
        rm "$error"
        return 1
    fi
    rm "$error"
}

assert_reference() {
    local ref=$1 expected=$2 output=$3 observed
    observed=$(observe_reference "$ref" "$output")
    if [[ $observed != "$expected" ]]; then
        printf 'Digest mismatch for %s: expected %s, observed %s\n' "$ref" "$expected" "$observed" >&2
        return 1
    fi
    printf '%s\t%s\n' "$ref" "$observed"
}

stage_reference() {
    local mode=$1 component=$2 variant=$3 ref expected observed
    local destination="evidence/manifests/$component-$variant.raw.json"
    ref="ghcr.io/stoa-platform/$component:$tag"
    if [[ $variant != index ]]; then ref="$ref-$variant"; fi
    expected=$(component_digest "$component" "$variant")
    observed=$(observe_reference "$ref" "$destination")
    if [[ $observed != absent && $observed != "$expected" ]]; then
        printf 'Refusing to overwrite %s: expected %s, observed %s\n' "$ref" "$expected" "$observed" >&2
        return 1
    fi
    if [[ $mode == preflight ]]; then
        printf '%s\t%s\t%s\n' "$ref" "$expected" "$observed"
        return
    fi
    if [[ $observed == absent ]]; then
        if [[ $variant == index ]]; then
            skopeo copy --all --preserve-digests "oci-archive:inputs/$component.oci.tar" "docker://$ref"
        else
            skopeo --override-os linux --override-arch "$variant" copy --preserve-digests \
                "oci-archive:inputs/$component.oci.tar" "docker://$ref"
        fi
    fi
    assert_reference "$ref" "$expected" "$destination"
}

verify_registry_objects() {
    local component arch repository expected name
    for component in "${components[@]}"; do
        repository="ghcr.io/stoa-platform/$component"
        for arch in "${platforms[@]}"; do
            expected=$(component_digest "$component" "$arch")
            assert_reference "$repository:$tag-$arch" "$expected" "evidence/manifests/$component-$arch.raw.json"
            assert_reference "$repository@$expected" "$expected" "evidence/manifests/$component-$arch.by-digest.json"
        done
        expected=$(component_digest "$component" index)
        assert_reference "$repository:$tag" "$expected" "evidence/manifests/$component-index.raw.json"
        assert_reference "$repository@$expected" "$expected" "evidence/manifests/$component-index.by-digest.json"
        jq -e --arg amd64 "$(component_digest "$component" amd64)" --arg arm64 "$(component_digest "$component" arm64)" '
          [.manifests[] | select(.platform.os == "linux") | {key: .platform.architecture, value: .digest}]
          | length == 2 and from_entries == {amd64: $amd64, arm64: $arm64}' "evidence/manifests/$component-index.raw.json" >/dev/null
        while IFS= read -r name; do
            assert_reference "$repository@$name" "$name" "evidence/manifests/${name#sha256:}.buildkit.json"
        done < <(jq -r --arg service "$component" '.components[] | select(.service == $service) | .buildkit_attestations[].manifest' lot2/image-chain.json)
    done
}

attach_exact_sbom() {
    local repository=$1 digest=$2 sbom=$3 manifest observed attachment expected
    manifest="evidence/sbom/${digest#sha256:}.attachment.json"
    attachment="$repository:sha256-${digest#sha256:}.sbom"
    expected="sha256:$(sha256sum "$sbom" | cut -d' ' -f1)"
    observed=$(observe_reference "$attachment" "$manifest")
    if [[ $observed == absent ]]; then
        cosign attach sbom --type spdx --input-format json --sbom "$sbom" "$repository@$digest"
        observed=$(observe_reference "$attachment" "$manifest")
    fi
    [[ $observed != absent ]]
    jq -e --arg expected "$expected" '.layers | length == 1 and .[0].digest == $expected and .[0].mediaType == "text/spdx+json"' "$manifest" >/dev/null
}

check_native_receipts
skopeo --version
{
    for component in "${components[@]}"; do
        for variant in "${platforms[@]}" index; do stage_reference preflight "$component" "$variant"; done
    done
} | tee evidence/tag-preflight.tsv

# Write platform references before their OCI indexes. Every write also rechecks the tag.
for variant in "${platforms[@]}" index; do
    for component in "${components[@]}"; do stage_reference copy "$component" "$variant"; done
done
verify_registry_objects | tee evidence/verified-registry-objects.tsv

verification_flags=(--certificate-identity "$identity" --certificate-oidc-issuer "$issuer")
for component in "${components[@]}"; do
    repository="ghcr.io/stoa-platform/$component"
    index=$(component_digest "$component" index)
    for arch in "${platforms[@]}"; do
        child=$(component_digest "$component" "$arch")
        sbom="evidence/sbom/$component-$arch.spdx.json"
        syft scan "registry:$repository@$child" --platform "linux/$arch" -o "spdx-json=$sbom"
        jq -e '.spdxVersion | startswith("SPDX-")' "$sbom" >/dev/null
        attach_exact_sbom "$repository" "$child" "$sbom"
        cosign attest --yes --type spdxjson --predicate "$sbom" "$repository@$child"
        cosign sign --yes "$repository@$child"
        cosign verify "${verification_flags[@]}" "$repository@$child" > "evidence/sbom/$component-$arch.signature.json"
        cosign verify-attestation --type spdxjson "${verification_flags[@]}" "$repository@$child" \
            > "evidence/sbom/$component-$arch.verified.json"
    done
    sbom="evidence/sbom/$component-index.spdx.json"
    python3 scripts/ci/demo-lot2-index-sbom.py "$repository" "$index" \
        "evidence/sbom/$component-amd64.spdx.json" "evidence/sbom/$component-arm64.spdx.json" > "$sbom"
    attach_exact_sbom "$repository" "$index" "$sbom"
    cosign attest --yes --type spdxjson --predicate "$sbom" "$repository@$index"
    cosign sign --yes "$repository@$index"
    cosign verify "${verification_flags[@]}" "$repository@$index" > "evidence/sbom/$component-index.signature.json"
    cosign verify-attestation --type spdxjson "${verification_flags[@]}" "$repository@$index" \
        > "evidence/sbom/$component-index.verified.json"
done
verify_registry_objects | tee evidence/final-registry-objects.tsv
