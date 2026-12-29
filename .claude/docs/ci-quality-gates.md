<!-- Chargé à la demande par skills/commands. Jamais auto-chargé. -->

---
description: CI quality gates — exact thresholds per component. Consult BEFORE committing.
globs: ".github/**,*-ci.yml"
---

# CI Quality Gates

## Pre-Push Local Gate (Gate 1)

The pre-push hook (`pre-push-quality-gate.sh`) runs **automatically on `git push`**. It detects changed components and runs their quality checks locally in ~60s. If any check fails, the push is blocked. This prevents creating PRs with lint/format/compile errors.

| Component | Checks | ~Duration |
|-----------|--------|-----------|
| Python (api) | ruff + black | ~2s |
| TypeScript (console) | eslint + prettier + tsc + axe-core | ~18s |
| TypeScript (portal) | eslint + prettier + tsc | ~8s |
| Rust (gateway) | cargo fmt + clippy (strict) | ~30s |
| E2E | axe-core (10 Console pages) | ~10s |
| Docs-only | skip | 0s |

The hook checks the checkout that the command pushes (`cd`, `git -C`, linked worktrees). It blocks when it cannot tell which commit is sent, for example `git commit ... && git push`: run the push alone, as `git -C /absolute/path push -u origin HEAD`.

Kill switch: `DISABLE_PRE_PUSH_GATE=1`. Emergency bypass: `SKIP_QUALITY_GATE=1` in push command.

## Full Deployment Lifecycle (Gate 2 — CI)

A change is NOT done until ArgoCD has synced the new image. The complete lifecycle:

```
1. PR created          → CI (lint, test, coverage) + security-scan.yml
2. CI Green            → 3 required checks pass (License Compliance, SBOM Generation, Verify Signed Commits)
3. Merge to main       → CI re-runs on main + Docker build + GHCR push
4. CI Green on main    → dispatch image-updated event to stoa-infra
5. stoa-infra          → updates Helm chart values with new image tag
6. ArgoCD auto-sync    → deploys new image (selfHeal + prune enabled)
7. CD Green            → smoke-test (health endpoint checks) + notify
8. Pod updated         → verify: ArgoCD Synced + Healthy
```

### What runs when

| Event | CI | Docker | GitOps Dispatch | Smoke Test |
|-------|-----|--------|----------------|------------|
| PR to main | Yes | No | No | No |
| Push to main (merge) | Yes | Yes | Yes | Yes |
| workflow_dispatch | Yes | Yes | Yes | Yes |

### Pipeline per component

| Component | Pipeline on merge | Deploy method |
|-----------|-------------------|---------------|
| control-plane-api | ci → integration → docker → gitops-deploy | ArgoCD (stoa-infra dispatch) |
| control-plane-ui | ci → docker → gitops-deploy | ArgoCD (stoa-infra dispatch) |
| portal | ci → docker → gitops-deploy | ArgoCD (stoa-infra dispatch) |
| stoa-gateway | ci → docker → gitops-deploy | ArgoCD (stoa-infra dispatch) |

### Path triggers

Each workflow only triggers on its own component paths:
- `control-plane-api/**`, `control-plane-ui/**` + `shared/**`, `portal/**` + `shared/**`, `stoa-gateway/**`
- `e2e-a11y-gate.yml` triggers on `control-plane-ui/**`, `portal/**`, `e2e/smoke-mock/**`, `e2e/fixtures/axe-helper*`
- `e2e-visual-regression.yml` triggers on `control-plane-ui/**`, `portal/**`, `e2e/visual/**`, `e2e/golden/**`
- `e2e-cross-validation.yml` triggers daily 07:00 UTC + manual (self-hosted, `continue-on-error: true`)
- `required-checks.yml` + `security-scan.yml` run on **ALL** PRs (no path filter)
- Docs-only changes (`*.md`, `.claude/**`) trigger these but NOT component CI

### Required checks (branch protection)

