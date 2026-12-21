package adapters_test

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/stoa-platform/stoa-go/internal/connect"
	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
	"github.com/stoa-platform/stoa-go/internal/xds"
)

type metricsControlPlane struct {
	updateErr, ackErr error
}

func (s *metricsControlPlane) Update(context.Context, []xds.Route) (string, error) {
	return "v1", s.updateErr
}

func (s *metricsControlPlane) WaitAck(context.Context, string, time.Duration) error {
	return s.ackErr
}

type envoyMetrics struct {
	snapshots       map[string]float64
	count           uint64
	seconds, active float64
}

func readEnvoyMetrics(t *testing.T) envoyMetrics {
	t.Helper()
	families, err := prometheus.DefaultGatherer.Gather()
	if err != nil {
		t.Fatal(err)
	}
	out := envoyMetrics{snapshots: make(map[string]float64)}
	for _, f := range families {
		switch f.GetName() {
		case "stoa_connect_envoy_xds_snapshots_total":
			for _, m := range f.Metric {
				out.snapshots[m.Label[0].GetValue()] = m.GetCounter().GetValue()
			}
		case "stoa_connect_envoy_xds_sync_duration_seconds":
			h := f.Metric[0].GetHistogram()
			out.count, out.seconds = h.GetSampleCount(), h.GetSampleSum()
		case "stoa_connect_envoy_routes_active":
			out.active = f.Metric[0].GetGauge().GetValue()
		}
	}
	return out
}

func TestRegressionCAB1977EnvoyXdsMetrics(t *testing.T) {
	ctx := t.Context()
	routes := []adapters.Route{
		{DeploymentID: "one", APIID: "orders", Activated: true},
		{DeploymentID: "two", APIID: "items", Activated: true},
		{DeploymentID: "inactive"},
	}
	for _, tc := range []struct {
		result            string
		updateErr, ackErr error
	}{
		{"ack", nil, nil},
		{"nack", nil, errors.New("xDS NACK for RDS: configuration rejected")},
		{"timeout", nil, fmt.Errorf("wait: %w", context.DeadlineExceeded)},
		{"error", errors.New("publication failed"), nil},
	} {
		t.Run(tc.result, func(t *testing.T) {
			server := &metricsControlPlane{}
			adapter, _, err := connect.ResolveAdapter(ctx, connect.DiscoveryConfig{GatewayType: "envoy", EnvoyServer: server})
			if err != nil {
				t.Fatal(err)
			}
			if _, err := adapter.SyncRoutes(ctx, "", routes[:1]); err != nil {
				t.Fatal(err)
			}
			server.updateErr, server.ackErr = tc.updateErr, tc.ackErr
			before := readEnvoyMetrics(t)
			_, err = adapter.SyncRoutes(ctx, "", routes)
			if (err == nil) != (tc.result == "ack") {
				t.Fatalf("unexpected sync error: %v", err)
			}
			after := readEnvoyMetrics(t)
			if after.snapshots[tc.result] != before.snapshots[tc.result]+1 {
				t.Errorf("expected one %s: %v -> %v", tc.result, before.snapshots, after.snapshots)
			}
			if after.count != before.count+1 || after.seconds <= before.seconds {
				t.Errorf("expected one positive duration: %+v -> %+v", before, after)
			}
			want := 1.0
			if tc.result == "ack" {
				want = 2
			}
			if after.active != want {
				t.Errorf("expected %v acknowledged routes, got %v", want, after.active)
			}
		})
	}
	t.Run("SSE removal", func(t *testing.T) {
		adapter := adapters.NewEnvoyAdapter(&metricsControlPlane{})
		adapter.SetSyncObserver(connect.RecordEnvoyXDSSync)
		if _, err := adapter.SyncRoutes(ctx, "", routes[:1]); err != nil {
			t.Fatal(err)
		}
		before := readEnvoyMetrics(t)
		if _, err := adapter.SyncRouteEvent(ctx, adapters.Route{DeploymentID: "one", Removing: true}); err != nil {
			t.Fatal(err)
		}
		after := readEnvoyMetrics(t)
		if after.active != 0 || after.snapshots["ack"] != before.snapshots["ack"]+1 {
			t.Errorf("expected removal of last route: %+v -> %+v", before, after)
		}
	})
	t.Run("no observer", func(t *testing.T) {
		before := readEnvoyMetrics(t)
		if _, err := adapters.NewEnvoyAdapter(&metricsControlPlane{}).SyncRoutes(ctx, "", routes); err != nil {
			t.Fatal(err)
		}
		if after := readEnvoyMetrics(t); after.count != before.count || after.active != before.active {
			t.Errorf("unexpected observation: %+v -> %+v", before, after)
		}
	})
}
