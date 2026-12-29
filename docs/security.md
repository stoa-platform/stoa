---
sidebar_position: 10
title: Security
description: STOA Platform security scanning, SBOM, and compliance policies
---

# Security

[![Security Scan](https://github.com/hlfh/stoa-platform/actions/workflows/security-scan.yml/badge.svg)](https://github.com/hlfh/stoa-platform/actions/workflows/security-scan.yml)

## CI Security Checks

The STOA Platform runs 9 automated security checks on every push to `main`/`develop`, on every PR to `main`, and daily at 06:00 UTC.

| # | Job | Tool | Scope | Fail Criteria |
|---|-----|------|-------|---------------|
| 1 | `verify-signatures` | GitHub commit verification (API) | All commits | Unverified commit (`SIGNED_COMMITS_MODE=warn` turns human commits into a warning); pull request commit without a DCO sign-off, merges excepted |
| 2 | `sast-rust` | Clippy (strict) | stoa-gateway | Any warning or denied lint |
| 3 | `sast-python` | Bandit | control-plane-api | Medium+ severity |
| 4 | `sast-javascript` | ESLint Security | control-plane-ui, portal | Error-level findings |
| 5 | `dependency-scan` | cargo-audit, pip-audit, npm audit | All dependencies | HIGH+ vulnerabilities |
| 6 | `secret-scan` | Gitleaks | Full git history | Any secret detected |
| 7 | `license-compliance` | Trivy SPDX | All packages | Warning on copyleft |
| 8 | `sbom-generation` | Trivy CycloneDX + SPDX | Full repository | N/A (generation only) |
| 9 | `container-scan` | Trivy image | Docker images | HIGH+ vulnerabilities |

## SBOM

Software Bill of Materials (SBOM) is generated automatically on every CI run in two formats:

- **CycloneDX** — machine-readable, integrates with dependency-track and similar tools
- **SPDX** — ISO/IEC 5962:2021 compliant, suitable for license compliance reporting

SBOM artifacts are retained for 90 days and downloadable from the GitHub Actions artifacts tab.

## Policies

### Dependency Management
- All dependencies are audited for known vulnerabilities (HIGH+)
- Python dependencies: `pip-audit`
- Rust dependencies: `cargo-audit`
- JavaScript dependencies: `npm audit`
- Dated dependency reviews are recorded in `scripts/ci/tracked-advisories.json`.
- The Monday Advisory Tracking job checks public advisory and release metadata.
- Fixes, withdrawals and overdue reviews request review through one deduplicated issue.
- The watcher is non-blocking; disabled runs and feed errors appear in its summary.
- Feed errors in three consecutive weekly summaries require review.

### Container Security
- Container images are scanned with Trivy before deployment
- HIGH and CRITICAL vulnerabilities with available fixes block the pipeline

### Secret Detection
- Full git history is scanned with Gitleaks on every push
- Any detected secret blocks the pipeline

### Signed Commits
- Every commit must be verified by GitHub: sign with a GPG or SSH key added to your account
- Every pull request commit, merges excepted, needs a `Signed-off-by` trailer (DCO)
- Release Please commits are recreated with the workflow token, so GitHub signs them (`scripts/ci/sign_release_commits.py`)

## AI Governance

The STOA MCP Gateway provides AI-native API access with built-in security controls:

- **OPA Policy Engine** — fine-grained RBAC for tool access
- **Metering Pipeline** — usage tracking and rate limiting via Kafka
- **Tenant Isolation** — Kubernetes namespace-based isolation via CRDs

## Supply Chain Security

SLSA provenance and Cosign image signing are tracked under [CAB-400](https://github.com/hlfh/stoa-platform/issues) and are not yet implemented.

## Contact

Report security vulnerabilities to [security@gostoa.dev](mailto:security@gostoa.dev).
