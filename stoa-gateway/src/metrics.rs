//! Gateway Metrics
//!
//! Prometheus metrics for the STOA Gateway:
//! - HTTP request counters and latency histograms (all endpoints)
//! - MCP tool call duration histograms
//! - SSE connection duration
//! - Rate limit and session gauges

use std::collections::{HashMap, HashSet};
use std::sync::Arc;

use once_cell::sync::Lazy;
use parking_lot::Mutex;
use prometheus::{
    core::Collector, proto::MetricFamily, register_counter_vec, register_gauge, register_gauge_vec,
    register_histogram_vec, register_int_counter, register_int_counter_vec, CounterVec, Gauge,
    GaugeVec, HistogramVec, IntCounter, IntCounterVec, IntGaugeVec, Opts,
};

use crate::resilience::CircuitState;

pub(crate) static LLM_CONCURRENCY_REJECTIONS: Lazy<IntCounterVec> = Lazy::new(|| {
    register_int_counter_vec!(
        "stoa_llm_concurrency_rejections_total",
        "LLM requests refused at concurrency limits",
        &["provider", "reason"]
    )
    .unwrap()
});

pub(crate) struct SnapshotMetrics {
    pub failures: IntCounter,
    pub unavailable: IntCounterVec,
}

impl Default for SnapshotMetrics {
    fn default() -> Self {
        let unavailable = IntCounterVec::new(
            Opts::new(
                "stoa_subscription_snapshot_unavailable_total",
                "Subscription decisions refused with HTTP 503",
            ),
            &["reason"],
        )
        .unwrap();
        for reason in ["missing", "expired"] {
            unavailable.with_label_values(&[reason]);
        }
        Self {
            failures: IntCounter::new(
                "stoa_subscription_snapshot_sync_failures_total",
                "Failed subscription downloads, checks or saves",
            )
            .unwrap(),
            unavailable,
        }
    }
}

impl SnapshotMetrics {
    // Scrape-local gauges keep concurrent scrapes from mixing two generations.
    pub fn collect(&self, (generation, age): (u64, i64)) -> Vec<MetricFamily> {
        let mut families = self.failures.collect();
        families.extend(self.unavailable.collect());
        for (name, help, value) in [
            (
                "stoa_subscription_snapshot_generation",
                "Published generation or zero",
                generation as f64,
            ),
            (
                "stoa_subscription_snapshot_age_seconds",
                "Age since production or -1 without snapshot",
                age as f64,
            ),
        ] {
            let gauge = Gauge::new(name, help).unwrap();
            gauge.set(value);
            families.extend(gauge.collect());
        }
        families
    }
}

pub(crate) static BULKHEAD_IN_FLIGHT: Lazy<prometheus::IntGauge> = Lazy::new(|| {
    prometheus::register_int_gauge!(
        "stoa_bulkhead_in_flight",
        "Published requests counted only when at least one concurrency limit is enabled. With both limits disabled the gauge stays zero regardless of traffic."
    )
    .unwrap()
});
pub(crate) static BULKHEAD_REJECTIONS: Lazy<IntCounterVec> = Lazy::new(|| {
    let counts = register_int_counter_vec!(
        "stoa_bulkhead_rejections_total",
        "Published requests refused at concurrency limits",
        &["scope"]
    )
    .unwrap();
    for scope in ["api", "consumer"] {
        counts.with_label_values(&[scope]);
    }
    counts
});

// === HTTP Metrics (all requests) ===

/// Counter of all HTTP requests by method, normalized route, and status code.
pub static HTTP_REQUESTS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_http_requests_total",
        "Total number of HTTP requests",
        &["method", "http_route", "status"]
    )
    .expect("Failed to create stoa_http_requests_total metric")
});

/// Histogram of HTTP request durations in seconds.
pub static HTTP_REQUEST_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_http_request_duration_seconds",
        "Duration of HTTP requests in seconds",
        &["method", "http_route"],
        vec![0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
    )
    .expect("Failed to create stoa_http_request_duration_seconds metric")
});

// === Tool Metrics ===

/// Histogram of MCP tool call durations in seconds
pub static MCP_TOOL_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_mcp_tool_duration_seconds",
        "Duration of MCP tool calls",
        &["tool", "tenant", "status"],
        vec![0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
    )
    .expect("Failed to create stoa_mcp_tool_duration_seconds metric")
});

/// Counter of MCP tool calls.
pub static MCP_TOOL_CALLS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_mcp_tools_calls_total",
        "Total number of MCP tool calls",
        &["tool", "tenant", "status"]
    )
    .expect("Failed to create stoa_mcp_tools_calls_total metric")
});

// === Tool Policy Metrics ===

const TOOL_POLICY_READINESS_REASONS: [&str; 4] = [
    "ok",
    "policy_not_loaded",
    "policy_stale",
    "trust_set_not_loaded",
];

pub(crate) fn new_tool_policy_refresh_failures() -> IntCounterVec {
    use crate::control_plane::tool_permissions::PermissionDenyReason;

    let failures = IntCounterVec::new(
        Opts::new(
            "stoa_tool_policy_refresh_failures_total",
            "Failed tool policy loads and refreshes (including on-demand refreshes) by cause",
        ),
        &["reason"],
    )
    .expect("Failed to create tool policy refresh failure counter");
    for reason in PermissionDenyReason::ALL {
        failures.with_label_values(&[reason.as_str()]);
    }
    failures
}

pub(crate) fn collect_tool_policy_metrics(
    readiness_failure: Option<&str>,
    refresh_failures: &IntCounterVec,
) -> Vec<MetricFamily> {
    let readiness = IntGaugeVec::new(
        Opts::new(
            "stoa_tool_policy_readiness",
            "Current gateway tool policy readiness reason (1 for the active reason)",
        ),
        &["reason"],
    )
    .expect("Failed to create tool policy readiness gauge");
    let active = readiness_failure.unwrap_or("ok");
    for reason in TOOL_POLICY_READINESS_REASONS {
        readiness
            .with_label_values(&[reason])
            .set(i64::from(reason == active));
    }

    let mut families = readiness.collect();
    families.extend(refresh_failures.collect());
    families
}

// === SSE Metrics ===

/// Histogram of SSE connection durations in seconds
pub static MCP_SSE_CONNECTION_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_mcp_sse_connection_duration_seconds",
        "Duration of SSE connections",
        &["tenant"],
        vec![1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1800.0]
    )
    .expect("Failed to create stoa_mcp_sse_connection_duration_seconds metric")
});

/// Gauge of active SSE connections
pub static MCP_SSE_CONNECTIONS_ACTIVE: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_mcp_sse_connections_active",
        "Number of active SSE connections"
    )
    .expect("Failed to create stoa_mcp_sse_connections_active metric")
});

// === Audit Forwarding Metrics ===

pub static AUDIT_SPOOL_DEPTH: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_audit_spool_depth",
        "Audit events waiting to be accepted by the Control Plane"
    )
    .expect("Failed to create stoa_audit_spool_depth metric")
});

pub static AUDIT_SPOOL_OLDEST_AGE_SECONDS: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_audit_spool_oldest_age_seconds",
        "Age of the oldest audit event waiting to be accepted"
    )
    .expect("Failed to create stoa_audit_spool_oldest_age_seconds metric")
});

/// Audit events that will never reach the Control Plane, by reason.
pub static AUDIT_GAPS_TOTAL: Lazy<IntCounterVec> = Lazy::new(|| {
    register_int_counter_vec!(
        "stoa_audit_gaps_total",
        "Audit events that cannot be forwarded to the Control Plane",
        &["reason"]
    )
    .expect("Failed to create stoa_audit_gaps_total metric")
});

/// Refusals missing from the decision journal, by reason: `budget` | `capacity` | `write_failed`.
pub static DECISION_JOURNAL_SKIPPED_TOTAL: Lazy<IntCounterVec> = Lazy::new(|| {
    register_int_counter_vec!(
        "stoa_decision_journal_skipped_total",
        "Authentication and consumer quota refusals not written to the decision journal",
        &["reason"]
    )
    .expect("Failed to create stoa_decision_journal_skipped_total metric")
});

// === Session Metrics ===

/// Gauge of active MCP sessions
pub static MCP_SESSIONS_ACTIVE: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!("stoa_mcp_sessions_active", "Number of active MCP sessions")
        .expect("Failed to create stoa_mcp_sessions_active metric")
});

// === Tool Expansion Metrics (CAB-2113 Phase 0) ===

/// Counter of catalog tool refresh cycles by expansion mode and outcome.
/// `mode` = `coarse` | `per-op`. `result` = `ok` | `err`.
pub static TOOL_EXPANSION_REFRESH_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_gateway_tool_expansion_refresh_total",
        "Total catalog tool refresh cycles by expansion mode and outcome",
        &["mode", "result"]
    )
    .expect("Failed to create stoa_gateway_tool_expansion_refresh_total metric")
});

/// Gauge of tools registered by the most recent refresh, by expansion mode.
pub static TOOL_EXPANSION_OPS_REGISTERED: Lazy<GaugeVec> = Lazy::new(|| {
    register_gauge_vec!(
        "stoa_gateway_tool_expansion_ops_registered",
        "Tools registered at last refresh cycle, by expansion mode",
        &["mode"]
    )
    .expect("Failed to create stoa_gateway_tool_expansion_ops_registered metric")
});

/// Counter of expansion refresh errors by coarse reason category.
/// `reason` = `transport` | `parse` | `upstream_status` | `empty_catalog`.
pub static TOOL_EXPANSION_ERRORS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_gateway_tool_expansion_errors_total",
        "Total expansion refresh errors by coarse reason",
        &["reason"]
    )
    .expect("Failed to create stoa_gateway_tool_expansion_errors_total metric")
});

// === TCP Early Filter Metrics (CAB-1830) ===

/// Counter of TCP connections rejected before HTTP processing.
pub static TCP_CONNECTIONS_REJECTED_PRE_TLS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_tcp_connections_rejected_pre_tls_total",
        "TCP connections rejected before TLS/HTTP processing",
        &["reason"]
    )
    .expect("Failed to create stoa_tcp_connections_rejected_pre_tls_total metric")
});

// === Rate Limit Metrics ===

/// Counter of rate limit hits
pub static RATE_LIMIT_HITS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_rate_limit_hits_total",
        "Total number of rate limit hits",
        &["tenant"]
    )
    .expect("Failed to create stoa_rate_limit_hits_total metric")
});

/// Gauge of rate limiter bucket count
pub static RATE_LIMIT_BUCKETS: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_rate_limit_buckets",
        "Number of active rate limit buckets"
    )
    .expect("Failed to create stoa_rate_limit_buckets metric")
});

// === Circuit Breaker Metrics (ADR-025) ===

/// Gauge of circuit breaker state per upstream.
/// Values: 0 = closed, 1 = open, 2 = half_open
pub static CIRCUIT_BREAKER_STATE: Lazy<GaugeVec> = Lazy::new(|| {
    register_gauge_vec!(
        "stoa_circuit_breaker_state",
        "Circuit breaker state per upstream (0=closed, 1=open, 2=half_open)",
        &["upstream"]
    )
    .expect("Failed to create stoa_circuit_breaker_state metric")
});

/// Counter of circuit breaker state transitions per upstream.
pub static CIRCUIT_BREAKER_TRANSITIONS_TOTAL: Lazy<IntCounterVec> = Lazy::new(|| {
    register_int_counter_vec!(
        "stoa_circuit_breaker_transitions_total",
        "Total circuit breaker state transitions per upstream",
        // The client indexes series by concatenated values, without separators. The
        // free-form label must stay last, after the prefix-free state names.
        &["from", "to", "upstream"]
    )
    .expect("Failed to create stoa_circuit_breaker_transitions_total metric")
});

