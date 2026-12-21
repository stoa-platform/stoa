# CI scripts

## Production promotion startup

Run `./scripts/ci/check-promotion-workflows.sh` from the repository root before
reviewing changes to the API, Console, Portal or Gateway promotion workflows.
It requires `actionlint` on `PATH` and Python 3.11 with pytest and PyYAML
(versions pinned in [factory.txt](../../.github/workflows/requirements/factory.txt)).

The command runs actionlint on the four callers and `reusable-promote.yml`,
then runs the CAB-3144 and CAB-3145 pytest checks. It exits nonzero if a push
to `main` no longer triggers a component build, the promotion job loses its
conditions or dependencies (`docker`, `deploy`, `smoke-test`), or the reusable
job stops targeting the `prod` environment. GitHub enforces manual approval
through the environment's required reviewers. This local check verifies the
YAML wiring only and never deploys.
