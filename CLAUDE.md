@AGENTS.md

## Claude Code

- [Subagents](.claude/agents/), [skills](.claude/skills/) and [slash commands](.claude/commands/) live under `.claude/`. See the [AI Factory guide](.claude/docs/ai-factory.md) for delegation, agent teams and session patterns.
- Consult [MCP integrations](.claude/docs/mcp-integrations.md) for the Claude.ai connectors. Check [Context7](.claude/docs/context7-usage.md) before assuming how a library API works.
- Consult the [cost model](.claude/docs/cost-model.md) for model selection and token budgets.
- Use `/clear` between MEGAs. Follow the [session lifecycle context thresholds](.claude/docs/session-lifecycle.md#step-3--context-budget) for delegation, `/compact` and session wrap-up.

### Rewrite vs Patch

- After two consecutive `Edit` failures on the same file, switch to a full `Write` or delegate to a subagent.
- Use `Write` from the start when the estimated diff exceeds 30% of the file. After more than three fix iterations on the same file in one session, use `/clear` or delegate to a subagent.
- See the [rewrite protocol](.claude/docs/rewrite-vs-patch.md) for the `/rewrite` skill and edit failure hook.
