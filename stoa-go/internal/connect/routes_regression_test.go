package connect

import (
	"testing"
	"time"
)

// regression for CAB-3227
func TestRegressionCAB3227_RouteSyncNonPositiveIntervalFallsBack(t *testing.T) {
	tests := []struct {
		name     string
		envVal   string
		expected time.Duration
	}{
		{
			name:     "negative duration falls back to default",
			envVal:   "-5s",
			expected: 30 * time.Second,
		},
		{
			name:     "zero duration falls back to default",
			envVal:   "0s",
			expected: 30 * time.Second,
		},
		{
			name:     "invalid duration falls back to default",
			envVal:   "invalid",
			expected: 30 * time.Second,
		},
		{
			name:     "positive duration is respected",
			envVal:   "45s",
			expected: 45 * time.Second,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("STOA_ROUTE_SYNC_INTERVAL", tc.envVal)
			cfg := RouteSyncConfigFromEnv()
			if cfg.Interval != tc.expected {
				t.Errorf("STOA_ROUTE_SYNC_INTERVAL=%q: expected %s, got %s", tc.envVal, tc.expected, cfg.Interval)
			}
		})
	}
}
