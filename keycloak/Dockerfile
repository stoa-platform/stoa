# STOA Keycloak - Custom theme image
# Based on official Keycloak with STOA dark theme
# Theme version: 2.2 - KC 26.8.2 upgrade (CVE fixes; 26.6 line ended at 26.6.4)
# Login theme: parent=keycloak (v1 FreeMarker; self-contained login.ftl/template.ftl)
# Account theme: parent=keycloak.v2 (current)
# Mode: production (start --optimized) with PostgreSQL backend (CAB-1955)

FROM quay.io/keycloak/keycloak:26.8.2@sha256:7e66a96e4739239070aeaf72e4c5decf0f7f682cfc725b9f7ea2b336eaba38b3 AS builder

# Copy STOA theme (invalidate cache on theme changes)
COPY themes/stoa /opt/keycloak/themes/stoa

# Configure for PostgreSQL + production mode
ENV KC_DB=postgres
ENV KC_HEALTH_ENABLED=true
ENV KC_HTTP_ENABLED=true
ENV KC_FEATURES=token-exchange,dpop,par

# Build optimized image
RUN /opt/keycloak/bin/kc.sh build

# Application version baked at build time. docker-publish passes the release
# tag version; manual or local builds default to 0.0.0-dev.
ARG APP_VERSION=0.0.0-dev
RUN printf '%s\n' "${APP_VERSION}" | { read -r version || true; printf '%s\n' "${version:-0.0.0-dev}"; } > /opt/keycloak/stoa-version.txt

# Production image
FROM quay.io/keycloak/keycloak:26.8.2@sha256:7e66a96e4739239070aeaf72e4c5decf0f7f682cfc725b9f7ea2b336eaba38b3

# Preserve the project distribution notices in the runtime image.
COPY LICENSE NOTICE /usr/share/licenses/stoa/

# Copy built providers and themes
COPY --from=builder /opt/keycloak/ /opt/keycloak/

ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
