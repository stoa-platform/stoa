#!/usr/bin/env bash
# Install the pinned gitsign binary used to sign and verify release tags.
set -euo pipefail

VERSION=0.17.1
SHA256=69213a8a0813a151e5a47d0060862952ff833a845d57309dff76f7ba6600abae
DEST="${RUNNER_TEMP:?}/gitsign-bin"

mkdir -p "$DEST"
curl -fsSL --retry 3 -o "$DEST/gitsign" \
  "https://github.com/sigstore/gitsign/releases/download/v${VERSION}/gitsign_${VERSION}_linux_amd64"
echo "$SHA256  $DEST/gitsign" | sha256sum -c -
chmod +x "$DEST/gitsign"
echo "$DEST" >> "${GITHUB_PATH:?}"
