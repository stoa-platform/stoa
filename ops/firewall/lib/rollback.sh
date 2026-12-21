# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

# shellcheck shell=bash
#
# Helper library for firewall deployment plan preparation and anti-lockout
# rollback orchestration (CAB-3127).
#
# Preparation-only: functions in this library only validate inputs, render
# commands for human review, and write local plan artifacts. They never
# execute firewall, SSH, or system scheduler commands.

readonly FW_EXIT_OK=0
readonly FW_EXIT_USAGE=2
readonly FW_EXIT_RULES=3
readonly FW_EXIT_OUTPUT=4

readonly FW_ROLE_PATTERN='^[a-z0-9][a-z0-9_-]*$'
readonly FW_ROLE_MAX_LEN=64
readonly FW_TIMEOUT_MIN=10
readonly FW_TIMEOUT_MAX=3600

readonly FW_REMOTE_BACKUP_DIR='/var/backups/stoa-firewall'

fw_err() {
  local message="$1"
  printf 'ERROR: %s\n' "${message}" >&2
}

fw_die() {
  local code="$1"
  local message="$2"
  fw_err "${message}"
  exit "${code}"
}

fw_shell_quote() {
  local value="$1" sq="'\\''"
  printf "'%s'" "${value//\'/${sq}}"
}

