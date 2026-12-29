//! Skill Health Tracker — per-skill success/failure monitoring (CAB-1551)
//!
//! Tracks execution outcomes per skill key with a circuit breaker pattern.
//! Each skill gets its own circuit breaker instance from the shared registry.

use parking_lot::RwLock;
use serde::Serialize;
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

use crate::metrics::{tenant_free_label, GENERIC_SKILL_UPSTREAM};
use crate::resilience::{CircuitBreaker, CircuitBreakerConfig, CircuitBreakerRegistry};

/// Per-skill health statistics.
#[derive(Debug, Clone, Serialize)]
pub struct SkillHealthStats {
    pub skill_key: String,
    pub success_count: u64,
    pub failure_count: u64,
    pub circuit_state: String,
    pub total_calls: u64,
    pub success_rate: f64,
}

/// Internal counters for a single skill.
struct SkillCounters {
    successes: AtomicU64,
    failures: AtomicU64,
}

/// Tracks health metrics per skill key and integrates with circuit breakers.
pub struct SkillHealthTracker {
    counters: RwLock<HashMap<String, Arc<SkillCounters>>>,
    circuit_breakers: Arc<CircuitBreakerRegistry>,
}

impl SkillHealthTracker {
    /// Create a new tracker with a dedicated circuit breaker registry for skills.
    pub fn new(cb_config: CircuitBreakerConfig) -> Self {
        Self {
            counters: RwLock::new(HashMap::new()),
            circuit_breakers: Arc::new(CircuitBreakerRegistry::new(cb_config)),
        }
    }

    /// Circuit of a skill. Its key is `{namespace}/{name}`, where the namespace is the
    /// tenant and the name can repeat it. Without a namespace, the tenant is unknown.
    fn circuit(&self, skill_key: &str) -> Arc<CircuitBreaker> {
        let tenant = skill_key.split_once('/').map_or("", |(ns, _)| ns);
        self.circuit_breakers
            .get_or_create_with_metrics_upstream(skill_key, || {
                tenant_free_label(skill_key, tenant, GENERIC_SKILL_UPSTREAM)
            })
    }

    /// Get or create counters for a skill key.
    fn get_counters(&self, skill_key: &str) -> Arc<SkillCounters> {
        {
            let counters = self.counters.read();
            if let Some(c) = counters.get(skill_key) {
                return c.clone();
            }
        }

        let mut counters = self.counters.write();
        counters
            .entry(skill_key.to_string())
            .or_insert_with(|| {
                Arc::new(SkillCounters {
                    successes: AtomicU64::new(0),
                    failures: AtomicU64::new(0),
                })
            })
            .clone()
    }

    /// Check if a skill execution should be allowed (circuit breaker check).
    pub fn allow_execution(&self, skill_key: &str) -> bool {
        let cb = self.circuit(skill_key);
        cb.allow_request()
    }

    /// Record a successful skill execution.
    pub fn record_success(&self, skill_key: &str) {
        let counters = self.get_counters(skill_key);
        counters.successes.fetch_add(1, Ordering::Relaxed);
        let cb = self.circuit(skill_key);
        cb.record_success();
    }

    /// Record a failed skill execution.
    pub fn record_failure(&self, skill_key: &str) {
        let counters = self.get_counters(skill_key);
        counters.failures.fetch_add(1, Ordering::Relaxed);
        let cb = self.circuit(skill_key);
        cb.record_failure();
    }

    /// Get health stats for a specific skill.
    ///
    /// Creates counters and a circuit breaker for `skill_key` if they
    /// don't yet exist — this is appropriate on *record* paths
    /// (`record_success` / `record_failure` / `allow_execution`) where
    /// we are about to track state anyway. For a pure read from an
    /// admin endpoint, prefer [`Self::stats_opt`] to avoid unbounded
    /// registry growth on unknown keys (GW-1 P1-5).
    pub fn stats(&self, skill_key: &str) -> SkillHealthStats {
        let counters = self.get_counters(skill_key);
        let successes = counters.successes.load(Ordering::Relaxed);
        let failures = counters.failures.load(Ordering::Relaxed);
        let total = successes + failures;
        let success_rate = if total > 0 {
            successes as f64 / total as f64
        } else {
            1.0
        };

        let cb = self.circuit(skill_key);
        let state = cb.state();

        SkillHealthStats {
            skill_key: skill_key.to_string(),
            success_count: successes,
            failure_count: failures,
            circuit_state: state.to_string(),
            total_calls: total,
            success_rate,
        }
    }

