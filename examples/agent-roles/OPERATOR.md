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

The `make demo` target requires caller-visible `decision_id` values and a
gateway-written `decisions.ndjson` journal. Both are unavailable with the
current gateway.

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
`run_demo.sh --show` report require a gateway that writes the journal.

The `stoactl decisions report` and `stoactl decisions mark-unexpected` commands
require a compatible CLI and an existing `decisions.ndjson` export.

## Local checks with synthetic credentials

Run the macOS onboarding check from `examples/agent-roles/`.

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

## Prérequis et migration autorisée sur profil actif

Un profil actif s’établit localement depuis une configuration explicitement provisionnée, sans IdP local de démo. L’opérateur fournit un fichier `--relay-config` en mode `0600` (relais approuvé et preuve d’enrôlement), un broker `stoactl relay serve --config /chemin/relay-config.json` actif et un coffre Vault HTTPS (`VAULT_ADDR=https://...`, `VAULT_TOKEN_FILE` pointant vers un jeton `0600`, `VAULT_CACERT` uniquement pour une CA privée, et un compte de lecture distinct dédié à la Gateway). L’import d’un serveur pair HTTPS exige son origine dans `STOA_POC_IMPORT_ALLOWED_ORIGINS`, distincte de la liste des origines sortantes `STOA_POC_OUTBOUND_ALLOWED_ORIGINS` utilisée par la Gateway pour ses appels amont. L’exécution d’un outil importé, y compris en cas fixture, exige cette autorisation d’origine et la règle `Action::Create` associée à l’outil importé ; la signature de rôle seule ne suffit pas.

```bash
stoactl doctor --client cursor --project-dir /chemin/projet --user-dir /chemin/profil
stoactl init --client cursor --project-dir /chemin/projet --user-dir /chemin/profil --relay-config /chemin/relay-config.json --plan-only
stoactl init --client cursor --project-dir /chemin/projet --user-dir /chemin/profil --relay-config /chemin/relay-config.json --state-dir /chemin/state-0700 --confirm "$PLAN_SHA256"
stoactl restore --state-dir /chemin/state-0700
stoactl restore --state-dir /chemin/state-0700 --transaction "$TX_UUID" --cleanup-remote --relay-config /chemin/relay-config.json
```

Lorsque plusieurs portées coexistent pour le client ciblé, `stoactl init --plan-only` exige `--target-scope` avec un nom complet et affiche les portées candidates dans son diagnostic. Une fois la portée précisée, `--plan-only` masque les champs sensibles (`[MASKED]`), vérifie l’absence de motif bloquant et calcule l’empreinte `SHA-256`. La commande d’application reprend exactement toutes les options de l’aperçu (dont `--relay-config`, `--target-scope` et `--codex-bin` pour Codex) en ajoutant `--state-dir` et `--confirm "$PLAN_SHA256"` (ou accord TTY interactif). `stoactl doctor` utilise les mêmes options de client, de racines et `--codex-bin`, sans `--relay-config`.

| Client | Options de `init --plan-only` et `init --confirm` |
| --- | --- |
| Cursor | `--client cursor --project-dir /chemin/projet --user-dir /chemin/profil --relay-config /chemin/relay-config.json` |
| Claude Code | `--client claude --project-dir /chemin/projet --user-dir /chemin/profil --relay-config /chemin/relay-config.json` |
| Codex | `--client codex --codex-bin /chemin/absolu/codex --project-dir /chemin/projet --user-dir /chemin/profil --relay-config /chemin/relay-config.json` |

| Client | Valeurs complètes admises pour `--target-scope` |
| --- | --- |
| Cursor | `cursor_project`, `cursor_user` |
| Claude Code | `claude_project`, `claude_user_project`, `claude_user_root` |
| Codex | `codex_project`, `codex_user` |

## Limites connues

- Les deux budgets chaîne et appelant racine résident en mémoire et repartent à zéro au redémarrage du processus Gateway. La démo simule les remboursements.
- Le fichier de plancher stocke la version et l’empreinte de la politique signée dans le volume Compose `role-floors` en mode `0600` et les conserve après redémarrage et recréation tant que le volume existe. La commande `docker compose down -v` retire ce volume.
- Seul le transport Streamable HTTP statique au schéma admis est importé. Aucun import STDIO arbitraire, OAuth tiers ni SSE legacy n’est admis, et les scopes incompatibles ne sont jamais supprimés.
- Les sauvegardes chiffrées et `stoactl restore` local conservent les secrets dans Vault. Le nettoyage distant côté Gateway s’exécute uniquement avec `--cleanup-remote --relay-config`, aucun nettoyage de secret n’intervient sans reçu, et `restore` rétablit localement les secrets historiques en échouant si le profil a été modifié depuis la migration.
- Le broker en mémoire ne transmet aucun secret au processus agent. L’exécution sur un même UID hôte sans dock reste une limite d’isolation OS, le dock Compose Linux isole les instances étroites, et les appels hors MCP ne passent pas par la passerelle.
