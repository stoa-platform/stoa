#!/usr/bin/env bash
# Locally use HEAD. On pull_request the checkout is a synthetic merge, so
# the workflow passes the actual PR head explicitly.
set -euo pipefail

head=${1:-HEAD}
limit=50
if ! base=$(git merge-base origin/main "$head"); then
  echo "::error::Cannot find a merge base with origin/main. Fetch full history and check the branch base." >&2
  exit 1
fi

count=$(git rev-list --count "$base..$head")
if (( count > limit )); then
  echo "::error::PR has $count commits since the merge base with origin/main (limit: $limit). Start from fresh origin/main and cherry-pick only the intended changes, or split the PR." >&2
  exit 1
fi
echo "Commits since the merge base with origin/main: $count (limit: $limit)."
