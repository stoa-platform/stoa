# Internal Documentation

This directory keeps the few maintainer files that scripts, contribution rules
or other pages still read. Earlier dated plans, bug reports and other working
notes remain available in the git history.

## Contents

| Path | Used by |
|------|---------|
| `plans/README.md`, `plans/_template.md`, `decisions/_template-plan-validation.md` | Plan registry, see [`AGENTS.md`](../../AGENTS.md) |
| `decisions/DECISIONS.md` | Log of notable technical decisions |
| `ci/cab-2618-required-checks.md` | [CI controls inventory](../ci/controls-truth-inventory.md) |
| `control-plane-ui/BACKEND-GAPS-CAB-2159.md`, `control-plane-ui/REWRITE-BUGS.md` | Console regression test `CAB-2164-ui-3-cleanup.test.ts` |
| `baselines/gateway.json` | `scripts/ci/perf-gate.sh` and `scripts/ci/perf-baseline.sh` |
| `stoa-impact.db`, `file-map.json`, `context-packs/`, `learning/` | Impact analysis scripts in `docs/scripts/`; encrypted with `git-crypt` |
| `audit/` | Encrypted with `git-crypt` |
