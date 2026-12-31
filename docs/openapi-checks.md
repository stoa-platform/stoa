# Control plane OpenAPI checks

Use Python 3.11 with the API dependencies, Node 22.24.0 and macOS or Linux x86-64.
From the repository root, regenerate before committing an API change.

```sh
(cd control-plane-api && python -I generate_openapi.py)
npm ci --prefix shared --ignore-scripts --no-audit
(cd shared && npm run generate:api-types)
```

The public version stays at 2.0.0 across package releases. Generation includes
chat and docs search. The download linked from both guides contains only the
operations in `control-plane-api/docs-operations.txt`, their referenced models
and matching tags. Review scope changes. Never edit generated files by hand.

After committing the changes, run the checks on the checked-out commit.
Uncommitted edits to the contract and lists do not count.

```sh
git fetch origin main
npm ci --prefix tools/openapi --ignore-scripts --no-audit
bin=$(mktemp -d)
bash tools/openapi/install-oasdiff.sh "$bin"
export PATH="$bin:$PATH"
python tools/openapi/lint.py HEAD
python -m tools.openapi.breaking HEAD
python -m unittest discover -s tools/openapi/tests
git diff --exit-code HEAD -- control-plane-api/openapi-snapshot.json apis/control-plane-api/openapi.json shared/api-types/generated.ts
```

CI judges a pull request with the rules of main, never with its own. To relax a
rule, change `redocly.yaml` or a script with its tests, then remove the stale
debt in a second pull request. To tighten one, fix the operations first.

## Lint

Fix new findings in the route or schema. Delete resolved lines from
`tools/openapi/debt.txt`. Only a deliberately public operation can add a line.
Document its reason individually, including for anonymous security alternatives.
A reason cannot open an operation that main protects: publish it under a new path.

```text
security-defined GET /v1/example # public: Users need this form before signing in.
```

For webhook `event` use `POST webhooks/event`. Missing declarations on legacy
internal operations do not imply public access. Keep the 4xx and description
rules even for public endpoints.

## Intentional breaking changes

Both scripts use the merge base of HEAD and origin/main. Stacked branches and
merge groups include all changes since that point. For each intended break,
copy the complete key after `Unreviewed: ` into `tools/openapi/breaking.txt`,
append ` | ` and a migration reason, commit and request API and security review.
Do not write ` | ` inside the reason itself.
Remove stale additions. The file is a history. Leave already merged lines alone
during a migration. Editing a reason or deleting history cannot approve a break.
For a repeated break append another line with a new reason. Do cleanup separately.
Labels, environment variables and PR text grant no exceptions.

Only ci-gate calls the contract workflow. Both jobs check out the event head.
In a merge group G2 built on G1, both comparisons start at the common ancestor
of G2 and origin/main. A reason added by G1 therefore still covers its break
in G2 until it reaches main. No standalone PR run is needed.
