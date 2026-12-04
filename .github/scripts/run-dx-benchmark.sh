#!/usr/bin/env bash
# Run the stoa-quickstart DX benchmark with a warm start measured 3 times.
#
# Usage: run-dx-benchmark.sh <quickstart-dir> [benchmark.sh args...]
#
# <quickstart-dir> must be a stoa-quickstart git checkout at exactly
# DX_QUICKSTART_SHA (below). Any other commit, or a HEAD that cannot be read,
# is refused before anything is patched or run. The DX Benchmark workflow
# checks out the same commit; keep both in sync.
#
# benchmark.sh lives in stoa-platform/stoa-quickstart and measures the warm
# start once. On shared runners that single sample is noisy, so this wrapper
# patches a temporary copy of the script (the checkout is left untouched):
#   - the warm start block runs 3 times, each run measured as upstream does;
#   - the median of the 3 samples is compared to the unchanged upstream
#     threshold (TARGET_WARM=30, strict "<") and drives PASS/FAIL;
#   - the 3 raw samples and the median are printed and shown in the results
#     table.
# Cold start and First API are untouched (one measurement each, same order).
#
# Output streams:
#   - stdout carries metric lines only: the cold, warm (x3) and first API
#     measurement lines, the warm start median line, the results table and
#     the overall PASS/FAIL verdict. Lines are kept by allow-list
#     (dx_is_metric_line); anything else is dropped from stdout. The workflow
#     sends only stdout to the job summary and the artifact.
#   - stderr carries the full benchmark output (machine profile, progress,
#     docker compose ps/logs printed by upstream dump_diagnostics, errors)
#     plus the wrapper's own messages. In CI it only reaches the step log.
#
# If upstream benchmark.sh no longer contains the exact blocks expected below,
# the wrapper fails before running anything instead of silently falling back
# to a single warm start sample. Update the expected blocks here when the
# upstream script changes.
#
# Sourcing this file defines the helpers without running the benchmark
# (used by .github/scripts/tests/test-run-dx-benchmark.sh).

set -euo pipefail

# stoa-quickstart commit the benchmark runs from. TEMPORARY pin: head of
# stoa-quickstart#9 (not merged yet, 2026-12-04); replace with the merge
# commit SHA of that PR before this PR is marked ready. Must match the `ref:`
# of the "Checkout quickstart benchmark" step in .github/workflows/benchmark.yml.
readonly DX_QUICKSTART_SHA=c95dc0c1328d5bc565e1070d5fad47ce410b03b9