3 required checks from `required-checks.yml` (lightweight, no concurrency group):
1. **License Compliance** — Trivy SPDX scan
2. **SBOM Generation** — CycloneDX + SPDX
3. **Verify Signed Commits** — signature check

1 required check from `regression-guard.yml`:
4. **Regression Test Guard** — blocks `fix()` PRs without regression tests (bypass: `skip-regression` label)

> `security-scan.yml` runs the heavy jobs (SAST, dependency audit, secrets, container scan) in parallel but is NOT required for merge.

### Post-merge verification

After merge, verify the full pipeline completed:
```bash
# Check CI + deploy status on main
gh run list --branch main --limit 5

# Verify ArgoCD sync status (all apps managed by ArgoCD)
KUBECONFIG=~/.kube/config-stoa-ovh kubectl get applications -n argocd \
  -o custom-columns='NAME:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status'

# Verify pod is running new image
KUBECONFIG=~/.kube/config-stoa-ovh kubectl get pods -n stoa-system -o wide
KUBECONFIG=~/.kube/config-stoa-ovh kubectl describe deployment/<name> -n stoa-system | grep Image
```

### Component → CD verification map

| Component | CI Workflow | ArgoCD App | Deploy Method | AWX? |
|-----------|-----------|------------|---------------|------|
| control-plane-api | `control-plane-api-ci` | `control-plane-api` | GitOps (stoa-infra → ArgoCD) | No |
| control-plane-ui | `control-plane-ui-ci` | `control-plane-ui` | GitOps (stoa-infra → ArgoCD) | No |
| portal | `stoa-portal-ci` | `stoa-portal` | GitOps (stoa-infra → ArgoCD) | No |
| stoa-gateway | `stoa-gateway-ci` | `stoa-gateway` | GitOps (stoa-infra → ArgoCD) | No |
| keycloak | N/A | N/A | AWX job template | Yes |
| apigateway (wM) | N/A | N/A | AWX job template | Yes |

#### AWX verification (when applicable)
```bash
# Check AWX job status (keycloak, apigateway changes)
kubectl exec -n stoa-system deploy/awx-web -- awx-manage list_instances
# Or via AWX API:
curl -s -u admin:$AWX_PASS https://awx.gostoa.dev/api/v2/jobs/?order_by=-finished&page_size=3
```

#### Known ArgoCD issues to watch for
| Symptom | Cause | Quick fix |
|---------|-------|-----------|
| `OutOfSync` + `spec.selector: immutable` | Helm chart selector != live deployment | Delete deployment, let ArgoCD recreate |
| `Degraded` + ingress conflict | Two apps claim same host | Disable ingress on the wrong app |
| `OutOfSync` + Kyverno blocked | Missing `privileged: false` | Add to values.yaml securityContext |
| `Unknown` + Healthy | App source unreachable or auto-sync off | Check repo access, manual sync |

## Python Thresholds

| Component | Coverage | Line Length | Ruff Rules | Notes |
|-----------|----------|-------------|------------|-------|
| control-plane-api | **70%** | 120 | E,W,F,I,B,C4,UP,ARG,SIM,S,DTZ,LOG,RUF | `--ignore tests/test_opensearch.py` for integration |

Historical: the retired `mcp-gateway` Python service had its own coverage gate (≥40%) with a simpler ruleset; those thresholds no longer apply.

Pre-push commands:
```bash
# control-plane-api
cd control-plane-api && pytest tests/ --cov=src --cov-fail-under=70 --ignore=tests/test_opensearch.py -q
```

## TypeScript Thresholds

| Component | ESLint max-warnings | Prettier | Build | Notes |
|-----------|-------------------|----------|-------|-------|
| control-plane-ui | **100** | blocking | `tsc -p tsconfig.app.json` | `tsconfig.app.json` excludes `**/*.test.ts(x)` |
| portal | **0** | blocking | `tsc -p tsconfig.app.json` | jsx-a11y plugin active |

