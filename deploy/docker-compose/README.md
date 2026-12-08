# STOA Platform - Quick Start

Launch the STOA Platform in under 5 minutes with Docker Compose.

## Prerequisites

- **Docker Desktop 4.x+** with at least **8GB RAM** allocated
- **docker compose v2.x+** (check with `docker compose version`)
- **Free ports**: 80, 3002, 5432, 8000, 8080, 8081, 9090, 9093, 9200, 5601

## One-command demo

From a fresh checkout with Docker Compose 2.24.4 or newer and OpenSSL
with Ed25519 support, run `make demo-up` from the repository root.
It generates the local environment and key material, pulls missing images
with up to eight Compose downloads in parallel, and starts the stack with
builds and further pulls disabled. The five-minute cold-start target includes
image downloads. Run `make demo-down` to stop the stack.

The demo overlay pins multi-platform indexes. STOA images come from
`ghcr.io`, Keycloak comes from `quay.io` and the other
default demo dependencies come from `mirror.gcr.io`. If a pull fails, the
command retries once using the same OpenSearch digests at `public.ecr.aws`
and keeps the other image references. The mirrors serve the same digests as
the original repositories. A second pull failure stops startup. The demo disables memory-mapped OpenSearch index storage so launching
it does not require changing the host's `vm.max_map_count`.

## Quick Start

```bash
# 1. Navigate to docker-compose directory
cd deploy/docker-compose

# 2. Copy environment file
cp .env.example .env

# 3. Start all services
docker compose up -d

# 4. Wait for services to be ready (~3-4 minutes)
../../scripts/demo/check-health.sh --wait

# 5. (Optional) Seed demo data
../../scripts/demo/seed-all.sh --skip-traffic
```

## Access the Platform

All services are accessible through the nginx reverse proxy on port 80:

| Service | URL | Credentials |
|---------|-----|-------------|
| **Console** | http://localhost | Provided on site |
| **Portal** | http://localhost/portal | Provided on site |
| **API Docs** | http://localhost/api/docs | Provided on site |
| **Keycloak** | http://localhost/auth | Provided on site |
| **Grafana** | http://localhost/grafana | Provided on site |
| **STOA Logs** | http://localhost/logs | Provided on site |
| **Prometheus** | http://localhost:9090 | Provided on site |
| **AlertManager** | http://localhost:9093 | Provided on site |
| **Rust Gateway** | http://localhost/gateway/health | Provided on site |

Direct access (bypassing proxy):

| Service | URL |
|---------|-----|
| Console | http://localhost:3000 |
| Portal | http://localhost:3002 |
| API | http://localhost:8000 |
| Gateway | http://localhost:8081 |
| Keycloak | http://localhost:8080 |
| Grafana | http://localhost:3001 |
| OpenSearch | https://localhost:9200 |
| OpenSearch Dashboards | http://localhost:5601 |

## Services (17 base)

| # | Service | Image | Purpose |
|---|---------|-------|---------|
| 1 | PostgreSQL 15 | postgres:15-alpine | Database |
| 2 | Keycloak 23.0 | quay.io/keycloak/keycloak:23.0 | Authentication + 5 federation realms |
| 3 | DB Migrate | control-plane-api:1.0.0 | Alembic migrations (one-shot) |
| 4 | Control Plane API | control-plane-api:1.0.0 | FastAPI backend |
| 5 | Console UI | control-plane-ui:1.0.0 | React admin interface |
| 6 | Portal | portal:1.0.0 | Developer portal |
| 7 | Rust Gateway | stoa-gateway (local build) | API gateway (edge-mcp mode) |
| 8 | Nginx | nginx:1.25-alpine | Reverse proxy |
| 9 | Prometheus | prom/prometheus:v2.48.0 | Metrics |
| 10 | Grafana | grafana/grafana:10.2.2 | Dashboards (12 pre-configured) |
| 11 | Loki | grafana/loki:2.9.3 | Log aggregation |
| 12 | Promtail | grafana/promtail:2.9.3 | Log shipping |
| 13 | AlertManager | prom/alertmanager:v0.27.0 | Alert routing |
| 14 | OpenSearch | opensearch:2.11.0 | Search + error snapshots |
| 15 | OpenSearch Dashboards | opensearch-dashboards:2.11.0 | STOA Logs UI |
| 16 | OpenSearch Init | opensearch:2.11.0 | Security setup (one-shot) |

**RAM usage**: ~3GB (fits on 8GB machines)

## Optional Profiles

```bash
# Add federation services (OpenLDAP + Federation Gateway)
docker compose --profile federation up -d

# Add OIDC-protected Prometheus (requires OIDC setup first)
docker compose --profile monitoring-oidc up -d

# All profiles
docker compose --profile federation --profile monitoring-oidc up -d
```

| Profile | Services Added | Extra RAM |
|---------|---------------|-----------|
| `federation` | OpenLDAP, Federation Gateway | ~256MB |
| `monitoring-oidc` | oauth2-proxy | ~64MB |

## First administrator

The default realm contains no user accounts. Create the first administrator with
[the bootstrap runbook](../../docs/runbooks/first-admin-bootstrap.md). Registration
requires an invitation by default; demo credentials must be generated on site.

## Demo accounts

```bash
set -a; . ./.env; set +a   # provides KEYCLOAK_ADMIN_PASSWORD
python3 scripts/demo_users.py
```