# Median of exactly 3 non-negative decimal values: sort, take the middle one.
# The value is printed unchanged (no reformatting).
dx_median() {
    local re='^[0-9]+([.][0-9]+)?$'
    local value
    if (($# != 3)); then
        echo "dx_median: expected 3 values, got $#" >&2
        return 2
    fi
    for value in "$@"; do
        if ! [[ $value =~ $re ]]; then
            echo "dx_median: not a duration in seconds: '$value'" >&2
            return 2
        fi
    done
    printf '%s\n' "$@" | LC_ALL=C sort -n | sed -n '2p'
}

# Succeeds when value < target (strict, same as upstream check_target):
# a value equal to the target fails.
dx_below_target() {
    local re='^[0-9]+([.][0-9]+)?$'
    if (($# != 2)) || ! [[ $1 =~ $re ]] || ! [[ $2 =~ $re ]]; then
        echo "dx_below_target: expected <value> <target>, got: $*" >&2
        return 2
    fi
    LC_ALL=C awk -v value="$1" -v target="$2" 'BEGIN { exit !((value + 0) < (target + 0)) }'
}

# --- Pinned upstream checkout -----------------------------------------------

# Succeeds only when the git checkout in <dir> has HEAD at DX_QUICKSTART_SHA
# (full 40-character comparison). There is no bypass.
dx_check_quickstart_sha() {
    local dir=$1
    local re='^[0-9a-f]{40}$'
    local head=""
    head=$(git -C "$dir" rev-parse --verify --quiet 'HEAD^{commit}') || head=""
    if ! [[ $head =~ $re ]]; then
        echo "run-dx-benchmark: cannot read a full commit SHA from the stoa-quickstart checkout; expected $DX_QUICKSTART_SHA" >&2
        return 1
    fi
    if [[ $head != "$DX_QUICKSTART_SHA" ]]; then
        echo "run-dx-benchmark: stoa-quickstart checkout is at $head, expected the pinned $DX_QUICKSTART_SHA" >&2
        return 1
    fi
}

# --- Expected upstream text (stoa-quickstart benchmark.sh) -----------------

dx_expected_warm_block() {
    cat <<'EOF'
# Warm start benchmark
echo -n "Running warm start benchmark... "
docker compose down > /dev/null 2>&1
START=$(get_time)
docker compose up -d $SERVICES > /dev/null 2>&1
wait_for_health
END=$(get_time)
RESULT_WARM=$(calc_duration "$START" "$END")
if check_target "$RESULT_WARM" "$TARGET_WARM"; then
    STATUS_WARM="PASS"
    echo -e "${GREEN}${RESULT_WARM}s${RESET}"
else
    STATUS_WARM="FAIL"
    FAILED=1
    echo -e "${RED}${RESULT_WARM}s (FAILED)${RESET}"
fi
EOF
}

dx_expected_warm_row() {
    cat <<'EOF'
echo "| Warm start | ${RESULT_WARM}s | < ${TARGET_WARM}s | ${STATUS_WARM} |"
EOF
}

# --- Replacement text -------------------------------------------------------

# Same per-run steps as the upstream block, repeated 3 times.
dx_warm_runs_block() {
    cat <<'EOF'
WARM_SAMPLES=""
for WARM_RUN in 1 2 3; do
    echo -n "Running warm start benchmark (run ${WARM_RUN}/3)... "
    docker compose down > /dev/null 2>&1
    START=$(get_time)
    docker compose up -d $SERVICES > /dev/null 2>&1
    wait_for_health
    END=$(get_time)
    WARM_SAMPLE=$(calc_duration "$START" "$END")
    WARM_SAMPLES="${WARM_SAMPLES:+${WARM_SAMPLES} }${WARM_SAMPLE}"
    echo "${WARM_SAMPLE}s"
done
RESULT_WARM=$(dx_median $WARM_SAMPLES)
WARM_SAMPLES_DISPLAY="${WARM_SAMPLES// /s, }s"
echo -n "Warm start median of 3 runs (${WARM_SAMPLES_DISPLAY}): "
if dx_below_target "$RESULT_WARM" "$TARGET_WARM"; then
    STATUS_WARM="PASS"
    echo -e "${GREEN}${RESULT_WARM}s${RESET}"
else
    STATUS_WARM="FAIL"
    FAILED=1
    echo -e "${RED}${RESULT_WARM}s (FAILED)${RESET}"
fi
EOF
}

dx_replacement_warm_block() {
    echo "# Warm start benchmark: median of 3 runs (patched by stoa .github/scripts/run-dx-benchmark.sh)"
    declare -f dx_median dx_below_target
    dx_warm_runs_block
}

dx_replacement_warm_row() {
    cat <<'EOF'
echo "| Warm start (median of 3: ${WARM_SAMPLES_DISPLAY}) | ${RESULT_WARM}s | < ${TARGET_WARM}s | ${STATUS_WARM} |"
EOF
}

# --- Patch ------------------------------------------------------------------

dx_drift() {
    echo "run-dx-benchmark: upstream benchmark.sh drifted: $1" >&2
    echo "run-dx-benchmark: refusing to run a single warm start sample; update .github/scripts/run-dx-benchmark.sh" >&2
}

# Count occurrences of a needle made of whole lines ("\n<lines>\n") in a
# haystack. Two back-to-back occurrences share the newline between them, so
# that newline is put back before searching for the next one.
dx_count() {
    local haystack=$1 needle=$2 count=0
    while [[ $haystack == *"$needle"* ]]; do
        haystack=$'\n'${haystack#*"$needle"}
        count=$((count + 1))
    done
    echo "$count"
}

# Patch <src> into <dst>. Writes nothing and returns 1 on drift.
# Errors are handled explicitly: callers may run this under `if`, where
# `set -e` does not apply inside the function.
dx_patch_benchmark() {
    local src=$1 dst=$2
    local nl=$'\n'
    local content warm_old warm_new row_old row_new before after

    if [[ ! -f $src ]]; then
        echo "run-dx-benchmark: benchmark script not found: $src" >&2
        return 1
    fi
    # Surround the text with newlines so every needle matches whole lines.
    content="${nl}$(<"$src")${nl}"

    warm_old="${nl}$(dx_expected_warm_block)${nl}"
    warm_new="${nl}$(dx_replacement_warm_block)${nl}"
    row_old="${nl}$(dx_expected_warm_row)${nl}"
    row_new="${nl}$(dx_replacement_warm_row)${nl}"

    case $(dx_count "$content" "${nl}TARGET_WARM=30${nl}") in
        1) ;;
        *) dx_drift "expected exactly one 'TARGET_WARM=30' line (warm start threshold < 30s)"; return 1 ;;
    esac
    case $(dx_count "$content" "$warm_old") in
        1) ;;
        0) dx_drift "warm start block not found"; return 1 ;;
        *) dx_drift "warm start block found more than once"; return 1 ;;
    esac
    case $(dx_count "$content" "$row_old") in
        1) ;;
        *) dx_drift "expected exactly one warm start row in the results table"; return 1 ;;
    esac

    # Keep the global order: cold start, warm start, first API call.
    # The needle consumed the newlines around the block; add them back for
    # these line-anchored checks only.
    before=${content%%"$warm_old"*}
    after=${content#*"$warm_old"}
    if [[ "${before}${nl}" != *"${nl}# Cold start benchmark${nl}"* ]]; then
        dx_drift "cold start benchmark no longer runs before the warm start"
        return 1
    fi
    if [[ "${nl}${after}" != *"${nl}# First API call benchmark${nl}"* ]]; then
        dx_drift "first API call benchmark no longer runs after the warm start"
        return 1
    fi
    if [[ "${nl}${after}" != *"$row_old"* ]]; then
        dx_drift "results table no longer follows the warm start block"
        return 1
    fi

    content="${before}${warm_new}${after}"
    before=${content%%"$row_old"*}
    after=${content#*"$row_old"}
    content="${before}${row_new}${after}"

    # Drop the leading newline added above; the trailing one ends the file.
    printf '%s' "${content#"$nl"}" >"$dst"
}

# --- Metrics-only output ----------------------------------------------------

dx_is_verdict_line() {
    [[ $1 == "All benchmarks passed!" || $1 == "Some benchmarks failed!" ]]
}

# Allow-list of the metric lines printed by the patched benchmark.sh (colors
# already stripped). Each pattern matches a whole line made of fixed labels,
# durations and PASS/FAIL only, so a kept line cannot carry free text.
dx_is_metric_line() {
    local d='[0-9]+([.][0-9]+)?s'
    local failed='( [(]FAILED[)])?'
    local timeout='health check timed out after [0-9]+s'
    local re
    if dx_is_verdict_line "$1"; then
        return 0
    fi
    for re in \
        "^Running cold start benchmark[.]{3} (${d}${failed}|${timeout})\$" \
        "^Running warm start benchmark [(]run [1-3]/3[)][.]{3} (${d}|${timeout})\$" \
        "^Warm start median of 3 runs [(]${d}, ${d}, ${d}[)]: ${d}${failed}\$" \
        "^Running first API call benchmark[.]{3} ${d}${failed}\$" \
        '^## Benchmark Results$' \
        '^[|] Metric [|] Result [|] Target [|] Status [|]$' \
        '^[|]--------[|]--------[|]--------[|]--------[|]$' \
        "^[|] (Cold start|Warm start [(]median of 3: ${d}, ${d}, ${d}[)]|First API) [|] ${d} [|] < ${d} [|] (PASS|FAIL) [|]\$"; do
        if [[ $1 =~ $re ]]; then
            return 0
        fi
    done
    return 1
}

# Read the benchmark output on stdin. Every line is copied unchanged to
# stderr; only metric lines (dx_is_metric_line) are written to stdout. Blank
# lines between kept lines are kept (at most one in a row) so the results
# table stays a separate markdown block. When no verdict was seen, a final
# line says so instead of leaving a silently partial summary.
dx_filter_metrics() {
    local sgr=$'\e''[[][0-9;]*m'
    local line plain kept=0 pending_blank=0 verdict=0
    while IFS= read -r line || [[ -n $line ]]; do
        printf '%s\n' "$line" >&2
        plain=$line
        while [[ $plain =~ $sgr ]]; do
            plain=${plain/"${BASH_REMATCH[0]}"/}
        done
        if [[ -z $plain ]]; then
            if ((kept)); then pending_blank=1; fi
            continue
        fi
        if ! dx_is_metric_line "$plain"; then
            continue
        fi
        if ((pending_blank)); then printf '\n'; fi
        printf '%s\n' "$plain"
        kept=1
        pending_blank=0
        if dx_is_verdict_line "$plain"; then verdict=1; fi
    done
    if ((verdict == 0)); then
        if ((kept)); then printf '\n'; fi
        echo "No overall verdict: benchmark.sh stopped early. The full output is in the step log (stderr)."
    fi
}

# --- Entry point ------------------------------------------------------------

dx_main() {
    if (($# < 1)); then
        echo "usage: run-dx-benchmark.sh <quickstart-dir> [benchmark.sh args...]" >&2
        return 2
    fi
    local quickstart_dir=$1
    shift

    if ! dx_check_quickstart_sha "$quickstart_dir"; then
        if [[ ${GITHUB_ACTIONS:-} == "true" ]]; then
            echo "::error title=DX benchmark wrapper::stoa-quickstart checkout is not at the pinned commit $DX_QUICKSTART_SHA; see the step log" >&2
        fi
        return 1
    fi

    local work_dir patched status=0
    work_dir=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/dx-benchmark.XXXXXX")
    # shellcheck disable=SC2064 # expand work_dir now
    trap "rm -rf '$work_dir'" EXIT
    patched="$work_dir/benchmark.sh"

    if ! dx_patch_benchmark "$quickstart_dir/benchmark.sh" "$patched"; then
        if [[ ${GITHUB_ACTIONS:-} == "true" ]]; then
            echo "::error title=DX benchmark wrapper::could not patch upstream benchmark.sh for a 3-run warm start; see the step log" >&2
        fi
        return 1
    fi

    # benchmark.sh drives docker compose from the current directory.
    # Its stdout and stderr both go through the filter: full text to stderr,
    # metric lines to stdout. With pipefail the status is benchmark.sh's
    # unless the filter itself fails.
    cd "$quickstart_dir"
    bash "$patched" "$@" 2>&1 | dx_filter_metrics || status=$?
    return "$status"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    dx_main "$@"
fi
