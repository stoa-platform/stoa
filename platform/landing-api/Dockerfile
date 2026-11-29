# syntax=docker/dockerfile:1
# STOA Control Plane - Multi-stage build

# ─────────────────────────────────────────────────────────────────
# Builder stage - install dependencies
# ─────────────────────────────────────────────────────────────────
# python:3.12-slim
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30 AS builder

WORKDIR /app

# Install build dependencies
COPY requirements-poetry.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements-poetry.txt

# Copy dependency files
COPY pyproject.toml poetry.lock* ./

# Export to requirements.txt (no dev dependencies)
RUN poetry export -f requirements.txt --output requirements.txt --without dev

# ─────────────────────────────────────────────────────────────────
# Production stage
# ─────────────────────────────────────────────────────────────────
# python:3.12-slim
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30

WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements from builder and install
COPY --from=builder /app/requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

# Copy application code
COPY src/ ./src/
COPY alembic/ ./alembic/
COPY alembic.ini .

# Create non-root user
RUN useradd -m -u 1000 stoa && chown -R stoa:stoa /app
USER stoa

# Health check
HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
    CMD curl -f http://localhost:8080/health || exit 1

# Run with uvicorn
EXPOSE 8080
ENV PYTHONPATH=/app/src

CMD ["uvicorn", "control_plane.main:app", "--host", "0.0.0.0", "--port", "8080"]
