//! Circuit Breaker Pattern
//!
//! Prevents cascading failures by fast-failing when backend is unhealthy.
//!
//! Hystrix-style state machine: Closed → Open → HalfOpen → Closed
//!
//! Uses a rolling time window to count failures (not consecutive).
//! Failures older than `window_size` are pruned automatically.

use parking_lot::RwLock;
use serde::Serialize;
use std::collections::{HashMap, VecDeque};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tracing::{debug, info, warn};

use crate::metrics;

/// Circuit breaker state
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CircuitState {
    /// Normal operation - requests pass through
    Closed,
    /// Circuit tripped - requests fail fast
    Open,
    /// Testing if backend recovered - limited requests allowed
    HalfOpen,
}

impl CircuitState {
    /// Bounded Prometheus label string for this state.
    pub const fn as_label(self) -> &'static str {
        match self {
            CircuitState::Closed => "closed",
            CircuitState::Open => "open",
            CircuitState::HalfOpen => "half_open",
        }
    }

    /// Numeric Prometheus gauge value (0 = closed, 1 = open, 2 = half_open).
    const fn as_gauge_value(self) -> f64 {
        match self {
            CircuitState::Closed => 0.0,
            CircuitState::Open => 1.0,
            CircuitState::HalfOpen => 2.0,
        }
    }
}

impl std::fmt::Display for CircuitState {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_label())
    }
}

/// Circuit breaker configuration
#[derive(Debug, Clone)]
pub struct CircuitBreakerConfig {
    /// Number of failures within window before opening circuit
    pub failure_threshold: u32,
    /// Time to wait before trying half-open
    pub reset_timeout: Duration,
    /// Number of successes needed to close from half-open
    pub success_threshold: u32,
    /// Rolling window duration for failure counting
    pub window_size: Duration,
}

impl Default for CircuitBreakerConfig {
    fn default() -> Self {
        Self {
            failure_threshold: 5,
            reset_timeout: Duration::from_secs(30),
            success_threshold: 2,
            window_size: Duration::from_secs(60),
        }
    }
}

/// Circuit breaker statistics
#[derive(Debug, Clone)]
pub struct CircuitBreakerStats {
    /// Current state
    pub state: CircuitState,
    /// Total successful calls
    pub success_count: u64,
    /// Total failed calls
    pub failure_count: u64,
    /// Failures within current rolling window
    pub failures_in_window: u32,
    /// Number of times circuit opened
    pub open_count: u64,
    /// Number of rejected calls (fast-fail)
    pub rejected_count: u64,
    /// Last state change timestamp
    pub last_state_change: Option<Instant>,
}

/// Internal mutable state
struct CircuitBreakerState {
    state: CircuitState,
    /// Rolling window of (timestamp, is_failure) entries
    window: VecDeque<(Instant, bool)>,
    half_open_successes: u32,
    last_failure_time: Option<Instant>,
    last_state_change: Option<Instant>,
}

/// Thread-safe circuit breaker
pub struct CircuitBreaker {
    name: String,
    metrics_upstream: String,
    config: CircuitBreakerConfig,
    state: RwLock<CircuitBreakerState>,
    // Atomic counters for metrics (no lock needed)
    success_count: AtomicU64,
    failure_count: AtomicU64,
    open_count: AtomicU64,
    rejected_count: AtomicU64,
}

impl CircuitBreaker {
    /// Create a new circuit breaker
    pub fn new(name: impl Into<String>, config: CircuitBreakerConfig) -> Arc<Self> {
        let name = name.into();
        let metrics_upstream = name.clone();
        Self::new_with_metrics_upstream(name, metrics_upstream, config)
    }

    /// Create a new circuit breaker with an explicit Prometheus `upstream` label source.
    pub fn new_with_metrics_upstream(
        name: impl Into<String>,
        metrics_upstream: impl Into<String>,
        config: CircuitBreakerConfig,
    ) -> Arc<Self> {
        let name = name.into();
        let metrics_upstream = metrics_upstream.into();
        metrics::update_circuit_breaker_state_for_label(
            &name,
            &metrics_upstream,
            CircuitState::Closed.as_gauge_value(),
        );
        Arc::new(Self {
            name,
            metrics_upstream,
            config,
            state: RwLock::new(CircuitBreakerState {
                state: CircuitState::Closed,
                window: VecDeque::new(),
                half_open_successes: 0,
                last_failure_time: None,
                last_state_change: Some(Instant::now()),
            }),
            success_count: AtomicU64::new(0),
            failure_count: AtomicU64::new(0),
            open_count: AtomicU64::new(0),
            rejected_count: AtomicU64::new(0),
        })
    }

    /// Materialize any elapsed `Open -> HalfOpen` timeout transition so the
    /// Prometheus state gauge and transition counter stay coherent even when
    /// no traffic arrives, returning the current state.
    pub fn sync_state(&self) -> CircuitState {
        let needs_half_open = {
            let state = self.state.read();
            let effective = self.effective_state(&state);
            if effective != CircuitState::HalfOpen || state.state != CircuitState::Open {
                return effective;
            }
            true
        };

        if needs_half_open {
            let transition = {
                let mut state = self.state.write();
                self.materialize_half_open_locked(&mut state)
            };
            if let Some((from, to)) = transition {
                self.publish_transition(from, to);
            }
        }

        let state = self.state.read();
        self.effective_state(&state)
    }

    /// Get current state
    pub fn state(&self) -> CircuitState {
        self.sync_state()
    }

    /// Get statistics
    pub fn stats(&self) -> CircuitBreakerStats {
        let _ = self.sync_state();
        let state = self.state.read();
        let failures_in_window =
            Self::count_failures_in_window(&state.window, self.config.window_size);
        CircuitBreakerStats {
            state: self.effective_state(&state),
            success_count: self.success_count.load(Ordering::Relaxed),
            failure_count: self.failure_count.load(Ordering::Relaxed),
            failures_in_window,
            open_count: self.open_count.load(Ordering::Relaxed),
            rejected_count: self.rejected_count.load(Ordering::Relaxed),
            last_state_change: state.last_state_change,
        }
    }

    /// Check effective state (handles timeout transitions)
    fn effective_state(&self, state: &CircuitBreakerState) -> CircuitState {
        match state.state {
            CircuitState::Open => {
                // Check if reset timeout has passed
                if let Some(last_failure) = state.last_failure_time {
                    if last_failure.elapsed() >= self.config.reset_timeout {
                        return CircuitState::HalfOpen;
                    }
                }
                CircuitState::Open
            }
            other => other,
        }
    }

