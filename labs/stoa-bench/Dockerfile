# python:3.11-slim-bookworm
FROM python:3.11-slim-bookworm@sha256:94a8fee35252d06ab75856f15f12c7bae67b10e8a6da93c7fded82b2610926cd AS base

# Non-root user
RUN groupadd -g 12345 bench && useradd -u 12345 -g bench -s /bin/sh bench

WORKDIR /bench

# Install dependencies (including pytest — needed at runtime for CUJ execution)
# requirements.lock: hash-pinned runtime deps from pyproject.toml plus the
# dev extras. The project itself is not installed: runner.py runs from /bench.
COPY pyproject.toml requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

# Copy source
COPY scoring/ scoring/
COPY tests/ tests/
COPY config/ config/
COPY runner.py .

# Ensure bench user owns the workdir
RUN chown -R bench:bench /bench

# History dir for L3 JSONL (mounted as emptyDir in K8s)
RUN mkdir -p /tmp/stoa-bench-history /tmp/stoa-bench-results && \
    chown -R bench:bench /tmp/stoa-bench-history /tmp/stoa-bench-results

USER bench

ENTRYPOINT ["python", "/bench/runner.py"]
CMD ["--cron"]
