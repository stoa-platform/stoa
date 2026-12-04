#!/usr/bin/env bash
# Offline test for .github/scripts/run-dx-benchmark.sh: no Docker, no network.
#
# Usage: bash .github/scripts/tests/test-run-dx-benchmark.sh
#
# fixtures/dx-benchmark/benchmark.sh is stoa-quickstart benchmark.sh at
# 86b7581 with the health check endpoint replaced by a placeholder (curl is
# stubbed here). docker, curl and the benchmark clock are stubbed on PATH, so
# every duration is scripted and the output is deterministic.
#
# Set DX_BENCHMARK_UPSTREAM=/path/to/benchmark.sh to also check that the patch
# applies to a real upstream copy.

# Literal shell code in single quotes is intentional throughout this file.
# shellcheck disable=SC2016

set -euo pipefail

TEST_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WRAPPER="$TEST_DIR/../run-dx-benchmark.sh"
FIXTURE="$TEST_DIR/fixtures/dx-benchmark/benchmark.sh"

# shellcheck source=SCRIPTDIR/../run-dx-benchmark.sh
source "$WRAPPER"

SCRATCH=$(mktemp -d "${TMPDIR:-/tmp}/test-dx-benchmark.XXXXXX")
trap 'rm -rf "$SCRATCH"' EXIT

PASSED=0
FAILED_TESTS=0
ok() {
    PASSED=$((PASSED + 1))
    echo "ok   - $1"
}
not_ok() {
    FAILED_TESTS=$((FAILED_TESTS + 1))
    echo "FAIL - $1" >&2
}
check() {
    local description=$1
    shift
    if "$@"; then ok "$description"; else not_ok "$description"; fi
}
contains() { [[ $1 == *"$2"* ]]; }

# --- 1. Median and threshold (warm start target: < 30s) ---------------------

assert_warm_verdict() {
    local expected_median=$1 expected_status=$2
    shift 2
    local median status
    if ! median=$(dx_median "$@"); then
        not_ok "median($*): dx_median failed"
        return 0
    fi
    if dx_below_target "$median" 30; then status=PASS; else status=FAIL; fi
    if [[ $median == "$expected_median" && $status == "$expected_status" ]]; then
        ok "median($*) = $median -> $status"
    else
        not_ok "median($*): expected $expected_median $expected_status, got $median $status"
    fi
}

# One sample above 30s (the failing runs measured 30.95s and 31.01s), median passes.
assert_warm_verdict 29.80 PASS 30.95 29.40 29.80
assert_warm_verdict 29.95 PASS 31.01 29.95 28.70
# Two samples above 30s: the median fails.
assert_warm_verdict 30.95 FAIL 30.95 31.01 29.00
assert_warm_verdict 30.20 FAIL 29.50 31.01 30.20
# Strict comparison: a median equal to the target fails, just below passes.
assert_warm_verdict 30.00 FAIL 30.00 29.00 31.00
assert_warm_verdict 29.99 PASS 29.99 30.00 12.50
# Numeric sort, not lexicographic (lexicographic order would pick 30.95).
assert_warm_verdict 10.25 PASS 9.5 30.95 10.25
# Order independence and duplicates.
assert_warm_verdict 28.10 PASS 45.00 28.10 28.10
assert_warm_verdict 28.10 PASS 28.10 45.00 28.10

assert_rejected() {
    local description=$1
    shift
    if "$@" 2>/dev/null; then not_ok "$description"; else ok "$description"; fi
}
assert_rejected "dx_median rejects 2 values" dx_median 29.00 29.50
assert_rejected "dx_median rejects 4 values" dx_median 29.00 29.50 29.60 29.70
assert_rejected "dx_median rejects a non-number" dx_median 29.00 abc 29.60
assert_rejected "dx_median rejects a comma decimal" dx_median 29.00 29,50 29.60
assert_rejected "dx_median rejects a negative value" dx_median 29.00 -1.00 29.60
assert_rejected "dx_below_target rejects a non-number" dx_below_target abc 30
check "dx_below_target 29.99 < 30" dx_below_target 29.99 30
assert_rejected "dx_below_target 30.00 is not < 30" dx_below_target 30.00 30
assert_rejected "dx_below_target 30.01 is not < 30" dx_below_target 30.01 30

# --- 2. Patch of the current upstream fixture -------------------------------