    /// Count failures within the rolling window (does not mutate)
    fn count_failures_in_window(window: &VecDeque<(Instant, bool)>, window_size: Duration) -> u32 {
        let cutoff = Instant::now() - window_size;
        window
            .iter()
            .filter(|(ts, is_failure)| *is_failure && *ts >= cutoff)
            .count() as u32
    }

    /// Prune entries older than window_size
    fn prune_window(window: &mut VecDeque<(Instant, bool)>, window_size: Duration) {
        let cutoff = Instant::now() - window_size;
        while let Some(&(ts, _)) = window.front() {
            if ts < cutoff {
                window.pop_front();
            } else {
                break;
            }
        }
    }

    /// Materialize an elapsed `Open -> HalfOpen` transition in place while holding
    /// the state write lock, updating the cached gauge under the lock so concurrent
    /// completions cannot regress it. Returns the transition to publish after unlock.
    fn materialize_half_open_locked(
        &self,
        state: &mut CircuitBreakerState,
    ) -> Option<(CircuitState, CircuitState)> {
        if state.state == CircuitState::Open {
            if let Some(last_failure) = state.last_failure_time {
                if last_failure.elapsed() >= self.config.reset_timeout {
                    debug!(circuit = %self.name, "Circuit transitioning to half-open");
                    state.state = CircuitState::HalfOpen;
                    state.half_open_successes = 0;
                    state.last_state_change = Some(Instant::now());
                    metrics::update_circuit_breaker_state_for_label(
                        &self.name,
                        &self.metrics_upstream,
                        CircuitState::HalfOpen.as_gauge_value(),
                    );
                    return Some((CircuitState::Open, CircuitState::HalfOpen));
                }
            }
        }
        None
    }

    fn publish_transition(&self, from: CircuitState, to: CircuitState) {
        metrics::record_circuit_breaker_transition(
            &self.metrics_upstream,
            from.as_label(),
            to.as_label(),
        );
    }

    /// Check if request should be allowed
    pub fn allow_request(&self) -> bool {
        let needs_half_open = {
            let state = self.state.read();
            match self.effective_state(&state) {
                CircuitState::Closed => return true,
                CircuitState::HalfOpen => state.state == CircuitState::Open,
                CircuitState::Open => {
                    self.rejected_count.fetch_add(1, Ordering::Relaxed);
                    debug!(
                        circuit = %self.name,
                        "Circuit open - request rejected"
                    );
                    return false;
                }
            }
        };

        if needs_half_open {
            let transition = {
                let mut state = self.state.write();
                self.materialize_half_open_locked(&mut state)
            };
            if let Some((from, to)) = transition {
                self.publish_transition(from, to);
            }
        }

        true
    }

    /// Record a successful call
    pub fn record_success(&self) {
        self.success_count.fetch_add(1, Ordering::Relaxed);

        let (first, second) = {
            let mut state = self.state.write();
            let mut first = self.materialize_half_open_locked(&mut state);
            let mut second = None;

            // Add success entry to rolling window and prune old entries
            state.window.push_back((Instant::now(), false));
            Self::prune_window(&mut state.window, self.config.window_size);

            match state.state {
                CircuitState::Closed => {
                    // Rolling window handles failure decay — no explicit reset needed
                }
                CircuitState::HalfOpen => {
                    state.half_open_successes += 1;
                    if state.half_open_successes >= self.config.success_threshold {
                        // Close the circuit
                        info!(
                            circuit = %self.name,
                            "Circuit closing after {} successes in half-open",
                            state.half_open_successes
                        );
                        state.state = CircuitState::Closed;
                        state.window.clear();
                        state.half_open_successes = 0;
                        state.last_state_change = Some(Instant::now());
                        metrics::update_circuit_breaker_state_for_label(
                            &self.name,
                            &self.metrics_upstream,
                            CircuitState::Closed.as_gauge_value(),
                        );
                        second = Some((CircuitState::HalfOpen, CircuitState::Closed));
                    }
                }
                CircuitState::Open => {
                    // Defensive branch: success recorded while still Open (before timeout)
                    state.state = CircuitState::HalfOpen;
                    state.half_open_successes = 1;
                    state.last_state_change = Some(Instant::now());
                    metrics::update_circuit_breaker_state_for_label(
                        &self.name,
                        &self.metrics_upstream,
                        CircuitState::HalfOpen.as_gauge_value(),
                    );
                    first = Some((CircuitState::Open, CircuitState::HalfOpen));

                    if state.half_open_successes >= self.config.success_threshold {
                        info!(
                            circuit = %self.name,
                            "Circuit closing after {} successes in half-open",
                            state.half_open_successes
                        );
                        state.state = CircuitState::Closed;
                        state.window.clear();
                        state.half_open_successes = 0;
                        state.last_state_change = Some(Instant::now());
                        metrics::update_circuit_breaker_state_for_label(
                            &self.name,
                            &self.metrics_upstream,
                            CircuitState::Closed.as_gauge_value(),
                        );
                        second = Some((CircuitState::HalfOpen, CircuitState::Closed));
                    }
                }
            }

            (first, second)
        };

        if let Some((from, to)) = first {
            self.publish_transition(from, to);
        }
        if let Some((from, to)) = second {
            self.publish_transition(from, to);
        }
    }

    /// Record a failed call
    pub fn record_failure(&self) {
        self.failure_count.fetch_add(1, Ordering::Relaxed);

        let (first, second) = {
            let mut state = self.state.write();
            // Materialize elapsed Open -> HalfOpen BEFORE overwriting last_failure_time
            let first = self.materialize_half_open_locked(&mut state);
            let mut second = None;

            // Add failure entry to rolling window and prune old entries
            state.window.push_back((Instant::now(), true));
            Self::prune_window(&mut state.window, self.config.window_size);
            state.last_failure_time = Some(Instant::now());

            let failures_in_window =
                Self::count_failures_in_window(&state.window, self.config.window_size);

            match state.state {
                CircuitState::Closed => {
                    if failures_in_window >= self.config.failure_threshold {
                        // Open the circuit
                        warn!(
                            circuit = %self.name,
                            failures = failures_in_window,
                            "Circuit opening after {} failures in window",
                            failures_in_window
                        );
                        state.state = CircuitState::Open;
                        state.last_state_change = Some(Instant::now());
                        self.open_count.fetch_add(1, Ordering::Relaxed);
                        metrics::update_circuit_breaker_state_for_label(
                            &self.name,
                            &self.metrics_upstream,
                            CircuitState::Open.as_gauge_value(),
                        );
                        second = Some((CircuitState::Closed, CircuitState::Open));
                    }
                }
                CircuitState::HalfOpen => {
                    // Failure in half-open → back to open
                    warn!(
                        circuit = %self.name,
                        "Circuit reopening after failure in half-open state"
                    );
                    state.state = CircuitState::Open;
                    state.half_open_successes = 0;
                    state.last_state_change = Some(Instant::now());
                    self.open_count.fetch_add(1, Ordering::Relaxed);
                    metrics::update_circuit_breaker_state_for_label(
                        &self.name,
                        &self.metrics_upstream,
                        CircuitState::Open.as_gauge_value(),
                    );
                    second = Some((CircuitState::HalfOpen, CircuitState::Open));
                }
                CircuitState::Open => {
                    // Already open, just update last failure time
                }
            }

            (first, second)
        };

        if let Some((from, to)) = first {
            self.publish_transition(from, to);
        }
        if let Some((from, to)) = second {
            self.publish_transition(from, to);
        }
    }