// === mTLS Metrics (CAB-864) ===

/// Counter of mTLS certificate validation outcomes.
pub static MTLS_VALIDATIONS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_mtls_validations_total",
        "Total mTLS certificate validations",
        &["result", "tenant"]
    )
    .expect("Failed to create stoa_mtls_validations_total metric")
});

/// Counter of RFC 8705 certificate-token binding checks.
pub static MTLS_BINDING_CHECKS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_mtls_binding_checks_total",
        "Total RFC 8705 certificate-token binding checks",
        &["result"]
    )
    .expect("Failed to create stoa_mtls_binding_checks_total metric")
});

/// Gauge of certificates expiring within 30 days.
pub static MTLS_CERTS_EXPIRING_SOON: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_mtls_certs_expiring_soon",
        "Number of certificates expiring within 30 days"
    )
    .expect("Failed to create stoa_mtls_certs_expiring_soon metric")
});

// === Guardrails Metrics (CAB-707) ===

/// Counter of PII detections in tool call arguments.
pub static GUARDRAILS_PII_DETECTED: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_guardrails_pii_detected_total",
        "Total PII detections in tool call arguments",
        &["action"]
    )
    .expect("Failed to create stoa_guardrails_pii_detected_total metric")
});

/// Counter of prompt injection attempts blocked.
pub static GUARDRAILS_INJECTION_BLOCKED: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_guardrails_injection_blocked_total",
        "Total prompt injection attempts blocked",
        &["tool"]
    )
    .expect("Failed to create stoa_guardrails_injection_blocked_total metric")
});

/// Counter of content filter events (CAB-1337 Phase 1).
/// Labels: action=blocked|sensitive, category=financial|medical|violence|malware
pub static GUARDRAILS_CONTENT_FILTERED: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_guardrails_content_filtered_total",
        "Total content filter events by action and category",
        &["action", "category"]
    )
    .expect("Failed to create stoa_guardrails_content_filtered_total metric")
});

pub const GUARDRAILS_FULL_DEPLOYMENT_MODES: [&str; 5] =
    ["edge-mcp", "sidecar", "proxy", "shadow", "unknown"];
pub const GUARDRAILS_FULL_SURFACES: [&str; 4] = ["mcp", "api_proxy", "dynamic_proxy", "ws_proxy"];
pub const GUARDRAILS_FULL_GUARDRAILS: [&str; 5] = [
    "pii",
    "injection",
    "prompt_guard",
    "content_filter",
    "rate_limit",
];
pub const GUARDRAILS_FULL_DECISIONS: [&str; 4] = ["allow", "redact", "block", "error"];

const GUARDRAILS_FULL_ZERO_INIT_SURFACES: [(&str, &str); 4] = [
    ("edge-mcp", "mcp"),
    ("proxy", "api_proxy"),
    ("proxy", "dynamic_proxy"),
    ("proxy", "ws_proxy"),
];

/// Counter of guardrail evaluations by bounded deployment mode, surface, and guardrail.
pub static GUARDRAILS_EVALUATIONS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_guardrails_evaluations_total",
        "Total guardrail policy evaluations",
        &["deployment_mode", "surface", "guardrail"]
    )
    .expect("Failed to create stoa_guardrails_evaluations_total metric")
});

/// Counter of guardrail decisions by bounded deployment mode, surface, guardrail, and decision.
pub static GUARDRAILS_DECISIONS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_guardrails_decisions_total",
        "Total guardrail policy decisions",
        &["deployment_mode", "surface", "guardrail", "decision"]
    )
    .expect("Failed to create stoa_guardrails_decisions_total metric")
});

// === Prompt Guard Metrics (CAB-1761) ===

/// Counter of prompt guard detections by category and action.
pub static PROMPT_GUARD_DETECTED: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_prompt_guard_detected_total",
        "Total prompt guard threat detections by category and action",
        &["category", "action"]
    )
    .expect("Failed to create stoa_prompt_guard_detected_total metric")
});

/// Counter of prompts scanned by the prompt guard (pass + detected).
pub static PROMPT_GUARD_SCANNED: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_prompt_guard_scanned_total",
        "Total prompts scanned by prompt guard",
        &["result"]
    )
    .expect("Failed to create stoa_prompt_guard_scanned_total metric")
});

// === RAG Injector Metrics (CAB-1761) ===

/// Counter of RAG context injection attempts by source and result.
pub static RAG_INJECTIONS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_rag_injections_total",
        "Total RAG context injection attempts by source and result",
        &["source", "result"]
    )
    .expect("Failed to create stoa_rag_injections_total metric")
});

/// Histogram of RAG source fetch duration in seconds.
pub static RAG_FETCH_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_rag_fetch_duration_seconds",
        "Duration of RAG context source fetch operations",
        &["source"]
    )
    .expect("Failed to create stoa_rag_fetch_duration_seconds metric")
});

// === Token Budget Metrics (CAB-1337 Phase 2) ===

/// Total tokens processed per tenant and direction.
pub static TOKEN_BUDGET_TOKENS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_token_budget_tokens_total",
        "Total tokens processed per tenant and direction",
        &["tenant", "direction"]
    )
    .expect("Failed to create stoa_token_budget_tokens_total metric")
});

/// Token budget exceeded events per tenant.
pub static TOKEN_BUDGET_EXCEEDED_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_token_budget_exceeded_total",
        "Total token budget exceeded events per tenant",
        &["tenant"]
    )
    .expect("Failed to create stoa_token_budget_exceeded_total metric")
});

// === DPoP Metrics (CAB-438, RFC 9449) ===

/// Counter of DPoP proof validations by result (valid, invalid_signature, expired, replay, etc.)
pub static DPOP_VALIDATIONS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_dpop_validations_total",
        "Total DPoP proof validations by result",
        &["result"]
    )
    .expect("Failed to create stoa_dpop_validations_total metric")
});

// === Sender-Constraint Metrics (CAB-1607) ===

/// Counter of unified sender-constraint checks by result, method, and tenant.
pub static SENDER_CONSTRAINT_CHECKS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_sender_constraint_checks_total",
        "Total sender-constraint checks (mTLS + DPoP unified pipeline)",
        &["result", "method", "tenant"]
    )
    .expect("Failed to create stoa_sender_constraint_checks_total metric")
});

// === Security Profile Enforcement Metrics (CAB-1744) ===

/// Counter of profile enforcement checks by result and profile.
pub static PROFILE_ENFORCEMENT_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_profile_enforcement_total",
        "Total security profile enforcement checks by result and profile",
        &["result", "profile"]
    )
    .expect("Failed to create stoa_profile_enforcement_total metric")
});

// === HEGEMON Supervision Metrics (CAB-1636) ===

/// Counter of HEGEMON supervision decisions by tier and action.
/// Labels: tier (autopilot|copilot|command), action (pass|notify|block).
pub static SUPERVISION_DECISIONS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_hegemon_supervision_decisions_total",
        "Total HEGEMON supervision decisions by tier and action",
        &["tier", "action"]
    )
    .expect("Failed to create stoa_hegemon_supervision_decisions_total metric")
});

/// Record a supervision decision.
pub fn record_supervision_decision(tier: &str, action: &str) {
    SUPERVISION_DECISIONS_TOTAL
        .with_label_values(&[tier, action])
        .inc();
}

// === HEGEMON Dispatch Metrics (CAB-1713) ===

/// Counter of HEGEMON dispatches by worker name.
pub static HEGEMON_DISPATCHES_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_hegemon_dispatches_total",
        "Total HEGEMON dispatches by worker",
        &["worker"]
    )
    .expect("Failed to create stoa_hegemon_dispatches_total metric")
});

/// Gauge of active (in-progress) HEGEMON dispatches.
pub static HEGEMON_DISPATCH_ACTIVE: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_hegemon_dispatch_active",
        "Number of active HEGEMON dispatches"
    )
    .expect("Failed to create stoa_hegemon_dispatch_active metric")
});

/// Histogram of HEGEMON dispatch durations in seconds, by worker.
pub static HEGEMON_DISPATCH_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_hegemon_dispatch_duration_seconds",
        "Duration of HEGEMON dispatches in seconds",
        &["worker"],
        vec![60.0, 300.0, 600.0, 900.0, 1800.0, 3600.0, 7200.0]
    )
    .expect("Failed to create stoa_hegemon_dispatch_duration_seconds metric")
});

/// Histogram of HEGEMON dispatch cost in USD, by worker.
pub static HEGEMON_DISPATCH_COST: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_hegemon_dispatch_cost_usd",
        "Cost of HEGEMON dispatches in USD",
        &["worker"],
        vec![0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0]
    )
    .expect("Failed to create stoa_hegemon_dispatch_cost_usd metric")
});

// === HEGEMON Budget Metrics (CAB-1716) ===

/// Gauge of daily spend per agent in USD.
pub static HEGEMON_BUDGET_DAILY_USD: Lazy<GaugeVec> = Lazy::new(|| {
    register_gauge_vec!(
        "stoa_hegemon_budget_daily_usd",
        "Daily budget spent per HEGEMON agent in USD",
        &["worker"]
    )
    .expect("Failed to create stoa_hegemon_budget_daily_usd metric")
});

// === OTel Metrics (CAB-1831) ===

/// Counter of OTel spans exported via tool spans.
pub static OTEL_SPANS_EXPORTED_TOTAL: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "gateway_otel_spans_exported_total",
        "Total number of OTel spans exported by the gateway"
    )
    .expect("Failed to create gateway_otel_spans_exported_total metric")
});

/// Update the spans exported gauge from the atomic counter in telemetry module.
pub fn sync_otel_spans_gauge() {
    OTEL_SPANS_EXPORTED_TOTAL.set(crate::telemetry::spans_exported_total() as f64);
}

// === Tool Discovery Metrics (CAB-1558) ===

/// Histogram of tool discovery (CP sync) durations in seconds, per tenant and outcome.
pub static TOOL_DISCOVERY_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_tool_discovery_duration_seconds",
        "Duration of tool discovery calls to control plane",
        &["tenant", "result"],
        vec![0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
    )
    .expect("Failed to create stoa_tool_discovery_duration_seconds metric")
});

/// Counter of tool discovery failures per tenant.
pub static TOOL_DISCOVERY_FAILURES_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_tool_discovery_failures_total",
        "Total tool discovery failures (CP unreachable or error)",
        &["tenant"]
    )
    .expect("Failed to create stoa_tool_discovery_failures_total metric")
});

// === Fallback Metrics (CAB-708) ===

/// Counter of fallback chain attempts (primary tool failed, trying fallbacks).
pub static FALLBACK_ATTEMPTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_fallback_attempts_total",
        "Total fallback chain attempts (primary tool failed)",
        &["tool"]
    )
    .expect("Failed to create stoa_fallback_attempts_total metric")
});

/// Counter of exhausted fallback chains (all providers failed).
pub static FALLBACK_EXHAUSTED: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_fallback_exhausted_total",
        "Total fallback chains exhausted (all providers failed)",
        &["tool"]
    )
    .expect("Failed to create stoa_fallback_exhausted_total metric")
});

// === Federation Metrics (CAB-1371) ===

/// Counter of federation requests by sub-account and status.
pub static FEDERATION_REQUESTS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_federation_requests_total",
        "Total federation requests by sub-account",
        &["sub_account_id", "master_account_id", "status"]
    )
    .expect("Failed to create stoa_federation_requests_total metric")
});

