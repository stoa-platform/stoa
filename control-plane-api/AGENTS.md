# Control Plane API

## Overview
FastAPI backend powering the STOA Console and Portal. Handles tenant management, API catalog, subscriptions, gateway deployments, RBAC, and GitOps orchestration.

## Tech Stack
- Python 3.11, FastAPI, SQLAlchemy 2.0 (async), Pydantic v2
- PostgreSQL (asyncpg), Alembic for migrations
- Keycloak (OIDC + RBAC), Kafka (aiokafka), Vault (hvac)
- OpenTelemetry instrumentation, Prometheus metrics

## Directory Structure
```
src/
├── main.py              # FastAPI app entry point
├── config.py            # Settings (Pydantic BaseSettings)
├── database.py          # Async SQLAlchemy engine/session
├── adapters/            # Gateway integrations (webmethods, stoa, template)
├── auth/                # Keycloak OIDC + RBAC dependencies
├── core/                # PII masking, config
├── features/            # Feature modules (error_snapshots)
├── middleware/           # HTTP logging, metrics, rate limiting
├── models/              # SQLAlchemy ORM models
├── repositories/        # Data access layer (CRUD)
├── routers/             # 38+ API endpoint modules
├── schemas/             # Pydantic request/response schemas
├── services/            # Business logic (keycloak, argocd, kafka, etc.)
└── workers/             # Background tasks (sync_engine, health_worker)
```

## Development
```bash
pip install -r requirements.txt
uvicorn src.main:app --reload          # Dev server
pytest --cov=src --cov-fail-under=70 --ignore=tests/test_opensearch.py -q
ruff check . && black --check .        # Lint
mypy src/                              # Type check
```

## Local Test Setup
- Tests run without external services — conftest.py mocks Kafka, Keycloak, GitLab, ArgoCD
- `KAFKA_ENABLED=false` is set in conftest (prevents any Kafka connection attempt)
- `@pytest.mark.integration` tests are auto-skipped when `DATABASE_URL` is not set
- To run integration tests locally: `DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/stoa_test pytest -m integration`
- OpenSearch tests are always ignored: `--ignore=tests/test_opensearch.py`

## Migrations
```bash
cd alembic/
alembic revision --autogenerate -m "description"
alembic upgrade head
```

## Key Patterns
- Repository pattern for data access (`repositories/`)
- Adapter pattern for multi-gateway support (`adapters/`)
- Dependency injection via FastAPI `Depends()`
- RBAC via `auth/rbac.py` decorators

## Dependencies
- **Depends on**: PostgreSQL, Keycloak, Kafka, Vault, OpenSearch
- **Depended on by**: control-plane-ui and portal (via REST API), and stoa-gateway

## Code Style
- Line length: 120
- ruff + black + isort + mypy

## Rules

See the [Python style guide](../.claude/docs/code-style-python.md), [testing standards](../.claude/docs/testing-standards.md) and [gateway adapters guide](../.claude/docs/gateway-adapters.md).

- Use a line length of 120, Ruff rules E,W,F,I,B,C4,UP,ARG,SIM,S,DTZ,LOG,RUF, Black and isort with `profile=black`.
- Type all definitions (`disallow_untyped_defs = true` in mypy). Default to async and use Pydantic v2 with Python 3.11.
- Keep coverage at 70% or higher. Run `pytest --cov=src --cov-fail-under=70 --ignore=tests/test_opensearch.py -q`.
- Use test-first development for features and fixes. Name fix regression tests `test_regression_<slug>_*`. The [Regression Guard](../.github/workflows/regression-guard.yml) blocks fix PRs that lack required regression coverage.
- Keep the boundary under test real. Prefer `httpx.MockTransport` to `AsyncMock` and FastAPI TestClient with an in-memory database to patching a repository.
- Implement all 16 `GatewayAdapterInterface` methods. Return `AdapterResult(success=False)` without raising for unsupported operations. Use `httpx.AsyncClient` and write at least 30 tests.
- Generate migrations with `alembic revision --autogenerate -m "..."` and run `alembic upgrade head`. COMMIT before `ADD VALUE` on an enum.

## Settings and migration gotchas

- [BASE_DOMAIN derived URLs](../.claude/docs/control-plane-api-settings.md#base_domain--derived-urls-recompute-on-settings-instantiation). Register new derived URLs in the validator's `derived` dictionary. Keep `gostoa.dev` literals in the `BASE_DOMAIN` default and validator fallback.
- [ENVIRONMENT fail-closed alias map](../.claude/docs/control-plane-api-settings.md#environment--fail-closed-alias-map-phase-3-a).
- [OpenSearch audit and docs endpoints](../.claude/docs/control-plane-api-settings.md#opensearch--audit-endpoint-vs-docsembedding-endpoint). Keep the endpoints separate and unwrap the audit password when passing it to the OpenSearch client.
- [Error-snapshot config and legacy prefix](../.claude/docs/control-plane-api-settings.md#stoa_api_snapshot_--error-snapshot-config-renamed-from-stoa_snapshots_).