    /// Execute a fallible operation with circuit breaker protection
    pub async fn call<F, T, E>(&self, f: F) -> Result<T, CircuitBreakerError<E>>
    where
        F: std::future::Future<Output = Result<T, E>>,
    {
        if !self.allow_request() {
            return Err(CircuitBreakerError::CircuitOpen);
        }

        match f.await {
            Ok(result) => {
                self.record_success();
                Ok(result)
            }
            Err(e) => {
                self.record_failure();
                Err(CircuitBreakerError::OperationFailed(e))
            }
        }
    }

    /// Reset the circuit breaker to closed state (admin operation)
    pub fn reset(&self) {
        let _ = self.reset_with_previous();
    }

    /// Reset the circuit breaker to closed and return the effective state it was in
    /// just before the reset (GW-1 P2-6). Atomic under the write lock, so
    /// there is no TOCTOU between reading the previous state and clearing
    /// it. Admin handlers use the return value to populate the
    /// `previous_state` field of the response body.
    pub fn reset_with_previous(&self) -> CircuitState {
        let (previous, first, second) = {
            let mut state = self.state.write();
            let first = self.materialize_half_open_locked(&mut state);
            let previous = state.state;
            info!(circuit = %self.name, previous_state = ?previous, "Circuit manually reset to closed");
            state.state = CircuitState::Closed;
            state.window.clear();
            state.half_open_successes = 0;
            state.last_failure_time = None;
            state.last_state_change = Some(Instant::now());
            metrics::update_circuit_breaker_state_for_label(
                &self.name,
                &self.metrics_upstream,
                CircuitState::Closed.as_gauge_value(),
            );
            let second = if previous != CircuitState::Closed {
                Some((previous, CircuitState::Closed))
            } else {
                None
            };
            (previous, first, second)
        };

        if let Some((from, to)) = first {
            self.publish_transition(from, to);
        }
        if let Some((from, to)) = second {
            self.publish_transition(from, to);
        }

        previous
    }

    /// Get the circuit breaker name
    pub fn name(&self) -> &str {
        &self.name
    }
}

// =============================================================================
// Circuit Breaker Registry (CAB-362)
// =============================================================================

/// Thread-safe registry of per-upstream circuit breakers.
///
/// Each upstream backend gets its own circuit breaker, created lazily on first
/// request. This prevents a single unhealthy upstream from cascading failures
/// to all other upstreams routed through the dynamic proxy.
pub struct CircuitBreakerRegistry {
    breakers: RwLock<HashMap<String, Arc<CircuitBreaker>>>,
    default_config: CircuitBreakerConfig,
}

impl CircuitBreakerRegistry {
    /// Create a new registry with the given default config for new circuit breakers.
    pub fn new(default_config: CircuitBreakerConfig) -> Self {
        Self {
            breakers: RwLock::new(HashMap::new()),
            default_config,
        }
    }

    /// Get an existing circuit breaker or create a new one for the given upstream name.
    pub fn get_or_create(&self, name: &str) -> Arc<CircuitBreaker> {
        // Fast path: read lock
        {
            let breakers = self.breakers.read();
            if let Some(cb) = breakers.get(name) {
                return cb.clone();
            }
        }

        // Slow path: write lock to insert
        let mut breakers = self.breakers.write();
        // Double-check after acquiring write lock
        if let Some(cb) = breakers.get(name) {
            return cb.clone();
        }

        let cb = CircuitBreaker::new(name, self.default_config.clone());
        breakers.insert(name.to_string(), cb.clone());
        cb
    }

    /// Get an existing circuit breaker or create a new one with an explicit
    /// Prometheus `upstream` label source.
    pub fn get_or_create_with_metrics_upstream(
        &self,
        name: &str,
        metrics_upstream: &str,
    ) -> Arc<CircuitBreaker> {
        // Fast path: read lock
        {
            let breakers = self.breakers.read();
            if let Some(cb) = breakers.get(name) {
                return cb.clone();
            }
        }

        // Slow path: write lock to insert
        let mut breakers = self.breakers.write();
        if let Some(cb) = breakers.get(name) {
            return cb.clone();
        }

        let cb = CircuitBreaker::new_with_metrics_upstream(
            name,
            metrics_upstream,
            self.default_config.clone(),
        );
        breakers.insert(name.to_string(), cb.clone());
        cb
    }

    /// Get an existing circuit breaker or create one with a custom config.
    pub fn get_or_create_with_config(
        &self,
        name: &str,
        config: CircuitBreakerConfig,
    ) -> Arc<CircuitBreaker> {
        // Fast path: read lock
        {
            let breakers = self.breakers.read();
            if let Some(cb) = breakers.get(name) {
                return cb.clone();
            }
        }

        // Slow path: write lock to insert with custom config
        let mut breakers = self.breakers.write();
        if let Some(cb) = breakers.get(name) {
            return cb.clone();
        }

        let cb = CircuitBreaker::new(name, config);
        breakers.insert(name.to_string(), cb.clone());
        cb
    }

    /// Peek an existing circuit breaker by name without creating one if it
    /// is absent. Unlike [`Self::get_or_create`], this is a pure read —
    /// callers that only want to inspect state (admin endpoints, health
    /// snapshots) must use this to avoid unbounded registry growth.
    pub fn get(&self, name: &str) -> Option<Arc<CircuitBreaker>> {
        self.breakers.read().get(name).cloned()
    }