fw_validate_role() {
  local role="$1"

  if [[ -z "${role}" ]]; then
    fw_err "Missing required option: --role <name>"
    return "${FW_EXIT_USAGE}"
  fi

  if (( ${#role} > FW_ROLE_MAX_LEN )); then
    fw_err "Invalid --role '${role}': maximum length is ${FW_ROLE_MAX_LEN} characters"
    return "${FW_EXIT_USAGE}"
  fi

  if [[ ! "${role}" =~ ${FW_ROLE_PATTERN} ]]; then
    fw_err "Invalid --role '${role}': must match ${FW_ROLE_PATTERN}"
    return "${FW_EXIT_USAGE}"
  fi

  return "${FW_EXIT_OK}"
}

fw_validate_timeout() {
  local raw_timeout="$1"

  if [[ -z "${raw_timeout}" ]]; then
    fw_err "Missing required option: --timeout-rollback <seconds>"
    return "${FW_EXIT_USAGE}"
  fi

  if [[ ! "${raw_timeout}" =~ ^[0-9]+$ ]]; then
    fw_err "Invalid --timeout-rollback '${raw_timeout}': must be a positive integer (${FW_TIMEOUT_MIN}..${FW_TIMEOUT_MAX} seconds)"
    return "${FW_EXIT_USAGE}"
  fi

  local digits="${raw_timeout#"${raw_timeout%%[!0]*}"}"
  if (( ${#digits} > ${#FW_TIMEOUT_MAX} )); then
    fw_err "Invalid --timeout-rollback '${raw_timeout}': must be between ${FW_TIMEOUT_MIN} and ${FW_TIMEOUT_MAX} seconds"
    return "${FW_EXIT_USAGE}"
  fi

  local timeout_sec
  timeout_sec=$((10#${raw_timeout}))

  if (( timeout_sec < FW_TIMEOUT_MIN || timeout_sec > FW_TIMEOUT_MAX )); then
    fw_err "Invalid --timeout-rollback '${raw_timeout}': must be between ${FW_TIMEOUT_MIN} and ${FW_TIMEOUT_MAX} seconds"
    return "${FW_EXIT_USAGE}"
  fi

  return "${FW_EXIT_OK}"
}

fw_validate_rules_file() {
  local rules_file="$1"

  if [[ -z "${rules_file}" ]]; then
    fw_err "Rules file path must not be empty"
    return "${FW_EXIT_RULES}"
  fi

  if [[ "${rules_file}" == *$'\n'* || "${rules_file}" == *$'\r'* ]]; then
    fw_err "Rules file path must not contain newline characters"
    return "${FW_EXIT_RULES}"
  fi

  if [[ ! -e "${rules_file}" ]]; then
    fw_err "Rules file not found: ${rules_file}"
    return "${FW_EXIT_RULES}"
  fi

  if [[ ! -f "${rules_file}" ]]; then
    fw_err "Rules path is not a regular file: ${rules_file}"
    return "${FW_EXIT_RULES}"
  fi

  if [[ ! -r "${rules_file}" ]]; then
    fw_err "Rules file is not readable: ${rules_file}"
    return "${FW_EXIT_RULES}"
  fi

  if [[ ! -s "${rules_file}" ]]; then
    fw_err "Rules file is empty: ${rules_file}"
    return "${FW_EXIT_RULES}"
  fi

  return "${FW_EXIT_OK}"
}

fw_rules_sha256() {
  local rules_file="$1"
  local digest=""

  if command -v sha256sum >/dev/null 2>&1; then
    digest="$(sha256sum "${rules_file}" 2>/dev/null | awk '{print $1}')" || digest=""
  elif command -v shasum >/dev/null 2>&1; then
    digest="$(shasum -a 256 "${rules_file}" 2>/dev/null | awk '{print $1}')" || digest=""
  fi

  if [[ -n "${digest}" ]]; then
    printf '%s' "${digest}"
  else
    printf 'unavailable'
  fi
}

fw_backup_path() {
  local role="$1"
  local timestamp="$2"
  printf '%s/%s-%s.nft' "${FW_REMOTE_BACKUP_DIR}" "${role}" "${timestamp}"
}

fw_rollback_unit() {
  local role="$1"
  local timestamp="$2"
  printf 'stoa-firewall-rollback-%s-%s' "${role}" "${timestamp}"
}

fw_prepare_stage1_backup() {
  local backup_path="$1"
  local quoted_dir quoted_backup
  quoted_dir="$(fw_shell_quote "${FW_REMOTE_BACKUP_DIR}")"
  quoted_backup="$(fw_shell_quote "${backup_path}")"

  printf 'install -d -m 0700 %s\n' "${quoted_dir}"
  printf '{ printf '\''flush ruleset\\n'\''; nft list ruleset; } > %s\n' "${quoted_backup}"
  printf 'chmod 0600 %s\n' "${quoted_backup}"
}

fw_prepare_stage2_apply() {
  local rules_file="$1"
  local quoted_rules
  quoted_rules="$(fw_shell_quote "${rules_file}")"

  printf 'nft -c -f %s\n' "${quoted_rules}"
  printf 'nft -f %s\n' "${quoted_rules}"
}

fw_prepare_stage3_schedule_rollback() {
  local unit_name="$1"
  local timeout_sec="$2"
  local backup_path="$3"
  local quoted_unit quoted_backup
  quoted_unit="$(fw_shell_quote "${unit_name}")"
  quoted_backup="$(fw_shell_quote "${backup_path}")"

  printf 'systemd-run --unit=%s --on-active=%ss --timer-property=AccuracySec=1s -- /usr/sbin/nft -f %s\n' \
    "${quoted_unit}" "${timeout_sec}" "${quoted_backup}"
}

fw_prepare_stage4_validate() {
  local role="$1"
  local quoted_role
  quoted_role="$(fw_shell_quote "${role}")"

  printf 'nft list ruleset >/dev/null\n'
  printf 'ss -tln\n'
  printf 'printf '\''[validate] role=%s connectivity and ruleset health check passed\\n'\'' %s\n' \
    '%s' "${quoted_role}"
}

fw_prepare_stage5_cancel_rollback() {
  local unit_name="$1"
  local quoted_timer quoted_service
  quoted_timer="$(fw_shell_quote "${unit_name}.timer")"
  quoted_service="$(fw_shell_quote "${unit_name}.service")"

  printf 'systemctl stop %s\n' "${quoted_timer}"
  printf 'systemctl reset-failed %s %s\n' "${quoted_service}" "${quoted_timer}"
}

fw_render_plan() {
  local role="$1"
  local timeout_sec="$2"
  local mode="$3"
  local timestamp="$4"
  local rules_file="$5"
  local rules_sha256="$6"
  local plan_file="$7"

  local backup_path unit_name quoted_backup quoted_timer
  backup_path="$(fw_backup_path "${role}" "${timestamp}")"
  unit_name="$(fw_rollback_unit "${role}" "${timestamp}")"
  quoted_backup="$(fw_shell_quote "${backup_path}")"
  quoted_timer="$(fw_shell_quote "${unit_name}.timer")"

  cat <<EOF
================================================================================
STOA Firewall Deployment & Anti-Lockout Rollback Plan (Preparation-Only)
================================================================================
role:             ${role}
timeout_rollback: ${timeout_sec}s
mode:             ${mode}
timestamp_utc:    ${timestamp}
rules_file:       ${rules_file}
rules_sha256:     ${rules_sha256}
backup_target:    ${backup_path}
rollback_unit:    ${unit_name}
plan_artifact:    ${plan_file}
execution_policy: local preparation only (no SSH, no live nft, no live scheduler)

--------------------------------------------------------------------------------
Stage 1: Backup (save current ruleset)
--------------------------------------------------------------------------------
EOF
  fw_prepare_stage1_backup "${backup_path}" | sed 's/^/  /'

  cat <<EOF

--------------------------------------------------------------------------------
Stage 2: Apply (atomic apply of target ruleset)
--------------------------------------------------------------------------------
EOF
  fw_prepare_stage2_apply "${rules_file}" | sed 's/^/  /'

  cat <<EOF

--------------------------------------------------------------------------------
Stage 3: Schedule rollback (schedule timed rollback using --timeout-rollback)
--------------------------------------------------------------------------------
EOF
  fw_prepare_stage3_schedule_rollback "${unit_name}" "${timeout_sec}" "${backup_path}" | sed 's/^/  /'

  cat <<EOF

--------------------------------------------------------------------------------
Stage 4: Validate (verify connectivity and ruleset health)
--------------------------------------------------------------------------------
EOF
  fw_prepare_stage4_validate "${role}" | sed 's/^/  /'

  cat <<EOF

--------------------------------------------------------------------------------
Stage 5: Cancel rollback (cancel scheduled rollback upon successful validation)
--------------------------------------------------------------------------------
EOF
  fw_prepare_stage5_cancel_rollback "${unit_name}" | sed 's/^/  /'

  cat <<EOF

================================================================================
Rollback Restoration Instructions
================================================================================
Automatic rollback:
  If Stage 5 is not executed within ${timeout_sec} seconds after Stage 3, the
  transient timer ${unit_name}.timer will trigger and atomically restore the
  saved ruleset from ${backup_path}.

Manual immediate restoration:
  nft -f ${quoted_backup}

Inspect pending rollback timer:
  systemctl status ${quoted_timer}

Cancel rollback timer after manual recovery:
  systemctl stop ${quoted_timer}
================================================================================
EOF
}

fw_write_plan_artifact() {
  local plan_file="$1"
  local plan_content="$2"

  if [[ -z "${plan_file}" ]]; then
    fw_err "Plan artifact path must not be empty"
    return "${FW_EXIT_OUTPUT}"
  fi

  if [[ -d "${plan_file}" ]]; then
    fw_err "Plan artifact path is a directory, not a file: ${plan_file}"
    return "${FW_EXIT_OUTPUT}"
  fi

  local parent_dir
  parent_dir="$(dirname -- "${plan_file}")"

  if [[ -e "${parent_dir}" && ! -d "${parent_dir}" ]]; then
    fw_err "Output directory path exists and is not a directory: ${parent_dir}"
    return "${FW_EXIT_OUTPUT}"
  fi

  if ! mkdir -p -- "${parent_dir}" 2>/dev/null; then
    fw_err "Failed to create output directory: ${parent_dir}"
    return "${FW_EXIT_OUTPUT}"
  fi

  if ! printf '%s\n' "${plan_content}" > "${plan_file}" 2>/dev/null; then
    fw_err "Failed to write rollback plan artifact: ${plan_file}"
    return "${FW_EXIT_OUTPUT}"
  fi

  return "${FW_EXIT_OK}"
}
