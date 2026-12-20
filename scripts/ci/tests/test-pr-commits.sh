#!/usr/bin/env bash
set -euo pipefail

guard="$(cd "$(dirname "$0")/.." && pwd)/check-pr-commits.sh"
repo=$(mktemp -d)
trap 'rm -rf "$repo"' EXIT
cd "$repo"
git init -q
git config user.name Test
git config user.email test
tree=$(git mktree </dev/null)
commit() { git -c commit.gpgsign=false commit-tree "$tree" -m "$@"; }

old=$(commit old)
main=$(commit main -p "$old")
git update-ref refs/remotes/origin/main "$main"
git update-ref HEAD "$(commit recent -p "$main")"
"$guard" | grep -F 'main: 1 '

# Diverge from the old common ancestor, as with a rewritten main.
branch=$old
for ((i=1; i<=50; i++)); do
  branch=$(commit "change $i" -p "$branch")
done
"$guard" "$branch" | grep -F 'main: 50 '
stale=$(commit stale -p "$branch")
if output=$("$guard" "$stale" 2>&1); then
  echo 'Expected the stale branch to be rejected' >&2
  exit 1
fi
grep -F '::error::PR has 51 commits ' <<< "$output"
echo 'PASS: recent HEAD, 50 commits accepted, stale branch with 51 rejected'