    /// Check if the circuit breaker for the given name is open (fast-failing).
    ///
    /// Returns false if no circuit breaker exists for the name (optimistic).
    pub fn is_open(&self, name: &str) -> bool {
        let breakers = self.breakers.read();
        match breakers.get(name) {
            Some(cb) => !cb.allow_request(),
            None => false, // No breaker = healthy (optimistic)
        }
    }

    /// Materialize any elapsed `Open -> HalfOpen` transitions across all
    /// registered circuit breakers (called before Prometheus `/metrics` scrapes).
    pub fn sync_all(&self) {
        let breakers: Vec<Arc<CircuitBreaker>> = {
            let guard = self.breakers.read();
            guard.values().cloned().collect()
        };
        for cb in breakers {
            let _ = cb.sync_state();
        }
    }

    /// Get stats for all circuit breakers.
    pub fn stats_all(&self) -> Vec<CircuitBreakerStatsEntry> {
        let breakers = self.breakers.read();
        breakers
            .iter()
            .map(|(name, cb)| {
                let stats = cb.stats();
                CircuitBreakerStatsEntry {
                    name: name.clone(),
                    state: stats.state.to_string(),
                    success_count: stats.success_count,
                    failure_count: stats.failure_count,
                    failures_in_window: stats.failures_in_window,
                    open_count: stats.open_count,
                    rejected_count: stats.rejected_count,
                }
            })
            .collect()
    }

    /// Reset a specific circuit breaker by name.
    pub fn reset(&self, name: &str) -> bool {
        self.reset_with_previous(name).is_some()
    }

    /// Reset a specific circuit breaker by name and return the state it
    /// was in just before the reset (GW-1 P2-6). Returns `None` when no
    /// circuit breaker exists under `name`. Admin handlers use this so
    /// the response body carries both `previous_state` and `new_state`
    /// without a separate lookup-then-reset TOCTOU.
    pub fn reset_with_previous(&self, name: &str) -> Option<CircuitState> {
        let breakers = self.breakers.read();
        breakers.get(name).map(|cb| cb.reset_with_previous())
    }
}

/// Stats entry for a single circuit breaker in the registry.
#[derive(Debug, Clone, Serialize)]
pub struct CircuitBreakerStatsEntry {
    pub name: String,
    pub state: String,
    pub success_count: u64,
    pub failure_count: u64,
    pub failures_in_window: u32,
    pub open_count: u64,
    pub rejected_count: u64,
}

/// Circuit breaker error
#[derive(Debug)]
pub enum CircuitBreakerError<E> {
    /// Circuit is open - request rejected
    CircuitOpen,
    /// Operation failed
    OperationFailed(E),
}

impl<E: std::fmt::Display> std::fmt::Display for CircuitBreakerError<E> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            CircuitBreakerError::CircuitOpen => write!(f, "Circuit breaker is open"),
            CircuitBreakerError::OperationFailed(e) => write!(f, "Operation failed: {}", e),
        }
    }
}

