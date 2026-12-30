#!/usr/bin/env bash
# Install only the verified executable into a caller-owned temporary directory.
set -euo pipefail
if [[ $# != 1 || ! -d "$1" ]]; then
  echo "Usage: bash tools/openapi/install-oasdiff.sh EXISTING_DIRECTORY" >&2
  exit 2
fi
platform="$(uname -s)-$(uname -m)"
case "$platform" in
  Linux-x86_64) target=linux_amd64; hash=faf630348c2618d855cefa27ecb3b35dd72e3cc4b8d938b9bc3a6cc2689c7d38 ;;
  Darwin-*) target=darwin_all; hash=9a3051adbe02293c482a56e52a4ff07b28cc4d7073a8ca25e2141205321b0962 ;;
  *) echo "Unsupported platform: $platform. Use Linux x86-64 or macOS." >&2; exit 2 ;;
esac
cd "$1"
trap 'rm -f oasdiff.tgz' EXIT
curl -fsSL --retry 3 "https://github.com/oasdiff/oasdiff/releases/download/v1.45.0/oasdiff_1.45.0_${target}.tar.gz" -o oasdiff.tgz
echo "$hash  oasdiff.tgz" | shasum -a 256 -c -
tar -xzf oasdiff.tgz oasdiff
