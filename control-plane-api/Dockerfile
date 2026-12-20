# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

# ==============================================================================
# Control Plane API: multi-stage build onto a distroless runtime (CAB-2353)
# ==============================================================================
#
#   1. builder       python:3.11-slim: installs the hash-locked dependencies
#                    into /usr/local next to CPython, then drops pip and the
#                    extension modules whose system libraries are not shipped.
#   2. runtime-libs  debian:trixie-slim: downloads the few shared libraries
#                    CPython and the wheels load, and records them in
#                    /var/lib/dpkg/status.d so image scanners still see them.
#   3. runtime       gcr.io/distroless/cc-debian13: glibc, OpenSSL, libgcc,
#                    libstdc++, zlib, CA certificates. No shell, no package
#                    manager, no util-linux, perl, tar or login tools.
#
# gcr.io/distroless/python3-* is not used: it ships Debian's own Python
# (3.11 on Debian 12, 3.13 on Debian 13), whose packages carry more scanner
# findings than this whole image. CPython stays the python:3.11-slim build.
# ==============================================================================

# --- Stage 1: dependencies ----------------------------------------------------
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS builder

# Install Python dependencies (pip is removed afterwards: not needed at runtime,
# and this keeps its vendored libraries out of the scanned image)
# requirements-lock.txt pins every package of requirements.txt, with pip,
# setuptools, jaraco.context and wheel, by version and hash.
WORKDIR /build
COPY requirements-lock.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements-lock.txt && \
    find /usr/local/lib -path '*/setuptools/_vendor/jaraco.context-*.dist-info' -exec rm -rf {} + && \
    find /usr/local/lib -path '*/setuptools/_vendor/wheel-*.dist-info' -exec rm -rf {} + && \
    pip uninstall -y pip && \
    rm -rf /usr/local/lib/python3.11/ensurepip /usr/local/bin/pip*

# Drop the extension modules whose system libraries the runtime does not
# carry: SQLite (tests only), dbm/gdbm, curses, readline, Tk, and libuuid
# (the uuid module falls back to its pure Python implementation).
RUN cd /usr/local/lib/python3.11/lib-dynload && \
    rm -f _sqlite3.*.so _dbm.*.so _gdbm.*.so _curses.*.so _curses_panel.*.so \
          readline.*.so _tkinter.*.so _uuid.*.so && \
    mkdir -p /rootfs-app/app