impl<E: std::error::Error + 'static> std::error::Error for CircuitBreakerError<E> {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            CircuitBreakerError::CircuitOpen => None,
            CircuitBreakerError::OperationFailed(e) => Some(e),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_circuit_breaker_starts_closed() {
        let cb = CircuitBreaker::new("test", CircuitBreakerConfig::default());
        assert_eq!(cb.state(), CircuitState::Closed);
        assert!(cb.allow_request());
    }

    #[test]
    fn test_circuit_opens_after_threshold() {
        let config = CircuitBreakerConfig {
            failure_threshold: 3,
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        // Record 3 failures (within rolling window)
        cb.record_failure();
        assert_eq!(cb.state(), CircuitState::Closed);
        cb.record_failure();
        assert_eq!(cb.state(), CircuitState::Closed);
        cb.record_failure();
        assert_eq!(cb.state(), CircuitState::Open);

        // Should reject requests
        assert!(!cb.allow_request());
    }

    #[test]
    fn test_success_does_not_reset_window() {
        let config = CircuitBreakerConfig {
            failure_threshold: 3,
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        // 2 failures, 1 success, then 1 more failure = 3 failures in window
        cb.record_failure();
        cb.record_failure();
        cb.record_success(); // Does NOT reset failures — they stay in window
        cb.record_failure();

        // 3 failures in window → circuit opens
        assert_eq!(cb.state(), CircuitState::Open);
    }

    #[test]
    fn test_reset_closes_circuit() {
        let config = CircuitBreakerConfig {
            failure_threshold: 1,
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        cb.record_failure();
        assert_eq!(cb.state(), CircuitState::Open);

        cb.reset();
        assert_eq!(cb.state(), CircuitState::Closed);
        assert!(cb.allow_request());
        assert_eq!(cb.stats().failures_in_window, 0);
    }

    #[test]
    fn test_stats() {
        let cb = CircuitBreaker::new("test", CircuitBreakerConfig::default());

        cb.record_success();
        cb.record_success();
        cb.record_failure();

        let stats = cb.stats();
        assert_eq!(stats.success_count, 2);
        assert_eq!(stats.failure_count, 1);
        assert_eq!(stats.failures_in_window, 1);
        assert_eq!(stats.state, CircuitState::Closed);
    }

    #[tokio::test]
    async fn test_half_open_transition() {
        let config = CircuitBreakerConfig {
            failure_threshold: 1,
            reset_timeout: Duration::from_millis(10),
            success_threshold: 1,
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        cb.record_failure();
        assert_eq!(cb.state(), CircuitState::Open);

        // Wait for reset timeout
        tokio::time::sleep(Duration::from_millis(15)).await;

        // Should transition to half-open
        assert_eq!(cb.state(), CircuitState::HalfOpen);
        assert!(cb.allow_request());
    }

    #[tokio::test]
    async fn test_half_open_closes_on_success() {
        let config = CircuitBreakerConfig {
            failure_threshold: 1,
            reset_timeout: Duration::from_millis(10),
            success_threshold: 1,
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        cb.record_failure();
        tokio::time::sleep(Duration::from_millis(15)).await;

        // In half-open
        assert_eq!(cb.state(), CircuitState::HalfOpen);

        // Record success
        cb.record_success();
        assert_eq!(cb.state(), CircuitState::Closed);
    }

    #[tokio::test]
    async fn test_call_with_success() {
        let cb = CircuitBreaker::new("test", CircuitBreakerConfig::default());

        let result: Result<i32, CircuitBreakerError<&str>> =
            cb.call(async { Ok::<i32, &str>(42) }).await;

        assert!(result.is_ok());
        assert_eq!(result.expect("should be ok"), 42);
        assert_eq!(cb.stats().success_count, 1);
    }

    #[tokio::test]
    async fn test_call_with_failure() {
        let config = CircuitBreakerConfig {
            failure_threshold: 2,
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        let result: Result<i32, CircuitBreakerError<&str>> =
            cb.call(async { Err::<i32, &str>("error") }).await;

        assert!(matches!(
            result,
            Err(CircuitBreakerError::OperationFailed("error"))
        ));
        assert_eq!(cb.stats().failure_count, 1);
    }

    #[tokio::test]
    async fn test_call_rejected_when_open() {
        let config = CircuitBreakerConfig {
            failure_threshold: 1,
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        // Open the circuit
        cb.record_failure();

        let result: Result<i32, CircuitBreakerError<&str>> =
            cb.call(async { Ok::<i32, &str>(42) }).await;

        assert!(matches!(result, Err(CircuitBreakerError::CircuitOpen)));
        assert_eq!(cb.stats().rejected_count, 1);
    }

    #[tokio::test]
    async fn test_rolling_window_expiry() {
        let config = CircuitBreakerConfig {
            failure_threshold: 3,
            window_size: Duration::from_millis(50),
            ..Default::default()
        };
        let cb = CircuitBreaker::new("test", config);

        // Record 2 failures
        cb.record_failure();
        cb.record_failure();
        assert_eq!(cb.state(), CircuitState::Closed);

        // Wait for window to expire
        tokio::time::sleep(Duration::from_millis(60)).await;

        // Record 1 more failure — old 2 are outside window
        cb.record_failure();

        // Should still be closed (only 1 failure in current window)
        assert_eq!(cb.state(), CircuitState::Closed);
        assert_eq!(cb.stats().failures_in_window, 1);
    }

    #[test]
    fn test_get_or_create_with_config() {
        let registry = CircuitBreakerRegistry::new(CircuitBreakerConfig::default());

        let custom_config = CircuitBreakerConfig {
            failure_threshold: 10,
            reset_timeout: Duration::from_secs(120),
            ..Default::default()
        };

        let cb = registry.get_or_create_with_config("custom-route", custom_config);
        assert_eq!(cb.state(), CircuitState::Closed);

        // Second call returns the same instance (not re-created)
        let cb2 = registry.get_or_create_with_config(
            "custom-route",
            CircuitBreakerConfig {
                failure_threshold: 99,
                ..Default::default()
            },
        );
        assert!(Arc::ptr_eq(&cb, &cb2));
    }

    fn transition_count(upstream: &str, from: &str, to: &str) -> u64 {
        metrics::CIRCUIT_BREAKER_TRANSITIONS_TOTAL
            .with_label_values(&[upstream, from, to])
            .get()
    }

    fn gauge_value(upstream: &str) -> f64 {
        metrics::CIRCUIT_BREAKER_STATE
            .with_label_values(&[upstream])
            .get()
    }

    #[tokio::test]
    async fn test_transitions_counter_and_gauge_full_lifecycle_and_scrape() {
        let name = "cb-lifecycle-scrape-test";
        let cb = CircuitBreaker::new(
            name,
            CircuitBreakerConfig {
                failure_threshold: 2,
                reset_timeout: Duration::from_millis(15),
                success_threshold: 2,
                ..Default::default()
            },
        );

        assert_eq!(gauge_value(name), 0.0);

        // Closed -> Open
        cb.record_failure();
        assert_eq!(transition_count(name, "closed", "open"), 0);
        cb.record_failure();
        assert_eq!(transition_count(name, "closed", "open"), 1);
        assert_eq!(gauge_value(name), 1.0);

        // Wait for timeout, then allow_request() materializes Open -> HalfOpen
        tokio::time::sleep(Duration::from_millis(25)).await;
        assert!(cb.allow_request());
        assert_eq!(transition_count(name, "open", "half_open"), 1);
        assert_eq!(gauge_value(name), 2.0);
        // Second admission while already HalfOpen must not double-count
        assert!(cb.allow_request());
        assert_eq!(transition_count(name, "open", "half_open"), 1);

        // HalfOpen -> Open on failed probe
        cb.record_failure();
        assert_eq!(transition_count(name, "half_open", "open"), 1);
        assert_eq!(gauge_value(name), 1.0);

        // Wait again, recover: Open -> HalfOpen -> Closed
        tokio::time::sleep(Duration::from_millis(25)).await;
        assert!(cb.allow_request());
        assert_eq!(transition_count(name, "open", "half_open"), 2);
        assert_eq!(gauge_value(name), 2.0);

        cb.record_success();
        assert_eq!(transition_count(name, "half_open", "closed"), 0);
        assert_eq!(gauge_value(name), 2.0);
        cb.record_success();
        assert_eq!(transition_count(name, "half_open", "closed"), 1);
        assert_eq!(gauge_value(name), 0.0);

        // Verify real Prometheus scrape output contains the metric name and labels
        let rendered = prometheus::TextEncoder::new()
            .encode_to_string(&prometheus::gather())
            .expect("encode Prometheus metrics");
        assert!(
            rendered.contains(&format!(
                "stoa_circuit_breaker_transitions_total{{from=\"closed\",to=\"open\",upstream=\"{name}\"}} 1"
            )),
            "missing closed->open metric in scrape output"
        );
        assert!(
            rendered.contains(&format!(
                "stoa_circuit_breaker_transitions_total{{from=\"open\",to=\"half_open\",upstream=\"{name}\"}} 2"
            )),
            "missing open->half_open metric in scrape output"
        );
        assert!(
            rendered.contains(&format!(
                "stoa_circuit_breaker_transitions_total{{from=\"half_open\",to=\"open\",upstream=\"{name}\"}} 1"
            )),
            "missing half_open->open metric in scrape output"
        );
        assert!(
            rendered.contains(&format!(
                "stoa_circuit_breaker_transitions_total{{from=\"half_open\",to=\"closed\",upstream=\"{name}\"}} 1"
            )),
            "missing half_open->closed metric in scrape output"
        );
        assert!(
            rendered.contains(&format!(
                "stoa_circuit_breaker_state{{upstream=\"{name}\"}} 0"
            )),
            "missing final gauge value in scrape output"
        );
    }

    #[tokio::test]
    async fn test_record_failure_after_timeout_emits_open_half_open_and_reopen() {
        let name = "cb-record-failure-after-timeout";
        let cb = CircuitBreaker::new(
            name,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                ..Default::default()
            },
        );

        cb.record_failure();
        assert_eq!(transition_count(name, "closed", "open"), 1);
        assert_eq!(gauge_value(name), 1.0);

        // Wait for reset_timeout without calling allow_request()
        tokio::time::sleep(Duration::from_millis(25)).await;

        // Direct record_failure must materialize Open -> HalfOpen BEFORE updating last_failure_time,
        // then immediately transition HalfOpen -> Open.
        // Assert on the exported series only: state() would re-check the short reset_timeout.
        cb.record_failure();
        assert_eq!(transition_count(name, "open", "half_open"), 1);
        assert_eq!(transition_count(name, "half_open", "open"), 1);
        assert_eq!(gauge_value(name), 1.0);
    }

    #[tokio::test]
    async fn test_record_success_and_call_after_timeout_thresholds_1_and_2() {
        // success_threshold = 1 via direct record_success() after timeout
        let name_t1 = "cb-success-after-timeout-t1";
        let cb1 = CircuitBreaker::new(
            name_t1,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                success_threshold: 1,
                ..Default::default()
            },
        );
        cb1.record_failure();
        tokio::time::sleep(Duration::from_millis(25)).await;
        cb1.record_success();
        assert_eq!(cb1.state(), CircuitState::Closed);
        assert_eq!(transition_count(name_t1, "open", "half_open"), 1);
        assert_eq!(transition_count(name_t1, "half_open", "closed"), 1);
        assert_eq!(gauge_value(name_t1), 0.0);

        // Defensive record_success() while Open before timeout with success_threshold = 1
        let name_def = "cb-defensive-open-success-t1";
        let cb_def = CircuitBreaker::new(
            name_def,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_secs(60),
                success_threshold: 1,
                ..Default::default()
            },
        );
        cb_def.record_failure();
        cb_def.record_success();
        assert_eq!(cb_def.state(), CircuitState::Closed);
        assert_eq!(transition_count(name_def, "open", "half_open"), 1);
        assert_eq!(transition_count(name_def, "half_open", "closed"), 1);
        assert_eq!(gauge_value(name_def), 0.0);

        // success_threshold = 2 via call() after timeout
        let name_t2 = "cb-call-after-timeout-t2";
        let cb2 = CircuitBreaker::new(
            name_t2,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                success_threshold: 2,
                ..Default::default()
            },
        );
        cb2.record_failure();
        tokio::time::sleep(Duration::from_millis(25)).await;

        let r1: Result<(), CircuitBreakerError<&str>> = cb2.call(async { Ok(()) }).await;
        assert!(r1.is_ok());
        assert_eq!(cb2.state(), CircuitState::HalfOpen);
        assert_eq!(transition_count(name_t2, "open", "half_open"), 1);
        assert_eq!(transition_count(name_t2, "half_open", "closed"), 0);
        assert_eq!(gauge_value(name_t2), 2.0);

        let r2: Result<(), CircuitBreakerError<&str>> = cb2.call(async { Ok(()) }).await;
        assert!(r2.is_ok());
        assert_eq!(cb2.state(), CircuitState::Closed);
        assert_eq!(transition_count(name_t2, "open", "half_open"), 1);
        assert_eq!(transition_count(name_t2, "half_open", "closed"), 1);
        assert_eq!(gauge_value(name_t2), 0.0);
    }

    #[tokio::test]
    async fn test_reset_all_four_states_and_repeated_reset() {
        // 1. Reset while Closed: no transition emitted, window cleared
        let name_closed = "cb-reset-from-closed";
        let cb = CircuitBreaker::new(
            name_closed,
            CircuitBreakerConfig {
                failure_threshold: 3,
                ..Default::default()
            },
        );
        cb.record_failure();
        assert_eq!(cb.reset_with_previous(), CircuitState::Closed);
        assert_eq!(cb.stats().failures_in_window, 0);
        assert_eq!(transition_count(name_closed, "closed", "closed"), 0);
        assert_eq!(gauge_value(name_closed), 0.0);

        // 2. Reset while Open (timeout not elapsed): open -> closed
        let name_open = "cb-reset-from-open";
        let cb = CircuitBreaker::new(
            name_open,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_secs(60),
                ..Default::default()
            },
        );
        cb.record_failure();
        assert_eq!(cb.reset_with_previous(), CircuitState::Open);
        assert_eq!(transition_count(name_open, "open", "closed"), 1);
        assert_eq!(gauge_value(name_open), 0.0);
        // Repeated reset is a no-op
        assert_eq!(cb.reset_with_previous(), CircuitState::Closed);
        assert_eq!(transition_count(name_open, "open", "closed"), 1);

        // 3. Reset while Open (timeout elapsed): open -> half_open, half_open -> closed
        let name_elapsed = "cb-reset-from-open-elapsed";
        let cb = CircuitBreaker::new(
            name_elapsed,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                ..Default::default()
            },
        );
        cb.record_failure();
        tokio::time::sleep(Duration::from_millis(25)).await;
        assert_eq!(cb.reset_with_previous(), CircuitState::HalfOpen);
        assert_eq!(transition_count(name_elapsed, "open", "half_open"), 1);
        assert_eq!(transition_count(name_elapsed, "half_open", "closed"), 1);
        assert_eq!(transition_count(name_elapsed, "open", "closed"), 0);
        assert_eq!(gauge_value(name_elapsed), 0.0);

        // 4. Reset while HalfOpen: half_open -> closed
        let name_ho = "cb-reset-from-half-open";
        let cb = CircuitBreaker::new(
            name_ho,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                ..Default::default()
            },
        );
        cb.record_failure();
        tokio::time::sleep(Duration::from_millis(25)).await;
        assert!(cb.allow_request());
        assert_eq!(cb.reset_with_previous(), CircuitState::HalfOpen);
        assert_eq!(transition_count(name_ho, "open", "half_open"), 1);
        assert_eq!(transition_count(name_ho, "half_open", "closed"), 1);
        assert_eq!(gauge_value(name_ho), 0.0);
    }

    #[test]
    fn test_concurrent_allow_request_after_timeout_emits_single_open_to_half_open() {
        let name = "cb-concurrent-allow-half-open";
        let cb = CircuitBreaker::new(
            name,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                ..Default::default()
            },
        );
        cb.record_failure();
        std::thread::sleep(Duration::from_millis(25));

        let threads = 16;
        let barrier = Arc::new(std::sync::Barrier::new(threads));
        let handles: Vec<_> = (0..threads)
            .map(|_| {
                let cb = cb.clone();
                let barrier = barrier.clone();
                std::thread::spawn(move || {
                    barrier.wait();
                    assert!(cb.allow_request());
                })
            })
            .collect();

        for h in handles {
            h.join().expect("thread panicked");
        }

        assert_eq!(transition_count(name, "open", "half_open"), 1);
        assert_eq!(gauge_value(name), 2.0);
    }

    #[test]
    fn test_concurrent_admission_and_completion_no_gauge_regression() {
        let name = "cb-concurrent-admission-completion";
        let cb = CircuitBreaker::new(
            name,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                success_threshold: 1,
                ..Default::default()
            },
        );
        cb.record_failure();
        std::thread::sleep(Duration::from_millis(25));

        let threads = 8;
        let barrier = Arc::new(std::sync::Barrier::new(threads));
        let handles: Vec<_> = (0..threads)
            .map(|i| {
                let cb = cb.clone();
                let barrier = barrier.clone();
                std::thread::spawn(move || {
                    barrier.wait();
                    assert!(cb.allow_request());
                    if i == 0 {
                        cb.record_success();
                    }
                })
            })
            .collect();

        for h in handles {
            h.join().expect("thread panicked");
        }

        assert_eq!(cb.state(), CircuitState::Closed);
        assert_eq!(transition_count(name, "open", "half_open"), 1);
        assert_eq!(transition_count(name, "half_open", "closed"), 1);
        assert_eq!(gauge_value(name), 0.0);
    }

    #[test]
    fn test_concurrent_resets_emit_single_transition() {
        let name = "cb-concurrent-resets";
        let cb = CircuitBreaker::new(
            name,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_secs(60),
                ..Default::default()
            },
        );
        cb.record_failure();

        let threads = 8;
        let barrier = Arc::new(std::sync::Barrier::new(threads));
        let handles: Vec<_> = (0..threads)
            .map(|_| {
                let cb = cb.clone();
                let barrier = barrier.clone();
                std::thread::spawn(move || {
                    barrier.wait();
                    cb.reset_with_previous()
                })
            })
            .collect();

        let prevs: Vec<_> = handles
            .into_iter()
            .map(|h| h.join().expect("thread panicked"))
            .collect();

        assert_eq!(
            prevs.iter().filter(|&&s| s == CircuitState::Open).count(),
            1
        );
        assert_eq!(transition_count(name, "open", "closed"), 1);
        assert_eq!(gauge_value(name), 0.0);
    }

    #[test]
    fn test_idle_timeout_materializes_half_open_on_metrics_sync() {
        let name = "cb-idle-timeout-metrics-sync";
        let registry = CircuitBreakerRegistry::new(CircuitBreakerConfig {
            failure_threshold: 1,
            reset_timeout: Duration::from_millis(15),
            success_threshold: 1,
            ..Default::default()
        });
        let cb = registry.get_or_create(name);

        // Trip the breaker to Open.
        cb.record_failure();
        assert_eq!(gauge_value(name), 1.0);
        assert_eq!(transition_count(name, "closed", "open"), 1);
        assert_eq!(transition_count(name, "open", "half_open"), 0);

        // Wait past reset_timeout with no traffic (no allow_request, completion, or reset).
        std::thread::sleep(Duration::from_millis(25));

        // Simulate a /metrics scrape refreshing all registered breakers.
        registry.sync_all();
        assert_eq!(gauge_value(name), 2.0);
        assert_eq!(transition_count(name, "open", "half_open"), 1);

        // Subsequent scrapes, state/stats observations, and traffic must not double-count.
        registry.sync_all();
        assert_eq!(cb.state(), CircuitState::HalfOpen);
        assert_eq!(cb.stats().state, CircuitState::HalfOpen);
        assert!(cb.allow_request());
        assert_eq!(gauge_value(name), 2.0);
        assert_eq!(transition_count(name, "open", "half_open"), 1);
    }

    #[test]
    fn test_circuit_breaker_metrics_sanitize_raw_url_and_tenant_id() {
        let url_cb = CircuitBreaker::new(
            "https://cb-sanitize-host.internal.example.com:8443/v1/orders?token=cb-sanitize-leaked",
            CircuitBreakerConfig {
                failure_threshold: 1,
                ..Default::default()
            },
        );
        let tenant_cb = CircuitBreaker::new(
            "tenant-cb-sanitize-a:c5a1712e-0b7d-4c1e-9d53-7a4e0f6b2d18:cb-sanitize-billing-api",
            CircuitBreakerConfig {
                failure_threshold: 1,
                ..Default::default()
            },
        );
        let uuid_only_cb = CircuitBreaker::new(
            "tenant-cb-sanitize-b/c5a1712e-0b7d-4c1e-9d53-7a4e0f6b2d18",
            CircuitBreakerConfig {
                failure_threshold: 1,
                ..Default::default()
            },
        );

        url_cb.record_failure();
        tenant_cb.record_failure();
        uuid_only_cb.record_failure();

        let rendered = prometheus::TextEncoder::new()
            .encode_to_string(&prometheus::gather())
            .expect("encode Prometheus metrics");

        for forbidden in [
            "cb-sanitize-host",
            "token=cb-sanitize-leaked",
            "tenant-cb-sanitize-a",
            "tenant-cb-sanitize-b",
            "c5a1712e-0b7d-4c1e-9d53-7a4e0f6b2d18",
        ] {
            assert!(
                !rendered.contains(forbidden),
                "raw URL or tenant identifier `{forbidden}` leaked into /metrics:\n{rendered}"
            );
        }

        assert!(
            rendered.contains("upstream=\"url_upstream\""),
            "expected sanitized url_upstream label in /metrics"
        );
        assert!(
            rendered.contains("upstream=\"cb-sanitize-billing-api\""),
            "expected sanitized service segment label in /metrics"
        );
        assert!(
            rendered.contains("upstream=\"other\""),
            "expected bounded other label for UUID-only upstream in /metrics"
        );
    }

    #[test]
    fn test_circuit_breaker_shared_bucket_gauge_does_not_hide_open_circuit() {
        // Different namespaces, same sanitized label. The bucket is process-global, so its
        // name must stay unique to this test.
        let shared_label = "shared-bucket-open-test";
        let cb_a = CircuitBreaker::new(
            "shared-bucket-ns-a:shared-bucket-open-test",
            CircuitBreakerConfig {
                failure_threshold: 1,
                ..Default::default()
            },
        );
        let cb_b = CircuitBreaker::new(
            "shared-bucket-ns-b/shared-bucket-open-test",
            CircuitBreakerConfig {
                failure_threshold: 1,
                ..Default::default()
            },
        );

        cb_a.record_failure();
        cb_b.record_failure();
        assert_eq!(gauge_value(shared_label), 1.0);

        // Closing one circuit in the shared bucket must not hide the still-open sibling.
        cb_b.reset();
        assert_eq!(gauge_value(shared_label), 1.0);

        // Once every circuit in the shared bucket is closed, the aggregated gauge returns to 0.
        cb_a.reset();
        assert_eq!(gauge_value(shared_label), 0.0);
    }

    #[test]
    fn test_circuit_breaker_shared_bucket_half_open_wins_over_closed() {
        let shared_label = "shared-bucket-half-open-test";
        let cb_a = CircuitBreaker::new_with_metrics_upstream(
            "shared-bucket-half-open-a",
            shared_label,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_millis(15),
                success_threshold: 2,
                ..Default::default()
            },
        );
        let cb_b = CircuitBreaker::new_with_metrics_upstream(
            "shared-bucket-half-open-b",
            shared_label,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_secs(60),
                ..Default::default()
            },
        );

        // Trip cb_a and let it transition to HalfOpen while cb_b stays Closed.
        cb_a.record_failure();
        assert_eq!(gauge_value(shared_label), 1.0);
        std::thread::sleep(Duration::from_millis(25));
        assert_eq!(cb_a.state(), CircuitState::HalfOpen);
        assert_eq!(gauge_value(shared_label), 2.0);

        // Closing cb_b must keep HalfOpen (2.0) winning over Closed (0.0).
        cb_b.reset();
        assert_eq!(gauge_value(shared_label), 2.0);

        // Opening cb_b while cb_a is HalfOpen lets Open (1.0) win over HalfOpen (2.0).
        cb_b.record_failure();
        assert_eq!(gauge_value(shared_label), 1.0);

        // Closing cb_b returns to HalfOpen (2.0); closing cb_a returns to Closed (0.0).
        cb_b.reset();
        assert_eq!(gauge_value(shared_label), 2.0);
        cb_a.reset();
        assert_eq!(gauge_value(shared_label), 0.0);
    }

    #[test]
    fn test_circuit_breaker_shared_bucket_concurrent_updates_stay_consistent() {
        let shared_label = "shared-bucket-concurrent-test";
        let cb_a = CircuitBreaker::new_with_metrics_upstream(
            "shared-bucket-concurrent-a",
            shared_label,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_secs(60),
                ..Default::default()
            },
        );
        let cb_b = CircuitBreaker::new_with_metrics_upstream(
            "shared-bucket-concurrent-b",
            shared_label,
            CircuitBreakerConfig {
                failure_threshold: 1,
                reset_timeout: Duration::from_secs(60),
                ..Default::default()
            },
        );

        for _ in 0..50 {
            // Start with cb_a open and cb_b closed.
            cb_a.record_failure();
            cb_b.reset();

            let barrier = Arc::new(std::sync::Barrier::new(2));
            let cb_a_t = cb_a.clone();
            let cb_b_t = cb_b.clone();
            let b1 = barrier.clone();
            let b2 = barrier.clone();

            // Concurrently close cb_a while opening cb_b in the same bucket.
            let h1 = std::thread::spawn(move || {
                b1.wait();
                cb_a_t.reset();
            });
            let h2 = std::thread::spawn(move || {
                b2.wait();
                cb_b_t.record_failure();
            });
            h1.join().expect("thread 1 panicked");
            h2.join().expect("thread 2 panicked");

            // After both complete, cb_b is Open and cb_a is Closed, so gauge must be 1.0.
            assert_eq!(
                gauge_value(shared_label),
                1.0,
                "out-of-order gauge write masked open sibling in shared bucket"
            );

            cb_b.reset();
            assert_eq!(gauge_value(shared_label), 0.0);
        }
    }

    #[test]
    fn test_circuit_breaker_tool_key_strips_trailing_tenant_id() {
        let tool_cb = CircuitBreaker::new(
            "tool:weather-lookup:acme-secret-tenant",
            CircuitBreakerConfig {
                failure_threshold: 1,
                ..Default::default()
            },
        );
        tool_cb.record_failure();

        let rendered = prometheus::TextEncoder::new()
            .encode_to_string(&prometheus::gather())
            .expect("encode Prometheus metrics");

        assert!(
            !rendered.contains("acme-secret-tenant"),
            "trailing tenant ID leaked into /metrics:\n{rendered}"
        );
        assert!(
            rendered.contains("upstream=\"weather-lookup\""),
            "expected tool name label in /metrics:\n{rendered}"
        );

        tool_cb.reset();
    }

    #[test]
    fn test_circuit_breaker_generated_and_shared_tool_labels_exclude_tenant() {
        let registry = CircuitBreakerRegistry::new(CircuitBreakerConfig {
            failure_threshold: 1,
            reset_timeout: Duration::from_secs(60),
            ..Default::default()
        });

        let cases = [
            (
                "tool:cb-label-tenant:billing:cb_label_create_invoice",
                "cb-label-tenant:billing:cb_label_create_invoice",
                "cb_label_create_invoice",
            ),
            (
                "tool:uac:cb-label-tenant:payments:cb_label_list_payments",
                "uac:cb-label-tenant:payments:cb_label_list_payments",
                "cb_label_list_payments",
            ),
            (
                "tool:demo:bank:cb-label-get-customer:secret-caller-tenant",
                "demo:bank:cb-label-get-customer",
                "cb-label-get-customer",
            ),
        ];

        let mut breakers = Vec::new();
        for (cb_key, tool_name, expected_label) in cases {
            let upstream = metrics::circuit_breaker_tool_upstream(tool_name);
            assert_eq!(upstream, expected_label);
            let cb = registry.get_or_create_with_metrics_upstream(cb_key, upstream);
            cb.record_failure();
            assert_eq!(gauge_value(expected_label), 1.0);
            breakers.push(cb);
        }

        let rendered = prometheus::TextEncoder::new()
            .encode_to_string(&prometheus::gather())
            .expect("encode Prometheus metrics");

        for forbidden in [
            "upstream=\"cb-label-tenant\"",
            "upstream=\"uac\"",
            "secret-caller-tenant",
        ] {
            assert!(
                !rendered.contains(forbidden),
                "tenant or namespace leaked into /metrics (`{forbidden}`):\n{rendered}"
            );
        }

        for (_, _, expected_label) in cases {
            assert!(
                rendered.contains(&format!("upstream=\"{expected_label}\"")),
                "expected upstream=\"{expected_label}\" in /metrics:\n{rendered}"
            );
        }

        for cb in breakers {
            cb.reset();
        }
    }
}