// === API Proxy Metrics (CAB-1726) ===

/// Counter of API proxy requests by backend, method, and status code.
pub static API_PROXY_REQUESTS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_api_proxy_requests_total",
        "Total API proxy requests by backend",
        &["backend", "method", "status"]
    )
    .expect("Failed to create stoa_api_proxy_requests_total metric")
});

/// Canonical demo-facing proxy request counter.
pub static PROXY_REQUESTS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "proxy_requests_total",
        "Total dynamic proxy requests by tenant, API, method, and status",
        &["tenant", "api", "method", "status"]
    )
    .expect("Failed to create proxy_requests_total metric")
});

/// Histogram of API proxy request durations in seconds, by backend.
pub static API_PROXY_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_api_proxy_duration_seconds",
        "Duration of API proxy requests in seconds",
        &["backend"],
        vec![0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
    )
    .expect("Failed to create stoa_api_proxy_duration_seconds metric")
});

/// Counter of API proxy rate limit rejections by backend.
pub static API_PROXY_RATE_LIMITED: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_api_proxy_rate_limited_total",
        "Total API proxy rate limit rejections",
        &["backend"]
    )
    .expect("Failed to create stoa_api_proxy_rate_limited_total metric")
});

/// Counter of API proxy circuit breaker rejections by backend.
pub static API_PROXY_CIRCUIT_OPEN: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_api_proxy_circuit_open_total",
        "Total API proxy circuit breaker rejections",
        &["backend"]
    )
    .expect("Failed to create stoa_api_proxy_circuit_open_total metric")
});

// === Connection Pool Metrics (CAB-1832) ===

/// Gauge of active (in-flight) connections per upstream.
pub static POOL_CONNECTIONS_ACTIVE: Lazy<GaugeVec> = Lazy::new(|| {
    register_gauge_vec!(
        "gateway_pool_connections_active",
        "Number of active (in-flight) proxy connections per upstream",
        &["upstream"]
    )
    .expect("Failed to create gateway_pool_connections_active metric")
});

/// Gauge of idle connections per upstream.
pub static POOL_CONNECTIONS_IDLE: Lazy<GaugeVec> = Lazy::new(|| {
    register_gauge_vec!(
        "gateway_pool_connections_idle",
        "Number of idle proxy connections per upstream",
        &["upstream"]
    )
    .expect("Failed to create gateway_pool_connections_idle metric")
});

/// Gauge of connection reuse ratio per upstream (0.0 = no reuse, 1.0 = all reused).
pub static POOL_REUSE_RATIO: Lazy<GaugeVec> = Lazy::new(|| {
    register_gauge_vec!(
        "gateway_pool_reuse_ratio",
        "Connection reuse ratio per upstream (reused / total requests)",
        &["upstream"]
    )
    .expect("Failed to create gateway_pool_reuse_ratio metric")
});

/// Counter of new connections opened per upstream.
pub static POOL_NEW_CONNECTIONS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "gateway_pool_new_connections_total",
        "Total new connections opened per upstream",
        &["upstream"]
    )
    .expect("Failed to create gateway_pool_new_connections_total metric")
});

// === Upstream Latency Metrics ===

/// Histogram of upstream (backend) response times in seconds.
pub static UPSTREAM_LATENCY: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_upstream_latency_seconds",
        "Backend upstream response time in seconds",
        &["upstream", "status"],
        vec![0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
    )
    .expect("Failed to create stoa_upstream_latency_seconds metric")
});

// === Load Balancer Metrics (CAB-1833) ===

/// Counter of load balancer selections by strategy and upstream URL.
pub static LB_SELECTIONS_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "gateway_lb_selections_total",
        "Total load balancer upstream selections",
        &["strategy", "upstream"]
    )
    .expect("Failed to create gateway_lb_selections_total metric")
});

/// Gauge of active connections per upstream (for least_conn visibility).
pub static LB_UPSTREAM_ACTIVE: Lazy<GaugeVec> = Lazy::new(|| {
    register_gauge_vec!(
        "gateway_lb_upstream_active_connections",
        "Active connections per upstream",
        &["upstream"]
    )
    .expect("Failed to create gateway_lb_upstream_active_connections metric")
});

/// Record a load balancer selection.
pub fn record_lb_selection(strategy: &str, upstream: &str) {
    LB_SELECTIONS_TOTAL
        .with_label_values(&[strategy, upstream])
        .inc();
}

// === Helper Functions ===

/// Record a tool call with timing and optional trace_id exemplar.
///
/// When OTel tracing is active, the histogram observation includes
/// a `trace_id` exemplar, enabling click-through from Grafana metrics
/// panels directly to the Tempo trace view.
pub fn record_tool_call(
    tool: &str,
    tenant: &str,
    status: &str,
    duration_secs: f64,
    _consumer_id: &str,
) {
    let histogram = MCP_TOOL_DURATION.with_label_values(&[tool, tenant, status]);

    // CAB-1088: exemplar support blocked on prometheus crate 0.14
    // (observe_with_exemplar not available in 0.13; track upstream PR)
    histogram.observe(duration_secs);

    // Per-consumer identifiers belong in traces/logs, not Prometheus labels.
    MCP_TOOL_CALLS_TOTAL
        .with_label_values(&[tool, tenant, status])
        .inc();
}

/// Track SSE connection (call on connect)
pub fn track_sse_connect() {
    MCP_SSE_CONNECTIONS_ACTIVE.inc();
}

/// Track SSE disconnect with duration
pub fn track_sse_disconnect(tenant: &str, duration_secs: f64) {
    MCP_SSE_CONNECTIONS_ACTIVE.dec();
    MCP_SSE_CONNECTION_DURATION
        .with_label_values(&[tenant])
        .observe(duration_secs);
}

// === WebSocket Metrics (CAB-1345) ===

/// Audit count of ignored client identity header values, including duplicates.
pub(crate) static MCP_WS_IGNORED_IDENTITY_HEADERS_TOTAL: Lazy<IntCounter> = Lazy::new(|| {
    register_int_counter!(
        "stoa_mcp_ws_ignored_identity_headers_total",
        "Client identity header values ignored during MCP WebSocket authentication"
    )
    .expect("Failed to create stoa_mcp_ws_ignored_identity_headers_total metric")
});

pub static MCP_WS_CONNECTIONS_ACTIVE: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_mcp_ws_connections_active",
        "Number of active WebSocket connections"
    )
    .expect("Failed to create stoa_mcp_ws_connections_active metric")
});

pub static MCP_WS_CONNECTION_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_mcp_ws_connection_duration_seconds",
        "Duration of WebSocket connections",
        &["tenant"],
        vec![1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1800.0]
    )
    .expect("Failed to create stoa_mcp_ws_connection_duration_seconds metric")
});

pub static MCP_WS_MESSAGES_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_mcp_ws_messages_total",
        "Total WebSocket messages",
        &["direction", "method"]
    )
    .expect("Failed to create stoa_mcp_ws_messages_total metric")
});

pub fn track_ws_connect() {
    MCP_WS_CONNECTIONS_ACTIVE.inc();
}

pub fn track_ws_disconnect(tenant: &str, duration_secs: f64) {
    MCP_WS_CONNECTIONS_ACTIVE.dec();
    MCP_WS_CONNECTION_DURATION
        .with_label_values(&[tenant])
        .observe(duration_secs);
}

pub fn track_ws_message(direction: &str, method: &str) {
    MCP_WS_MESSAGES_TOTAL
        .with_label_values(&[direction, method])
        .inc();
}

// === WebSocket Proxy Metrics (CAB-1758) ===

pub static WS_PROXY_CONNECTIONS_ACTIVE: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_ws_proxy_connections_active",
        "Number of active WebSocket proxy connections"
    )
    .expect("Failed to create stoa_ws_proxy_connections_active metric")
});

pub static WS_PROXY_CONNECTION_DURATION: Lazy<HistogramVec> = Lazy::new(|| {
    register_histogram_vec!(
        "stoa_ws_proxy_connection_duration_seconds",
        "Duration of WebSocket proxy connections",
        &["tenant"],
        vec![1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1800.0]
    )
    .expect("Failed to create stoa_ws_proxy_connection_duration_seconds metric")
});

pub static WS_PROXY_MESSAGES_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_ws_proxy_messages_total",
        "Total WebSocket proxy messages relayed",
        &["direction", "route_id"]
    )
    .expect("Failed to create stoa_ws_proxy_messages_total metric")
});

pub static WS_PROXY_RATE_LIMITED_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_ws_proxy_rate_limited_total",
        "Total WebSocket proxy messages dropped by rate limiter",
        &["route_id", "source"]
    )
    .expect("Failed to create stoa_ws_proxy_rate_limited_total metric")
});

pub fn track_ws_proxy_connect() {
    WS_PROXY_CONNECTIONS_ACTIVE.inc();
}

pub fn track_ws_proxy_disconnect(tenant: &str, duration_secs: f64) {
    WS_PROXY_CONNECTIONS_ACTIVE.dec();
    WS_PROXY_CONNECTION_DURATION
        .with_label_values(&[tenant])
        .observe(duration_secs);
}

pub fn track_ws_proxy_message(direction: &str, route_id: &str) {
    WS_PROXY_MESSAGES_TOTAL
        .with_label_values(&[direction, route_id])
        .inc();
}

pub fn track_ws_proxy_rate_limited(route_id: &str, source: &str) {
    WS_PROXY_RATE_LIMITED_TOTAL
        .with_label_values(&[route_id, source])
        .inc();
}

// === SOAP/XML Bridge Metrics (CAB-1762) ===

static SOAP_PROXY_REQUESTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_soap_proxy_requests_total",
        "Total SOAP proxy requests",
        &["route_id"]
    )
    .expect("Failed to create stoa_soap_proxy_requests_total metric")
});

static SOAP_PROXY_RESPONSES: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_soap_proxy_responses_total",
        "Total SOAP proxy responses by success/failure",
        &["route_id", "success"]
    )
    .expect("Failed to create stoa_soap_proxy_responses_total metric")
});

static SOAP_PROXY_FAULTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_soap_proxy_faults_total",
        "Total SOAP faults detected in responses",
        &["route_id"]
    )
    .expect("Failed to create stoa_soap_proxy_faults_total metric")
});

static SOAP_BRIDGE_REQUESTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_soap_bridge_requests_total",
        "Total SOAP bridge tool invocations",
        &["operation"]
    )
    .expect("Failed to create stoa_soap_bridge_requests_total metric")
});

static SOAP_BRIDGE_RESPONSES: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_soap_bridge_responses_total",
        "Total SOAP bridge tool responses by success/failure",
        &["operation", "success"]
    )
    .expect("Failed to create stoa_soap_bridge_responses_total metric")
});

pub fn track_soap_proxy_request(route_id: &str) {
    SOAP_PROXY_REQUESTS.with_label_values(&[route_id]).inc();
}

pub fn track_soap_proxy_response(route_id: &str, success: bool) {
    SOAP_PROXY_RESPONSES
        .with_label_values(&[route_id, if success { "true" } else { "false" }])
        .inc();
}

pub fn track_soap_proxy_fault(route_id: &str) {
    SOAP_PROXY_FAULTS.with_label_values(&[route_id]).inc();
}

pub fn track_soap_bridge_request(operation: &str) {
    SOAP_BRIDGE_REQUESTS.with_label_values(&[operation]).inc();
}

