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
  `Changed`, `Fixed`, `Security` or `Breaking changes`. Internal changes (CI,
  tests, refactoring) need no entry.
- release-please is configured to open per-component release pull requests
  from conventional commits. Merging one bumps that component's version, tag
  and `CHANGELOG.md` only; it is not a platform release.
  Release Please creates the component's GitHub Release as a draft.
  A maintainer reviews and publishes it after the workflow succeeds.

### Preparing the release notes

1. Review the **Unreleased** section of [CHANGELOG.md](CHANGELOG.md) and
   compare it with the pull requests merged since the last platform release.
2. Add missing user-visible changes and remove purely internal changes.
3. Check that every breaking change appears under `Breaking changes` with
   the action users must take.
4. If the release includes a breaking change or requires manual action, copy
   the relevant templates from `docs/releases/_template/` to
   `docs/releases/vX.Y.Z/`. Otherwise, the changelog section is enough.
5. Use the changelog section as the only source for the GitHub Release notes.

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

3. The `v*` tag triggers the `Release` workflow. It checks that the tagged
   commit is on `main` and that the tag is annotated, signed and verified by
   GitHub. If these checks pass, it publishes the GitHub Release with generated
   notes and the SBOM attached.
4. As soon as the workflow finishes, copy the new changelog section verbatim
   into `release-notes.md`. Return the release to draft and replace the
   generated notes in one command.

   ```bash
   gh release edit vX.Y.0 --draft --notes-file release-notes.md
   ```

5. Review the draft, then publish it from your own maintainer account.

   ```bash
   gh release edit vX.Y.0 --draft=false
   ```

6. Publishing the release triggers `Publish Docker Images` through the
   `release` event of type `published`. Before announcing the release, verify
   that the workflow started for this tag and successfully built, signed and
   pushed the images for every service. If it did not start or failed, hold
   the announcement and open a separate issue for the workflow.

The `Release` workflow publishes the initial release with its automatic
`GITHUB_TOKEN`. GitHub Actions generally skips workflows triggered by events
from this token, which is why a maintainer republishes the release. A manual
run of `Publish Docker Images` skips the SemVer image tags because the
workflow enables them only for the `release` event.

### Signed tags

Every release tag must be annotated and signed. The workflows check this before
they create a release and never move an existing tag.

| Tag | Signed by |
|-----|-----------|
| `vX.Y.Z` | A maintainer, with `git tag -s` |
| `<component>-vX.Y.Z` | `release-please.yml`, with the release signing key |
| `helm-vX.Y.Z` | `helm-release.yml`, with the release signing key |

Signatures use a GPG or SSH key registered on a GitHub account, and the
workflows require GitHub to report them as **Verified**. Keyless (X.509)
signatures are not accepted. A signature by the release signing key proves only
that this key was used. It does not prove which workflow or branch signed the
tag, or that a person approved the release.

Check a published tag with GitHub:

```bash
tag=stoa-gateway-vX.Y.Z
sha=$(gh api "repos/stoa-platform/stoa/git/ref/tags/$tag" --jq .object.sha)
gh api "repos/stoa-platform/stoa/git/tags/$sha" --jq '.tagger, .verification.verified'
```

### Release signing key

The signing jobs read the key from the `release-signing` environment. Until a
maintainer has completed this setup, the first component or chart release fails
without creating a tag. There is no fallback to an unsigned tag.

Create the environment **before** merging a workflow that references it. GitHub
creates a missing environment on first use, without any protection.

1. Choose the GitHub account that signs. Its name appears on every release tag.
2. Create a dedicated key without a passphrase, on a trusted machine. Never
   reuse a personal key. Ed25519 SSH is recommended:

   ```bash
   ssh-keygen -t ed25519 -N "" -C "stoa release signing" -f release-signing
   ```

3. Add `release-signing.pub` to that account, under **Settings > SSH and GPG
   keys**, with the key type **Signing Key**. Do not add it as an authentication
   key. For a GPG key, add the public key there. Its user ID must contain the
   tagger email.
4. Create the `release-signing` environment under **Settings > Environments**.
   Set **Deployment branches and tags** to **Selected branches and tags**, with
   the single branch rule `main` and no tag rule.
5. Add these values to that environment, not to the repository:

   | Name | Kind | Value |
   |------|------|-------|
   | `RELEASE_SIGNING_KEY` | Secret | Private key: OpenSSH or PEM for SSH, ASCII-armored for GPG |
   | `RELEASE_SIGNING_KEY_TYPE` | Variable | `ssh` or `gpg` |
   | `RELEASE_TAGGER_NAME` | Variable | Name shown on the tags |
   | `RELEASE_TAGGER_EMAIL` | Variable | Verified email of the account. Its `noreply` address is recommended |

6. Delete the local copy of the private key.

Required reviewers on the environment are optional. They pause every component
release and every change to the chart's `Chart.yaml` until someone approves.

A workflow verifies its signature locally before it pushes the tag, but only
GitHub can tell whether the key and email belong to the account. If GitHub
rejects the new tag, correct the account or its keys and rerun the failed jobs.
If the tag has the wrong tagger or key, or GitHub still rejects it, a maintainer
must delete it before the rerun, because workflows never replace a tag.

To rotate the key, add the new public key to the account and replace the secret.
Keep the old public key on the account so that existing tags stay verified. If
the old key leaked, delete it from the account and review the tags it signed.

### Signing a component tag by hand

A maintainer can sign a component tag instead, for example if the release
signing key is unavailable. Push it on the merge commit of the release pull
request before the `create-releases` job runs, or after that job failed without
creating the tag:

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
| Docker images | `ghcr.io/stoa-platform/*:X.Y.Z` |
| SBOM | Attached to the GitHub Release and to Docker images (SPDX) |
| Image signatures | Cosign keyless (GitHub OIDC) |
| Tag signatures | GPG or SSH, verified by GitHub |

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
  ghcr.io/stoa-platform/control-plane-api:X.Y.Z
```

### Verify SBOM

```bash
cosign download sbom ghcr.io/stoa-platform/control-plane-api:X.Y.Z
```

### Verify SBOM Attestation

```bash
cosign verify-attestation \
  --certificate-identity-regexp="https://github.com/stoa-platform/*" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  --type spdxjson \
  ghcr.io/stoa-platform/control-plane-api:X.Y.Z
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
  control-plane-api=ghcr.io/stoa-platform/control-plane-api:X.Y.Z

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
| Component release (`<component>-vX.Y.Z`) | No fixed date. `Release Please` refreshes release pull requests every two hours. A maintainer decides when to merge. |