Pre-push commands:
```bash
# control-plane-ui
cd control-plane-ui && npm run lint && npm run format:check && npx tsc -p tsconfig.app.json --noEmit

# portal
cd portal && npm run lint && npm run format:check && npx tsc -p tsconfig.app.json --noEmit
```

## Rust Thresholds

Zero tolerance — any warning = CI failure.

```bash
cd stoa-gateway
RUSTFLAGS=-Dwarnings cargo clippy --all-targets --all-features -- -D warnings
cargo fmt --check
cargo test --all-features
```

SAST clippy (security-scan.yml) — stricter:
```bash
cargo clippy --all-targets --all-features -- \
  -W warnings \
  -D clippy::todo \
  -D clippy::unimplemented \
  -D clippy::dbg_macro \
  -W clippy::unwrap_used \
  -W clippy::expect_used \
  -W clippy::panic
```

## Regression Guard (regression-guard.yml) — REQUIRED CHECK

Runs on all PRs. Detects `fix()` PRs (via title prefix or body keywords) and **blocks merge** if no regression test is present.

| Detection | Source |
|-----------|--------|
| Title prefix `fix(` or `hotfix(` | PR title |
| Keywords: regression, bug fix, fixes #, fixes CAB-, root cause | PR body |

| Test pattern | Language |
|--------------|----------|
| `test_regression_*` files | Python |
| `regression/*.test.ts(x)` files | TypeScript |
| `fn regression_*` functions in `.rs` diff | Rust |
| `@regression` tag in `.feature` diff | E2E (Playwright BDD) |

**Mode**: **Blocking** (required check, exit 1 on missing regression test).

**Bypasses**:
- `skip-regression` label on PR — for documented hotfixes where regression test is impractical
- Docs-only fix PRs (only `.md`, `.yml`, `.yaml`, `.json`, `.toml`, `.claude/`, `.github/` changed) — auto-pass
- Non-fix PRs (`feat()`, `chore()`, `refactor()`, etc.) — auto-pass

## Docker Build

| Setting | Value |
|---------|-------|
| Platform | `linux/amd64` (K3s Hetzner target) |
| Monorepo context | `control-plane-ui`, `portal` (for `shared/` deps) |
| Registry | Host: `ghcr.io`; namespace: `stoa-platform` |

## Security Pipeline (security-scan.yml)

| Tool | Scope | Blocking? |
|------|-------|-----------|
| Gitleaks | Entire repo, `.gitleaks.toml` config | Yes |
| Bandit | control-plane-api, MEDIUM+ severity+confidence | Yes |
| ESLint security plugin | control-plane-ui, portal (7 rules) | 2 critical rules blocking (`detect-eval-with-expression`, `detect-unsafe-regex`) |
| Clippy SAST | stoa-gateway (strict rules above) | Yes (`-D` rules) |
| Trivy | Container images: fixable CRITICAL/HIGH and any CRITICAL | Yes; unfixed HIGH is SARIF-only |
| Cargo audit | stoa-gateway, all advisories | Yes |
| pip-audit | control-plane-api, all advisories except the documented CVE-2024-23342 exception | Yes |
| npm audit | control-plane-ui and portal, production dependencies, HIGH+ | Yes |

### Container vulnerability policy

Container Scan blocks on fixable CRITICAL/HIGH and on any CRITICAL finding.
Unfixed HIGH findings remain visible in GitHub Security (SARIF) only.

| Gate | Severity | Upstream fix | Effect |
|------|----------|--------------|--------|
| Blocking | CRITICAL,HIGH | Available | Fail (`ignore-unfixed: true`, `exit-code: 1`) |
| Blocking | CRITICAL | With or without | Fail (`ignore-unfixed: false`, `exit-code: 1`) |
| Reporting | HIGH | Unavailable | GitHub Security (SARIF) only |