pub fn track_soap_bridge_response(operation: &str, success: bool) {
    SOAP_BRIDGE_RESPONSES
        .with_label_values(&[operation, if success { "true" } else { "false" }])
        .inc();
}

// === gRPC Protocol Metrics (CAB-1755) ===

static GRPC_PROXY_REQUESTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_grpc_proxy_requests_total",
        "Total gRPC proxy requests",
        &["route_id"]
    )
    .expect("Failed to create stoa_grpc_proxy_requests_total metric")
});

static GRPC_PROXY_RESPONSES: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_grpc_proxy_responses_total",
        "Total gRPC proxy responses by success/failure",
        &["route_id", "success"]
    )
    .expect("Failed to create stoa_grpc_proxy_responses_total metric")
});

static GRPC_BRIDGE_REQUESTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_grpc_bridge_requests_total",
        "Total gRPC bridge tool invocations",
        &["method"]
    )
    .expect("Failed to create stoa_grpc_bridge_requests_total metric")
});

static GRPC_BRIDGE_RESPONSES: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_grpc_bridge_responses_total",
        "Total gRPC bridge tool responses by success/failure",
        &["method", "success"]
    )
    .expect("Failed to create stoa_grpc_bridge_responses_total metric")
});

pub fn track_grpc_proxy_request(route_id: &str) {
    GRPC_PROXY_REQUESTS.with_label_values(&[route_id]).inc();
}

pub fn track_grpc_proxy_response(route_id: &str, success: bool) {
    GRPC_PROXY_RESPONSES
        .with_label_values(&[route_id, if success { "true" } else { "false" }])
        .inc();
}

pub fn track_grpc_bridge_request(method: &str) {
    GRPC_BRIDGE_REQUESTS.with_label_values(&[method]).inc();
}

pub fn track_grpc_bridge_response(method: &str, success: bool) {
    GRPC_BRIDGE_RESPONSES
        .with_label_values(&[method, if success { "true" } else { "false" }])
        .inc();
}

// === GraphQL Protocol Metrics (CAB-1756) ===

static GRAPHQL_PROXY_REQUESTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_graphql_proxy_requests_total",
        "Total GraphQL proxy requests",
        &["route_id"]
    )
    .expect("Failed to create stoa_graphql_proxy_requests_total metric")
});

static GRAPHQL_PROXY_RESPONSES: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_graphql_proxy_responses_total",
        "Total GraphQL proxy responses by success/failure",
        &["route_id", "success"]
    )
    .expect("Failed to create stoa_graphql_proxy_responses_total metric")
});

static GRAPHQL_BRIDGE_REQUESTS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_graphql_bridge_requests_total",
        "Total GraphQL bridge tool requests",
        &["field"]
    )
    .expect("Failed to create stoa_graphql_bridge_requests_total metric")
});

static GRAPHQL_BRIDGE_RESPONSES: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_graphql_bridge_responses_total",
        "Total GraphQL bridge tool responses by success/failure",
        &["field", "success"]
    )
    .expect("Failed to create stoa_graphql_bridge_responses_total metric")
});

pub fn track_graphql_proxy_request(route_id: &str) {
    GRAPHQL_PROXY_REQUESTS.with_label_values(&[route_id]).inc();
}

pub fn track_graphql_proxy_response(route_id: &str, success: bool) {
    GRAPHQL_PROXY_RESPONSES
        .with_label_values(&[route_id, if success { "true" } else { "false" }])
        .inc();
}

pub fn track_graphql_bridge_request(field: &str) {
    GRAPHQL_BRIDGE_REQUESTS.with_label_values(&[field]).inc();
}

pub fn track_graphql_bridge_response(field: &str, success: bool) {
    GRAPHQL_BRIDGE_RESPONSES
        .with_label_values(&[field, if success { "true" } else { "false" }])
        .inc();
}

// === Kafka Event Bridge Metrics (CAB-1757) ===

static KAFKA_BRIDGE_PUBLISH: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_kafka_bridge_publish_total",
        "Total Kafka bridge publish requests by topic and success/failure",
        &["topic", "success"]
    )
    .expect("Failed to create stoa_kafka_bridge_publish_total metric")
});

static KAFKA_BRIDGE_SUBSCRIBE: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_kafka_bridge_subscribe_total",
        "Total Kafka bridge subscribe requests by tenant",
        &["tenant_id"]
    )
    .expect("Failed to create stoa_kafka_bridge_subscribe_total metric")
});

pub fn track_kafka_bridge_publish(topic: &str, success: bool) {
    KAFKA_BRIDGE_PUBLISH
        .with_label_values(&[topic, if success { "true" } else { "false" }])
        .inc();
}

pub fn track_kafka_bridge_subscribe(tenant_id: &str) {
    KAFKA_BRIDGE_SUBSCRIBE.with_label_values(&[tenant_id]).inc();
}

// === Plugin SDK Metrics (CAB-1759) ===

/// Counter of plugin executions by plugin name, phase, and result.
static PLUGIN_EXECUTIONS: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_plugin_executions_total",
        "Total plugin executions by plugin, phase, and result",
        &["plugin", "phase", "result"]
    )
    .expect("Failed to create stoa_plugin_executions_total metric")
});

/// Counter of plugin load/unload events by plugin name and action.
static PLUGIN_LIFECYCLE: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_plugin_lifecycle_total",
        "Total plugin lifecycle events (load, unload, hot-reload)",
        &["plugin", "action"]
    )
    .expect("Failed to create stoa_plugin_lifecycle_total metric")
});

pub fn track_plugin_execution(plugin: &str, phase: &str, result: &str) {
    PLUGIN_EXECUTIONS
        .with_label_values(&[plugin, phase, result])
        .inc();
}

pub fn track_plugin_lifecycle(plugin: &str, action: &str) {
    PLUGIN_LIFECYCLE.with_label_values(&[plugin, action]).inc();
}

/// Update session count gauge
pub fn update_session_count(count: usize) {
    MCP_SESSIONS_ACTIVE.set(count as f64);
}

/// Record rate limit hit
pub fn record_rate_limit_hit(tenant: &str) {
    RATE_LIMIT_HITS.with_label_values(&[tenant]).inc();
}

/// Update rate limit bucket count
pub fn update_rate_limit_buckets(count: usize) {
    RATE_LIMIT_BUCKETS.set(count as f64);
}

// === Circuit Breaker metrics helpers ===

const MAX_CIRCUIT_BREAKER_UPSTREAMS: usize = 128;
const MAX_UPSTREAM_LABEL_LEN: usize = 64;
/// Label of the MCP tool circuits whose name may identify a tenant.
pub(crate) const GENERIC_TOOL_UPSTREAM: &str = "mcp_tool";
/// Label of the REST route circuits whose route id may identify a tenant.
pub(crate) const GENERIC_ROUTE_UPSTREAM: &str = "rest_route";
/// Label of the skill circuits whose key may identify a tenant.
pub(crate) const GENERIC_SKILL_UPSTREAM: &str = "skill";
/// Label of the circuits keyed by a raw URL.
pub(crate) const URL_UPSTREAM: &str = "url_upstream";

static CIRCUIT_BREAKER_UPSTREAMS: Lazy<Mutex<HashSet<String>>> =
    Lazy::new(|| Mutex::new(HashSet::new()));

/// Buckets by exported label. Bounded like the labels themselves, so entries are kept.
static CIRCUIT_BREAKER_BUCKETS: Lazy<Mutex<HashMap<String, Arc<Mutex<CircuitBreakerBucket>>>>> =
    Lazy::new(|| Mutex::new(HashMap::new()));

/// Live circuits sharing one exported label, counted by state.
struct CircuitBreakerBucket {
    closed: usize,
    open: usize,
    half_open: usize,
    gauge: Gauge,
}

impl CircuitBreakerBucket {
    fn count_mut(&mut self, state: CircuitState) -> &mut usize {
        match state {
            CircuitState::Closed => &mut self.closed,
            CircuitState::Open => &mut self.open,
            CircuitState::HalfOpen => &mut self.half_open,
        }
    }

    /// Open wins over HalfOpen, which wins over Closed, so that a healthy circuit
    /// never masks an unhealthy one behind the same label.
    fn publish(&self) {
        let state = if self.open > 0 {
            CircuitState::Open
        } else if self.half_open > 0 {
            CircuitState::HalfOpen
        } else {
            CircuitState::Closed
        };
        self.gauge.set(state.as_gauge_value());
    }
}

/// One circuit's contribution to `stoa_circuit_breaker_state`, released on drop.
///
/// Each circuit owns its handle, so circuits with the same name never overwrite each
/// other. The bucket lock is a leaf lock: nothing else is locked while it is held.
pub(crate) struct CircuitBreakerGauge {
    bucket: Arc<Mutex<CircuitBreakerBucket>>,
    state: CircuitState,
}

impl CircuitBreakerGauge {
    /// Register a closed circuit under the sanitized form of `upstream`.
    pub(crate) fn new(upstream: &str) -> Self {
        let label = sanitize_circuit_breaker_upstream(upstream);
        let bucket = CIRCUIT_BREAKER_BUCKETS
            .lock()
            .entry(label)
            .or_insert_with_key(|label| {
                Arc::new(Mutex::new(CircuitBreakerBucket {
                    closed: 0,
                    open: 0,
                    half_open: 0,
                    gauge: CIRCUIT_BREAKER_STATE.with_label_values(&[label.as_str()]),
                }))
            })
            .clone();
        let state = CircuitState::Closed;
        {
            let mut bucket = bucket.lock();
            *bucket.count_mut(state) += 1;
            bucket.publish();
        }
        Self { bucket, state }
    }

    /// Move this circuit to `state`. The gauge is written under the bucket lock, so
    /// concurrent updates are never published out of order.
    pub(crate) fn set(&mut self, state: CircuitState) {
        let mut bucket = self.bucket.lock();
        *bucket.count_mut(self.state) -= 1;
        *bucket.count_mut(state) += 1;
        self.state = state;
        bucket.publish();
    }
}

impl Drop for CircuitBreakerGauge {
    fn drop(&mut self) {
        let mut bucket = self.bucket.lock();
        *bucket.count_mut(self.state) -= 1;
        bucket.publish();
    }
}

fn normalize_circuit_breaker_upstream(raw: &str) -> String {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return "unknown".to_string();
    }
    // Never expose raw URLs (scheme, host, credentials, path, or query) in /metrics.
    if trimmed.contains("://") {
        return URL_UPSTREAM.to_string();
    }
    // Raw tool keys embed the tenant in a position that depends on the tool source.
    // Tool circuits get their label from `Tool::circuit_breaker_upstream` instead.
    if trimmed.starts_with("tool:") {
        return GENERIC_TOOL_UPSTREAM.to_string();
    }
    // Strip leading tenant/namespace qualifiers (e.g. "tenant-acme:billing" or "acme/orders").
    let candidate = trimmed
        .rsplit([':', '/'])
        .find(|s| !s.is_empty())
        .unwrap_or(trimmed);

    let lower = candidate.to_ascii_lowercase();
    if lower.starts_with("tenant-")
        || lower.starts_with("tenant_")
        || (lower.len() >= 8 && lower.chars().all(|c| c.is_ascii_hexdigit() || c == '-'))
        || lower.chars().all(|c| c.is_ascii_digit())
    {
        return "other".to_string();
    }

    let mut sanitized: String = lower
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect();
    sanitized = sanitized.trim_matches('_').to_string();
    if sanitized.len() > MAX_UPSTREAM_LABEL_LEN {
        sanitized.truncate(MAX_UPSTREAM_LABEL_LEN);
        // The cut can expose a separator that was inside the name.
        sanitized.truncate(sanitized.trim_end_matches(['-', '_']).len());
    }
    if sanitized.is_empty() {
        "unknown".to_string()
    } else {
        sanitized
    }
}

