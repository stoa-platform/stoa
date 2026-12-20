#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

if ! command -v actionlint >/dev/null; then
  echo "Install actionlint and add it to PATH to check promotion workflows." >&2
  exit 127
fi

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
actionlint \
  .github/workflows/control-plane-api-ci.yml \
  .github/workflows/control-plane-ui-ci.yml \
  .github/workflows/stoa-portal-ci.yml \
  .github/workflows/stoa-gateway-ci.yml \
  .github/workflows/reusable-promote.yml

python3 -m pytest -q \
  scripts/ci/tests/test_regression_cab3144_component_prod_promotion.py \
  scripts/ci/tests/test_regression_cab3145_promotion_checks.py
