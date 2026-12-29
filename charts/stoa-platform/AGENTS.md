# Helm Chart — stoa-platform

## Overview
Helm 3 chart for deploying the STOA Platform to Kubernetes. Manages gateway deployments, secrets, service monitors, and OpenAPI sync jobs.

## Chart Info
- Name: `stoa-platform`
- Version: 0.1.0
- AppVersion: 2.0.0

## Templates
| Template | Purpose |
|----------|---------|
| `_helpers.tpl` | Template helpers |
| `stoa-gateway-deployment.yaml` | Rust gateway Deployment |
| `stoa-gateway-secret.yaml` | Gateway secrets (JWT_SECRET, etc.) |
| `stoa-gateway-service.yaml` | Gateway Service |
| `stoa-gateway-servicemonitor.yaml` | Prometheus ServiceMonitor |
| `gateway-openapi-sync-job.yaml` | CronJob for OpenAPI sync |

## Values Structure
```yaml
gateway:              # Retired Python gateway values
  # container image pinned by digest
  edgeMcp: ...        # Edge-MCP mode config
  sidecar: ...        # Future
  proxy: ...          # Future
  shadow: ...         # Future

stoaGateway:          # Rust gateway
  enabled: true
  # container image pinned by digest
  replicas: 2
  controlPlaneUrl: ...
  keycloakUrl: ...
  resources: ...

gatewaySync:          # OpenAPI sync to webMethods
  enabled: false
  schedule: "*/30 * * * *"
```

## Values Overrides
| File | Environment |
|------|-------------|
| `values.yaml` | Base/default |
| `values-dev.yaml` | Dev |
| `values-staging.yaml` | Staging |
| `values-prod.yaml` | Production |

## Commands
```bash
helm lint charts/stoa-platform
helm template stoa-platform ./charts/stoa-platform  # Dry-run
helm upgrade --install stoa-platform ./charts/stoa-platform -n stoa-system --create-namespace
```

## Release Workflow
- **Workflow**: [Helm release](../../.github/workflows/helm-release.yml)
- **Trigger**: Push to main changing `charts/stoa-platform/Chart.yaml`
- **Creates**: Signed Git tag `helm-vX.Y.Z` + GitHub Release with packaged `.tgz` and its SPDX SBOM
- **Idempotent**: If the release already exists, verifies its tag and SBOM and adds a missing SBOM. Fails on a draft or any mismatch

## Dependencies
- **Depends on**: Container images (control-plane-api and stoa-gateway)
- **Depended on by**: ArgoCD (GitOps deployment)

## Rules

See the [Kubernetes deployment guide](../../.claude/docs/k8s-deploy.md) and [secrets guide](../../.claude/docs/secrets-management.md).

- Set `securityContext.privileged: false` on each container. Kyverno Enforce requires the explicit setting.
- Set `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]` and `seccompProfile: RuntimeDefault`.
- For single-replica Deployments, set `strategy.rollingUpdate.maxUnavailable: 1` and `maxSurge: 0` to avoid rollout deadlocks.
- For nginx, set `readOnlyRootFilesystem: false` so envsubst can write to `/etc/nginx/conf.d/`.
- Use a variable in nginx `proxy_pass` (`set $be "$VAR"; proxy_pass $be;`) to avoid startup crashes caused by static hostnames.
- For envsubst, use a custom script in `/docker-entrypoint.d/19-*.sh` and a template in `/etc/nginx/custom-templates/`. Do not use `NGINX_ENVSUBST_FILTER`.
- Point probes at the dedicated `/health` endpoint.
- Match Service ports to the deployment's `values.yaml`.
- CI requires `apply-manifest` between `docker` and `deploy`. Do not use `kubectl replace --force` or `--server-side`.
- Use `REPLACE_FROM_VAULT` for Kubernetes secret values. Gitleaks and the pre-edit hook block literal secrets.
