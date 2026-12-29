# Releasing STOA Platform

This document describes the release process for STOA Platform.

## Versioning

We follow [Semantic Versioning](https://semver.org/):

```
v{MAJOR}.{MINOR}.{PATCH}[-{PRERELEASE}]
```

| Increment | When |
|-----------|------|
| MAJOR | Breaking API changes |
| MINOR | New features (backward compatible) |
| PATCH | Bug fixes |
| PRERELEASE | alpha, beta, rc |

## Release Process

A platform release is cut once per milestone, and at most once a month. Pull
requests are never released individually.

### Between releases

- Every pull request that changes user-facing behaviour adds a line to the
  **Unreleased** section of [CHANGELOG.md](CHANGELOG.md), under `Added`,
  `Fixed`, `Security` or `Breaking changes`. Internal changes (CI, tests,
  refactoring) need no entry.
- release-please is configured to open per-component release pull requests
  from conventional commits. Merging one bumps that component's version, tag
  and `CHANGELOG.md` only; it is not a platform release.

### Cutting a platform release

1. Open a release pull request that renames `## [Unreleased]` to
   `## [X.Y.0] - YYYY-MM-DD`, adds an empty `## [Unreleased]` section above
   it, and sets the same version in `version.txt`. Choose the version with the
   Versioning table above.
2. Merge it, then tag the merge commit with a signed tag and push the tag:

   ```bash
   git tag -s vX.Y.0 -m "vX.Y.0"
   git push origin vX.Y.0
   ```

3. The `v*` tag triggers the Release workflow. It stops before creating the
   GitHub Release if the tagged commit is not on `main`, or if the tag is
   lightweight, unsigned or not verified by GitHub, then creates the release
   with its SBOM. The tag also triggers the Docker publish workflow, which
   builds, signs and pushes the images for every service.
4. Replace the generated release notes with the new CHANGELOG section, copied
   verbatim into a file:

   ```bash
   gh release edit vX.Y.0 --notes-file release-notes.md
   ```

### Signed tags

Every release tag must be annotated and signed. The workflows check this before
they create a release and never move an existing tag.

| Tag | Signed by | Verified with |
|-----|-----------|---------------|
| `vX.Y.Z` | A maintainer, with `git tag -s` | GitHub signature verification |
| `<component>-vX.Y.Z` | `release-please.yml`, keyless | gitsign |
| `helm-vX.Y.Z` | `helm-release.yml`, keyless | gitsign |

Keyless signatures use [gitsign](https://github.com/sigstore/gitsign) with the
GitHub OIDC identity of the workflow, the same trust model as the image
signatures. They prove which workflow signed the tag, not that a person approved
it. GitHub does not trust the Sigstore root for Git objects and shows these tags
as **Unverified**. Verify them with gitsign:

```bash
git fetch origin tag stoa-gateway-vX.Y.Z
gitsign verify-tag \
  --certificate-identity="https://github.com/stoa-platform/stoa/.github/workflows/release-please.yml@refs/heads/main" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  stoa-gateway-vX.Y.Z
```

A maintainer can sign a component tag instead, for example if Sigstore is
unavailable. Push it on the merge commit of the release pull request before the
`create-releases` job runs, or after that job failed without creating the tag:

```bash
git tag -s stoa-gateway-vX.Y.Z -m "stoa-gateway-vX.Y.Z" <merge-commit>
git push origin stoa-gateway-vX.Y.Z
gh run rerun <release-please-run-id> --failed
```

The workflow accepts that tag only if GitHub verifies its signature. Component
tags created before this check was introduced can be lightweight. They are left
unchanged.

### Out-of-band patch

A security or data-loss fix that cannot wait for the next milestone follows
the same steps with a PATCH version (`vX.Y.Z`).

## Artifacts

Each release produces:

| Artifact | Location |
|----------|----------|
| Docker images | `ghcr.io/stoa-platform/*:vX.Y.Z` |
| SBOM | Attached to the GitHub Release and to Docker images (SPDX) |
| Signatures | Cosign keyless (GitHub OIDC) |

SBOM files attached to the GitHub Release:

| File | Releases | Content |
|------|----------|---------|
| `<tag>.source.spdx.json` | Components and `v*` | Dependencies locked in the sources, including development dependencies |
| `<tag>.image-amd64.spdx.json`, `<tag>.image-arm64.spdx.json` | Components with an image | Packages found in each platform image |
| `<tag>.image-index.spdx.json` | Components with an image | Links the platform SBOMs to the published image index |
| `<tag>.spdx.json` | `helm-v*` | Chart archive and the images it deploys with default values |

Component SBOMs are attached while the release is still a draft. A missing or
invalid SBOM fails the release workflow, so publish a draft only after its
Release Please run has succeeded.

## Verifying Releases

### Verify Docker Image Signature

```bash
cosign verify \
  --certificate-identity-regexp="https://github.com/stoa-platform/*" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  ghcr.io/stoa-platform/control-plane-api:v2.3.0
```

### Verify SBOM

```bash
cosign download sbom ghcr.io/stoa-platform/control-plane-api:v2.3.0
```

### Verify SBOM Attestation

```bash
cosign verify-attestation \
  --certificate-identity-regexp="https://github.com/stoa-platform/*" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  --type spdxjson \
  ghcr.io/stoa-platform/control-plane-api:v2.3.0
```

## Release Checklist

- [ ] All tests passing on `main`
- [ ] `Unreleased` moved to the new version section in CHANGELOG.md, `version.txt` updated
- [ ] Release tag signed, SBOM attached to the GitHub Release
- [ ] Documentation updated
- [ ] Breaking changes documented
- [ ] Migration guide (if needed)
- [ ] GitHub Release notes equal the CHANGELOG section

## Rollback

```bash
# Via kubectl
kubectl set image deployment/control-plane-api \
  control-plane-api=ghcr.io/stoa-platform/control-plane-api:v2.2.0

# Via Helm
helm rollback stoa-prod 1

# Via ArgoCD
argocd app rollback stoa-prod
```

## Environments

| Environment | Helm Values | Domain |
|-------------|-------------|--------|
| Dev | `values.yaml` + `values-dev.yaml` | dev.gostoa.dev |
| Staging | `values.yaml` + `values-staging.yaml` | staging.gostoa.dev |
| Production | `values.yaml` + `values-prod.yaml` | gostoa.dev |

```bash
# Deploy to specific environment
helm upgrade --install stoa-dev ./charts/stoa-platform \
  -f charts/stoa-platform/values.yaml \
  -f charts/stoa-platform/values-dev.yaml \
  -n stoa-dev
```

## Release Schedule

| Type | Frequency |
|------|-----------|
| Platform release (`vX.Y.0`) | One per milestone, at most one per month |
| Out-of-band patch (`vX.Y.Z`) | Only for security or data-loss fixes that cannot wait |