/// Whether the label exported for `upstream` could identify `tenant`.
///
/// Case and separators are ignored: `Acme-Corp` must also match `acme_corp`. The raw value
/// is checked too, because truncation can export only the beginning of the tenant. A tenant
/// without any ASCII letter or digit cannot be compared, so it always matches.
pub(crate) fn exposes_tenant(upstream: &str, tenant: &str) -> bool {
    let fold = |value: &str| -> String {
        value
            .chars()
            .flat_map(char::to_lowercase)
            .filter(char::is_ascii_alphanumeric)
            .collect()
    };
    let tenant = fold(tenant);
    fold(upstream).contains(&tenant)
        || fold(&normalize_circuit_breaker_upstream(upstream)).contains(&tenant)
}

/// Reduce `name` to a label source that cannot identify `tenant`: drop a leading tenant and
/// its separators, then fall back to `generic` when the tenant remains or is empty.
pub(crate) fn tenant_free_label<'a>(name: &'a str, tenant: &str, generic: &'a str) -> &'a str {
    let is_separator = |c: char| !c.is_alphanumeric();
    let label = name
        .strip_prefix(tenant)
        .filter(|rest| rest.starts_with(is_separator))
        .map_or(name, |rest| rest.trim_start_matches(is_separator));
    if exposes_tenant(label, tenant) {
        generic
    } else {
        label
    }
}

/// Sanitize and cardinality-bound a circuit breaker upstream label for Prometheus.
///
/// Strips raw URLs, tenant prefixes, and UUID/numeric IDs, and caps distinct
/// exported label values to `MAX_CIRCUIT_BREAKER_UPSTREAMS` (overflow maps to `"other"`).
pub fn sanitize_circuit_breaker_upstream(upstream: &str) -> String {
    let normalized = normalize_circuit_breaker_upstream(upstream);
    let mut tracked = CIRCUIT_BREAKER_UPSTREAMS.lock();
    if tracked.contains(&normalized) {
        return normalized;
    }
    if tracked.len() < MAX_CIRCUIT_BREAKER_UPSTREAMS {
        tracked.insert(normalized.clone());
        normalized
    } else {
        "other".to_string()
    }
}

/// Record a circuit breaker state transition for an upstream.
/// `from` and `to` use the bounded state label strings (`closed`, `open`, `half_open`).
pub fn record_circuit_breaker_transition(upstream: &str, from: &str, to: &str) {
    let label = sanitize_circuit_breaker_upstream(upstream);
    CIRCUIT_BREAKER_TRANSITIONS_TOTAL
        .with_label_values(&[from, to, label.as_str()])
        .inc();
}

// === Quota metrics helpers ===

/// Update remaining quota for a consumer.
///
/// Per-consumer quota values are intentionally not exported as Prometheus
/// labels. They should be exposed through tenant-safe APIs, traces, or logs.
pub fn update_quota_remaining(_consumer: &str, _period: &str, _remaining: f64) {
    // No-op by design: consumer IDs are forbidden as Prometheus labels.
}

// === Guardrails metrics helpers ===

/// Record a PII detection event (action: "redacted" or "blocked").
pub fn record_guardrails_pii(action: &str) {
    GUARDRAILS_PII_DETECTED.with_label_values(&[action]).inc();
}

/// Record a prompt injection block event.
pub fn record_guardrails_injection(tool: &str) {
    GUARDRAILS_INJECTION_BLOCKED
        .with_label_values(&[tool])
        .inc();
}

/// Record a content filter event (CAB-1337 Phase 1).
/// action: "blocked" | "sensitive"
/// category: "financial" | "medical" | "violence" | "malware"
pub fn record_guardrails_content_filter(action: &str, category: &str) {
    GUARDRAILS_CONTENT_FILTERED
        .with_label_values(&[action, category])
        .inc();
}

pub fn record_guardrail_evaluation(deployment_mode: &str, surface: &str, guardrail: &str) {
    let Some((deployment_mode, surface, guardrail)) =
        bounded_guardrail_labels(deployment_mode, surface, guardrail)
    else {
        return;
    };

    GUARDRAILS_EVALUATIONS_TOTAL
        .with_label_values(&[deployment_mode, surface, guardrail])
        .inc();
}

pub fn record_guardrail_decision(
    deployment_mode: &str,
    surface: &str,
    guardrail: &str,
    decision: &str,
) {
    let Some((deployment_mode, surface, guardrail)) =
        bounded_guardrail_labels(deployment_mode, surface, guardrail)
    else {
        return;
    };
    let Some(decision) = bounded_label(decision, &GUARDRAILS_FULL_DECISIONS) else {
        return;
    };

    GUARDRAILS_DECISIONS_TOTAL
        .with_label_values(&[deployment_mode, surface, guardrail, decision])
        .inc();
}

fn bounded_guardrail_labels<'a>(
    deployment_mode: &'a str,
    surface: &'a str,
    guardrail: &'a str,
) -> Option<(&'a str, &'a str, &'a str)> {
    let deployment_mode = if GUARDRAILS_FULL_DEPLOYMENT_MODES.contains(&deployment_mode) {
        deployment_mode
    } else {
        "unknown"
    };
    let surface = bounded_label(surface, &GUARDRAILS_FULL_SURFACES)?;
    let guardrail = bounded_label(guardrail, &GUARDRAILS_FULL_GUARDRAILS)?;
    Some((deployment_mode, surface, guardrail))
}

fn bounded_label<'a>(value: &'a str, allowed: &[&str]) -> Option<&'a str> {
    allowed.contains(&value).then_some(value)
}

// === Prompt Guard metrics helpers (CAB-1761) ===

/// Record a prompt guard detection event.
pub fn record_prompt_guard_detected(category: &str, action: &str) {
    PROMPT_GUARD_DETECTED
        .with_label_values(&[category, action])
        .inc();
}

/// Record a prompt guard scan result (pass or detected).
pub fn record_prompt_guard_scanned(result: &str) {
    PROMPT_GUARD_SCANNED.with_label_values(&[result]).inc();
}

// === RAG Injector metrics helpers (CAB-1761) ===

/// Record a RAG context injection attempt.
pub fn record_rag_injection(source: &str, result: &str) {
    RAG_INJECTIONS_TOTAL
        .with_label_values(&[source, result])
        .inc();
}

/// Record the duration of a RAG source fetch.
pub fn record_rag_fetch_duration(source: &str, duration_secs: f64) {
    RAG_FETCH_DURATION
        .with_label_values(&[source])
        .observe(duration_secs);
}

/// Record token consumption for a tenant.
pub fn record_token_budget_usage(tenant: &str, direction: &str, tokens: u64) {
    TOKEN_BUDGET_TOKENS_TOTAL
        .with_label_values(&[tenant, direction])
        .inc_by(tokens as f64);
}

/// Record a token budget exceeded event.
pub fn record_token_budget_exceeded(tenant: &str) {
    TOKEN_BUDGET_EXCEEDED_TOTAL
        .with_label_values(&[tenant])
        .inc();
}

// === Tool discovery metrics helpers ===

/// Record a tool discovery attempt with duration and result.
pub fn record_tool_discovery(tenant: &str, result: &str, duration_secs: f64) {
    TOOL_DISCOVERY_DURATION
        .with_label_values(&[tenant, result])
        .observe(duration_secs);
    if result != "success" {
        TOOL_DISCOVERY_FAILURES_TOTAL
            .with_label_values(&[tenant])
            .inc();
    }
}

// === Fallback metrics helpers ===

/// Record a fallback chain attempt for a tool.
pub fn record_fallback_attempt(tool: &str) {
    FALLBACK_ATTEMPTS.with_label_values(&[tool]).inc();
}

/// Record an exhausted fallback chain for a tool.
pub fn record_fallback_exhausted(tool: &str) {
    FALLBACK_EXHAUSTED.with_label_values(&[tool]).inc();
}

// === Upstream latency helpers ===

/// Record upstream (backend) response latency.
pub fn record_upstream_latency(upstream: &str, status: u16, duration_secs: f64) {
    let status_str = status.to_string();
    UPSTREAM_LATENCY
        .with_label_values(&[upstream, &status_str])
        .observe(duration_secs);
}

// === Federation metrics helpers ===

/// Record a federation request with sub-account, master account, and status.
pub fn record_federation_request(sub_account_id: &str, master_account_id: &str, status: &str) {
    FEDERATION_REQUESTS_TOTAL
        .with_label_values(&[sub_account_id, master_account_id, status])
        .inc();
}

// === DPoP metrics helpers ===

/// Record a DPoP validation outcome.
pub fn record_dpop_validation(result: &str) {
    DPOP_VALIDATIONS_TOTAL.with_label_values(&[result]).inc();
}

// === mTLS metrics helpers ===

/// Record an mTLS validation outcome.
pub fn record_mtls_validation(result: &str, tenant: &str) {
    MTLS_VALIDATIONS_TOTAL
        .with_label_values(&[result, tenant])
        .inc();
}

/// Record an RFC 8705 binding check outcome.
pub fn record_mtls_binding_check(result: &str) {
    MTLS_BINDING_CHECKS_TOTAL.with_label_values(&[result]).inc();
}

// === Sender-Constraint metrics helpers ===

/// Record a sender-constraint check outcome.
pub fn record_sender_constraint_check(result: &str, method: &str, tenant: &str) {
    SENDER_CONSTRAINT_CHECKS_TOTAL
        .with_label_values(&[result, method, tenant])
        .inc();
}

// === Profile Enforcement metrics helpers (CAB-1744) ===

/// Record a security profile enforcement check outcome.
pub fn record_profile_enforcement(result: &str, profile: &str) {
    PROFILE_ENFORCEMENT_TOTAL
        .with_label_values(&[result, profile])
        .inc();
}

// === API proxy metrics helpers (CAB-1726) ===

/// Record an API proxy request with backend, method, status, and duration.
pub fn record_api_proxy_request(backend: &str, method: &str, status: u16, duration_secs: f64) {
    let status_str = status.to_string();
    API_PROXY_REQUESTS_TOTAL
        .with_label_values(&[backend, method, &status_str])
        .inc();
    API_PROXY_DURATION
        .with_label_values(&[backend])
        .observe(duration_secs);
}

/// Record a dynamic proxy request using the stable demo smoke metric name.
pub fn record_proxy_request(tenant: &str, api: &str, method: &str, status: u16) {
    let status_str = status.to_string();
    PROXY_REQUESTS_TOTAL
        .with_label_values(&[tenant, api, method, &status_str])
        .inc();
}

/// Record an API proxy rate limit rejection.
pub fn record_api_proxy_rate_limited(backend: &str) {
    API_PROXY_RATE_LIMITED.with_label_values(&[backend]).inc();
}

/// Record an API proxy circuit breaker rejection.
pub fn record_api_proxy_circuit_open(backend: &str) {
    API_PROXY_CIRCUIT_OPEN.with_label_values(&[backend]).inc();
}

