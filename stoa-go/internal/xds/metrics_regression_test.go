package xds

import (
	"errors"
	"io"
	"testing"
	"time"

	discovery "github.com/envoyproxy/go-control-plane/envoy/service/discovery/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	"github.com/prometheus/client_golang/prometheus"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type serverMetrics struct {
	active, updates float64
	responses       map[[2]string]float64
}

func readServerMetrics(t *testing.T) serverMetrics {
	t.Helper()
	families, err := prometheus.DefaultGatherer.Gather()
	if err != nil {
		t.Fatal(err)
	}
	out := serverMetrics{responses: make(map[[2]string]float64)}
	for _, f := range families {
		switch f.GetName() {
		case "stoa_xds_streams_active":
			out.active = f.Metric[0].GetGauge().GetValue()
		case "stoa_xds_snapshot_updates_total":
			out.updates = f.Metric[0].GetCounter().GetValue()
		case "stoa_xds_responses_total":
			for _, m := range f.Metric {
				labels := map[string]string{}
				for _, label := range m.Label {
					labels[label.GetName()] = label.GetValue()
				}
				key := [2]string{labels["type_url"], labels["result"]}
				if len(labels) != 2 || (key[1] != "ack" && key[1] != "nack") {
					t.Fatalf("unexpected response labels: %v", labels)
				}
				out.responses[key] = m.GetCounter().GetValue()
			}
		}
	}
	return out
}

func TestRegressionCAB1977XDSServerMetrics(t *testing.T) {
	for _, kind := range []string{"", resource.EndpointType, resource.ClusterType + "/custom"} {
		if got := metricTypeURL(kind); got != "other" {
			t.Errorf("metric type URL for %q = %q, want other", kind, got)
		}
	}
	s, client := harness(t, own)
	ctx := t.Context()
	before := readServerMetrics(t)
	version, err := s.Update(ctx, routes())
	if err != nil {
		t.Fatal(err)
	}
	stream := open(t, client)
	kinds := []string{resource.ClusterType, resource.ListenerType, resource.RouteType}
	for _, kind := range kinds {
		r := receive(t, stream, kind, "own")
		if err := stream.Send(&discovery.DiscoveryRequest{TypeUrl: kind, VersionInfo: version, ResponseNonce: r.Nonce}); err != nil {
			t.Fatal(err)
		}
	}
	// Re-reading the same result must not count another node response.
	for range 2 {
		if err := s.WaitAck(ctx, version, time.Second); err != nil {
			t.Fatal(err)
		}
	}
	active := readServerMetrics(t)
	if delta := active.active - before.active; delta != 1 {
		t.Fatalf("active streams delta = %v, want 1", delta)
	}
	for _, kind := range kinds {
		key := [2]string{kind, "ack"}
		if delta := active.responses[key] - before.responses[key]; delta != 1 {
			t.Errorf("%s ACK delta = %v, want 1", kind, delta)
		}
	}
	if err := stream.CloseSend(); err != nil {
		t.Fatal(err)
	}
	if _, err := stream.Recv(); !errors.Is(err, io.EOF) {
		t.Fatalf("closing stream: %v", err)
	}
	if got := readServerMetrics(t).active; got != before.active {
		t.Fatalf("active streams after close = %v, want %v", got, before.active)
	}

	version, err = s.Update(ctx, nil)
	if err != nil {
		t.Fatal(err)
	}
	stream = open(t, client)
	r := receive(t, stream, resource.ClusterType, "own")
	if err := stream.Send(&discovery.DiscoveryRequest{
		TypeUrl: r.TypeUrl, ResponseNonce: r.Nonce,
		ErrorDetail: status.New(codes.InvalidArgument, "rejected").Proto(),
	}); err != nil {
		t.Fatal(err)
	}
	if err := s.WaitAck(ctx, version, time.Second); err == nil {
		t.Fatal("expected NACK")
	}
	invalid := routes()
	invalid[0].Path = ""
	if _, err := s.Update(ctx, invalid); err == nil {
		t.Fatal("expected invalid update to fail")
	}
	after := readServerMetrics(t)
	if delta := after.updates - before.updates; delta != 3 {
		t.Errorf("snapshot update delta = %v, want 3 including failed attempt", delta)
	}
	key := [2]string{resource.ClusterType, "nack"}
	if delta := after.responses[key] - before.responses[key]; delta != 1 {
		t.Errorf("CDS NACK delta = %v, want 1", delta)
	}
}