    /// Peek-only version of [`Self::stats`] — returns `Some` if counters
    /// or a circuit breaker already exist for `skill_key`, and `None`
    /// otherwise. Never inserts anything into the internal maps.
    ///
    /// Admin endpoints use this to surface "skill exists but never
    /// called yet" as a distinct shape (zero counts, closed CB) from
    /// "skill is unknown" (404) without the old `stats()` side effect
    /// of synthesising a fake-positive entry for every probed key.
    pub fn stats_opt(&self, skill_key: &str) -> Option<SkillHealthStats> {
        let counters_snapshot = {
            let counters = self.counters.read();
            counters.get(skill_key).cloned()
        };
        let cb = self.circuit_breakers.get(skill_key);

        if counters_snapshot.is_none() && cb.is_none() {
            return None;
        }

        let (successes, failures) = counters_snapshot
            .as_ref()
            .map(|c| {
                (
                    c.successes.load(Ordering::Relaxed),
                    c.failures.load(Ordering::Relaxed),
                )
            })
            .unwrap_or((0, 0));
        let total = successes + failures;
        let success_rate = if total > 0 {
            successes as f64 / total as f64
        } else {
            1.0
        };

        // If we have counters but no CB (unreachable today, record paths
        // always create both), default to "closed" for the state string.
        let circuit_state = cb
            .map(|c| c.state().to_string())
            .unwrap_or_else(|| "closed".to_string());

        Some(SkillHealthStats {
            skill_key: skill_key.to_string(),
            success_count: successes,
            failure_count: failures,
            circuit_state,
            total_calls: total,
            success_rate,
        })
    }

    /// Get health stats for all tracked skills.
    pub fn stats_all(&self) -> Vec<SkillHealthStats> {
        let counters = self.counters.read();
        counters.keys().map(|key| self.stats(key)).collect()
    }

    /// Reset circuit breaker for a specific skill.
    pub fn reset_circuit_breaker(&self, skill_key: &str) -> bool {
        self.circuit_breakers.reset(skill_key)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    fn default_config() -> CircuitBreakerConfig {
        CircuitBreakerConfig {
            failure_threshold: 3,
            reset_timeout: Duration::from_secs(30),
            success_threshold: 2,
            window_size: Duration::from_secs(60),
        }
    }

    #[test]
    fn regression_skill_circuit_label_excludes_its_namespace() {
        let tracker = SkillHealthTracker::new(default_config());
        for key in [
            "skill-label-ns/skill-label-review",
            "skill-label-ns/review-Skill_Label_NS",
            "skill-label-ns-without-separator",
        ] {
            tracker.record_failure(key);
            assert!(tracker.circuit_breakers.get(key).is_some());
        }

        let rendered = prometheus::TextEncoder::new()
            .encode_to_string(&prometheus::gather())
            .expect("encode Prometheus metrics");
        let state = |label: &str| format!("stoa_circuit_breaker_state{{upstream=\"{label}\"}} ");
        assert!(rendered.contains(&state("skill-label-review")));
        assert!(rendered.contains(&state("skill")));
        assert!(!rendered.contains("skill-label-ns"));
        assert!(!rendered.contains("skill_label_ns"));
    }

    #[test]
    fn test_record_success() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_success("ns/my-skill");

        let stats = tracker.stats("ns/my-skill");
        assert_eq!(stats.success_count, 1);
        assert_eq!(stats.failure_count, 0);
        assert_eq!(stats.total_calls, 1);
        assert!((stats.success_rate - 1.0).abs() < f64::EPSILON);
        assert_eq!(stats.circuit_state, "closed");
    }

    #[test]
    fn test_record_failure() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_failure("ns/my-skill");