/// Add canonical ownership to exported metrics while retaining legacy labels.
/// Unattributed/platform aggregates remain unlabeled and admin-only. Runtime
/// metrics must not gain a tenant dimension just because they share a registry.
pub fn canonicalize_tenant_labels(families: &mut [prometheus::proto::MetricFamily]) {
    for family in families {
        for metric in family.mut_metric() {
            if metric
                .get_label()
                .iter()
                .any(|label| label.get_name() == "tenant_id")
            {
                continue;
            }
            let Some(tenant) = metric
                .get_label()
                .iter()
                .find(|label| label.get_name() == "tenant" && !label.get_value().is_empty())
                .map(|label| label.get_value().to_string())
            else {
                continue;
            };
            let mut label = prometheus::proto::LabelPair::default();
            label.set_name("tenant_id".to_string());
            label.set_value(tenant);
            let mut labels = metric.get_label().to_vec();
            labels.push(label);
            metric.set_label(labels);
        }
    }
}

// === HTTP metrics helpers ===

const MAX_HTTP_METRIC_SERIES: usize = 4096;
const HTTP_METRIC_OVERFLOW: &str = "__overflow__";
static HTTP_METRIC_SERIES: Lazy<Mutex<HttpMetricSeries>> = Lazy::new(Mutex::default);

#[derive(Default)]
struct HttpMetricSeries {
    admitted: HashSet<(String, String, u16)>,
}

impl HttpMetricSeries {
    fn labels<'a>(
        &mut self,
        method: &'a str,
        route: &'a str,
        status: u16,
        limit: usize,
    ) -> (&'a str, &'a str) {
        if method.len() <= 32 && route.len() <= 256 {
            let key = (method.to_owned(), route.to_owned(), status);
            // Prometheus retains children for the lifetime of the process.
            // Keep serving admitted labels once the budget fills.
            if self.admitted.len() < limit {
                self.admitted.insert(key);
                return (method, route);
            }
            if self.admitted.contains(&key) {
                return (method, route);
            }
        }
        (HTTP_METRIC_OVERFLOW, HTTP_METRIC_OVERFLOW)
    }
}

/// Record an HTTP request with method, normalized route, status, and duration.
pub fn record_http_request(method: &str, http_route: &str, status: u16, duration_secs: f64) {
    let (method, http_route) =
        HTTP_METRIC_SERIES
            .lock()
            .labels(method, http_route, status, MAX_HTTP_METRIC_SERIES);
    let status_str = status.to_string();
    HTTP_REQUESTS_TOTAL
        .with_label_values(&[method, http_route, &status_str])
        .inc();
    HTTP_REQUEST_DURATION
        .with_label_values(&[method, http_route])
        .observe(duration_secs);
}

/// Normalize a request path to a low-cardinality label.
///
/// Replaces dynamic path segments (UUIDs, numeric IDs) with placeholders
/// to prevent label cardinality explosion in Prometheus.
pub fn normalize_path(path: &str) -> String {
    let segments: Vec<&str> = path.split('/').collect();
    let normalized: Vec<String> = segments
        .iter()
        .map(|s| {
            if s.is_empty() {
                String::new()
            } else if s.chars().all(|c| c.is_ascii_hexdigit() || c == '-') && s.len() >= 8 {
                // UUID-like or hex ID
                ":id".to_string()
            } else if s.chars().all(|c| c.is_ascii_digit()) && !s.is_empty() {
                // Numeric ID
                ":id".to_string()
            } else {
                s.to_string()
            }
        })
        .collect();
    let result = normalized.join("/");
    if result.is_empty() {
        "/".to_string()
    } else {
        result
    }
}

// === Route Reload Metrics (CAB-1828) ===

/// Counter of route table reload attempts by trigger and result.
pub static ROUTE_RELOAD_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_route_reload_total",
        "Total route table reload attempts",
        &["trigger", "result"]
    )
    .expect("Failed to create stoa_route_reload_total metric")
});

pub(crate) static ROUTE_RELOAD_ACK_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_route_reload_ack_total",
        "Route reload acknowledgements by trigger and result",
        &["trigger", "result"]
    )
    .expect("Failed to create stoa_route_reload_ack_total metric")
});

pub(crate) fn collect_route_reload_age(state: &crate::state::AppState) -> Vec<MetricFamily> {
    if state.config.standalone || !state.config.route_reload_enabled {
        return Vec::new();
    }
    let age = Gauge::new(
        "stoa_route_reload_age_seconds",
        "Seconds since the last route table update from the control plane, or -1 before the first update",
    )
    .expect("Failed to create stoa_route_reload_age_seconds metric");
    age.set(
        state
            .last_route_sync
            .lock()
            .map_or(-1.0, |time| time.elapsed().as_secs() as f64),
    );
    age.collect()
}

/// Gauge of routes loaded after the last successful reload.
pub static ROUTE_RELOAD_ROUTES_LOADED: Lazy<Gauge> = Lazy::new(|| {
    register_gauge!(
        "stoa_route_reload_routes_loaded",
        "Number of routes loaded after last successful reload"
    )
    .expect("Failed to create stoa_route_reload_routes_loaded metric")
});

/// Record a route reload event.
pub fn record_route_reload(trigger: &str, result: &str, routes_count: usize) {
    ROUTE_RELOAD_TOTAL
        .with_label_values(&[trigger, result])
        .inc();
    if result == "success" {
        ROUTE_RELOAD_ROUTES_LOADED.set(routes_count as f64);
    }
}

/// Contracts set aside at startup, by reason.
pub static CONTRACT_QUARANTINE_TOTAL: Lazy<CounterVec> = Lazy::new(|| {
    register_counter_vec!(
        "stoa_contract_quarantine_total",
        "Total stored contracts set aside at startup",
        &["reason"]
    )
    .expect("Failed to create stoa_contract_quarantine_total metric")
});

/// Force-initialize all Lazy metrics so they appear in /metrics output
/// even before any traffic arrives. Call this once at startup.
pub fn init_all_metrics() {
    Lazy::force(&BULKHEAD_IN_FLIGHT);
    Lazy::force(&BULKHEAD_REJECTIONS);
    // Touch each Lazy static to force registration with the global Prometheus registry
    Lazy::force(&HTTP_REQUESTS_TOTAL);
    Lazy::force(&HTTP_REQUEST_DURATION);
    Lazy::force(&MCP_TOOL_DURATION);
    Lazy::force(&MCP_TOOL_CALLS_TOTAL);
    Lazy::force(&MCP_SSE_CONNECTION_DURATION);
    Lazy::force(&MCP_SSE_CONNECTIONS_ACTIVE);
    Lazy::force(&MCP_SESSIONS_ACTIVE);
    Lazy::force(&AUDIT_SPOOL_DEPTH);
    Lazy::force(&AUDIT_SPOOL_OLDEST_AGE_SECONDS);
    Lazy::force(&AUDIT_GAPS_TOTAL);
    Lazy::force(&DECISION_JOURNAL_SKIPPED_TOTAL);
    Lazy::force(&MCP_WS_IGNORED_IDENTITY_HEADERS_TOTAL);
    Lazy::force(&MCP_WS_CONNECTIONS_ACTIVE);
    Lazy::force(&WS_PROXY_CONNECTIONS_ACTIVE);
    Lazy::force(&RATE_LIMIT_HITS);
    Lazy::force(&RATE_LIMIT_BUCKETS);
    Lazy::force(&CIRCUIT_BREAKER_STATE);
    Lazy::force(&CIRCUIT_BREAKER_TRANSITIONS_TOTAL);
    Lazy::force(&GUARDRAILS_PII_DETECTED);
    Lazy::force(&GUARDRAILS_INJECTION_BLOCKED);
    Lazy::force(&GUARDRAILS_CONTENT_FILTERED);
    Lazy::force(&GUARDRAILS_EVALUATIONS_TOTAL);
    Lazy::force(&GUARDRAILS_DECISIONS_TOTAL);
    Lazy::force(&TOKEN_BUDGET_TOKENS_TOTAL);
    Lazy::force(&TOKEN_BUDGET_EXCEEDED_TOTAL);
    Lazy::force(&TOOL_DISCOVERY_DURATION);
    Lazy::force(&TOOL_DISCOVERY_FAILURES_TOTAL);
    Lazy::force(&FALLBACK_ATTEMPTS);
    Lazy::force(&FALLBACK_EXHAUSTED);
    Lazy::force(&POOL_CONNECTIONS_ACTIVE);
    Lazy::force(&POOL_CONNECTIONS_IDLE);
    Lazy::force(&POOL_REUSE_RATIO);
    Lazy::force(&POOL_NEW_CONNECTIONS);
    Lazy::force(&UPSTREAM_LATENCY);
    Lazy::force(&API_PROXY_REQUESTS_TOTAL);
    Lazy::force(&PROXY_REQUESTS_TOTAL);
    Lazy::force(&API_PROXY_DURATION);
    Lazy::force(&API_PROXY_RATE_LIMITED);
    Lazy::force(&API_PROXY_CIRCUIT_OPEN);
    Lazy::force(&MTLS_VALIDATIONS_TOTAL);
    Lazy::force(&MTLS_BINDING_CHECKS_TOTAL);
    Lazy::force(&MTLS_CERTS_EXPIRING_SOON);
    Lazy::force(&FEDERATION_REQUESTS_TOTAL);
    Lazy::force(&crate::memory::MEMORY_USAGE_BYTES);
    Lazy::force(&crate::memory::MEMORY_LIMIT_BYTES);
    Lazy::force(&crate::memory::BACKPRESSURE_ACTIVE);
    Lazy::force(&crate::memory::BACKPRESSURE_REJECTIONS_TOTAL);
    Lazy::force(&crate::memory::OPEN_FDS);
    crate::server::init_metrics();
    Lazy::force(&DPOP_VALIDATIONS_TOTAL);
    Lazy::force(&SENDER_CONSTRAINT_CHECKS_TOTAL);
    Lazy::force(&SUPERVISION_DECISIONS_TOTAL);
    Lazy::force(&HEGEMON_DISPATCHES_TOTAL);
    Lazy::force(&HEGEMON_DISPATCH_ACTIVE);
    Lazy::force(&HEGEMON_DISPATCH_DURATION);
    Lazy::force(&HEGEMON_DISPATCH_COST);
    Lazy::force(&HEGEMON_BUDGET_DAILY_USD);
    Lazy::force(&OTEL_SPANS_EXPORTED_TOTAL);
    Lazy::force(&TCP_CONNECTIONS_REJECTED_PRE_TLS);
    Lazy::force(&ROUTE_RELOAD_TOTAL);
    CONTRACT_QUARANTINE_TOTAL.with_label_values(&["invalid"]);
    CONTRACT_QUARANTINE_TOTAL.with_label_values(&["collision"]);
    Lazy::force(&ROUTE_RELOAD_ROUTES_LOADED);
    Lazy::force(&LB_SELECTIONS_TOTAL);
    Lazy::force(&LB_UPSTREAM_ACTIVE);

    init_guardrails_full_metric_series();
}

fn init_guardrails_full_metric_series() {
    init_guardrails_metric_series(&GUARDRAILS_EVALUATIONS_TOTAL, &GUARDRAILS_DECISIONS_TOTAL);
}

fn init_guardrails_metric_series(evaluations: &CounterVec, decisions: &CounterVec) {
    for (deployment_mode, surface) in GUARDRAILS_FULL_ZERO_INIT_SURFACES {
        for guardrail in GUARDRAILS_FULL_GUARDRAILS {
            evaluations.with_label_values(&[deployment_mode, surface, guardrail]);
            for decision in GUARDRAILS_FULL_DECISIONS {
                decisions.with_label_values(&[deployment_mode, surface, guardrail, decision]);
            }
        }
    }
}

/// Get the total number of MCP tool calls across all labels.
pub fn get_requests_total() -> u64 {
    let families = MCP_TOOL_CALLS_TOTAL.collect();
    let mut total = 0u64;
    for family in &families {
        for metric in family.get_metric() {
            total += metric.get_counter().get_value() as u64;
        }
    }
    total
}

