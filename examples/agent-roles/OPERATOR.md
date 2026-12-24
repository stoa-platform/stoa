# Operator guide for agent role access control

## Base local scenario

Run these commands from `examples/agent-roles/` with Docker Engine, Docker
Compose v2, `openssl`, and `python3` with `cryptography` installed on the host.
Keep `STOA_POC_DECISIONS_EXPORT_DIR` unset to skip the journal export step.

```bash
unset STOA_POC_DECISIONS_EXPORT_DIR
./scripts/run_demo.sh --prepare
./scripts/run_demo.sh
```

`make demo` builds its own images and runs a shorter preview with the same
variable unset. With `STOA_POC_DECISIONS_EXPORT_DIR` set to an existing private
directory (mode `0700`), it also exports the decision journal and matches each
`decision_id` against it. The current gateway provides neither, so that check
fails.

## Local `stoactl` installation demo

The standalone install checks and the full live story require a gateway-written
decision journal and cannot complete with the current gateway. The local story
for chapters 1–3 runs without the journal.

The installation demo uses prebuilt images and a compatible `stoactl` source
module. The launcher masks input for the passphrase and the provider key entered
through `stoactl credentials add anthropic`. The private anonymous pipe carries
unencrypted bytes in memory, and the vault file stays encrypted at rest. The
launcher unlocks the vault over a private Unix socket to Docker, keeps the key
out of the Claude environment, and removes the temporary vault on exit.

```bash
./scripts/agent_demo.sh --prepare
STOA_POC_STOACTL_SRC=/path/to/stoactl-module ./scripts/install_demo.sh --show
```

The live workflow combines the refund scenario with a Claude Code `--bare`
inference check using a limited local grant and a `READY` prompt. Anthropic may
bill the request, and the CLI may retry it.

The standalone `--show --verify-local` workflow uses synthetic provider values
and skips model inference. It shares the install checks' journal requirement.

```bash
STOA_POC_STOACTL_SRC=/path/to/stoactl-module ./scripts/install_demo.sh --show --verify-local
```

### Local story

The local story uses synthetic credentials and masked paths. It runs `import`,
`list`, and `probe`, and checks direct HTTPS authentication failures. This mode
skips live inference and billing.

The demo stores fixtures as AES-256-GCM ciphertext using Go. It handles the
Gemini CLI `.env` file and Antigravity's native environment separately.

```bash
STOA_POC_STOACTL_SRC=/path/to/stoactl-module ./scripts/install_demo.sh --show --story --verify-local
```

## Guided demo (chapters 1–5)

