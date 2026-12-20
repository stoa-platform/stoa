#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "$0")/../../.." && pwd)
check="$root/scripts/ci/regression-preflight.sh"
workflow="$root/.github/workflows/regression-guard.yml"

# Flag changes to the guard's EREs, including case sensitivity.
patterns=$(grep -oE "grep -[qicv]+E '[^']+'" "$workflow")
while IFS= read -r pattern; do
  grep -Fq -- "$pattern" "$check" || { echo "Missing workflow pattern: $pattern"; exit 1; }
done <<< "$patterns"

repo=$(mktemp -d)
trap 'rm -rf "$repo"' EXIT
cd "$repo"
git init -q
git config user.name Test
git config user.email test
git config commit.gpgsign false
echo 'fn regression_old() {}' > existing.rs
git add existing.rs
git commit -qm base

cases=0
expect() {
  local expected=$1 file=$2 content=$3 title=${4:-'fix(api): retry'} body=${5:-}
  local result=0 output
  git update-ref refs/remotes/origin/main HEAD
  mkdir -p "$(dirname "$file")"
  printf '%s\n' "$content" > "$file"
  git add "$file"
  git commit -qm "case $cases"
  output=$("$check" "$title" "$body" 2>&1) || result=$?
  if [[ "$result" != "$expected" ]]; then
    echo "$file: expected $expected, got $result: $output" >&2
    exit 1
  fi
  cases=$((cases+1))
}

expect 1 tests/test_retry.py 'def test_regression_retry(): pass'
expect 0 tests/test_regression_retry.py 'def test_retry(): pass'
expect 1 regression/retry.spec.ts 'test()' 'HOTFIX(ui): retry'
expect 0 regression/retry.test.ts 'test()'
expect 0 src/regression/sub/retry.test.tsx 'test()'
expect 0 retry.rs 'fn regression_retry() {}'
expect 1 existing.rs 'fn retry() {}'
expect 0 retry_test.go 'func TestRegressionRetry() {}'
expect 0 comment_test.go '// regression for CAB-123'
expect 0 another_test.go '// Regression test for CAB-123'
expect 1 retry.go 'func TestRegressionRetry() {}'
expect 0 retry.feature '@regression'
expect 1 retry.feature '@Regression'
expect 0 README.md 'docs'
expect 0 .github/tool.sh 'config'
expect 1 src/code.py 'a' 'Retry' 'Root cause identified'
expect 0 src/code.py 'b' 'ci(api): retry' 'fixes CAB-123'
expect 0 src/code.py 'c' 'fix: retry'
# Invalid inputs must never be treated as a docs-only change.
rc=0
"$check" 'fix(api): retry' '' missing-base > /dev/null 2>&1 || rc=$?
[[ "$rc" == 2 ]]
echo "PASS: $cases regression preflight cases and missing base"
