# Build stage
# NOTE: Build context must be repo root (not portal/)
# Use: docker build -f portal/Dockerfile .
FROM node:20-alpine@sha256:fb4cd12c85ee03686f6af5362a0b0d56d50c58a04632e6c0fb8363f609372293 AS builder

WORKDIR /app

# Copy shared package first (monorepo dependency)
COPY shared/package*.json ./shared/
RUN cd shared && npm ci --ignore-scripts --legacy-peer-deps

# Copy main package files
COPY portal/package*.json ./portal/

# Install dependencies
WORKDIR /app/portal
RUN npm ci --legacy-peer-deps

# Copy source files (tsconfig.base.json needed by tsconfig.json extends)
WORKDIR /app
COPY tsconfig.base.json ./
COPY shared/ ./shared/
COPY portal/ ./portal/

WORKDIR /app/portal

# Build arguments - Override with --build-arg during docker build
# Example: docker build --build-arg VITE_BASE_DOMAIN=staging.example.com .

# Leave the *_URL arguments empty: they are set at container startup, or derived from
# VITE_BASE_DOMAIN (see docker-entrypoint.d/19-envsubst-custom.sh).

# Core Configuration
ARG VITE_BASE_DOMAIN=gostoa.dev
ARG VITE_ENVIRONMENT=production
ARG VITE_APP_TITLE="STOA Developer Portal"
ARG APP_VERSION=
ARG VITE_APP_VERSION=

# MCP Gateway Configuration
ARG VITE_MCP_URL=
ARG VITE_MCP_TIMEOUT=30000

# API Configuration (direct connection to Control-Plane-API)
ARG VITE_API_URL=
ARG VITE_API_TIMEOUT=30000

# Keycloak Authentication - DIFFERENT CLIENT from Console
ARG VITE_KEYCLOAK_URL=
ARG VITE_KEYCLOAK_REALM=stoa
ARG VITE_KEYCLOAK_CLIENT_ID=stoa-portal

# External Services
ARG VITE_CONSOLE_URL=
ARG VITE_DOCS_URL=

# Feature Flags
ARG VITE_ENABLE_MCP_TOOLS=true
ARG VITE_ENABLE_SUBSCRIPTIONS=true
ARG VITE_ENABLE_API_CATALOG=true
ARG VITE_ENABLE_DEBUG=false

# UI Settings
ARG VITE_ITEMS_PER_PAGE=20
ARG VITE_REFRESH_INTERVAL=30000

# Set environment variables from build args
ENV VITE_BASE_DOMAIN=$VITE_BASE_DOMAIN \
    VITE_ENVIRONMENT=$VITE_ENVIRONMENT \
    VITE_APP_TITLE=$VITE_APP_TITLE \
    VITE_APP_VERSION=$VITE_APP_VERSION \
    VITE_MCP_URL=$VITE_MCP_URL \
    VITE_MCP_TIMEOUT=$VITE_MCP_TIMEOUT \
    VITE_API_URL=$VITE_API_URL \
    VITE_API_TIMEOUT=$VITE_API_TIMEOUT \
    VITE_KEYCLOAK_URL=$VITE_KEYCLOAK_URL \
    VITE_KEYCLOAK_REALM=$VITE_KEYCLOAK_REALM \
    VITE_KEYCLOAK_CLIENT_ID=$VITE_KEYCLOAK_CLIENT_ID \
    VITE_CONSOLE_URL=$VITE_CONSOLE_URL \
    VITE_DOCS_URL=$VITE_DOCS_URL \
    VITE_ENABLE_MCP_TOOLS=$VITE_ENABLE_MCP_TOOLS \
    VITE_ENABLE_SUBSCRIPTIONS=$VITE_ENABLE_SUBSCRIPTIONS \
    VITE_ENABLE_API_CATALOG=$VITE_ENABLE_API_CATALOG \
    VITE_ENABLE_DEBUG=$VITE_ENABLE_DEBUG \
    VITE_ITEMS_PER_PAGE=$VITE_ITEMS_PER_PAGE \
    VITE_REFRESH_INTERVAL=$VITE_REFRESH_INTERVAL

# Cache-bust: ARG change invalidates this layer, ensuring fresh Vite build per commit
ARG CACHEBUST=unknown
# Prefer the release-tag build-arg; fall back to package.json or 0.0.0-dev for local builds.
RUN VERSION="$(node -p "const pick = (v) => (typeof v === 'string' ? v.trim() : ''); pick(process.env.VITE_APP_VERSION) || pick(process.env.APP_VERSION) || pick(require('./package.json').version) || '0.0.0-dev'")" \
    && export VITE_APP_VERSION="$VERSION" \
    && npm run build

# Production stage - Use nginx-unprivileged for Kubernetes compatibility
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

# Default API backend (overridden by K8s env var)
ENV API_BACKEND_URL=http://control-plane-api:8000

# Addresses frozen in the page by the build, for its Content-Security-Policy
ARG VITE_BASE_DOMAIN=gostoa.dev
ARG VITE_API_URL=
ARG VITE_KEYCLOAK_URL=
ARG VITE_MCP_URL=
ENV PORTAL_BUILD_BASE_DOMAIN=$VITE_BASE_DOMAIN \
    PORTAL_BUILD_API_URL=$VITE_API_URL \
    PORTAL_BUILD_KEYCLOAK_URL=$VITE_KEYCLOAK_URL \
    PORTAL_BUILD_MCP_URL=$VITE_MCP_URL

# Copy entrypoint scripts (DNS resolver extraction + envsubst with explicit var filter)
COPY portal/docker-entrypoint.d/15-extract-dns-resolver.envsh /docker-entrypoint.d/15-extract-dns-resolver.envsh
COPY portal/docker-entrypoint.d/19-envsubst-custom.sh /docker-entrypoint.d/19-envsubst-custom.sh

# Copy nginx template to custom dir (NOT /etc/nginx/templates/ — avoids built-in envsubst)
COPY portal/nginx.conf.template /etc/nginx/custom-templates/default.conf.template

# Copy built app
COPY --from=builder /app/portal/dist /usr/share/nginx/html

# nginx-unprivileged listens on 8080
EXPOSE 8080

# nginx-unprivileged already runs as non-root user (nginx:101)
CMD ["nginx", "-g", "daemon off;"]