The full story includes live inference and requires a gateway-written decision
journal. Use the [local story command](#local-story) to run chapters 1–3 with
this gateway.

```bash
STOA_POC_STOACTL_SRC=/path/to/stoactl-module ./scripts/install_demo.sh --show --story --anthropic-key-file /path/to/anthropic-key
```

### Scope and key protection

- `stoactl connect` attaches temporary CLI configurations for Claude Code, Vibe,
  Antigravity, and Codex to the scoped relay. Claude Code performs the live
  inference through the local gateway using `claude-sonnet-4-6`.
- Pass `--anthropic-key-file` a regular file owned by the current user, with
  mode `0600` and a size of 1–4097 bytes. Symbolic links are rejected. The
  launcher passes the file descriptor directly to `stoactl credentials add`
  for the temporary vault and keeps the path and key out of its output.

## Interactive Claude Code demo through a child MCP relay

The interactive and `--verify-relay` workflows require caller-visible decision
IDs and a gateway-written decision journal. Both workflows are unavailable
with the current gateway.

### 1. Build `stoactl`

Run this command from the compatible `stoactl` source module.

```bash
go build -o /tmp/stoa-demo-stoactl .
```

### 2. Prepare the local images

Run this command from `examples/agent-roles/`.

```bash
./scripts/agent_demo.sh --prepare
```

### 3. Run the live Claude Code demo

```bash
STOA_POC_STOACTL_BIN=/tmp/stoa-demo-stoactl ./scripts/agent_demo.sh --api-key-file /path/to/private-0600-file
```

The interactive script displays native Claude Code tool responses in the left
tmux pane and a separate proof summary in the right pane when its prerequisites
are met. Use `Ctrl+O` to inspect the transcript. The script removes the temporary
Claude profile at the end of the session.

### 4. Verify the relay without model inference (`--verify-relay`)

```bash
STOA_POC_STOACTL_BIN=/tmp/stoa-demo-stoactl ./scripts/agent_demo.sh --verify-relay --headless
```

### Notes

- Use a dedicated Anthropic key in a file owned by the current user with mode
  `0600`. The mock counts caller authorization headers in
  `caller_auth_headers_seen`.
- The demo uses temporary CLI profiles.
- `--verify-relay` is designed to check MCP calls and revocation without model
  inference. The `--api-key-file` mode also uses Claude Code.
- The elapsed time covers startup and scenario execution. The final display
  period and cleanup fall outside that measurement.
- The script uses a private tmux socket and closes the session at the end.
  Use `Ctrl-b d` to detach.

## Decision journal export and rotation

The Compose file reserves `STOA_POC_DECISIONS_DIR`,
`STOA_POC_DECISIONS_MAX_BYTES`, and `STOA_POC_DECISIONS_MAX_FILES` for decision
journal support. The current gateway ignores these settings. The export helper
expects journal files under `/tmp/stoa-poc-floors/decisions` in the `role-floors`
volume. `export_decisions.sh`, `run_observability.sh --rotation-proof`, and the
`run_demo.sh --show` report require a gateway that writes the journal. The
gateway's `STOA_DECISIONS_DIR` setting does not cover the `/mcp/poc` route used
by these scripts.

The `stoactl decisions report` and `stoactl decisions mark-unexpected` commands
require a compatible CLI and an existing `decisions.ndjson` export.

## Local checks with synthetic credentials

Run the macOS onboarding check from `examples/agent-roles/` with a CLI and
gateway that support the relay migration workflow described below.

```bash
./scripts/run_onboarding.sh --prepare
STOA_POC_STOACTL_BIN=/absolute/path/to/stoactl ./scripts/run_onboarding.sh --client cursor
```

`run_onboarding.sh` accepts `--client cursor`, `--client claude`,
`--client codex --codex-bin /absolute/path/to/codex`, and `--debug` (or
`STOA_POC_ONBOARDING_DEBUG=1`). It previews the migration with `--plan-only`,
confirms the fingerprint, calls MCP through the relay, and restarts the gateway
and broker. It runs `stoactl doctor` on a copy and `stoactl restore` in a
disposable directory. It uses synthetic profiles throughout.

The Linux Compose relay dock check requires a gateway-written decision journal
and cannot complete with the current gateway. It mounts a Linux ELF binary
read-only and checks container isolation (`network_mode: none`, `read_only`,
`cap_drop: ALL`, no `docker.sock`, and dedicated socket volumes).

```bash
./scripts/run_relay_dock.sh --prepare
STOA_POC_STOACTL_LINUX_BIN=/absolute/path/to/stoactl-linux ./scripts/run_relay_dock.sh
```

## Active profile migration prerequisites

This workflow requires a compatible `stoactl` and a gateway with support for
the relay and tool import. It uses an explicitly provisioned configuration
without a local demo IdP. Supply the following prerequisites.

- A `--relay-config` file with mode `0600` containing the approved relay and
  enrollment proof.
- A running broker started with
  `stoactl relay serve --config /path/to/relay-config.json`.
- An HTTPS Vault endpoint (`VAULT_ADDR=https://...`), a `VAULT_TOKEN_FILE`
  pointing to a token file with mode `0600`, and a separate read account for the
  gateway. Set `VAULT_CACERT` only when using a private CA.

To import an HTTPS peer server, add its origin to
`STOA_POC_IMPORT_ALLOWED_ORIGINS`. The gateway uses a separate list,
`STOA_POC_OUTBOUND_ALLOWED_ORIGINS`, for upstream calls. Calling an imported
tool, including a fixture tool, requires an allowed origin, an `Action::Create`
rule for that tool, and a signed role.

```bash
stoactl doctor --client cursor --project-dir /path/to/project --user-dir /path/to/profile
stoactl init --client cursor --project-dir /path/to/project --user-dir /path/to/profile --relay-config /path/to/relay-config.json --plan-only
stoactl init --client cursor --project-dir /path/to/project --user-dir /path/to/profile --relay-config /path/to/relay-config.json --state-dir /path/to/state-0700 --confirm "$PLAN_SHA256"
stoactl restore --state-dir /path/to/state-0700
stoactl restore --state-dir /path/to/state-0700 --transaction "$TX_UUID" --cleanup-remote --relay-config /path/to/relay-config.json
```

When multiple scopes exist for the selected client, `stoactl init --plan-only`
lists the candidates and requires a full scope name through `--target-scope`.
Once the scope is set, `--plan-only` replaces sensitive fields with `[MASKED]`,
checks for blockers, and computes the SHA-256 fingerprint. To apply the plan,
reuse the same client, directory, relay, and scope options, including
`--codex-bin` for Codex. Replace `--plan-only` with `--state-dir` and
`--confirm "$PLAN_SHA256"`, or confirm interactively in a TTY. For
`stoactl doctor`, use the same client and directory options and, for Codex,
the same `--codex-bin`. Omit `--relay-config` for `stoactl doctor`.

| Client | Options for `init --plan-only` and `init --confirm` |
| --- | --- |
| Cursor | `--client cursor --project-dir /path/to/project --user-dir /path/to/profile --relay-config /path/to/relay-config.json` |
| Claude Code | `--client claude --project-dir /path/to/project --user-dir /path/to/profile --relay-config /path/to/relay-config.json` |
| Codex | `--client codex --codex-bin /absolute/path/to/codex --project-dir /path/to/project --user-dir /path/to/profile --relay-config /path/to/relay-config.json` |

| Client | Full values accepted by `--target-scope` |
| --- | --- |
| Cursor | `cursor_project`, `cursor_user` |
| Claude Code | `claude_project`, `claude_user_project`, `claude_user_root` |
| Codex | `codex_project`, `codex_user` |

## Known limits

- Chain and root-caller budgets live in memory and reset when the gateway
  restarts. The demo simulates refunds.
- The policy floor file stores the signed policy version and fingerprint with
  mode `0600` in the Compose `role-floors` volume. The file survives container
  restarts and recreation while the volume exists. `docker compose down -v`
  removes the volume.

The relay migration workflow has these additional limits.

- Import supports only static Streamable HTTP configurations that match the
  accepted schema. Arbitrary STDIO, third-party OAuth, and legacy SSE imports
  are unsupported. Import preserves incompatible scopes.
- Encrypted backups and local `stoactl restore` preserve secrets in Vault.
  Remote cleanup through the gateway requires `--cleanup-remote`,
  `--relay-config`, and a receipt before any secret can be cleaned up.
  `stoactl restore` restores the previous secrets locally and fails if the
  profile changed after migration.
- The in-memory broker keeps secrets out of the agent process. Running under
  the same host UID without the relay dock limits OS isolation. The Linux
  Compose relay dock isolates individual relay instances. Calls outside MCP
  bypass the gateway.
