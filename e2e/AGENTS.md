# E2E Tests

## Overview
Playwright + BDD end-to-end tests with Gherkin feature files. Covers Portal, Console, Gateway, and TTFTC (Time to First Tool Call) scenarios.

## Tech Stack
- Playwright and playwright-bdd (versions in [package.json](package.json)), TypeScript
- Gherkin `.feature` files as source of truth

## Test Projects

| Project | Base URL | Auth | Tests |
|---------|----------|------|-------|
| auth-setup | — | Keycloak login | fixtures/auth.setup.ts |
| portal-chromium | STOA_PORTAL_URL | parzival state | features/portal-* |
| console-chromium | STOA_CONSOLE_URL | parzival state | features/console-* |
| gateway | STOA_GATEWAY_URL | API keys | features/gateway-* |
| ttftc | STOA_PORTAL_URL | fresh (alex) | features/alex-ttftc |

## Personas (Ready Player One theme)

| Persona | Tenant | Role | Default App |
|---------|--------|------|-------------|
| parzival | high-five | tenant-admin | console |
| art3mis | high-five | devops | portal |
| aech | high-five | viewer | portal |
| sorrento | ioi | tenant-admin | console |
| i-r0k | ioi | viewer | portal |
| anorak | * (all) | cpi-admin | console |
| alex | oasis | viewer | portal |

## Commands
```bash
npm run test:e2e       # Full suite
npm run test:smoke     # @smoke only
npm run test:critical  # @critical only
npm run test:portal    # @portal only
npm run test:console   # @console only
npm run test:gateway   # @gateway only
npm run test:demo      # @demo only
```

## Dependencies
- **Depends on**: All running services (Portal, Console, API, Gateway, Keycloak)
- See the [E2E skill](../.claude/skills/e2e-test.md) for detailed patterns and step definitions

## Rules

See the [E2E audit standard](../.claude/docs/e2e-audit.md) and [testing standards](../.claude/docs/testing-standards.md).

- Archive evidence after every run in a private `<date>-<topic>/` directory outside the public repository. Include `README.md`, `report/index.html` and `results.json`. A session without its archive is incomplete.
- Fix blockers so tests run without skips.
- Use real data. Every dashboard value must come from an action in a previous phase.
- Treat screenshots as assertions. Use `fullPage: true` and name them `trace-<app>-<page>.png`.
- In Phase D, query the API and assert that counts match the actions from previous phases.
- Keep runs idempotent without cleanup. Use timestamps in names and handle HTTP 409.
- Tag regression scenarios covering fixes with `@regression` (see [Regression Guard](../.github/workflows/regression-guard.yml)).
- Update Playwright scenarios for feature and fix tickets in the same PR.
- Use `data-testid` values of the form `<section>-<element>[-<variant>]`. The `-count`, `-timestamp` and `-duration` suffixes are masked automatically.
- Use the axe-core `critical` threshold (WCAG 2.1 AA). Add new Console pages to `CONSOLE_PAGES`.
- Keep visual regression goldens in `e2e/golden/` and regenerate them with Docker. See the [accessibility and visual regression rules](../.claude/docs/testing-standards.md#accessibility--visual-regression-rule).
