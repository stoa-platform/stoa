# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

# ==============================================================================
# STOA Gateway — Optimized Multi-Stage Build with cargo-chef
# ==============================================================================
#
# cargo-chef splits the build into stages:
#   1. chef     — Alpine Rust toolchain (musl) with cargo-chef and C build tools
#   2. planner  — analyse deps from Cargo.toml/Cargo.lock
#   3. builder  — build deps (cached), then build a static musl binary
#   4. runtime-debian — Debian slim with a shell and curl, for the local
#                       compose files and e2e tests whose healthchecks run
#                       curl inside the container (`target: runtime-debian`)
#   5. runtime  — distroless/static, no libc, no shell, no package manager:
#                 default target, the image CI publishes and scans
#
# The binary is statically linked against musl (CAB-2353): the runtime image
# carries no glibc, OpenSSL, libgcc or libstdc++ packages. TLS is rustls with
# aws-lc-rs or ring, built into the binary. librdkafka (kafka feature) and
# zlib are linked statically as well.
#
# Dependency layer is rebuilt only when Cargo.toml or Cargo.lock changes.
# Source-only changes skip dep compilation entirely.
#
# Build:
#   docker buildx build --platform linux/amd64 -t stoa-gateway:latest .
#   (add linux/arm64 for local Mac dev if needed)
# ==============================================================================

# --- Stage 1: Toolchain -------------------------------------------------------
FROM rust:1.100-alpine@sha256:8d0e82abfdf9a38071e07cabc5afba4ddbe077631a80e4e742a760c38beadc33 AS chef
# musl-dev and g++: C/C++ sources of aws-lc-sys, ring, zstd-sys and librdkafka.
# cmake, make, perl: librdkafka (kafka) and the native parts of pingora.
# zlib-static: libz-sys links zlib statically into the musl binary.
# curl-dev: headers only; librdkafka includes curl.h even when built
# WITH_CURL=0, and nothing links libcurl.
# git: the regorus build script runs `git rev-parse HEAD`.
RUN apk add --no-cache musl-dev g++ make cmake perl pkgconf linux-headers \
      zlib-dev zlib-static curl-dev git && \
    cargo install cargo-chef --locked
ENV LIBZ_SYS_STATIC=1 \
    PKG_CONFIG_ALL_STATIC=1

# --- Stage 2: Plan dependencies -----------------------------------------------
FROM chef AS planner
WORKDIR /app
COPY Cargo.toml Cargo.lock* ./
COPY crates ./crates
COPY src ./src
COPY policies ./policies
COPY benches ./benches
COPY build.rs ./
COPY proto ./proto
RUN cargo chef prepare --recipe-path recipe.json

# --- Stage 3: Build -----------------------------------------------------------
FROM chef AS builder

# Feature flags for community/enterprise image split (ADR-041 Phase 3)
#   empty   = community (default — lean image, no optional deps)
#   kafka   = Kafka metering (librdkafka built with cmake)
#   k8s     = K8s CRD watcher (kube, k8s-openapi)
#   pingora = Pingora connection pool (pingora-core)
# Example: docker build --build-arg FEATURES="kafka,pingora" .
ARG FEATURES=""
# Companion profile: disable Cargo defaults explicitly, including future defaults.
ARG NO_DEFAULT_FEATURES=false

WORKDIR /app

# Cook dependencies (cached unless Cargo.toml/Cargo.lock change)
COPY --from=planner /app/recipe.json recipe.json
RUN if [ "${NO_DEFAULT_FEATURES}" = true ]; then set -- --no-default-features; else set --; fi && \
    cargo chef cook --locked --release --features "${FEATURES}" "$@" --recipe-path recipe.json

# Cache-bust: ensures source changes always trigger recompilation
# (GHA Docker layer cache can otherwise serve stale compiled artifacts)
ARG CACHEBUST=unknown
RUN echo "Build revision: ${CACHEBUST}"

# Build the actual application (only this layer rebuilds on src changes).
# The build fails if the binary asks for a dynamic loader or a shared library.
COPY Cargo.toml Cargo.lock* ./
COPY crates ./crates
COPY src ./src
COPY policies ./policies
COPY benches ./benches
COPY build.rs ./
COPY proto ./proto
RUN if [ "${NO_DEFAULT_FEATURES}" = true ]; then set -- --no-default-features; else set --; fi && \
    cargo build --locked --release --features "${FEATURES}" "$@" && \
    strip target/release/stoa-gateway && \
    ! readelf -l target/release/stoa-gateway | grep -q 'Requesting program interpreter' && \
    ! readelf -d target/release/stoa-gateway | grep -q NEEDED

# --- Stage 4: Debian runtime (local compose and e2e only) ----------------------
# Not published: CI builds the default target below. Kept for the compose
# files and e2e tests that run curl inside the container. The binary is static.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS runtime-debian

# Preserve the project distribution notices in the runtime image.
COPY LICENSE NOTICE /usr/share/licenses/stoa/

RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
    && rm -rf /var/lib/apt/lists/*

# UID 1000 for k8s runAsNonRoot compatibility
RUN groupadd -r -g 1000 stoa && useradd -r -u 1000 -g stoa -d /app stoa

WORKDIR /app

COPY --from=builder /app/target/release/stoa-gateway /app/stoa-gateway
RUN chown -R stoa:stoa /app \
    && install -d -m 0700 -o stoa -g stoa /tmp/stoa-poc-floors

USER 1000
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

ENV STOA_HOST=0.0.0.0 \
    STOA_PORT=8080 \
    STOA_LOG_LEVEL=info \
    STOA_LOG_FORMAT=json

ENTRYPOINT ["/app/stoa-gateway"]

# --- Stage 5: Runtime (default target, published and scanned) ------------------
# distroless/static: CA certificates, tzdata, /etc/passwd and /tmp only. No
# libc (the binary is static), no shell, no package manager, no curl.
# Kubernetes probes /health/live and /health/ready over HTTP.
FROM gcr.io/distroless/static-debian13@sha256:4c2cd1dee442c9a99924a378c7c126fac8fef14771579ef567c3f2bdd7a5122a AS runtime

COPY LICENSE NOTICE /usr/share/licenses/stoa/

WORKDIR /app

# Owned by root: the runtime user can execute the binary, not replace it.
COPY --from=builder /app/target/release/stoa-gateway /app/stoa-gateway

# Numeric on purpose: the base has no passwd entry for 1000, and k8s
# runAsNonRoot checks the number. The group is explicit so the process does
# not run with gid 0.
USER 1000:1000
EXPOSE 8080

ENV STOA_HOST=0.0.0.0 \
    STOA_PORT=8080 \
    STOA_LOG_LEVEL=info \
    STOA_LOG_FORMAT=json

ENTRYPOINT ["/app/stoa-gateway"]