PATCHED="$SCRATCH/patched-benchmark.sh"
check "patch applies to the benchmark.sh fixture" dx_patch_benchmark "$FIXTURE" "$PATCHED"
check "patched script is valid bash" bash -n "$PATCHED"
patched_text=$(<"$PATCHED")
check "patched script runs the warm start 3 times" contains "$patched_text" 'for WARM_RUN in 1 2 3; do'
check "patched script defines dx_median" contains "$patched_text" 'dx_median ()'
check "patched script compares the median" contains "$patched_text" 'dx_below_target "$RESULT_WARM" "$TARGET_WARM"'
check "patched script keeps TARGET_WARM=30" contains "$patched_text" $'\nTARGET_WARM=30\n'
if contains "$patched_text" "$(dx_expected_warm_block)"; then
    not_ok "patched script no longer contains the single warm start block"
else
    ok "patched script no longer contains the single warm start block"
fi

# Everything outside the warm start block and its table row is unchanged.
section_before_warm() { sed '/^# Warm start benchmark/,$d' "$1"; }
section_api_to_table() { sed -n '/^# First API call benchmark$/,/^echo "| Warm start/p' "$1" | sed '$d'; }
section_after_warm_row() { sed '1,/^echo "| Warm start/d' "$1"; }
same_section() { [[ "$("$1" "$FIXTURE")" == "$("$1" "$PATCHED")" ]]; }
check "cold start section unchanged" same_section section_before_warm
check "first API section unchanged" same_section section_api_to_table
check "results tail unchanged" same_section section_after_warm_row
ends_with_newline() { [[ $(tail -c 1 "$1" | od -An -tx1 | tr -d ' \n') == 0a ]]; }
check "patched copy ends with a newline like upstream" ends_with_newline "$PATCHED"

if [[ -n ${DX_BENCHMARK_UPSTREAM:-} ]]; then
    check "patch applies to DX_BENCHMARK_UPSTREAM" \
        dx_patch_benchmark "$DX_BENCHMARK_UPSTREAM" "$SCRATCH/patched-upstream.sh"
fi

# --- 3. Divergent upstream copies are refused --------------------------------

make_divergent() {
    local name=$1
    shift
    "$@" "$FIXTURE" >"$SCRATCH/$name.sh"
}
make_divergent changed-warm-command \
    sed 's/^docker compose up -d \$SERVICES > /docker compose up -d --wait $SERVICES > /'
make_divergent removed-warm-block awk '/^# Warm start benchmark$/ { skip = 1 } !skip { print } skip && /^fi$/ { skip = 0 }'
make_divergent duplicated-warm-block \
    awk '/^# Warm start benchmark$/ { grab = 1 } { print } grab { block = block $0 "\n" } grab && /^fi$/ { grab = 0; printf "%s", block }'
make_divergent warm-after-first-api awk '
    /^# Warm start benchmark$/ { grab = 1 }
    grab { block = block $0 "\n"; if (/^fi$/) grab = 0; next }
    { print }
    /^# First API call benchmark$/ { api = 1 }
    api && /^fi$/ { api = 0; printf "\n%s", block }'
make_divergent changed-threshold sed 's/^TARGET_WARM=30$/TARGET_WARM=35/'
make_divergent changed-table-row sed 's/^echo "| Warm start |/echo "| Warm |/'
make_divergent missing-first-api-marker sed '/^# First API call benchmark$/d'
cp "$PATCHED" "$SCRATCH/already-patched.sh"

for name in changed-warm-command removed-warm-block duplicated-warm-block warm-after-first-api changed-threshold \
    changed-table-row missing-first-api-marker already-patched; do
    if cmp -s "$FIXTURE" "$SCRATCH/$name.sh"; then
        not_ok "divergent fixture '$name' differs from the fixture"
        continue
    fi
    out="$SCRATCH/$name.out"
    if dx_patch_benchmark "$SCRATCH/$name.sh" "$out" 2>"$SCRATCH/$name.err"; then
        not_ok "divergent fixture '$name' is refused"
    elif [[ -e $out ]]; then
        not_ok "divergent fixture '$name' is refused without writing a patched copy"
    elif ! grep -q 'drifted' "$SCRATCH/$name.err"; then
        not_ok "divergent fixture '$name' is refused with a drift message"
    else
        ok "divergent fixture '$name' is refused ($(head -n 1 "$SCRATCH/$name.err" | sed 's/^run-dx-benchmark: //'))"
    fi
done

# --- 4. Wrapper end to end with stubbed docker, curl and clock ---------------

