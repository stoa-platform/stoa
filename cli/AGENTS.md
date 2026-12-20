# STOA CLI

The Python CLI is retired. See the [archived CLI notice](README.md), [historical Python CLI reference](../.claude/docs/legacy-python-cli.md) and [current Go CLI](../stoa-go/README.md).

## Rules

See the [stoactl guide](../.claude/docs/stoactl-usage.md), [CLI-first guide](../.claude/docs/cli-first.md) and [Python style guide](../.claude/docs/code-style-python.md).

- Prefer `stoactl` over curl or Bash for supported operations. Read the [CLI reference](../.claude/context/cli-reference.md) before scanning source.
- Support `--output json|yaml|table|csv` on all commands.
- Default `--redact-pii` to true for `audit export`.
- Run [the CLI context generator](../scripts/generate-cli-context.sh) after adding a command or schema.