SARIF includes CRITICAL/HIGH with or without a fix (`exit-code: 0`), and its
upload is best effort. Both failure gates run independently after earlier
failures unless cancelled. Neither the scan job nor either failure gate uses
`continue-on-error`. A missing Dockerfile fails the job. Dependency Scan remains
blocking. The SARIF and CRITICAL invocations set `TRIVY_IGNOREFILE=/dev/null`,
so repository ignore files cannot suppress findings in reports or in the
CRITICAL gate. The fixable HIGH+ gate reads a file generated for each run under
`runner.temp` from `REPORT_ONLY` in `.github/scripts/security-scan-changes.py`:
vulnerability IDs per scan target, all expiring on `REPORT_ONLY_UNTIL`
(2026-12-31). The list is empty since Keycloak 26.8.3 fixed Guava (CVE-2026-102554, CAB-3048).
The repository `.trivyignore`, VEX documents, and whole-image exceptions are
never used. A target with `blocking: false` keeps the HIGH gate green through its
exit code, so it never turns the job or "Scan results" red.

## GitOps Deploy Pipeline

All components use GitOps for deployment. CI dispatches image updates to stoa-infra,
ArgoCD auto-syncs the change to the cluster:
```
ci → docker → gitops-deploy (dispatch to stoa-infra) → ArgoCD sync → smoke-test
```

Workflow: `reusable-gitops-deploy.yml` — dispatches `image-updated` event to `PotoMitan/stoa-infra`.
Requires: `STOA_INFRA_DISPATCH_TOKEN` secret (PAT with repo scope).

ArgoCD apps (OVH prod): `control-plane-api`, `control-plane-ui`, `stoa-portal`, `stoa-gateway`.
All have `automated.selfHeal: true` + `automated.prune: true`.
Source: `stoa-infra` Helm charts (`charts/<component>/values.yaml`).

## CI Health Policy

**CI noise = P0.** A red `main` branch blocks ALL new feature work across all instances.

| Priority | Action | Who |
|----------|--------|-----|
| P0 | Red `main` — fix immediately | Any instance, `/ci-fix` skill |
| P1 | Flaky test — stabilize or quarantine | Same instance that introduced it |
| P2 | Non-required check failing | Track in memory.md "CI Known Issues" |

**Rule**: No instance may start a new feature ticket while `main` CI is red. Fix first, then resume.

## Common CI Failure Patterns

| Pattern | Cause | Fix |
|---------|-------|-----|
| `eslint: too many warnings (N > max)` | New warnings added | Fix warnings or raise max (ratchet only) |
| `coverage below threshold` | New code untested | Add tests or lower threshold (justified) |
| `clippy::xxx` warning | Rust lint violation | Fix the clippy issue, never suppress |
| `prettier: formatting mismatch` | Unstaged format changes | `npm run format` and commit |
| `tsc: Cannot find module` in Docker | Test imports outside build context | Ensure `tsconfig.app.json` excludes test files |
| `bddgen: missing step definitions` | Feature file without steps | Add `@wip` tag and `tags: 'not @wip'` |
| `bandit: MEDIUM severity` | Security pattern detected | Fix or add `# nosec` with justification |
| `gitleaks: secret detected` | Hardcoded secret or false positive | Remove secret or update `.gitleaks.toml` allowlist |
| `CrashLoopBackOff` after deploy | envsubst, missing env var, bad config | Check `kubectl logs --previous`, verify env vars |
| `Kyverno: blocked` | Missing `privileged: false` explicit | Add full securityContext (see k8s-deploy.md) |

## Pre-Commit Checklist by Component

### Python (control-plane-api)
```bash
ruff check . && black --check . && pytest tests/ --cov=src --cov-fail-under=<threshold> -q
```

### TypeScript (control-plane-ui / portal)
```bash
npm run lint && npm run format:check && npx tsc -p tsconfig.app.json --noEmit && npm run test -- --run
```

### Rust (stoa-gateway)
```bash
cargo fmt --check && RUSTFLAGS=-Dwarnings cargo clippy --all-targets --all-features -- -D warnings && cargo test --all-features
```