This creates `demo-admin` (`tenant-admin`) and `demo-consumer` (`viewer`) in the
`stoa` realm and saves their usernames and generated passwords in `demo-users.txt`
with mode `0600`. The file is created next to `.env` in the current directory, or
in the Docker Compose directory if there is no local `.env`. Stdout shows only
account status and the file path when passwords are saved. Use the file to sign
in to the console and keep it out of Git.

A rerun leaves existing accounts and their saved passwords unchanged. Use
`--rotate` to replace the saved passwords and restore any missing demo role.

To display new passwords once, run this from an interactive terminal after
loading the same `.env`:

```bash
python3 scripts/demo_users.py --show-once
```

The script requires a controlling terminal before it creates any accounts. It
displays each new account's username and password there after Keycloak accepts
the update. Stdout and stderr carry status only, including when redirected.
Save each displayed password securely for sign-in. This mode leaves any existing
`demo-users.txt` untouched. If an account was recreated, its entry in that file
may be out of date.

After an interruption, keep any passwords already displayed and rerun
`--show-once` to create any remaining accounts. The script skips existing
accounts, including those whose setup was interrupted before a password was set.
If an existing account has an incomplete setup or you missed a password, use
`--rotate` to restore missing roles and save replacement passwords for both
accounts in `demo-users.txt`.

## Demo Data Seeding

```bash
# Seed everything (APIs, consumers, OpenSearch errors, traffic)
../../scripts/demo/seed-all.sh  # Supply the credential through the environment.

# Seed only OpenSearch error snapshots
../../scripts/demo/seed-all.sh --opensearch-only

# Skip traffic generator
../../scripts/demo/seed-all.sh --skip-traffic

# Include federation isolation tests
../../scripts/demo/seed-all.sh --federation
```

## Common Commands

```bash
# Check health of all services
../../scripts/demo/check-health.sh

# Wait for all services to become healthy
../../scripts/demo/check-health.sh --wait

# View logs
docker compose logs -f

# View specific service logs
docker compose logs -f control-plane-api

# Stop all services
docker compose stop

# Reset everything (destroy all data)
docker compose down -v
docker compose up -d
```

## Troubleshooting

### Port Conflicts

Edit `.env` to change ports:

```env
PORT_CONSOLE=3003      # Change Console port
PORT_KEYCLOAK=8082     # Change Keycloak port
```

### Keycloak Takes Long to Start

Keycloak needs 60-90 seconds to start and import 6 realms. This is normal.

```bash
docker compose logs -f keycloak
```

### OpenSearch Won't Start

OpenSearch requires `vm.max_map_count >= 262144`:

```bash
# macOS: Docker Desktop handles this automatically
# Linux:
sudo sysctl -w vm.max_map_count=262144
```

### Rust Gateway Build Fails

The gateway builds from source. Ensure Rust toolchain is available or use cached layers:

```bash
# Rebuild gateway only
docker compose build stoa-gateway
docker compose up -d stoa-gateway
```

## Architecture

```
              ┌─────────────────────────────────────────────────────────┐
              │                  nginx (port 80)                        │
              │  /        /api   /auth  /portal /gateway /grafana /logs │
              └──┬────────┬──────┬──────┬───────┬───────┬────────┬─────┘
                 │        │      │      │       │       │        │
         Console UI    API   Keycloak Portal  Gateway Grafana  OS Dashboards
          (3000)     (8000)  (8080)  (3002)   (8081)  (3001)    (5601)
                       │      │                 │       │          │
                  PostgreSQL ──┘                 │  Prometheus   OpenSearch
                   (5432)                        │   (9090)      (9200)
                                                 │       │
                                            Loki ┘  AlertManager
                                           (3100)    (9093)
```

## Next Steps

1. **Sign in**: Create the demo accounts (see [Demo accounts](#demo-accounts)) and sign in to the console as `demo-admin`
2. **Seed Demo Data**: Run `seed-all.sh` for a fully populated platform
3. **Explore Grafana**: Check the 12 pre-configured dashboards
4. **Try the Gateway**: Send requests through `http://localhost/gateway/health`

## Support

- **Documentation**: https://docs.gostoa.dev
- **Issues**: https://github.com/stoa-platform/stoa/issues

## Realm import origins

Keycloak imports the mounted JSON files directly with `--import-realm`. Its
native `${VARIABLE}` replacement reads the container environment; Compose does
not interpolate bind-mounted JSON. No preprocessing command is needed.

Set these absolute base URLs without a trailing slash in `.env` before the first
import (see `.env.example`):

| Variable | Local default | Purpose |
|----------|---------------|---------|
| `CONSOLE_ORIGIN` | `http://localhost:3000` | Console redirects and web origins |
| `PORTAL_ORIGIN` | `http://localhost:3002` | Portal redirects and web origins |
| `FEDERATION_KEYCLOAK_URL` | `http://keycloak:8080` | Broker callback base for both IdP source realms |

The standalone federation Compose file also passes `FEDERATION_KEYCLOAK_URL`
with the same default. Loopback callbacks remain available for local browsers.
Startup import skips realms that already exist; changing these variables does
not reconcile an existing realm. Review and apply its redirect/origin policy
explicitly when updating an installation. Offline installations must already
have their container images available locally.
