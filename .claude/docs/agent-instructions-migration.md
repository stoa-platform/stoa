# Agent instruction migration

The checkout baseline is `4445e049`. The two root files already pointed to the contributor guide after `45133815` (#3199). The first two tables cover the checkout baseline. The final table traces the older root sections named in CAB-2651 to their current counterparts.

## Root entry points at the checkout baseline

| Before | After |
| --- | --- |
| Root `AGENTS.md` contributor guide pointer | [Root AGENTS.md](../../AGENTS.md) retains the [contributor guide](../../CONTRIBUTING.md) link. |
| Root `CLAUDE.md` contributor guide pointer | [Root CLAUDE.md](../../CLAUDE.md) imports [root AGENTS.md](../../AGENTS.md), which retains the pointer. |

## Component sections at the checkout baseline

Each component `CLAUDE.md` imports the adjacent `AGENTS.md`. “Rules” is the English rendering of the former component rules heading.

| Before | After |
| --- | --- |
| `charts/stoa-platform/CLAUDE.md` · Helm Chart — stoa-platform | [AGENTS.md](../../charts/stoa-platform/AGENTS.md) |
| `charts/stoa-platform/CLAUDE.md` · Overview | [Overview](../../charts/stoa-platform/AGENTS.md#overview) |
| `charts/stoa-platform/CLAUDE.md` · Chart Info | [Chart Info](../../charts/stoa-platform/AGENTS.md#chart-info) |
| `charts/stoa-platform/CLAUDE.md` · Templates | [Templates](../../charts/stoa-platform/AGENTS.md#templates) |
| `charts/stoa-platform/CLAUDE.md` · Values Structure | [Values Structure](../../charts/stoa-platform/AGENTS.md#values-structure) |
| `charts/stoa-platform/CLAUDE.md` · Values Overrides | [Values Overrides](../../charts/stoa-platform/AGENTS.md#values-overrides) |
| `charts/stoa-platform/CLAUDE.md` · Commands | [Commands](../../charts/stoa-platform/AGENTS.md#commands) |
| `charts/stoa-platform/CLAUDE.md` · Release Workflow | [Release Workflow](../../charts/stoa-platform/AGENTS.md#release-workflow) |
| `charts/stoa-platform/CLAUDE.md` · Dependencies | [Dependencies](../../charts/stoa-platform/AGENTS.md#dependencies) |
| `charts/stoa-platform/CLAUDE.md` · Rules | [Rules](../../charts/stoa-platform/AGENTS.md#rules) |
| `cli/CLAUDE.md` · STOA CLI | [AGENTS.md](../../cli/AGENTS.md) |
| `cli/CLAUDE.md` · Overview | [Overview](legacy-python-cli.md#overview) |
| `cli/CLAUDE.md` · Tech Stack | [Tech Stack](legacy-python-cli.md#tech-stack) |
| `cli/CLAUDE.md` · Commands | [Commands](legacy-python-cli.md#commands) |
| `cli/CLAUDE.md` · Directory Structure | [Directory Structure](legacy-python-cli.md#directory-structure) |
| `cli/CLAUDE.md` · Development | [Development](legacy-python-cli.md#development) |
| `cli/CLAUDE.md` · Dependencies | [Dependencies](legacy-python-cli.md#dependencies) |
| `cli/CLAUDE.md` · Rules | [Rules](../../cli/AGENTS.md#rules) and [historical Python code style](legacy-python-cli.md#code-style) |
| `control-plane-api/CLAUDE.md` · Control Plane API | [AGENTS.md](../../control-plane-api/AGENTS.md) |
| `control-plane-api/CLAUDE.md` · Overview | [Overview](../../control-plane-api/AGENTS.md#overview) |
| `control-plane-api/CLAUDE.md` · Tech Stack | [Tech Stack](../../control-plane-api/AGENTS.md#tech-stack) |
| `control-plane-api/CLAUDE.md` · Directory Structure | [Directory Structure](../../control-plane-api/AGENTS.md#directory-structure) |
| `control-plane-api/CLAUDE.md` · Development | [Development](../../control-plane-api/AGENTS.md#development) |
| `control-plane-api/CLAUDE.md` · Local Test Setup | [Local Test Setup](../../control-plane-api/AGENTS.md#local-test-setup) |
| `control-plane-api/CLAUDE.md` · Migrations | [Migrations](../../control-plane-api/AGENTS.md#migrations) |
| `control-plane-api/CLAUDE.md` · Key Patterns | [Key Patterns](../../control-plane-api/AGENTS.md#key-patterns) |
| `control-plane-api/CLAUDE.md` · Dependencies | [Dependencies](../../control-plane-api/AGENTS.md#dependencies) |
| `control-plane-api/CLAUDE.md` · Code Style | [Code Style](../../control-plane-api/AGENTS.md#code-style) |
| `control-plane-api/CLAUDE.md` · Rules | [Rules](../../control-plane-api/AGENTS.md#rules) |
| `control-plane-api/CLAUDE.md` · BASE_DOMAIN — derived URLs recompute on Settings instantiation | [BASE_DOMAIN — derived URLs recompute on Settings instantiation](control-plane-api-settings.md#base_domain--derived-urls-recompute-on-settings-instantiation) |
| `control-plane-api/CLAUDE.md` · ENVIRONMENT — fail-closed alias map (Phase 3-A) | [ENVIRONMENT — fail-closed alias map (Phase 3-A)](control-plane-api-settings.md#environment--fail-closed-alias-map-phase-3-a) |
| `control-plane-api/CLAUDE.md` · OpenSearch — audit endpoint vs docs/embedding endpoint | [OpenSearch — audit endpoint vs docs/embedding endpoint](control-plane-api-settings.md#opensearch--audit-endpoint-vs-docsembedding-endpoint) |
| `control-plane-api/CLAUDE.md` · STOA_API_SNAPSHOT_* — error-snapshot config (renamed from STOA_SNAPSHOTS_*) | [STOA_API_SNAPSHOT_* — error-snapshot config (renamed from STOA_SNAPSHOTS_*)](control-plane-api-settings.md#stoa_api_snapshot_--error-snapshot-config-renamed-from-stoa_snapshots_) |
| `control-plane-ui/CLAUDE.md` · Console UI (Control Plane) | [AGENTS.md](../../control-plane-ui/AGENTS.md) |
| `control-plane-ui/CLAUDE.md` · Overview | [Overview](../../control-plane-ui/AGENTS.md#overview) |
| `control-plane-ui/CLAUDE.md` · Tech Stack | [Tech Stack](../../control-plane-ui/AGENTS.md#tech-stack) |
| `control-plane-ui/CLAUDE.md` · Directory Structure | [Directory Structure](../../control-plane-ui/AGENTS.md#directory-structure) |
| `control-plane-ui/CLAUDE.md` · Development | [Development](../../control-plane-ui/AGENTS.md#development) |
| `control-plane-ui/CLAUDE.md` · Key Patterns | [Key Patterns](../../control-plane-ui/AGENTS.md#key-patterns) |
| `control-plane-ui/CLAUDE.md` · Dependencies | [Dependencies](../../control-plane-ui/AGENTS.md#dependencies) |
| `control-plane-ui/CLAUDE.md` · OIDC Client | [OIDC Client](../../control-plane-ui/AGENTS.md#oidc-client) |
| `control-plane-ui/CLAUDE.md` · Rules | [Rules](../../control-plane-ui/AGENTS.md#rules) |
| `e2e/CLAUDE.md` · E2E Tests | [AGENTS.md](../../e2e/AGENTS.md) |
| `e2e/CLAUDE.md` · Overview | [Overview](../../e2e/AGENTS.md#overview) |
| `e2e/CLAUDE.md` · Tech Stack | [Tech Stack](../../e2e/AGENTS.md#tech-stack) |
| `e2e/CLAUDE.md` · Test Projects | [Test Projects](../../e2e/AGENTS.md#test-projects) |
| `e2e/CLAUDE.md` · Personas (Ready Player One theme) | [Personas (Ready Player One theme)](../../e2e/AGENTS.md#personas-ready-player-one-theme) |
| `e2e/CLAUDE.md` · Commands | [Commands](../../e2e/AGENTS.md#commands) |
| `e2e/CLAUDE.md` · Dependencies | [Dependencies](../../e2e/AGENTS.md#dependencies) |
| `e2e/CLAUDE.md` · Rules | [Rules](../../e2e/AGENTS.md#rules) |
| `portal/CLAUDE.md` · Developer Portal | [AGENTS.md](../../portal/AGENTS.md) |
| `portal/CLAUDE.md` · Overview | [Overview](../../portal/AGENTS.md#overview) |
| `portal/CLAUDE.md` · Tech Stack | [Tech Stack](../../portal/AGENTS.md#tech-stack) |
| `portal/CLAUDE.md` · Directory Structure | [Directory Structure](../../portal/AGENTS.md#directory-structure) |
| `portal/CLAUDE.md` · Development | [Development](../../portal/AGENTS.md#development) |
| `portal/CLAUDE.md` · Differences from Console UI | [Differences from Console UI](../../portal/AGENTS.md#differences-from-console-ui) |
| `portal/CLAUDE.md` · Dependencies | [Dependencies](../../portal/AGENTS.md#dependencies) |
| `portal/CLAUDE.md` · OIDC Client | [OIDC Client](../../portal/AGENTS.md#oidc-client) |
| `portal/CLAUDE.md` · Rules | [Rules](../../portal/AGENTS.md#rules) |
| `stoa-gateway/CLAUDE.md` · STOA Gateway (Rust) | [AGENTS.md](../../stoa-gateway/AGENTS.md) |
| `stoa-gateway/CLAUDE.md` · Overview | [Overview](../../stoa-gateway/AGENTS.md#overview) |
| `stoa-gateway/CLAUDE.md` · Status: Work In Progress (Phase 12) | [Capabilities](../../stoa-gateway/AGENTS.md#capabilities) |
| `stoa-gateway/CLAUDE.md` · Tech Stack | [Tech Stack](../../stoa-gateway/AGENTS.md#tech-stack) |
| `stoa-gateway/CLAUDE.md` · Directory Structure | [Directory Structure](../../stoa-gateway/AGENTS.md#directory-structure) |
| `stoa-gateway/CLAUDE.md` · Feature Flags (ADR-041 Phase 3) | [Feature Flags (ADR-041 Phase 3)](../../stoa-gateway/AGENTS.md#feature-flags-adr-041-phase-3) |
| `stoa-gateway/CLAUDE.md` · Development | [Development](../../stoa-gateway/AGENTS.md#development) |
| `stoa-gateway/CLAUDE.md` · Dependencies | [Dependencies](../../stoa-gateway/AGENTS.md#dependencies) |
| `stoa-gateway/CLAUDE.md` · Rules | [Rules](../../stoa-gateway/AGENTS.md#rules) |

The previous Python CLI examples and its Python formatting rule are in the [historical CLI reference](legacy-python-cli.md). Runtime and component facts use the current manifests and architecture docs. The Console's inherited guidance specifies a 100-warning ratchet. The existing [package script](../../control-plane-ui/package.json) runs ESLint with a 110-warning limit.

## Root sections before the public repository refresh

Source: the parent of `45133815`. Current counterparts reflect the contributor policy and repository layout on the checkout baseline. These rows trace the November 12 ticket's historical starting point.

| Before | Current counterpart |
| --- | --- |
| Root `AGENTS.md` · title and introduction | [Root AGENTS.md](../../AGENTS.md) is the shared source. |
| Root `AGENTS.md` · Contract | [Root AGENTS.md](../../AGENTS.md) and the component pairs document the shared rules and on-demand references. |
| Root `AGENTS.md` · Language | [Documentation](../../AGENTS.md#documentation) and [Language](../../CONTRIBUTING.md#language). |
| Root `AGENTS.md` · Architecture (quick reference) | [Architecture and components](../../AGENTS.md#architecture-and-components). |
| Root `AGENTS.md` · Agent-facing API doctrine | [UAC and agent-facing APIs](../../AGENTS.md#uac-and-agent-facing-apis). |
| Root `AGENTS.md` · Historical note | [Architecture and components](../../AGENTS.md#architecture-and-components) records the retired Python gateway. |
| Root `CLAUDE.md` · title | [Root AGENTS.md](../../AGENTS.md) and [root CLAUDE.md](../../CLAUDE.md). |
| Root `CLAUDE.md` · Project | [STOA Platform](../../AGENTS.md). |
| Root `CLAUDE.md` · UAC / Agent Contract Doctrine | [UAC and agent-facing APIs](../../AGENTS.md#uac-and-agent-facing-apis) and the [UAC guide](uac-llm-ready.md). |
| Root `CLAUDE.md` · Architecture | [Architecture and components](../../AGENTS.md#architecture-and-components) and the [architecture diagram](../../docs/platform.md#architecture). |
| Root `CLAUDE.md` · Components | [Architecture and components](../../AGENTS.md#architecture-and-components) and [gateway modes](../../docs/architecture/gateway-deployment-modes.md). |
| Root `CLAUDE.md` · RBAC Roles | [RBAC roles](../../AGENTS.md#rbac-roles), linked to the implementation. |
| Root `CLAUDE.md` · Runtime Versions | [Architecture and components](../../AGENTS.md#architecture-and-components), checked against current CI and manifests. |
| Root `CLAUDE.md` · Session Workflow | [Workflow](../../AGENTS.md#workflow) and [Git and merge](../../AGENTS.md#git-and-merge). |
| Root `CLAUDE.md` · AI Factory | [Claude Code](../../CLAUDE.md#claude-code) and [AI Factory](ai-factory.md). |
| Root `CLAUDE.md` · Subagents (`.claude/agents/`) | [Claude Code](../../CLAUDE.md#claude-code) and [subagent definitions](../agents/). |
| Root `CLAUDE.md` · MCP Integrations (Claude.ai Native) | [MCP integrations](mcp-integrations.md), linked from [Claude Code](../../CLAUDE.md#claude-code). |
| Root `CLAUDE.md` · When to read `.claude/docs/` | [Root AGENTS.md](../../AGENTS.md) describes on-demand use. |
| Root `CLAUDE.md` · Skills (`.claude/skills/`) | [Skills](../skills/), linked from [Claude Code](../../CLAUDE.md#claude-code). |
| Root `CLAUDE.md` · Slash Commands (`.claude/commands/`) | [Commands](../commands/), linked from [Claude Code](../../CLAUDE.md#claude-code). |
| Root `CLAUDE.md` · Agent Teams (experimental) | [Agent Teams setup](ai-factory.md#pattern-4-agent-teams-opt-in-experimental). |
| Root `CLAUDE.md` · Parallel Sessions (git worktrees) | [Phase ownership](phase-ownership.md) and the [AI Factory delegation patterns](ai-factory.md#delegation-patterns). The parent revision records the local shell aliases. |
| Root `CLAUDE.md` · Context Compiler (mandatory) | [Workflow](../../AGENTS.md#workflow), the [impact analysis protocol](../../docs/IMPACT-ANALYSIS-PROTOCOL.md), and the [Context Compiler guide](../../docs/CONTEXT-COMPILER.md). |
| Root `CLAUDE.md` · CI Integration | The [Context Compiler automated flow](../../docs/CONTEXT-COMPILER.md#automated-flow) records which jobs were retired. |
| Root `CLAUDE.md` · Manual usage | [Context Compiler guide](../../docs/CONTEXT-COMPILER.md), [scripts](../../docs/scripts/) and the [impact database](../../docs/internal/stoa-impact.db). |
| Root `CLAUDE.md` · Rules | [Root AGENTS.md](../../AGENTS.md) has the shared rule summaries and topic links. |
| Root `CLAUDE.md` · Workflow & Sessions | [Workflow](../../AGENTS.md#workflow), [workflow essentials](workflow-essentials.md#session-end-state-lint-mandatory-before-session-end) and [Claude Code context management](../../CLAUDE.md#claude-code). |
| Root `CLAUDE.md` · Quality & CI | [Quality and CI](../../AGENTS.md#quality-and-ci), [CI quality gates](ci-quality-gates.md), [testing standards](testing-standards.md) and [Git safeguards](git-workflow.md#what-claude-never-does). |
| Root `CLAUDE.md` · Rewrite vs Patch (context rot mitigation) | [Rewrite vs Patch](../../CLAUDE.md#rewrite-vs-patch) and the [rewrite protocol](rewrite-vs-patch.md). |
| Root `CLAUDE.md` · Git & Merge | [Git and merge](../../AGENTS.md#git-and-merge), [Git workflow](git-workflow.md) and the [E2E audit standard](e2e-audit.md). The audit moved to a private archive in `812505ad` (#3198). |
| Root `CLAUDE.md` · Council & MEGA | [Workflow](../../AGENTS.md#workflow), [Council S3](council-s3.md), [MEGA close gate](mega-verification.md) and the [plan registry](../../docs/internal/plans/README.md). |
| Root `CLAUDE.md` · Security | [Security](../../AGENTS.md#security), [infrastructure protection](security-foundation.md) and [secrets management](secrets-management.md). |
| Root `CLAUDE.md` · Documentation | [Documentation](../../AGENTS.md#documentation) and [documentation strategy](documentation.md). |
| Root `CLAUDE.md` · Tooling | [Workflow](../../AGENTS.md#workflow) for CLI-first, [AI Factory](ai-factory.md) for Linear state changes and [Claude Code](../../CLAUDE.md#claude-code) for Context7. |
| Root `CLAUDE.md` · Phase Ownership (multi-instance) | [Workflow](../../AGENTS.md#workflow) and [phase ownership](phase-ownership.md). |
| Root `CLAUDE.md` · Repos | [Related public repositories](../../docs/platform.md#related-repositories). The parent revision records the old inventory. |