REAL_PYTHON3=$(command -v python3)
STUBS="$SCRATCH/stubs"
mkdir -p "$STUBS"
cat >"$STUBS/docker" <<'EOF'
#!/usr/bin/env bash
echo "docker $*" >>"$DX_TEST_DOCKER_LOG"
EOF
cat >"$STUBS/curl" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
# benchmark.sh reads the clock with python3; serve scripted timestamps and
# delegate every other python3 call (durations, thresholds) to the real one.
cat >"$STUBS/python3" <<'EOF'
#!/usr/bin/env bash
if [[ ${1:-} == "-c" && ${2:-} == "import time; print(time.time())" ]]; then
    index=$(($(<"$DX_TEST_CLOCK_INDEX") + 1))
    echo "$index" >"$DX_TEST_CLOCK_INDEX"
    value=$(sed -n "${index}p" "$DX_TEST_CLOCK")
    if [[ -z $value ]]; then
        echo "fake clock exhausted" >&2
        exit 1
    fi
    echo "$value"
    exit 0
fi
exec "$DX_TEST_REAL_PYTHON3" "$@"
EOF
chmod +x "$STUBS/docker" "$STUBS/curl" "$STUBS/python3"

# run_wrapper <name> <benchmark.sh source> <clock timestamps...>
# Runs the wrapper as the workflow does; sets RUN_STATUS, RUN_OUT, RUN_DOCKER.
run_wrapper() {
    local name=$1 source_script=$2
    shift 2
    local dir="$SCRATCH/run-$name"
    mkdir -p "$dir/quickstart"
    cp "$source_script" "$dir/quickstart/benchmark.sh"
    printf '%s\n' "$@" >"$dir/clock"
    echo 0 >"$dir/clock-index"
    : >"$dir/docker.log"
    RUN_STATUS=0
    (
        cd "$dir/quickstart"
        env -u GITHUB_ACTIONS PATH="$STUBS:$PATH" \
            DX_TEST_REAL_PYTHON3="$REAL_PYTHON3" \
            DX_TEST_CLOCK="$dir/clock" DX_TEST_CLOCK_INDEX="$dir/clock-index" \
            DX_TEST_DOCKER_LOG="$dir/docker.log" RUNNER_TEMP="$dir" \
            bash "$WRAPPER" . --ci >"$dir/output.txt" 2>"$dir/stderr.txt"
    ) || RUN_STATUS=$?
    RUN_OUT=$(<"$dir/output.txt")
    RUN_DOCKER=$(<"$dir/docker.log")
    RUN_CLOCK_READS=$(<"$dir/clock-index")
    RUN_DIR=$dir
}

# Line number of the first output line containing a literal string (0 if none).
line_of() { grep -nF -- "$2" <<<"$1" | head -n 1 | cut -d: -f1 || true; }

# Clock: cold 60.50s, warm 30.95s / 29.40s / 29.80s, first API 0.12s.
run_wrapper median-passes "$FIXTURE" 1000 1060.50 2000 2030.95 3000 3029.40 4000 4029.80 5000 5000.12
check "median passes: exit status 0" test "$RUN_STATUS" -eq 0
check "median passes: clock read 10 times (cold 2, warm 3x2, API 2)" test "$RUN_CLOCK_READS" -eq 10
check "median passes: raw sample 1 printed" contains "$RUN_OUT" "Running warm start benchmark (run 1/3)... 30.95s"
check "median passes: raw sample 2 printed" contains "$RUN_OUT" "Running warm start benchmark (run 2/3)... 29.40s"
check "median passes: raw sample 3 printed" contains "$RUN_OUT" "Running warm start benchmark (run 3/3)... 29.80s"
check "median passes: median line printed" \
    contains "$RUN_OUT" "Warm start median of 3 runs (30.95s, 29.40s, 29.80s): 29.80s"
check "median passes: table row shows samples, median and PASS" \
    contains "$RUN_OUT" "| Warm start (median of 3: 30.95s, 29.40s, 29.80s) | 29.80s | < 30s | PASS |"
check "median passes: cold start measured once, unchanged target" \
    contains "$RUN_OUT" "| Cold start | 60.50s | < 120s | PASS |"
check "median passes: first API measured once, unchanged target" \
    contains "$RUN_OUT" "| First API | 0.12s | < 0.5s | PASS |"
