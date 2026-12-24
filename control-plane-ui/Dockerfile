# Build stage
# NOTE: Build context must be repo root (not control-plane-ui/)
# Use: docker build -f control-plane-ui/Dockerfile .
FROM node:20-alpine@sha256:fb4cd12c85ee03686f6af5362a0b0d56d50c58a04632e6c0fb8363f609372293 AS builder

WORKDIR /app

# Copy shared package first (monorepo dependency)
COPY shared/package*.json ./shared/
RUN cd shared && npm ci --ignore-scripts --legacy-peer-deps

# Copy main package files
COPY control-plane-ui/package*.json ./control-plane-ui/

# Install dependencies (matches portal: .npmrc is not copied by package*.json glob)
WORKDIR /app/control-plane-ui
RUN npm ci --legacy-peer-deps

# Copy source files (tsconfig.base.json needed by tsconfig.json extends)
WORKDIR /app
COPY tsconfig.base.json ./
COPY shared/ ./shared/
COPY control-plane-ui/ ./control-plane-ui/

WORKDIR /app/control-plane-ui

# Build arguments - Override with --build-arg during docker build
# Example: docker build --build-arg VITE_BASE_DOMAIN=staging.example.com .

# Core Configuration
ARG VITE_BASE_DOMAIN=gostoa.dev
ARG VITE_ENVIRONMENT=production
ARG VITE_APP_TITLE="STOA Control Plane"
ARG APP_VERSION=
ARG VITE_APP_VERSION=

# API Configuration (direct connection to Control-Plane-API)
ARG VITE_API_URL=https://api.gostoa.dev
ARG VITE_API_TIMEOUT=30000

# Keycloak Authentication
ARG VITE_KEYCLOAK_URL=https://auth.gostoa.dev
ARG VITE_KEYCLOAK_REALM=stoa
ARG VITE_KEYCLOAK_CLIENT_ID=control-plane-ui

# External Services
ARG VITE_GATEWAY_URL=https://vps-wm.gostoa.dev
ARG VITE_AWX_URL=https://awx.gostoa.dev
ARG VITE_PORTAL_URL=https://portal.gostoa.dev
ARG VITE_GITLAB_URL=https://gitlab.com
ARG VITE_GRAFANA_URL=/grafana/

# Feature Flags
ARG VITE_ENABLE_MONITORING=true
ARG VITE_ENABLE_GITOPS=true
ARG VITE_ENABLE_DEBUG=false
ARG VITE_ENABLE_APPLICATIONS=true
ARG VITE_ENABLE_AI_TOOLS=true

# MCP Gateway
ARG VITE_MCP_GATEWAY_URL=https://mcp.gostoa.dev

# UI Settings
ARG VITE_ITEMS_PER_PAGE=20
ARG VITE_REFRESH_INTERVAL=30000

# Set environment variables from build args
ENV VITE_BASE_DOMAIN=$VITE_BASE_DOMAIN \
    VITE_ENVIRONMENT=$VITE_ENVIRONMENT \
    VITE_APP_TITLE=$VITE_APP_TITLE \
    VITE_APP_VERSION=$VITE_APP_VERSION \
    VITE_API_URL=$VITE_API_URL \
    VITE_API_TIMEOUT=$VITE_API_TIMEOUT \
    VITE_KEYCLOAK_URL=$VITE_KEYCLOAK_URL \
    VITE_KEYCLOAK_REALM=$VITE_KEYCLOAK_REALM \
    VITE_KEYCLOAK_CLIENT_ID=$VITE_KEYCLOAK_CLIENT_ID \
    VITE_GATEWAY_URL=$VITE_GATEWAY_URL \
    VITE_AWX_URL=$VITE_AWX_URL \
    VITE_PORTAL_URL=$VITE_PORTAL_URL \
    VITE_GITLAB_URL=$VITE_GITLAB_URL \
    VITE_GRAFANA_URL=$VITE_GRAFANA_URL \
    VITE_ENABLE_MONITORING=$VITE_ENABLE_MONITORING \
    VITE_ENABLE_GITOPS=$VITE_ENABLE_GITOPS \
    VITE_ENABLE_DEBUG=$VITE_ENABLE_DEBUG \
    VITE_ENABLE_APPLICATIONS=$VITE_ENABLE_APPLICATIONS \
    VITE_ENABLE_AI_TOOLS=$VITE_ENABLE_AI_TOOLS \
    VITE_MCP_GATEWAY_URL=$VITE_MCP_GATEWAY_URL \
    VITE_ITEMS_PER_PAGE=$VITE_ITEMS_PER_PAGE \
    VITE_REFRESH_INTERVAL=$VITE_REFRESH_INTERVAL

