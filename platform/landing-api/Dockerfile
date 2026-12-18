# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

# Keep CPython 3.12 and its native dependencies on the same Debian release.
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30 AS pythonbase

# Isolate Poetry and its dependencies from the application.
FROM pythonbase AS exporter
WORKDIR /app
COPY requirements-poetry.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements-poetry.txt
COPY pyproject.toml poetry.lock ./
RUN poetry export -f requirements.txt --output requirements.txt --without dev

FROM pythonbase AS builder
COPY --from=exporter /app/requirements.txt .
RUN pip install --no-cache-dir --no-compile --require-hashes -r requirements.txt && \
    pip uninstall -y pip && \
    rm -rf /usr/local/lib/python3.12/ensurepip

# Drop unused extensions whose libraries are absent from distroless.
# uuid falls back to its pure Python implementation.
RUN cd /usr/local/lib/python3.12/lib-dynload && \
    rm -f _sqlite3.*.so _dbm.*.so _gdbm.*.so _curses.*.so _curses_panel.*.so \
          readline.*.so _tkinter.*.so _uuid.*.so

# Copy the remaining CPython libraries with their symlinks, licenses and
# scanner metadata. Python slim already omits most Debian documentation.
RUN set -eu; \
    status=/rootfs/var/lib/dpkg/status.d; \
    mkdir -p "$status" /rootfs/usr/local/bin; \
    install -d -o 1000 -g 1000 /rootfs/app; \
    cd /usr/local/bin; \
    cp -a python python3 python3.12 uvicorn alembic /rootfs/usr/local/bin/; \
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

WORKDIR /app
COPY --chown=1000:1000 src/ ./src/
COPY --chown=1000:1000 alembic/ ./alembic/
COPY --chown=1000:1000 alembic.ini .

ENV PATH=/usr/local/bin:/usr/bin:/bin \
    LD_LIBRARY_PATH=/usr/local/lib \
    HOME=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src

USER 1000:1000
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8080/health', timeout=3).close()"]

ENTRYPOINT []
CMD ["uvicorn", "control_plane.main:app", "--host", "0.0.0.0", "--port", "8080"]
