# Control plane OpenAPI checks

From the repository root with Python 3.11, API dependencies and Node 22.24.0, regenerate before committing.

```sh
(cd control-plane-api && python -I generate_openapi.py)
npm ci --prefix shared --ignore-scripts --no-audit
(cd shared && npm run generate:api-types)
```

After committing, run `git fetch origin main`, `npm ci --prefix tools/openapi --ignore-scripts --no-audit`,
`python tools/openapi/lint.py HEAD` and `python -m unittest discover -s tools/openapi/tests`.
The lint compares HEAD with its merge base with origin/main. Remove resolved entries from `tools/openapi/debt.txt`.
Fix new findings in the API. Only deliberate public access can add a line, for example
`security-defined GET /v1/example # public: Users need this form before signing in.`

A reason cannot open an operation that main protects: publish it under a new path.

CI judges a pull request with the rules of main. To relax a rule, change `redocly.yaml` or `lint.py` with its tests,
then remove the stale debt in a second pull request. To tighten one, fix the operations first.
