# =============================================================================
# STOA Platform - OpenSearch Sync Service
# =============================================================================
# Multi-stage build for minimal image size
# =============================================================================

FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30 AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --no-compile -r requirements.txt && \
    pip uninstall -y pip && \
    rm -rf /usr/local/lib/python3.12/ensurepip

# Drop unused extensions whose libraries are absent from distroless.
# uuid falls back to its pure Python implementation.
RUN cd /usr/local/lib/python3.12/lib-dynload && \
    rm -f _sqlite3.*.so _dbm.*.so _gdbm.*.so _curses.*.so _curses_panel.*.so \
          readline.*.so _tkinter.*.so _uuid.*.so

# Distroless provides glibc, OpenSSL, zlib and zstd. Copy the remaining
# CPython and libpq dependencies with their symlinks, licenses and metadata.
RUN set -eu; \
    status=/rootfs/var/lib/dpkg/status.d; \
    mkdir -p "$status" /rootfs/usr/local/bin; \
    cd /usr/local/bin; \
    cp -a python python3 python3.12 /rootfs/usr/local/bin/; \
    for pkg in libbz2-1.0 libffi8 liblzma5 libcrypt1 \
               libpq5 libldap2 libsasl2-2 libgssapi-krb5-2 libkrb5-3 \
               libk5crypto3 libkrb5support0 libcom-err2 libkeyutils1; do \
        dpkg-query -L "$pkg" | grep -E '/usr/lib/.*\.so(\.|$)|/copyright$' | xargs cp -a --parents -t /rootfs; \
        dpkg-query -s "$pkg" > "$status/$pkg"; \
        dpkg-query --control-show "$pkg" md5sums | grep -E 'usr/lib/.*\.so(\.|$)|/copyright$' > "$status/$pkg.md5sums"; \
    done; \
    cd /rootfs; \
    md5sum --check "$status"/*.md5sums

FROM gcr.io/distroless/cc-debian13@sha256:d3060f1f46d2e4b2e11b5dfc1244df4402ec9f3e3cc2ecca5eae6bd1ee76890a AS runtime
COPY --from=builder /rootfs/ /
COPY --from=builder /usr/local/lib/ /usr/local/lib/

WORKDIR /app
COPY sync_service.py .

ENV PATH=/usr/local/bin:/usr/bin:/bin \
    LD_LIBRARY_PATH=/usr/local/lib \
    PYTHONDONTWRITEBYTECODE=1

USER 1000

# Default command
ENTRYPOINT ["python", "sync_service.py"]
CMD ["--mode", "realtime"]

# Health check
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "sync_service.py", "--mode", "health"]

# Labels
LABEL org.opencontainers.image.title="STOA OpenSearch Sync Service" \
      org.opencontainers.image.description="Syncs PostgreSQL tools catalog to OpenSearch" \
      org.opencontainers.image.vendor="STOA Platform" \
      org.opencontainers.image.source="https://github.com/stoa-platform/stoa"
