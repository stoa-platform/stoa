# Control plane OpenAPI checks

Use Python 3.11 with the API dependencies, Node 22.13+ and a checkout with current
`origin/main`. Run from the repository root on macOS or Linux x86-64.

```sh
git fetch origin main
(cd control-plane-api && python -I generate_openapi.py)
npm ci --prefix shared --ignore-scripts
(cd shared && npm run generate:api-types)
npm ci --prefix tools/openapi --ignore-scripts
bin=$(mktemp -d)
bash tools/openapi/install-oasdiff.sh "$bin"
export PATH="$bin:$PATH"
python tools/openapi/lint.py HEAD
python -m tools.openapi.breaking HEAD
python -m unittest discover -s tools/openapi/tests
git diff --exit-code -- control-plane-api/openapi-snapshot.json apis/control-plane-api/openapi.json shared/api-types/generated.ts
```

The snapshot includes chat and docs search. The download linked from the English
and French docs keeps the surviving historical operations in
`control-plane-api/docs-operations.txt` and their reachable models. Review changes
to that scope separately. Never edit either generated document by hand.

Fix new lint errors at the route. Delete resolved lines from `tools/openapi/debt.txt`.
Each public endpoint is recorded individually. A missing security declaration
on an internal endpoint does not imply anonymous access.

Breaking checks compare the working snapshot with the merge base of HEAD and
`origin/main`. For an intentional change, copy the full key following
`Unreviewed: ` into `tools/openapi/breaking.txt`, append ` | ` and a migration
reason, and request API and security review of the diff. Each key must match
exactly once. Remove stale entries when the baseline advances. Labels, environment
variables and PR descriptions cannot grant exceptions.
