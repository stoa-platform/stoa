//! Round-robin load balancer (CAB-1833).

use std::sync::atomic::{AtomicUsize, Ordering};

use super::LoadBalancer;

/// Lock-free round-robin that skips unhealthy backends.
pub struct RoundRobin {
    counter: AtomicUsize,
    count: usize,
}

impl RoundRobin {
    pub fn new(count: usize) -> Self {
        Self {
            counter: AtomicUsize::new(0),
            count,
        }
    }
}

impl LoadBalancer for RoundRobin {
    fn select(&self, healthy: &[bool]) -> Option<usize> {
        if self.count == 0 {
            return None;
        }
        let mut start = self.counter.load(Ordering::Relaxed);
        loop {
            let idx = (start..self.count)
                .chain(0..start)
                .find(|&idx| healthy.get(idx).copied().unwrap_or(false))?;
            let next = (idx + 1) % self.count;
            match self.counter.compare_exchange_weak(
                start,
                next,
                Ordering::Relaxed,
                Ordering::Relaxed,
            ) {
                Ok(_) => return Some(idx),
                Err(current) => start = current,
            }
        }
    }

    fn report_start(&self, _idx: usize) {}
    fn report_done(&self, _idx: usize) {}
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_cycles_through_backends() {
        let lb = RoundRobin::new(3);
        let healthy = [true, true, true];
        let a = lb.select(&healthy).unwrap();
        let b = lb.select(&healthy).unwrap();
        let c = lb.select(&healthy).unwrap();
        // All three should be distinct
        assert_ne!(a, b);
        assert_ne!(b, c);
        // Fourth wraps around
        let d = lb.select(&healthy).unwrap();
        assert_eq!(d, a);
    }

    #[test]
    fn test_skips_unhealthy() {
        let lb = RoundRobin::new(3);
        let healthy = [false, true, false];
        for _ in 0..5 {
            assert_eq!(lb.select(&healthy), Some(1));
        }
    }

    #[test]
    fn regression_round_robin_skips_unhealthy_fairly() {
        let lb = RoundRobin::new(3);
        let healthy = [true, false, true];
        let selections = [(); 6].map(|_| lb.select(&healthy));
        assert_eq!(selections, [0, 2, 0, 2, 0, 2].map(Some));
    }

    #[test]
    fn test_all_unhealthy() {
        let lb = RoundRobin::new(3);
        let healthy = [false, false, false];
        assert_eq!(lb.select(&healthy), None);
    }

    #[test]
    fn test_empty() {
        let lb = RoundRobin::new(0);
        assert_eq!(lb.select(&[]), None);
    }
}
