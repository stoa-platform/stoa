# Contributing to STOA

First off, thank you for considering contributing to STOA! 🏛️

## Code of Conduct

This project and everyone participating in it is governed by our [Code of Conduct](CODE_OF_CONDUCT.md). By participating, you are expected to uphold this code. Please report unacceptable behavior to conduct@gostoa.dev.

## Your first contribution

New to STOA? This is the short path. The rest of this guide is reference
material you can read later.

1. **Pick an issue.** Browse issues labeled
   [`good first issue`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
   and comment on the one you want, so nobody else picks it at the same time.
   Not sure where to start? Ask in
   [Discussions](https://github.com/stoa-platform/stoa/discussions).
2. **Set up only what you touch.** You do not need the full platform. Install
   the toolchain of the component named in the issue (for example Python for
   `control-plane-api/`, Node.js for `portal/`, Rust for `stoa-gateway/`) and
   run its tests as described in
   [DEVELOPMENT.md](DEVELOPMENT.md#component-setup).
3. **Open a pull request.** Fork the repository, create a branch
   (`docs/…`, `fix/…`, `test/…`), and open a pull request that links the issue.
   Commits must be signed and signed off (`git commit -S -s`); see
   [Developer Certificate of Origin](#developer-certificate-of-origin-dco).
4. **Expect a first response.** We aim to reply to external contributors within
   3 business days (see [SUPPORT.md](SUPPORT.md#first-response)). This is a target:
   response times depend on maintainer availability. If you have not heard back
   after that, a reminder comment is welcome. Small, focused pull requests are
   reviewed fastest.

## How Can I Contribute?

### Reporting Bugs

Before creating bug reports, please check existing issues to avoid duplicates. When you create a bug report, include as many details as possible:

- **Use a clear and descriptive title**
- **Describe the exact steps to reproduce the problem**
- **Provide specific examples** (config snippets, logs, etc.)
- **Describe the behavior you observed and what you expected**
- **Include your environment** (OS, Docker version, K8s version, etc.)

### Suggesting Enhancements

Enhancement suggestions are tracked as GitHub issues. When creating an enhancement suggestion:

- **Use a clear and descriptive title**
- **Provide a detailed description of the suggested enhancement**
- **Explain why this enhancement would be useful**
- **List any alternatives you've considered**

### Creating Issues

We follow the **Marchemalo Standard** for issue quality. Every ticket should pass this test:

> *"Would an architect with 40 years of experience understand this issue in 30 seconds and know exactly what to deliver?"*

#### Required Elements

Each issue MUST include:

| Element | Description |
|---------|-------------|
| **🎯 Objective** | One clear sentence stating what will be delivered |
| **💡 Why Now** | Context, urgency, and impact if not done |
| **📋 Deliverables** | Explicit list of what will be produced |
| **✅ Definition of Done** | Objective, verifiable criteria |
| **⏱️ Estimation** | Story points or time estimate |

#### Issue Template

```markdown
## 🎯 Objective
[One clear sentence]

## 💡 Why Now
[Context and urgency]

## 📋 Deliverables
- [ ] Deliverable 1
- [ ] Deliverable 2

## ✅ Definition of Done
- [ ] Verifiable criterion 1
- [ ] Verifiable criterion 2
- [ ] Tests pass
- [ ] Documentation updated (if applicable)

## ⏱️ Estimation
[X points] or [~Xh]

## 🔗 References
- Link 1
- Link 2
```

#### Anti-patterns to Avoid

| ❌ Bad | ✅ Good |
|--------|---------|
| "Improve the site" | "Add 3 concrete use cases to /use-cases with diagrams" |
| "Fix the bug" | "Endpoint /v1/users returns 500 when email=null → return 400 with message" |
| "Documentation" | "Create ADR-005 for multi-tenant isolation decision" |
| No DoD | "Done when: tests pass + docs updated + review approved" |

#### Splitting Large Issues

If an issue is estimated at **> 5 story points**, it MUST be split into smaller issues.

#### Non-Conforming Issues

Issues that don't meet the Marchemalo Standard will be labeled `needs-triage` and require revision before being worked on.

### Pull Requests

1. Fork the repo and create your branch from `main`
2. Follow our coding standards and conventions
3. Add tests if applicable
4. Ensure the test suite passes
5. Update documentation as needed
6. Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md) if the change is visible to users
7. Submit your pull request!

### Picking Up a Good First Issue

Issues labeled `good first issue` are open to anyone.
To claim one, comment "I'd like to take this" on the issue. No need to ask for assignment.
After about two weeks without a comment or pull request, the issue is open to anyone again, no blame attached.
The same two-week rule applies to issues labeled `help wanted` or `community`.

### Beyond Good First Issues

Looking for something larger? These labels list open work that is ready for contributors:

- [`help wanted`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22): work the maintainers would like help with.
- [`difficulty:intermediate`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22difficulty%3Aintermediate%22): some familiarity with the component is needed.
- [`difficulty:advanced`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22difficulty%3Aadvanced%22): deep knowledge of the component is needed.
- [`community`](https://github.com/stoa-platform/stoa/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22community%22): topics driven with the community, with more room for your own design.

Comment on the issue with a short outline of your approach before you write a large change, so that a maintainer can confirm the direction.

## AI Usage Policy

AI-assisted contributions are welcome when AI involvement is transparent and a
named person stays accountable for the change.

Contributors may use AI tools to explore ideas, explain code, draft code or
documentation, propose tests, and assist with debugging and review. The same
contribution standards apply regardless of the tool used.

- **You remain responsible.** Understand every submitted change and verify its
  correctness, security, licensing, and suitability for the project. AI output
  is a draft, not evidence that a change is correct.
- **Every change is reviewed before merge.** A maintainer reads the final diff,
  except for the limited delegated merges described in
  [Review Before Merge](#review-before-merge).
- **Keep prompts free of secrets and private data.** Never send credentials,
  tokens, private keys, personal data, customer data, or confidential source code
  or documents to an AI tool, including through attachments or automatic context
  collection. Use public material or sanitized, synthetic examples instead.
- **Make AI involvement explicit.** Follow the commit trailer convention below
  for AI-produced content and completed human verification.

### Review Before Merge

**By default, a maintainer reads the final diff** before merge, checks generated
claims and references, and runs or reviews the relevant tests. This always
applies to contributions from outside the maintainer team.

**Delegated merges.** A maintainer can let AI agents merge a change that those
agents prepared, without a human reading the diff, only when the change is one of
these:

- a bug fix, with a regression test that fails without it;
- an addition to an existing feature that keeps its contracts and defaults;
- a refactoring that does not change behavior;
- new tests, without weakening existing ones;
- a factual, wording or formatting correction in the documentation, except in the
  policy, governance, license, security, ADR and roadmap texts.

A maintainer still reads the diff, whatever the size of the change, when it:

- breaks or changes a public API, contract, CRD, command or configuration default;
- changes authentication, authorization, cryptography, or what a tenant can access;
- changes another security control, such as secret or personal data redaction, audit
  integrity, rate limits, input validation or outbound request filtering;
- fixes a vulnerability: follow [Vulnerability Handling](docs/security/vulnerability-handling.md);
- changes the rules, permissions or hooks that AI agents work under;
- contains a database migration, changes a dependency, or removes a feature or data;
- changes CI, release, deployment or infrastructure;
- touches a policy, governance, license, security, ADR or roadmap text, even for
  its wording, or makes a security or compliance statement;
- changes more than 300 lines outside tests, or fits none of the cases above.

A delegated merge requires all of the following, for the exact head commit of the
pull request, from the entry into the merge queue until the merge. A new commit,
including an update from `main`, voids the reviews. If a condition stops holding,
the pull request leaves the queue.

1. Every required check passes, and the tests of each changed component ran in CI.
   AI reviewers read the tests but do not run them.
2. One security review and at least two code reviews approve the commit. None of
   them comes from the vendor of a tool that wrote part of the change, and the code
   reviews come from different vendors.
3. No reviewer considers that a maintainer should read the change. The agent that
   coordinates the work cannot overrule a reviewer, or a check of the changed
   files against the two lists above.
4. No finding on confidentiality, tenant isolation, integrity, data loss or
   availability is left open, even one rated low. A new commit does not close a
   finding: the reviewer who raised it confirms that it is resolved.
5. A pull request comment records the commit, the maintainer who delegates, every
   tool that wrote part of the change, the reviewers and their conclusions, and
   that no human read the final diff. For a bug fix, it also names the regression
   test and shows it failing without the fix and passing with it. The comment is
   not edited afterwards.

The merge queue also tests the change together with the current `main`, and merges
it only if the required checks pass there too.

The maintainer who delegates stays accountable for the merge. Different vendors
do not make AI reviews independent, and they can miss the same defect. After a
serious defect merged this way, delegated merges stop until a maintainer has
reviewed the cause. Report a security defect as described in
[SECURITY.md](SECURITY.md).

### AI and Human Verification Trailers

**Traceability start marker: 2026-11-05.** This convention applies prospectively
to new contributions from this date. Do not rewrite past history, backfill
trailers on old commits, or infer AI use or human verification for older work.

Use these exact trailer names in the final paragraph of the commit message:

```text
AI-Generated-By: <tool>
Human-Verified-By: <name>
```

Keep them in the same trailer block as `Signed-off-by: <name> <email>`, the
required [DCO sign-off](#developer-certificate-of-origin-dco), with no blank line
in between, so that `git interpret-trailers` sees both.

- Add `AI-Generated-By` when an AI tool produced any submitted content, including
  code, tests, or documentation. Replace `<tool>` with the actual tool name;
  repeat the trailer if multiple tools produced content.
- Add `Human-Verified-By` only after the named human has actually verified the
  final change. Replace `<name>` with that person's name, with their agreement.
  An AI agent must never claim to be the human verifier or invent an attestation.
- If no human has read the final diff, omit `Human-Verified-By` and say in the
  pull request whether that review is pending or delegated. When a human verifies
  the change after its last commit, record it in a pull request comment that names
  the commit: the merge queue writes the merge commit message. Keep the
  `AI-Generated-By` trailers of the commits, and do not rewrite earlier commits.
- These trailers complement the required DCO `Signed-off-by` trailer and commit
  signature; they do not replace either or establish human review by themselves.

An optional [commit message template](.gitmessage) provides commented prompts.
From the repository root, enable it in the local repository configuration:

```bash
git config --local commit.template "$(pwd)/.gitmessage"
git commit -S -s
```

Edit the message in your editor: write a Conventional Commit subject and body,
then copy and fill in only the applicable trailers, removing the leading `#`.
Do not submit placeholder values. The template leaves attestations commented
out so that it cannot assert a review that has not happened. `-S` signs the
commit and `-s` adds DCO sign-off; `git commit -m` bypasses the template.
See [`scripts/commit-provenance.md`](scripts/commit-provenance.md) for optional
local commit-hook tooling.

## Development Setup

New to the project? The [contributor getting-started guide](docs/contributing/getting-started.md) walks through fork, environment, local run, tests and the pull request checks, and links back here for the conventions.

### Prerequisites

| Tool | Version | Install |
|------|---------|---------|
| Docker & Docker Compose | 24+ | [docker.com](https://docs.docker.com/get-docker/) |
| Python | 3.11+ | `brew install python@3.11` or [python.org](https://www.python.org/) |
| Node.js | 20 LTS | `brew install node@20` or [nodejs.org](https://nodejs.org/) |
| Rust | stable | `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \| sh` |
| librdkafka | latest | `brew install librdkafka` (macOS) or `apt install librdkafka-dev` (Linux) |
| cmake | latest | `brew install cmake` (macOS) — needed for gateway Kafka feature |

### Option 1: Full Platform via Docker Compose (Recommended for first run)

This starts **everything** — API, UI, Portal, Gateway, Keycloak, PostgreSQL, OpenSearch, Prometheus, Grafana — in one command:

```bash
# Clone
git clone https://github.com/stoa-platform/stoa.git
cd stoa

# Start all services
cd deploy/docker-compose
docker compose up -d

# Wait for all services to be healthy (~2-3 min)
docker compose ps

# Access the platform:
#   Console UI:   http://localhost        (via nginx)
#   Keycloak:     http://localhost:8080   (admin/admin)
#   OpenSearch:   http://keycloak:5601/logs (OIDC login)
#   Grafana:      http://localhost/grafana
#   API:          http://localhost/api/v1/health
```

**Demo users** (Keycloak):

| User | Password | Role |
|------|----------|------|
| halliday | `ReadyPlayer1!rpo` | Platform admin (cpi-admin) |
| parzival | `CopperKey2045!s` | Tenant admin (oasis-gunters) |
| art3mis | `JadeKey2045!a` | Tenant admin (oasis-gunters) |
| sorrento | `CrystalKey2045!x` | Tenant admin (ioi-sixers) |

**Troubleshooting**:

| Symptom | Fix |
|---------|-----|
| Keycloak fails with "wrong password" | `docker compose down -v keycloak && docker compose up -d keycloak` (wipe H2 DB) |
| OpenSearch 401 | `docker volume rm stoa-quickstart_opensearch-data stoa-quickstart_opensearch-security && docker compose up -d opensearch` |
| Port 8080 in use | Set `PORT_KEYCLOAK=8180` in `.env` |

### Option 2: Component Development (Faster iteration)

Start only the dependencies via Docker Compose, then run the component you're working on locally:

```bash
# Start dependencies only (DB, Keycloak, message broker)
cd deploy/docker-compose
docker compose up -d postgres keycloak redpanda

# In a new terminal — run the component you're working on:

# API (Python)
cd control-plane-api
pip install -r requirements.txt
uvicorn src.main:app --reload --port 8000

# Console UI (React)
cd control-plane-ui
npm install
npm start  # http://localhost:5173

# Portal (React)
cd portal
npm install
npm start  # http://localhost:5174

# Gateway (Rust)
cd stoa-gateway
cargo run
```

### Option 3: Make targets

```bash
# Install all component dependencies
make setup

# Run components (each in a separate terminal)
make run-api
make run-ui
make run-gateway

# Run all tests
make test
```

## Coding Standards

### Language

STOA is an open source project with an international audience, so English is the default for everything that lands in this repository or is published from it:

- pull request titles, descriptions and review comments;
- commit messages;
- code comments, log messages and error messages;
- documentation, runbooks, changelogs and release notes;
- issues and public communication about the project.

Private, internal discussions may use another language, but anything committed or published must be in English. When you touch a file that still contains non-English text, translating it in the same change is welcome but not required.

### Branch Naming

Use prefixes to categorize your branches:

| Prefix | Purpose |
|--------|---------|
| `feat/` | New feature |
| `fix/` | Bug fix |
| `docs/` | Documentation only |
| `refactor/` | Code refactoring |
| `test/` | Adding or updating tests |
| `chore/` | Maintenance tasks |

**Example:** `feat/add-rate-limiting`

### Commit Messages

We follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <description>

[optional body]

[optional footer(s)]
```

**Types:** `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `chore`, `ci`, `build`, `revert`

**Scopes (optional):** `api`, `ui`, `portal`, `mcp`, `gateway`, `helm`, `ci`, `docs`, `deps`, `security`, `demo`

**Examples:**
```
feat(gateway): add rate limiting per tenant
fix(api): handle null subscription gracefully
docs: update API reference for v0.2
```

> Commits are validated automatically by [commitlint](https://commitlint.js.org/) via a Husky git hook. Invalid commit messages will be rejected locally.

> For AI-produced content and completed human verification, add the footers described in [AI and Human Verification Trailers](#ai-and-human-verification-trailers).

The Husky hooks also require Python 3 and scan staged additions and commit messages for private
keys, access tokens, and literal credentials. Sensitive filenames (`.env*` except
`.env*.example`/`.sample`/`.template`, `*.pem`, `*.key`, `*.tfvars`, `credentials`,
`credentials.json`) are rejected when added or renamed. Install the hooks with `npm ci` at the
repository root. Use variable references (for example `process.env.API_KEY`) or
`REPLACE_FROM_VAULT` instead of literal credentials; diagnostics omit matched data.
This local check complements the full Gitleaks scan in CI.

Run the offline hook regression tests with:

```bash
python3 -B -m unittest scripts.ci.tests.test_regression_precommit_secrets -v
```

### Developer Certificate of Origin (DCO)

All contributions must be signed off to certify you have the right to submit the code under the project's open source license.

**Sign your commits:**
```bash
git commit -s -m "feat(api): add new endpoint"
```

This adds a `Signed-off-by: Your Name <email>` line to your commit. See [CLA.md](CLA.md) for detailed instructions on signing commits, configuring automatic sign-off, and fixing unsigned commits.

<a id="the-dco-check-and-squash-merges"></a>

#### The DCO check and merge commits

The required `Verify Signed Commits` check covers both the signature (GPG or SSH, verified by GitHub) and the `Signed-off-by: Name <email>` trailer of every commit in your pull request. It fails if either is missing, on the pull request and again in the merge queue. Merge commits need a verified signature but no sign-off. Bots follow the same rules: their commits are signed by GitHub and carry their own sign-off.

We merge pull requests into `main` with a merge commit. Your original commits and their `Signed-off-by:` trailers remain unchanged in the project history.

If you missed a sign-off, fix it on your branch and push the updated commits to the same pull request. Choose the command that fits your situation.

```bash
git commit --amend -s --no-edit      # last commit only
git rebase --signoff origin/main     # every commit on the branch
git cherry-pick -s <sha>             # when backporting a commit from a merged pull request
git push --force-with-lease
```

### Code Style

- **Python:** Follow PEP 8, use `ruff` for linting and `black` for formatting
- **TypeScript:** Use ESLint + Prettier with project config
- **All:** Keep functions small and focused, write meaningful comments

### License Headers

All source files must include an Apache 2.0 license header with SPDX identifier. A script is provided to check and add headers automatically:

```bash
# Check for missing headers (CI mode — exits 1 if any missing)
python scripts/add-license-headers.py --check .

# Preview what would change
python scripts/add-license-headers.py --dry-run .

# Add headers to all files missing them
python scripts/add-license-headers.py .
```

The script supports Python, Rust, TypeScript, JavaScript, Go, Java, Shell, YAML, CSS, SQL, and more. It uses the appropriate comment style for each file type.

Expected header format (Python example):

```python
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
```

## Testing

```bash
# Run all tests
make test

# Run by component
make test-api        # pytest (control-plane-api)
make test-ui         # vitest (console UI)
make test-portal     # vitest (portal)
make test-gateway    # cargo test (gateway)
make test-cli        # pytest (CLI)
```

## Linting

```bash
# Run all linters
make lint

# Run by component
make lint-api        # ruff + black
make lint-ui         # eslint + prettier + tsc
make lint-portal     # eslint + prettier + tsc
make lint-gateway    # clippy + fmt

# List all available make targets
make help
```

## Documentation

- Update relevant docs when changing functionality
- Write in English (see [Language](#language)), using clear, concise wording
- Include code examples where helpful
- Keep the README up to date
- Record user-visible changes under **Unreleased** in [CHANGELOG.md](CHANGELOG.md); releases are cut per milestone as described in [RELEASING.md](RELEASING.md)

## Community

- [Discord](https://discord.gostoa.dev) — Chat with the community
- [Twitter/X](https://x.com/gostoa) — Follow for updates
- [Email](mailto:hello@gostoa.dev) — Reach out directly

## Recognition

Contributors are recognized in our [CONTRIBUTORS.md](CONTRIBUTORS.md) file and release notes. We appreciate every contribution, no matter how small!

---

Thank you for contributing to STOA! 🚀
