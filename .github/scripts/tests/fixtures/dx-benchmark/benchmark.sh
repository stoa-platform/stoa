#!/usr/bin/env bash
# STOA Platform - OSS Killer DX Benchmark
# Usage: ./benchmark.sh [--ci]
#
# Targets (OSS Killer Standard):
#   Cold start: < 120s
#   Warm start: < 30s
#   First API:  < 0.5s

set -euo pipefail

# Configuration
TARGET_COLD=120
TARGET_WARM=30
TARGET_API=0.5
SERVICES="postgres redis redpanda keycloak control-plane"
HEALTH_TIMEOUT_SECONDS=${HEALTH_TIMEOUT_SECONDS:-180}

# Colors (disabled in CI)
if [[ "${CI:-}" == "true" ]] || [[ "${1:-}" == "--ci" ]]; then
    GREEN="" RED="" RESET="" BOLD=""
else
    GREEN="\033[0;32m" RED="\033[0;31m" RESET="\033[0m" BOLD="\033[1m"
fi

# Cross-platform helpers
get_cpu() {
    if [[ "$(uname)" == "Darwin" ]]; then
        sysctl -n machdep.cpu.brand_string 2>/dev/null || echo "Unknown"
    else
        grep -m1 'model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2 | xargs || echo "Unknown"
    fi
}

get_ram() {
    if [[ "$(uname)" == "Darwin" ]]; then
        echo "$(($(sysctl -n hw.memsize) / 1024 / 1024 / 1024)) GB"
    else
        free -h 2>/dev/null | awk '/Mem:/{print $2}' || echo "Unknown"
    fi
}

get_time() {
    python3 -c 'import time; print(time.time())'
}

calc_duration() {
    python3 -c "print(f'{$2 - $1:.2f}')"
}

check_target() {
    local value=$1 target=$2
    python3 -c "exit(0 if $value < $target else 1)"
}

status_icon() {
    if check_target "$1" "$2"; then
        echo -e "${GREEN}PASS${RESET}"
    else
        echo -e "${RED}FAIL${RESET}"
    fi
}

dump_diagnostics() {
    echo ""
    echo "## Docker diagnostics"
    docker compose ps || true
    docker compose logs --tail=120 $SERVICES || true
}

wait_for_health() {
    local deadline=$((SECONDS + HEALTH_TIMEOUT_SECONDS))
    until curl -sf "${FIXTURE_BASE_URL:-}/health" > /dev/null 2>&1; do
        if (( SECONDS >= deadline )); then
            echo "health check timed out after ${HEALTH_TIMEOUT_SECONDS}s"
            dump_diagnostics
            return 1
        fi
        sleep 0.5
    done
}

# Header
echo -e "${BOLD}STOA Platform - OSS Killer DX Benchmark${RESET}"
echo "========================================"
echo ""

# Machine profile
echo "## Machine Profile"
echo ""
echo "| Property | Value |"
echo "|----------|-------|"
echo "| Date | $(date -Iseconds) |"
echo "| OS | $(uname -s) $(uname -r) |"
echo "| CPU | $(get_cpu) |"
echo "| RAM | $(get_ram) |"
echo "| Docker | $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo 'N/A') |"
echo ""

# Clean slate
echo "Preparing environment..."
docker compose down -v > /dev/null 2>&1 || true

# Results storage (bash 3.2 compatible)
RESULT_COLD=""
RESULT_WARM=""
RESULT_API=""
STATUS_COLD=""
STATUS_WARM=""
STATUS_API=""
FAILED=0

# Cold start benchmark
echo -n "Running cold start benchmark... "
START=$(get_time)
docker compose up -d --build $SERVICES > /dev/null 2>&1
wait_for_health
END=$(get_time)
RESULT_COLD=$(calc_duration "$START" "$END")
if check_target "$RESULT_COLD" "$TARGET_COLD"; then
    STATUS_COLD="PASS"
    echo -e "${GREEN}${RESULT_COLD}s${RESET}"
else
    STATUS_COLD="FAIL"
    FAILED=1
    echo -e "${RED}${RESULT_COLD}s (FAILED)${RESET}"
fi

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

# First API call benchmark
echo -n "Running first API call benchmark... "
START=$(get_time)
curl -sf "${FIXTURE_BASE_URL:-}/" > /dev/null
END=$(get_time)
RESULT_API=$(calc_duration "$START" "$END")
if check_target "$RESULT_API" "$TARGET_API"; then
    STATUS_API="PASS"
    echo -e "${GREEN}${RESULT_API}s${RESET}"
else
    STATUS_API="FAIL"
    FAILED=1
    echo -e "${RED}${RESULT_API}s (FAILED)${RESET}"
fi

# Results table
echo ""
echo "## Benchmark Results"
echo ""
echo "| Metric | Result | Target | Status |"
echo "|--------|--------|--------|--------|"
echo "| Cold start | ${RESULT_COLD}s | < ${TARGET_COLD}s | ${STATUS_COLD} |"
echo "| Warm start | ${RESULT_WARM}s | < ${TARGET_WARM}s | ${STATUS_WARM} |"
echo "| First API | ${RESULT_API}s | < ${TARGET_API}s | ${STATUS_API} |"
echo ""

# Summary
if [[ $FAILED -eq 0 ]]; then
    echo -e "${GREEN}${BOLD}All benchmarks passed!${RESET}"
    exit 0
else
    echo -e "${RED}${BOLD}Some benchmarks failed!${RESET}"
    exit 1
fi