# --- Stage 2: shared libraries loaded by CPython and the wheels ----------------
# ldd over /usr/local: libbz2 (bz2), libffi (ctypes, cffi), liblzma (lzma) and
# libcrypt (crypt). glibc, OpenSSL, zlib, libzstd, libgcc and libstdc++ come with
# the distroless base.
# libssl3t64 was pinned to the trixie-security build while the distroless base
# shipped 3.5.9-1~deb13u1 (CVE-2026-107494, CVE-2026-124709). The current base
# digest carries 3.5.10-1~deb13u1, the same build, so the pin is redundant and
# can be removed in a follow-up. Until then its libssl/libcrypto files and its
# status.d entries overwrite the identical base ones.
# Each package is recorded in status.d with its control fields and md5sums, as
# in the distroless base. libssl3t64 also keeps its changelogs: the base ships
# them, and they must match the new md5sums.
# Versions are pinned to the trixie packages current for this base digest; a
# Debian update makes the download fail and must be reviewed with the bump.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS runtime-libs
WORKDIR /debs
RUN apt-get update && \
    apt-get download libbz2-1.0=1.0.8-6 libffi8=3.4.8-2 liblzma5=5.8.1-1+deb13u2 \
      libcrypt1=1:4.4.38-1 libssl3t64=3.5.10-1~deb13u1 && \
    mkdir -p /rootfs/var/lib/dpkg/status.d && \
    for deb in ./*.deb; do \
      pkg="$(dpkg-deb --field "$deb" Package)" && \
      dpkg-deb --extract "$deb" /rootfs && \
      dpkg-deb --field "$deb" > "/rootfs/var/lib/dpkg/status.d/$pkg" && \
      dpkg-deb --info "$deb" md5sums > "/rootfs/var/lib/dpkg/status.d/$pkg.md5sums" ; \
    done && \
    find /rootfs/usr/share/doc -type f ! -name copyright ! -path '*/doc/libssl3t64/*' -delete && \
    rm -rf /rootfs/usr/share/lintian /rootfs/usr/share/man /var/lib/apt/lists/*

# --- Stage 3: runtime (default target, published and scanned) -------------------
FROM gcr.io/distroless/cc-debian13@sha256:d3060f1f46d2e4b2e11b5dfc1244df4402ec9f3e3cc2ecca5eae6bd1ee76890a AS runtime

# Preserve the project distribution notices in the runtime image.
COPY LICENSE NOTICE /usr/share/licenses/stoa/

COPY --from=runtime-libs /rootfs/ /
COPY --from=builder /usr/local/ /usr/local/

# /app and the application files stay owned by UID 1000, as before (the base
# has no passwd entry for it, and k8s runAsNonRoot checks the number).
COPY --from=builder --chown=1000:1000 /rootfs-app/ /
WORKDIR /app
COPY --chown=1000:1000 src/ ./src/
COPY --chown=1000:1000 scripts/ ./scripts/
COPY --chown=1000:1000 alembic.ini ./
COPY --chown=1000:1000 alembic/ ./alembic/

# CPython lives in /usr/local (python:3.11-slim layout). The base has no
# ld.so.cache, so libpython is found through LD_LIBRARY_PATH. HOME matches the
# former stoa user's home.
ENV PATH=/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin \
    LD_LIBRARY_PATH=/usr/local/lib \
    LANG=C.UTF-8 \
    HOME=/app

# Environment variables with defaults
# Override at runtime with Docker environment flags or Kubernetes ConfigMap/Secrets

# Application version served by /health. docker-publish passes the release tag
# (or the pyproject version on manual dispatch). Local builds default to 0.0.0-dev.
ARG APP_VERSION=0.0.0-dev
ENV VERSION=${APP_VERSION:-0.0.0-dev}

# Python optimization
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Core Configuration
ENV BASE_DOMAIN=gostoa.dev \
    ENVIRONMENT=production \
    DEBUG=false \
    LOG_LEVEL=INFO \
    LOG_FORMAT=json

# Keycloak Authentication
ENV KEYCLOAK_URL=https://auth.gostoa.dev \
    KEYCLOAK_REALM=stoa \
    KEYCLOAK_CLIENT_ID=control-plane-api \
    KEYCLOAK_CLIENT_SECRET="" \
    KEYCLOAK_VERIFY_SSL=true

# GitLab Integration
ENV GITLAB_URL=https://gitlab.com \
    GITLAB_TOKEN="" \
    GITLAB_PROJECT_ID="" \
    GITLAB_WEBHOOK_SECRET="" \
    GITLAB_DEFAULT_BRANCH=main

# Kafka/Redpanda
ENV KAFKA_BOOTSTRAP_SERVERS=redpanda.stoa-system.svc.cluster.local:9092 \
    KAFKA_SECURITY_PROTOCOL=PLAINTEXT \
    KAFKA_SASL_MECHANISM="" \
    KAFKA_SASL_USERNAME="" \
    KAFKA_SASL_PASSWORD=""

# API Gateway
ENV GATEWAY_URL=https://vps-wm.gostoa.dev \
    GATEWAY_ADMIN_USER=Administrator \
    GATEWAY_ADMIN_PASSWORD=""

# CORS
ENV CORS_ORIGINS=https://console.gostoa.dev,http://localhost:3000,http://localhost:5173

# Rate Limiting
ENV RATE_LIMIT_REQUESTS=100 \
    RATE_LIMIT_WINDOW_SECONDS=60

# Expose port
EXPOSE 8000

# Switch to non-root user (numeric UID and GID: k8s runAsNonRoot checks the
# number, and the group keeps the process off gid 0)
USER 1000:1000

# Health check: exec form, Python only (no shell or curl in the image)
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=5)"]

# Run the application (the base image entrypoint is empty: exec form only)
ENTRYPOINT []
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
