FROM python:3.11-slim@sha256:db20d8506e2f15b6db39b40b6015ca46bae855dec6dd326d462cfe79ae972893 AS builder

RUN pip install --no-cache-dir --no-compile requests==2.31.0 && \
    pip uninstall -y pip setuptools wheel && \
    rm -rf /usr/local/lib/python3.11/ensurepip

# Drop unused extensions whose libraries are absent from distroless.
# The uuid module falls back to its pure Python implementation.
RUN cd /usr/local/lib/python3.11/lib-dynload && \
    rm -f _sqlite3.*.so _dbm.*.so _gdbm.*.so _curses.*.so _curses_panel.*.so \
          readline.*.so _tkinter.*.so _uuid.*.so

# Preserve library symlinks, licenses and scanner metadata from Debian 13.
RUN set -eu; \
    status=/rootfs/var/lib/dpkg/status.d; \
    mkdir -p "$status" /rootfs/usr/local/bin; \
    cd /usr/local/bin; \
    cp -a python python3 python3.11 /rootfs/usr/local/bin/; \
    for pkg in libbz2-1.0 libffi8 liblzma5 libcrypt1; do \
        dpkg-query -L "$pkg" | grep -E '/usr/lib/.*\.so\.|/copyright$' | xargs cp -a --parents -t /rootfs; \
        dpkg-query -s "$pkg" > "$status/$pkg"; \
        dpkg-query --control-show "$pkg" md5sums | grep -E 'usr/lib/|/copyright$' > "$status/$pkg.md5sums"; \
    done; \
    cd /rootfs; \
    md5sum --check "$status"/*.md5sums

FROM gcr.io/distroless/cc-debian13@sha256:d3060f1f46d2e4b2e11b5dfc1244df4402ec9f3e3cc2ecca5eae6bd1ee76890a AS runtime
COPY --from=builder /rootfs/ /
COPY --from=builder /usr/local/lib/ /usr/local/lib/

LABEL org.opencontainers.image.source="https://github.com/stoa-platform/stoa"
LABEL org.opencontainers.image.description="STOA Traffic Generator"

COPY scripts/traffic/continuous-heartbeat.py /app/heartbeat.py

WORKDIR /app

ENV PATH=/usr/local/bin:/usr/bin:/bin \
    LD_LIBRARY_PATH=/usr/local/lib \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER nobody

ENTRYPOINT ["python", "heartbeat.py"]
