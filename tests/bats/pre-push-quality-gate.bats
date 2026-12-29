#!/usr/bin/env bats

setup() {
  hook="$BATS_TEST_DIRNAME/../../.claude/hooks/pre-push-quality-gate.sh"
  cd "$BATS_TEST_TMPDIR"
  unset DISABLE_COUNCIL_GATE DISABLE_PRE_PUSH_GATE DISABLE_OPSEC_SCAN
  export COUNCIL_HISTORY_FILE="$PWD/council-history.jsonl"
  export COUNCIL_MIN_DIFF_LINES=1
  export PATH="$PWD/bin:$PATH"
  mkdir bin scripts
  git init -q -b topic
  git config user.name Tester
  git config user.email tester
  git config commit.gpgsign false
  git commit --allow-empty -qm base
  git update-ref refs/remotes/origin/main HEAD
  echo change > input
  git add input
  git commit -qm change

  printf '#!/bin/sh\necho 0\n' > bin/pgrep
  printf '#!/bin/sh\ncat >/dev/null\nexit "${SCAN_RC:-0}"\n' > bin/gitleaks
  cat > scripts/council-review.sh <<'REVIEW'
#!/bin/sh
touch reviewed
echo "403 private-diagnostic" >&2
exit "${REVIEW_RC:-0}"
REVIEW
  chmod +x bin/* scripts/council-review.sh
}

push_gate() {
  bash "$hook" >stdout 2>stderr <<INPUT
{"tool_name":"Bash","cwd":"$PWD","tool_input":{"command":"${1:-}git push -u origin topic"}}
INPUT
}

assert_warning() {
  run push_gate
  [ "$status" -eq 0 ]
  grep -q 'WARNING.*Council S3' stderr
  [ ! -s stdout ]
  if grep -q 'private-diagnostic' stderr "$COUNCIL_HISTORY_FILE"; then
    return 1
  fi
  jq -es 'length == 1 and .[0].verdict == "warn-non-bloquant"
    and (.[0].timestamp | fromdateiso8601 > 0)' "$COUNCIL_HISTORY_FILE"
}

@test "Council S3 REWORK warns and allows push" {
  export REVIEW_RC=1
  assert_warning
  grep -q REWORK stderr
}

@test "Council S3 technical error including 403 warns without leaking diagnostics" {
  export REVIEW_RC=2
  assert_warning
}

@test "Council S3 unavailable warns and allows push" {
  rm scripts/council-review.sh
  assert_warning
}

@test "Council S3 timeout bounds a stalled review" {
  export COUNCIL_TIMEOUT_S=1
  printf '#!/bin/sh\nexec sleep 5\n' > scripts/council-review.sh
  assert_warning
  grep -qi timeout stderr
}

@test "Council S3 log write failure remains advisory" {
  export REVIEW_RC=2 COUNCIL_HISTORY_FILE="$PWD/missing/history"
  run push_gate
  [ "$status" -eq 0 ]
  grep -q WARNING stderr
}

@test "Council S3 success produces no warning" {
  run push_gate
  [ "$status" -eq 0 ]
  [ -f reviewed ]
  if grep -q WARNING stderr; then return 1; fi
  [ ! -s "$COUNCIL_HISTORY_FILE" ]
}

@test "Council S3 kill switch is logged without running the review" {
  export DISABLE_COUNCIL_GATE=1
  run push_gate
  [ "$status" -eq 0 ]
  [ ! -f reviewed ]
  jq -e '.status == "BYPASSED" and .reason == "local_kill_switch"' "$COUNCIL_HISTORY_FILE"
}

@test "Inline kill switch still runs checks and records the bypass" {
  run push_gate "DISABLE_COUNCIL_GATE=1 "
  [ "$status" -eq 0 ]
  [ ! -f reviewed ]
  jq -e '.status == "BYPASSED"' "$COUNCIL_HISTORY_FILE"
  export SCAN_RC=1
  run push_gate "DISABLE_COUNCIL_GATE=1 "
  [ "$status" -eq 2 ]
}

@test "Gitleaks remains blocking even with Council disabled" {
  export SCAN_RC=1 DISABLE_COUNCIL_GATE=1
  run push_gate
  [ "$status" -eq 2 ]
  grep -qi gitleaks stderr
}

@test "OpSec still blocks before Council" {
  printf '#!/bin/sh\nexit 1\n' > scripts/opsec-scan.sh
  chmod +x scripts/opsec-scan.sh
  run push_gate
  [ "$status" -eq 2 ]
  [ ! -f reviewed ]
  grep -q 'OpSec scan BLOCKED' stderr
}