check "median passes: overall PASS" contains "$RUN_OUT" "All benchmarks passed!"
cold_line=$(line_of "$RUN_OUT" "Running cold start benchmark")
warm1_line=$(line_of "$RUN_OUT" "(run 1/3)")
warm3_line=$(line_of "$RUN_OUT" "(run 3/3)")
api_line=$(line_of "$RUN_OUT" "Running first API call benchmark")
check "median passes: order is cold, warm x3, first API" \
    test "${cold_line:-0}" -gt 0 -a "${cold_line:-0}" -lt "${warm1_line:-0}" \
    -a "${warm1_line:-0}" -lt "${warm3_line:-0}" -a "${warm3_line:-0}" -lt "${api_line:-0}"
expected_docker=$(
    cat <<'EOF'
docker version --format {{.Server.Version}}
docker compose down -v
docker compose up -d --build postgres redis redpanda keycloak control-plane
docker compose down
docker compose up -d postgres redis redpanda keycloak control-plane
docker compose down
docker compose up -d postgres redis redpanda keycloak control-plane
docker compose down
docker compose up -d postgres redis redpanda keycloak control-plane
EOF
)
check "median passes: docker calls are 1 cold build then 3 warm restarts" test "$RUN_DOCKER" = "$expected_docker"
check "median passes: quickstart checkout left untouched" cmp -s "$FIXTURE" "$RUN_DIR/quickstart/benchmark.sh"
check "median passes: temporary patched copy removed" test -z "$(find "$RUN_DIR" -maxdepth 1 -name 'dx-benchmark.*')"

# Clock: warm 31.01s / 30.20s / 29.50s -> median 30.20s fails.
run_wrapper median-fails "$FIXTURE" 1000 1060.50 2000 2031.01 3000 3030.20 4000 4029.50 5000 5000.12
check "median fails: exit status 1" test "$RUN_STATUS" -eq 1
check "median fails: median line printed" \
    contains "$RUN_OUT" "Warm start median of 3 runs (31.01s, 30.20s, 29.50s): 30.20s (FAILED)"
check "median fails: table row shows samples, median and FAIL" \
    contains "$RUN_OUT" "| Warm start (median of 3: 31.01s, 30.20s, 29.50s) | 30.20s | < 30s | FAIL |"
check "median fails: cold start still passes" contains "$RUN_OUT" "| Cold start | 60.50s | < 120s | PASS |"
check "median fails: first API still passes" contains "$RUN_OUT" "| First API | 0.12s | < 0.5s | PASS |"
check "median fails: overall FAIL" contains "$RUN_OUT" "Some benchmarks failed!"

# Clock: warm 30.00s / 29.00s / 31.00s -> median exactly 30.00s fails.
run_wrapper median-equals-target "$FIXTURE" 1000 1060.50 2000 2030.00 3000 3029.00 4000 4031.00 5000 5000.12
check "median = 30.00s: exit status 1" test "$RUN_STATUS" -eq 1
check "median = 30.00s: FAIL" \
    contains "$RUN_OUT" "| Warm start (median of 3: 30.00s, 29.00s, 31.00s) | 30.00s | < 30s | FAIL |"

# Drifted upstream: the wrapper stops before running anything.
run_wrapper drifted "$SCRATCH/changed-warm-command.sh" 1000 1060.50
check "drifted upstream: non-zero exit status" test "$RUN_STATUS" -ne 0
check "drifted upstream: no docker call" test -z "$RUN_DOCKER"
check "drifted upstream: no benchmark output" test -z "$RUN_OUT"
check "drifted upstream: clear error on stderr" grep -q 'warm start block not found' "$RUN_DIR/stderr.txt"

# No benchmark.sh in the quickstart directory.
mkdir -p "$SCRATCH/empty-quickstart"
RUN_STATUS=0
env -u GITHUB_ACTIONS PATH="$STUBS:$PATH" DX_TEST_DOCKER_LOG="$SCRATCH/empty-docker.log" \
    bash "$WRAPPER" "$SCRATCH/empty-quickstart" --ci >/dev/null 2>"$SCRATCH/empty.err" || RUN_STATUS=$?
check "missing benchmark.sh: non-zero exit status" test "$RUN_STATUS" -ne 0
check "missing benchmark.sh: clear error on stderr" grep -q 'benchmark script not found' "$SCRATCH/empty.err"
check "missing benchmark.sh: no docker call" test ! -e "$SCRATCH/empty-docker.log"

echo ""
echo "$PASSED passed, $FAILED_TESTS failed"
((FAILED_TESTS == 0))
