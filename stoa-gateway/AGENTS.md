# STOA Gateway (Rust)

## Overview
Rust implementation of the unified STOA gateway. It superseded the retired Python gateway. See [ADR-024 gateway modes](../docs/architecture/gateway-deployment-modes.md) for edge-mcp, sidecar, proxy and shadow.

## Capabilities
Includes MCP discovery, tool proxy, JWT/OAuth2 auth, SSE transport, Prometheus metrics.

## Tech Stack
- Rust 2021 edition, Tokio 1 (async runtime), Axum 0.7 (web framework)
- serde/serde_json (serialization), Figment (layered config: YAML + env)
- jsonwebtoken 10 (JWT), reqwest 0.12 (HTTP client)
- moka 0.12 (in-memory cache for API keys + JWKS)
- prometheus 0.13, tracing/tracing-subscriber (structured JSON logging)
- tokio-stream, futures (SSE streams)

## Directory Structure
```
src/
├── main.rs              # Entry point + Axum router setup
├── main_wiring.rs       # Dependency injection / AppState construction
├── state.rs             # AppState (shared application state)
├── config.rs            # Figment-based layered configuration
├── metrics.rs           # Prometheus metrics registry
├── rate_limit.rs        # Rate limiting
├── auth/                # API key auth (api_key.rs), OAuth2, Keycloak OIDC
├── control_plane/       # Client for control-plane-api, tool proxy
├── handlers/            # Admin handlers
├── mcp/                 # MCP protocol implementation
│   ├── discovery.rs     # Capabilities, health, discovery
│   ├── session.rs       # Session management
│   ├── sse.rs           # Server-Sent Events transport
│   ├── handlers.rs      # Tool call, tool list
│   └── tools/           # proxy_tool, stoa_tools
├── proxy/               # Dynamic proxy, webmethods integration
├── routes/              # Route definitions
└── uac/                 # Universal API Contract
```

## Feature Flags (ADR-041 Phase 3)

Optional Cargo features for community/enterprise image split:

| Feature | Crate | Purpose | Build Dep |
|---------|-------|---------|-----------|
| `kafka` | rdkafka | Kafka metering | cmake, libsasl2-dev |
| `k8s` | kube, k8s-openapi, schemars | K8s CRD watcher | None |

Note: OpenTelemetry is always compiled in. No-op when `STOA_OTEL_ENDPOINT` is absent.

Default features: **none** (community image — lean, no optional deps).

```bash
# Community build (default)
cargo build --release

# Enterprise build (all features)
cargo build --release --features "kafka,k8s"

# Docker: community
docker build -t stoa-gateway:community .

# Docker: enterprise
docker build --build-arg FEATURES="kafka,k8s" -t stoa-gateway:enterprise .
```

## Development
```bash
cargo check              # Fast compile check
cargo test               # Run tests (default features)
cargo test --features k8s # Run tests with K8s feature
cargo clippy             # Lint
cargo fmt --check        # Format check
cargo run                # Run server
```

Note: `cargo test --all-features` requires cmake (for rdkafka). Use `cargo test` locally.

## Dependencies
- **Depends on**: control-plane-api (config/tool sync), Keycloak (JWT verification)
- **Depended on by**: gateway clients using REST or MCP

## Rules

See the [Rust style guide](../.claude/docs/code-style-rust.md), [gateway benchmarks](../.claude/docs/gateway-arena.md), [gateway adapters](../.claude/docs/gateway-adapters.md) and [MCP OAuth guide](../.claude/docs/mcp-oauth.md).

- Clippy warnings fail CI. Justify every `#[allow(...)]`.
- Run `RUSTFLAGS=-Dwarnings cargo clippy --all-targets --all-features -- -D warnings` and `cargo fmt --check` to match CI.
- SAST denies `clippy::todo`, `clippy::unimplemented` and `clippy::dbg_macro`.
- Use the toolchain in `rust-toolchain.toml`, including for `cargo fmt`.
- Use `anyhow` for application errors, `thiserror` for library errors and prefer `?` for propagation.
- Put tests in inline `#[cfg(test)] mod tests` modules and use `#[tokio::test]` for async tests.
- `cargo test --all-features` requires librdkafka (brew or apt). `cargo test` suffices locally.
- For OAuth, publish the canonical issuer (`Config::keycloak_issuer_url`, also used to validate `iss`) in `authorization_servers`, never the gateway or the internal Keycloak URL. Return 503 when it is not configured. Serve no authorization server metadata at the gateway root (404). Strip `scope` during DCR. Exempt `/.well-known/*`, `/oauth/*` and `/mcp/*` from mTLS.
- Arena benchmarks use L0 (30-minute k6), L1 (AI readiness) and L2 (15-minute critical user journeys). Use the local echo backend for fair comparisons.
