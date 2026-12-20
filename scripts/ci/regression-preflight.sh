#!/usr/bin/env bash
# Run after committing, before opening a PR:
# scripts/ci/regression-preflight.sh "$title" "$body" && gh pr create --title "$title" --body "$body"
# Mirrors .github/workflows/regression-guard.yml without requiring a PR or token.
set -euo pipefail

if (( $# < 1 || $# > 3 )) || [[ -z "$1" ]]; then
  echo "Usage: $0 TITLE [BODY [BASE_REF]] (default: origin/main)" >&2
  exit 2
fi
title=$1
body=${2:-}
range="${3:-origin/main}...HEAD"
root=$(git rev-parse --show-toplevel)
cd "$root"

if ! grep -qiE '^(fix|hotfix)\(' <<< "$title"; then
  if grep -qiE '^(feat|chore|refactor|docs|style|perf|test|ci|build)\(' <<< "$title" ||
     ! grep -qiE '(fixes regression|regression fix|bug.?fix|fixes #|fixes CAB-|root cause)' <<< "$body"; then
    echo "Regression Guard: no fix detected."
    exit 0
  fi
fi

if ! files=$(git diff --name-only "$range" --); then
  echo "Cannot compare $range. Fetch the base ref before running preflight." >&2
  exit 2
fi
if ! grep -vE '\.(md|yml|yaml|json|toml)$' <<< "$files" |
     grep -vE '^\.claude/' | grep -vE '^\.github/' > /dev/null; then
  echo "Regression Guard: docs/config only."
  exit 0
fi

if grep -qE 'test_regression_' <<< "$files" ||
   grep -qE 'regression/.*\.test\.(ts|tsx)' <<< "$files"; then
  echo "Regression test path found."
  exit 0
fi
# Count matches so grep consumes the entire diff even with pipefail.
if grep -qE '\.rs$' <<< "$files" &&
   git diff "$range" -- '*.rs' | grep -cE '^\+.*fn regression_' > /dev/null; then
  echo "Rust regression test found."
  exit 0
fi
if grep -qE '_test\.go$' <<< "$files" &&
   git diff "$range" -- '*_test.go' | grep -cE '^\+.*(func TestRegression|// [Rr]egression for CAB-|// [Rr]egression test for CAB-)' > /dev/null; then
  echo "Go regression test found."
  exit 0
fi
if grep -qE '\.feature$' <<< "$files" &&
   git diff "$range" -- '*.feature' | grep -cE '^\+.*@regression' > /dev/null; then
  echo "E2E regression scenario found."
  exit 0
fi

echo "Regression Guard: no matching test in $range. Check test_regression_ paths, regression/*.test.ts(x), fn regression_, TestRegression in *_test.go or @regression in .feature files." >&2
exit 1