/// Get the error rate (errors / total) across all MCP tool calls.
/// Returns 0.0 if no requests have been processed yet.
pub fn get_error_rate() -> f64 {
    let families = MCP_TOOL_CALLS_TOTAL.collect();
    let mut total = 0.0_f64;
    let mut errors = 0.0_f64;
    for family in &families {
        for metric in family.get_metric() {
            let val = metric.get_counter().get_value();
            total += val;
            // Convention: status label "error" or "failure" counts as error
            for label in metric.get_label() {
                if label.get_name() == "status" && label.get_value() != "success" {
                    errors += val;
                }
            }
        }
    }
    if total == 0.0 {
        0.0
    } else {
        errors / total
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn regression_transition_series_do_not_share_an_index_entry() {
        // Both series had the same concatenated values while `upstream` came first.
        let short = "transition-index-collision-";
        let long = format!("{short}half_");
        CIRCUIT_BREAKER_TRANSITIONS_TOTAL
            .with_label_values(&["half_open", "closed", short])
            .inc();
        CIRCUIT_BREAKER_TRANSITIONS_TOTAL
            .with_label_values(&["open", "closed", &long])
            .inc_by(2);

        let rendered = prometheus::TextEncoder::new()
            .encode_to_string(&prometheus::gather())
            .expect("encode Prometheus metrics");
        for (from, upstream, count) in [("half_open", short, 1), ("open", long.as_str(), 2)] {
            let series = format!(
                "stoa_circuit_breaker_transitions_total{{from=\"{from}\",to=\"closed\",upstream=\"{upstream}\"}} {count}\n"
            );
            assert!(rendered.contains(&series), "missing `{series}`");
        }
    }

    #[test]
    fn regression_truncated_upstream_label_has_no_trailing_separator() {
        let prefix = "p".repeat(MAX_UPSTREAM_LABEL_LEN - 5);
        for name in ["half_status", "half-status", "ha_-_status"] {
            let label = normalize_circuit_breaker_upstream(&format!("{prefix}{name}"));
            assert!(label.starts_with(&prefix));
            assert!(label.ends_with(|c: char| c.is_ascii_alphanumeric()));
        }
    }

    #[test]
    fn regression_tenant_free_label_checks_the_exported_form() {
        let label = |name, tenant| tenant_free_label(name, tenant, GENERIC_ROUTE_UPSTREAM);
        assert_eq!(label("demo-echo", "demo"), "echo");
        assert_eq!(label("acme/corp:orders", "acme/corp"), "orders");
        assert_eq!(label("orders", "demo"), "orders");

        // Truncation keeps only a part of the tenant.
        let cut = format!(
            "{}-acme-corporation",
            "x".repeat(MAX_UPSTREAM_LABEL_LEN - 5)
        );
        for (name, tenant) in [
            ("demo", "demo"),
            ("demo-demo-echo", "demo"),
            ("uac:demo:live-api:0", "demo"),
            ("echo-ACME_corp", "acme-corp"),
            // The accent is exported as `_`, which leaves `de_mo`.
            ("echo-de\u{e9}mo", "demo"),
            (cut.as_str(), "acme-corporation"),
            ("orders", ""),
            ("orders", "--"),
        ] {
            assert_eq!(label(name, tenant), GENERIC_ROUTE_UPSTREAM, "{name}");
        }
    }

    #[test]
    fn tool_policy_refresh_failures_start_at_zero_for_each_reason() {
        use crate::control_plane::tool_permissions::PermissionDenyReason;

        let families = new_tool_policy_refresh_failures().collect();
        let samples = families[0].get_metric();
        assert_eq!(samples.len(), PermissionDenyReason::ALL.len());
        for reason in PermissionDenyReason::ALL {
            assert!(samples.iter().any(|sample| {
                let labels = sample.get_label();
                labels.len() == 1
                    && labels[0].get_name() == "reason"
                    && labels[0].get_value() == reason.as_str()
                    && sample.get_counter().get_value() == 0.0
            }));
        }
    }

    #[test]
    fn tool_policy_readiness_exports_one_active_reason() {
        let failures = new_tool_policy_refresh_failures();
        for active in TOOL_POLICY_READINESS_REASONS {
            let failure = (active != "ok").then_some(active);
            let families = collect_tool_policy_metrics(failure, &failures);
            let samples = families[0].get_metric();
            assert_eq!(samples.len(), TOOL_POLICY_READINESS_REASONS.len());
            for sample in samples {
                let labels = sample.get_label();
                assert_eq!(labels.len(), 1);
                assert_eq!(labels[0].get_name(), "reason");
                let expected = if labels[0].get_value() == active {
                    1.0
                } else {
                    0.0
                };
                assert_eq!(sample.get_gauge().get_value(), expected);
            }
        }
    }

    #[test]
    fn test_record_tool_call() {
        // Should not panic
        record_tool_call("test_tool", "tenant-1", "success", 0.05, "consumer-1");
    }

    #[test]
    fn test_sse_tracking() {
        track_sse_connect();
        track_sse_disconnect("tenant-1", 30.0);
    }

    #[test]
    fn test_get_requests_total() {
        // Record some calls and verify total is non-negative
        record_tool_call(
            "metric_test_tool",
            "metric-tenant",
            "success",
            0.01,
            "consumer-1",
        );
        let total = get_requests_total();
        assert!(total >= 1, "Expected at least 1 request, got {}", total);
    }

    #[test]
    fn test_get_error_rate_with_no_errors() {
        // Record only success calls
        record_tool_call(
            "rate_test_tool",
            "rate-tenant",
            "success",
            0.01,
            "consumer-1",
        );
        let rate = get_error_rate();
        // Rate should be between 0.0 and 1.0
        assert!(
            (0.0..=1.0).contains(&rate),
            "Error rate out of range: {}",
            rate
        );
    }

    #[test]
    fn test_get_error_rate_with_errors() {
        // Record both success and error calls
        record_tool_call("err_test_tool", "err-tenant", "success", 0.01, "consumer-1");
        record_tool_call("err_test_tool", "err-tenant", "error", 0.05, "consumer-1");
        let rate = get_error_rate();
        assert!(rate > 0.0, "Expected non-zero error rate, got {}", rate);
        assert!(rate <= 1.0, "Error rate out of range: {}", rate);
    }

    #[test]
    fn test_record_http_request() {
        // Should not panic
        record_http_request("GET", "/health", 200, 0.001);
        record_http_request("POST", "/mcp/tools/call", 200, 0.05);
        record_http_request("GET", "/mcp/tools/list", 401, 0.002);
    }

    #[test]
    fn spec_ac1_guardrails_full_metrics_exist_with_locked_labels() {
        init_all_metrics();
        let body = encode_metrics();
        let full_metric_lines = guardrails_full_metric_lines(&body);

        assert!(
            body.contains("stoa_guardrails_evaluations_total"),
            "AC1 red: evaluations counter is not registered yet"
        );
        assert!(
            body.contains("stoa_guardrails_decisions_total"),
            "AC1 red: decisions counter is not registered yet"
        );

        for label in ["deployment_mode", "surface", "guardrail"] {
            assert!(
                full_metric_lines.iter().any(|line| line.contains(label)),
                "AC1 red: guardrails full metrics must expose bounded label `{label}` only"
            );
        }
        assert!(
            full_metric_lines
                .iter()
                .any(|line| line.contains("decision=")),
            "AC1 red: decisions counter must expose the locked decision label"
        );
    }

    #[test]
    fn spec_ac2_mcp_path_records_all_guardrail_decisions() {
        let handlers = include_str!("mcp/handlers.rs");
        let guardrails = include_str!("guardrails/mod.rs");

        assert!(
            handlers.contains("record_mcp_guardrail_metric_event"),
            "AC2 red: MCP tool-call path does not record full guardrail evaluations yet"
        );
        for decision in ["Allow", "Redact", "Block", "Error"] {
            assert!(
                guardrails.contains(&format!("{decision},")),
                "AC2 red: MCP path must emit decision={decision}"
            );
        }
    }

    #[test]
    fn spec_ac3_non_mcp_paths_record_observe_only_guardrails() {
        let api_proxy = include_str!("proxy/api_proxy_handler.rs");
        let dynamic_proxy = include_str!("proxy/dynamic.rs");
        let observe_only = include_str!("proxy/observe_only_guardrails.rs");

        assert!(
            api_proxy.contains("record_observe_only_guardrails"),
            "AC3 red: api_proxy has no observe-only guardrail evaluation metric"
        );
        assert!(
            dynamic_proxy.contains("record_observe_only_guardrails"),
            "AC3 red: dynamic_proxy has no observe-only guardrail evaluation metric"
        );
        assert!(
            observe_only.contains("record_guardrail_evaluation"),
            "AC3 red: observe-only helper must emit full guardrail evaluation metrics"
        );
        assert!(
            api_proxy.contains("observe_only") && dynamic_proxy.contains("observe_only"),
            "AC3 red: non-MCP guardrails must be explicitly observe-only before enforcement"
        );
    }

    #[test]
    fn spec_ac7_guardrails_full_metrics_exclude_forbidden_labels() {
        init_all_metrics();
        let body = encode_metrics();
        let full_metric_lines = guardrails_full_metric_lines(&body);

        assert!(
            !full_metric_lines.is_empty(),
            "AC7 red: cannot verify forbidden labels until full guardrails metrics exist"
        );
        for forbidden in [
            "tenant_id=",
            "tenant=",
            "route=",
            "policy=",
            "tool=",
            "trace_id=",
            "span_id=",
            "request_id=",
            "user_id=",
            "consumer=",
            "path=",
            "url=",
        ] {
            assert!(
                full_metric_lines
                    .iter()
                    .all(|line| !line.contains(forbidden)),
                "AC7 red: forbidden label `{forbidden}` leaked in full guardrails metrics:\n{}",
                full_metric_lines.join("\n")
            );
        }
    }

    #[test]
    fn spec_ac10_guardrails_full_metrics_zero_initialize_bounded_series() {
        // A fresh registry proves initial zeros independently of concurrent tool calls.
        let registry = prometheus::Registry::new();
        let evaluations = CounterVec::new(
            prometheus::Opts::new("stoa_guardrails_evaluations_total", "Test evaluations"),
            &["deployment_mode", "surface", "guardrail"],
        )
        .unwrap();
        let decisions = CounterVec::new(
            prometheus::Opts::new("stoa_guardrails_decisions_total", "Test decisions"),
            &["deployment_mode", "surface", "guardrail", "decision"],
        )
        .unwrap();
        registry.register(Box::new(evaluations.clone())).unwrap();
        registry.register(Box::new(decisions.clone())).unwrap();
        init_guardrails_metric_series(&evaluations, &decisions);
        let mut encoded = Vec::new();
        prometheus::Encoder::encode(
            &prometheus::TextEncoder::new(),
            &registry.gather(),
            &mut encoded,
        )
        .unwrap();
        let body = String::from_utf8(encoded).unwrap();

        for (deployment_mode, surface) in GUARDRAILS_FULL_ZERO_INIT_SURFACES {
            for guardrail in GUARDRAILS_FULL_GUARDRAILS {
                let expected = format!(
                    r#"stoa_guardrails_evaluations_total{{deployment_mode="{deployment_mode}",guardrail="{guardrail}",surface="{surface}"}} 0"#
                );
                assert!(
                    body.contains(&expected),
                    "AC10 red: producer-presence zero series missing `{expected}`"
                );
                for decision in GUARDRAILS_FULL_DECISIONS {
                    let expected = format!(
                        r#"stoa_guardrails_decisions_total{{decision="{decision}",deployment_mode="{deployment_mode}",guardrail="{guardrail}",surface="{surface}"}} 0"#
                    );
                    assert!(
                        body.contains(&expected),
                        "AC10 red: producer-presence zero series missing `{expected}`"
                    );
                }
            }
        }

        let expected_evaluations =
            GUARDRAILS_FULL_ZERO_INIT_SURFACES.len() * GUARDRAILS_FULL_GUARDRAILS.len();
        let expected_decisions = expected_evaluations * GUARDRAILS_FULL_DECISIONS.len();
        assert_eq!(expected_evaluations, 20);
        assert_eq!(expected_decisions, 80);
        assert!(
            expected_evaluations + expected_decisions <= 500,
            "guardrails full zero-init contract exceeds A3 ceiling"
        );

        let evaluations_series = guardrails_evaluation_metric_lines(&body);
        let decisions_series = guardrails_decision_metric_lines(&body);
        let total_series = evaluations_series.len() + decisions_series.len();
        assert!(evaluations_series.len() >= expected_evaluations);
        assert!(decisions_series.len() >= expected_decisions);
        assert!(
            total_series <= 500,
            "guardrails full metrics exceed A3 ceiling: {total_series}"
        );
    }

    #[test]
    fn spec_ac10_record_helpers_increment_only_bounded_labels() {
        init_all_metrics();
        record_guardrail_evaluation("raw-mode", "mcp", "pii");
        record_guardrail_decision("raw-mode", "mcp", "pii", "allow");
        record_guardrail_decision("proxy", "api_proxy", "rate_limit", "rate_limited");

        let body = encode_metrics();
        for expected in [
            r#"stoa_guardrails_evaluations_total{deployment_mode="unknown",guardrail="pii",surface="mcp"} 1"#,
            r#"stoa_guardrails_decisions_total{decision="allow",deployment_mode="unknown",guardrail="pii",surface="mcp"} 1"#,
        ] {
            assert!(
                body.contains(expected),
                "guardrails full metric helper output missing `{expected}`"
            );
        }
        assert!(
            !body.contains(r#"decision="rate_limited""#),
            "rate_limited is forbidden as a guardrails decision label"
        );
    }

    #[test]
    fn spec_ac11_skipped_body_paths_have_no_guardrail_counter_increment() {
        let api_proxy = include_str!("proxy/api_proxy_handler.rs");
        let dynamic_proxy = include_str!("proxy/dynamic.rs");
        let observe_only = include_str!("proxy/observe_only_guardrails.rs");

        assert!(
            observe_only.contains("GuardrailBodyApplicability::Skipped"),
            "AC11 red: skipped-body guardrail applicability is not modeled yet"
        );
        assert!(
            api_proxy.contains("classify_buffered_json_body")
                && dynamic_proxy.contains("buffer_json_request_for_observe_only")
                && observe_only.contains("without_guardrail_counter_increment"),
            "AC11 red: skip branches must explicitly avoid evaluations/decisions increments"
        );
    }

    #[test]
    fn regression_http_metrics_use_normalized_route_label() {
        let route = normalize_path("/admin/apis/550e8400-e29b-41d4-a716-446655440000");
        record_http_request("GET", &route, 200, 0.001);

        let body = encode_metrics();

        assert!(
            body.contains(r#"http_route="/admin/apis/:id""#),
            "stoa_http_requests_total must expose normalized http_route, got:\n{}",
            body
        );
        assert!(
            !body.contains(r#"path="/admin/apis/550e8400-e29b-41d4-a716-446655440000""#),
            "raw paths must not be exported as Prometheus labels:\n{}",
            body
        );
    }

    #[test]
    fn regression_tool_call_metric_does_not_export_consumer_id_label() {
        record_tool_call(
            "cardinality_tool",
            "tenant-cardinality",
            "success",
            0.01,
            "consumer-forbidden",
        );

        let body = encode_metrics();

        assert!(
            body.contains(r#"stoa_mcp_tools_calls_total"#),
            "expected tool call metric in /metrics body:\n{}",
            body
        );
        assert!(
            !body.contains("consumer_id="),
            "consumer_id is forbidden as a Prometheus label:\n{}",
            body
        );
        assert!(
            !body.contains("consumer-forbidden"),
            "consumer identifiers must not leak into Prometheus output:\n{}",
            body
        );
    }

    #[test]
    fn regression_quota_remaining_does_not_export_consumer_label() {
        update_quota_remaining("consumer-forbidden", "daily", 42.0);

        let body = encode_metrics();

        assert!(
            !body.contains("stoa_quota_remaining"),
            "per-consumer quota remaining must not be exported as Prometheus metrics:\n{}",
            body
        );
        assert!(
            !body.contains("consumer-forbidden"),
            "consumer identifiers must not leak into Prometheus output:\n{}",
            body
        );
    }

    #[test]
    fn regression_demo_smoke_exports_proxy_requests_total() {
        record_proxy_request("demo", "demo-api-smoke", "GET", 200);

        let metric_families = prometheus::gather();
        let mut buffer = Vec::new();
        let encoder = prometheus::TextEncoder::new();
        prometheus::Encoder::encode(&encoder, &metric_families, &mut buffer)
            .expect("encode prometheus metrics");
        let body = String::from_utf8(buffer).expect("prometheus metrics should be utf-8");

        assert!(
            body.contains(r#"proxy_requests_total{api="demo-api-smoke",method="GET",status="200",tenant="demo"}"#),
            "proxy_requests_total sample missing from /metrics body:\n{}",
            body
        );
    }

    #[test]
    fn test_http_metric_series_retains_existing_labels_and_groups_overflow() {
        let mut series = HttpMetricSeries::default();
        let overflow = (HTTP_METRIC_OVERFLOW, HTTP_METRIC_OVERFLOW);
        assert_eq!(series.labels("GET", "/first", 200, 2), ("GET", "/first"));
        assert_eq!(series.labels("GET", &"/".repeat(257), 200, 2), overflow);
        assert_eq!(series.labels(&"X".repeat(33), "/first", 200, 2), overflow);
        assert_eq!(series.labels("GET", "/first", 404, 2), ("GET", "/first"));
        assert_eq!(series.labels("GET", "/new", 200, 2), overflow);
        assert_eq!(series.labels("OTHER", "/first", 200, 2), overflow);
        assert_eq!(series.labels("GET", "/first", 503, 2), overflow);
        assert_eq!(series.labels("GET", "/first", 200, 2), ("GET", "/first"));
        assert_eq!(series.admitted.len(), 2);
    }

    #[test]
    fn test_normalize_path_static() {
        assert_eq!(normalize_path("/health"), "/health");
        assert_eq!(normalize_path("/mcp/tools/list"), "/mcp/tools/list");
        assert_eq!(normalize_path("/admin/apis"), "/admin/apis");
        assert_eq!(normalize_path("/metrics"), "/metrics");
    }

    #[test]
    fn test_normalize_path_uuid() {
        assert_eq!(
            normalize_path("/admin/apis/550e8400-e29b-41d4-a716-446655440000"),
            "/admin/apis/:id"
        );
        assert_eq!(
            normalize_path("/admin/quotas/abcdef12-3456-7890-abcd-ef1234567890/reset"),
            "/admin/quotas/:id/reset"
        );
    }

    #[test]
    fn test_normalize_path_numeric_id() {
        assert_eq!(normalize_path("/admin/apis/42"), "/admin/apis/:id");
        assert_eq!(
            normalize_path("/admin/circuit-breakers/12345/reset"),
            "/admin/circuit-breakers/:id/reset"
        );
    }

    #[test]
    fn test_normalize_path_root() {
        assert_eq!(normalize_path("/"), "/");
    }

    #[test]
    fn test_normalize_path_preserves_short_hex() {
        // Short segments that happen to be hex should NOT be normalized
        // (e.g., "mcp", "sse", "v1" are fine)
        assert_eq!(normalize_path("/mcp/v1/tools"), "/mcp/v1/tools");
        assert_eq!(normalize_path("/mcp/sse"), "/mcp/sse");
    }

    #[test]
    fn test_record_federation_request() {
        record_federation_request("sub-acct-1", "master-acct-1", "success");
        record_federation_request("sub-acct-1", "master-acct-1", "denied");
        record_federation_request("sub-acct-2", "master-acct-1", "rate_limited");
    }

    #[test]
    fn test_record_token_budget_usage() {
        record_token_budget_usage("tenant-budget-test", "input", 100);
        record_token_budget_usage("tenant-budget-test", "output", 50);
    }

    #[test]
    fn test_record_token_budget_exceeded() {
        record_token_budget_exceeded("tenant-exceeded-test");
    }

    #[test]
    fn test_init_all_metrics_no_panic() {
        // Should not panic — forces all Lazy statics to initialize
        init_all_metrics();
    }

    #[test]
    fn regression_cab3157_websocket_active_gauges_exist_before_traffic() {
        for _ in 0..2 {
            init_all_metrics();
            let body = encode_metrics();
            // Concurrent WebSocket tests can change the values in the global registry.
            for name in [
                "stoa_mcp_ws_connections_active",
                "stoa_ws_proxy_connections_active",
            ] {
                let samples = body
                    .lines()
                    .filter(|line| line.split_whitespace().next() == Some(name))
                    .count();
                assert_eq!(samples, 1, "expected one sample for {name}");
            }
        }
    }

    #[test]
    fn canonical_tenant_labels_preserve_legacy_without_labeling_runtime() {
        let mut legacy = prometheus::proto::Metric::default();
        let mut tenant = prometheus::proto::LabelPair::default();
        tenant.set_name("tenant".to_string());
        tenant.set_value("tenant-a".to_string());
        legacy.set_label(vec![tenant]);
        let mut family = prometheus::proto::MetricFamily::default();
        family.set_metric(vec![legacy, prometheus::proto::Metric::default()]);
        let mut families = vec![family];
        canonicalize_tenant_labels(&mut families);
        canonicalize_tenant_labels(&mut families);
        let metrics = families[0].get_metric();
        assert_eq!(metrics[0].get_label().len(), 2);
        assert!(metrics[0]
            .get_label()
            .iter()
            .any(|l| l.get_name() == "tenant_id" && l.get_value() == "tenant-a"));
        assert!(metrics[1].get_label().is_empty());
    }

    fn encode_metrics() -> String {
        let metric_families = prometheus::gather();
        let mut buffer = Vec::new();
        let encoder = prometheus::TextEncoder::new();
        prometheus::Encoder::encode(&encoder, &metric_families, &mut buffer)
            .expect("encode prometheus metrics");
        String::from_utf8(buffer).expect("prometheus metrics should be utf-8")
    }

    fn guardrails_full_metric_lines(body: &str) -> Vec<&str> {
        body.lines()
            .filter(|line| {
                line.starts_with("stoa_guardrails_evaluations_total")
                    || line.starts_with("stoa_guardrails_decisions_total")
            })
            .collect()
    }

    fn guardrails_evaluation_metric_lines(body: &str) -> Vec<&str> {
        body.lines()
            .filter(|line| line.starts_with("stoa_guardrails_evaluations_total{"))
            .collect()
    }

    fn guardrails_decision_metric_lines(body: &str) -> Vec<&str> {
        body.lines()
            .filter(|line| line.starts_with("stoa_guardrails_decisions_total{"))
            .collect()
    }
}