        let stats = tracker.stats("ns/my-skill");
        assert_eq!(stats.success_count, 0);
        assert_eq!(stats.failure_count, 1);
        assert!((stats.success_rate - 0.0).abs() < f64::EPSILON);
    }

    #[test]
    fn test_circuit_opens_after_threshold() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_failure("ns/flaky");
        tracker.record_failure("ns/flaky");
        tracker.record_failure("ns/flaky");

        let stats = tracker.stats("ns/flaky");
        assert_eq!(stats.circuit_state, "open");
        assert!(!tracker.allow_execution("ns/flaky"));
    }

    #[test]
    fn test_allow_execution_when_closed() {
        let tracker = SkillHealthTracker::new(default_config());
        assert!(tracker.allow_execution("ns/healthy"));
    }

    #[test]
    fn test_mixed_success_failure() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_success("ns/mixed");
        tracker.record_success("ns/mixed");
        tracker.record_failure("ns/mixed");

        let stats = tracker.stats("ns/mixed");
        assert_eq!(stats.total_calls, 3);
        assert!((stats.success_rate - 2.0 / 3.0).abs() < 0.001);
    }

    #[test]
    fn test_stats_all() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_success("ns/a");
        tracker.record_failure("ns/b");

        let all = tracker.stats_all();
        assert_eq!(all.len(), 2);
    }

    #[test]
    fn test_reset_circuit_breaker() {
        let config = CircuitBreakerConfig {
            failure_threshold: 1,
            ..default_config()
        };
        let tracker = SkillHealthTracker::new(config);
        tracker.record_failure("ns/broken");

        assert!(!tracker.allow_execution("ns/broken"));
        assert!(tracker.reset_circuit_breaker("ns/broken"));
        assert!(tracker.allow_execution("ns/broken"));
    }

    #[test]
    fn test_reset_nonexistent_returns_false() {
        let tracker = SkillHealthTracker::new(default_config());
        assert!(!tracker.reset_circuit_breaker("ns/unknown"));
    }

    #[test]
    fn test_no_calls_success_rate_is_one() {
        let tracker = SkillHealthTracker::new(default_config());
        let stats = tracker.stats("ns/new-skill");
        assert!((stats.success_rate - 1.0).abs() < f64::EPSILON);
    }

    #[test]
    fn test_skill_isolation() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_success("ns/a");
        tracker.record_failure("ns/b");

        assert_eq!(tracker.stats("ns/a").success_count, 1);
        assert_eq!(tracker.stats("ns/a").failure_count, 0);
        assert_eq!(tracker.stats("ns/b").success_count, 0);
        assert_eq!(tracker.stats("ns/b").failure_count, 1);
    }

    // ── GW-1 P1-5: stats_opt peek-only semantics ──────────────────────

    // Core invariant: calling `stats_opt` for an unknown key must not
    // grow the internal maps. This is what stops `/admin/skills/:id/health`
    // from being a memory-growth vector when probed with random IDs.
    #[test]
    fn regression_stats_opt_unknown_key_returns_none_and_does_not_create_state() {
        let tracker = SkillHealthTracker::new(default_config());
        assert!(tracker.stats_opt("ns/ghost").is_none());

        // Second probe also returns None — state was not inserted by the first.
        assert!(tracker.stats_opt("ns/ghost").is_none());

        // `stats_all` enumerates the tracked set; must still be empty.
        assert!(tracker.stats_all().is_empty());
    }

    #[test]
    fn test_stats_opt_returns_some_after_record() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_success("ns/seen");
        let stats = tracker
            .stats_opt("ns/seen")
            .expect("record path should populate");
        assert_eq!(stats.success_count, 1);
        assert_eq!(stats.failure_count, 0);
    }

    // After `record_*`, repeated `stats_opt` reads are idempotent — they
    // don't touch counters or CB, so the tracked set stays at exactly
    // the keys that have been recorded.
    #[test]
    fn test_stats_opt_reads_are_idempotent() {
        let tracker = SkillHealthTracker::new(default_config());
        tracker.record_failure("ns/only-one");
        for _ in 0..50 {
            let _ = tracker.stats_opt("ns/only-one");
            let _ = tracker.stats_opt("ns/never-heard-of-this");
        }
        let all = tracker.stats_all();
        assert_eq!(all.len(), 1);
        assert_eq!(all[0].skill_key, "ns/only-one");
    }
}