# Cache-bust: ARG change invalidates this layer, ensuring fresh Vite build per commit
# while npm ci layers above remain cached. Prevents stale JS chunks from GHA Docker cache.
ARG CACHEBUST=unknown
# Prefer the release-tag build-arg; fall back to package.json or 0.0.0-dev for local builds.
RUN VERSION="$(node -p "const pick = (v) => (typeof v === 'string' ? v.trim() : ''); pick(process.env.VITE_APP_VERSION) || pick(process.env.APP_VERSION) || pick(require('./package.json').version) || '0.0.0-dev'")" \
    && export VITE_APP_VERSION="$VERSION" \
    && npm run build

# Production stage - Use nginx-unprivileged for security (non-root)
FROM nginxinc/nginx-unprivileged:alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e AS runtime

# Preserve the project distribution notices in the runtime image.
COPY LICENSE NOTICE /usr/share/licenses/stoa/

# Upgrade Alpine packages to fix CVEs (zlib CVE-2026-22184, CVE-2026-27171;
# libxml2 and libexpat, CAB-2353).
# The release build reuses the GitHub Actions layer cache, so an unchanged
# `apk upgrade` layer would keep the packages of the previous build. Change
# APK_UPGRADE_REFRESH to force a fresh upgrade when Alpine ships new fixes.
ARG APK_UPGRADE_REFRESH=2026-11-30
USER root
RUN echo "apk refresh ${APK_UPGRADE_REFRESH}" && apk upgrade --no-cache
USER nginx

# Default backend URLs (overridable via K8s env vars)
ENV API_BACKEND_URL=http://control-plane-api:8000 \
    LOGS_BACKEND_URL=http://opensearch-dashboards:5601 \
    GRAFANA_BACKEND_URL=http://grafana:3000 \
    PROMETHEUS_BACKEND_URL=http://prometheus:9090

# Runtime SPA config — injected into runtime-config.js at container startup.
# Override via K8s deployment.yaml or docker-compose env vars.
# Empty = app falls back to Vite build-time defaults.
ENV VITE_KEYCLOAK_URL="" \
    VITE_KEYCLOAK_REALM="" \
    VITE_KEYCLOAK_CLIENT_ID="" \
    VITE_API_URL="" \
    VITE_BASE_DOMAIN="" \
    VITE_ENVIRONMENT="" \
    VITE_GATEWAY_URL="" \
    VITE_MCP_GATEWAY_URL="" \
    VITE_PORTAL_URL="" \
    VITE_GRAFANA_URL="" \
    VITE_ARGOCD_URL="" \
    VITE_ENABLE_ADVANCED_SCREENS=""

# Entrypoint scripts (run in alphabetical order at container startup):
# 15-extract-dns-resolver.envsh — exports DNS_RESOLVER from /etc/resolv.conf
# 19-envsubst-custom.sh — nginx config + runtime-config.js for SPA
# The template is in /etc/nginx/custom-templates/ (NOT /etc/nginx/templates/)
# so the built-in 20-envsubst-on-templates.sh has nothing to process and
# won't clobber nginx variables like $uri, $host, $http_upgrade, etc.
COPY control-plane-ui/docker-entrypoint.d/15-extract-dns-resolver.envsh /docker-entrypoint.d/15-extract-dns-resolver.envsh
COPY control-plane-ui/docker-entrypoint.d/19-envsubst-custom.sh /docker-entrypoint.d/19-envsubst-custom.sh
COPY control-plane-ui/nginx.conf.template /etc/nginx/custom-templates/default.conf.template

# Copy built app
COPY --from=builder /app/control-plane-ui/dist /usr/share/nginx/html

# Allow nginx user to write runtime-config.js and sed -i index.html at startup.
# sed -i creates a temp file in the same directory, so the dir itself must be writable.
USER root
RUN chown -R nginx:nginx /usr/share/nginx/html
USER nginx

# nginx-unprivileged listens on 8080
EXPOSE 8080

# nginx-unprivileged already runs as non-root user (nginx:101)
CMD ["nginx", "-g", "daemon off;"]
