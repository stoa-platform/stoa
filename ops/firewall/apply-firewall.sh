#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

#
# Safe preparation-only orchestration wrapper for atomic firewall rule
# deployment with a timed anti-lockout rollback plan (CAB-3127).
#
# This script NEVER opens SSH connections, NEVER modifies live firewall state,
# and NEVER registers jobs with a live system scheduler. It validates arguments,
# prepares the 5-stage deployment/rollback command sequence for human review,
# and writes a local rollback plan artifact.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROLLBACK_LIB="${SCRIPT_DIR}/lib/rollback.sh"

if [[ ! -r "${ROLLBACK_LIB}" ]]; then
  printf 'ERROR: Required library not found: %s\n' "${ROLLBACK_LIB}" >&2
  exit 1
fi

# shellcheck source=ops/firewall/lib/rollback.sh
source "${ROLLBACK_LIB}"

usage() {
  cat <<'EOF'
Usage: apply-firewall.sh [OPTIONS] --role <name> --timeout-rollback <seconds>

Preparation-only wrapper that builds an ordered 5-stage atomic firewall
deployment and anti-lockout rollback plan for human review. No live firewall,
SSH, or scheduler commands are ever executed.

Required options:
  --role <name>                  Target host role (^[a-z0-9][a-z0-9_-]*$, max 64 chars)
  --timeout-rollback <seconds>   Rollback timer in seconds (integer, 10..3600)

Optional flags:
  --dry-run                      Verbose preparation mode: print all 5 stages to stdout
  --rules-file <path>            Path to target nftables rules file
                                 (default: ops/firewall/examples/<role>.nft.example)
  --output-dir <path>            Directory for generated rollback plan artifact
                                 (default: ${TMPDIR:-/tmp}/stoa-firewall-plans)
  --plan-file <path>             Explicit path for rollback plan artifact
                                 (overrides --output-dir filename generation)
  -h, --help                     Show this help message and exit

Exit codes:
  0  Plan prepared and artifact written successfully
  2  Usage error (missing required option, unknown flag, or invalid value)
  3  Rules file error (missing, unreadable, or empty rules file)
  4  Output error (unable to create output directory or write plan artifact)

Example:
  ops/firewall/apply-firewall.sh \
    --dry-run \
    --role gateway \
    --timeout-rollback 120
EOF
}

require_arg_value() {
  local flag="$1"
  local remaining="$2"
  if (( remaining < 2 )); then
    fw_die "${FW_EXIT_USAGE}" "Option ${flag} requires a value"
  fi
}

main() {
  local dry_run="false"
  local role=""
  local timeout_rollback=""
  local rules_file=""
  local output_dir=""
  local plan_file=""

  if (( $# == 0 )); then
    fw_err "No arguments provided. Use --help for usage."
    exit "${FW_EXIT_USAGE}"
  fi

  while (( $# > 0 )); do
    case "$1" in
      --dry-run)
        dry_run="true"
        shift
        ;;
      --role)
        require_arg_value "$1" "$#"
        role="$2"
        shift 2
        ;;
      --role=*)
        role="${1#*=}"
        shift
        ;;
      --timeout-rollback)
        require_arg_value "$1" "$#"
        timeout_rollback="$2"
        shift 2
        ;;
      --timeout-rollback=*)
        timeout_rollback="${1#*=}"
        shift
        ;;
      --rules-file)
        require_arg_value "$1" "$#"
        rules_file="$2"
        shift 2
        ;;
      --rules-file=*)
        rules_file="${1#*=}"
        shift
        ;;
      --output-dir)
        require_arg_value "$1" "$#"
        output_dir="$2"
        shift 2
        ;;
      --output-dir=*)
        output_dir="${1#*=}"
        shift
        ;;
      --plan-file)
        require_arg_value "$1" "$#"
        plan_file="$2"
        shift 2
        ;;
      --plan-file=*)
        plan_file="${1#*=}"
        shift
        ;;
      -h|--help)
        usage
        exit "${FW_EXIT_OK}"
        ;;
      -*)
        fw_die "${FW_EXIT_USAGE}" "Unknown option: $1 (use --help for usage)"
        ;;
      *)
        fw_die "${FW_EXIT_USAGE}" "Unexpected positional argument: $1 (use --help for usage)"
        ;;
    esac
  done

  fw_validate_role "${role}" || exit "${FW_EXIT_USAGE}"
  fw_validate_timeout "${timeout_rollback}" || exit "${FW_EXIT_USAGE}"

  local timeout_sec
  timeout_sec=$((10#${timeout_rollback}))

  if [[ -z "${rules_file}" ]]; then
    rules_file="${SCRIPT_DIR}/examples/${role}.nft.example"
  fi
  fw_validate_rules_file "${rules_file}" || exit "${FW_EXIT_RULES}"

  local timestamp
  timestamp="$(date -u '+%Y%m%dT%H%M%SZ')"

  if [[ -z "${plan_file}" ]]; then
    if [[ -z "${output_dir}" ]]; then
      local tmp_base="${TMPDIR:-/tmp}"
      tmp_base="${tmp_base%/}"
      output_dir="${tmp_base}/stoa-firewall-plans"
    fi
    plan_file="${output_dir}/rollback-plan-${role}-${timestamp}.log"
  fi

  local mode="prepare-only"
  if [[ "${dry_run}" == "true" ]]; then
    mode="dry-run"
  fi

  local rules_sha256
  rules_sha256="$(fw_rules_sha256 "${rules_file}")"

  local plan_content
  plan_content="$(fw_render_plan \
    "${role}" \
    "${timeout_sec}" \
    "${mode}" \
    "${timestamp}" \
    "${rules_file}" \
    "${rules_sha256}" \
    "${plan_file}")"

  fw_write_plan_artifact "${plan_file}" "${plan_content}" || exit "${FW_EXIT_OUTPUT}"

  if [[ "${dry_run}" == "true" ]]; then
    printf '%s\n' "${plan_content}"
  else
    printf 'Preparation-only mode: live firewall, SSH, and scheduler execution is disabled.\n'
    printf 'Prepared 5-stage deployment and rollback plan for role=%s (timeout=%ss).\n' \
      "${role}" "${timeout_sec}"
    printf 'Plan artifact written to: %s\n' "${plan_file}"
    printf 'Re-run with --dry-run to print all 5 stages to stdout for review.\n'
  fi

  exit "${FW_EXIT_OK}"
}

main "$@"
