package xds

import (
	"math"
	"slices"
	"strings"
	"testing"
	"time"

	cluster "github.com/envoyproxy/go-control-plane/envoy/config/cluster/v3"
	listener "github.com/envoyproxy/go-control-plane/envoy/config/listener/v3"
	trace "github.com/envoyproxy/go-control-plane/envoy/config/trace/v3"
	auth "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/ext_authz/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	tls "github.com/envoyproxy/go-control-plane/envoy/extensions/transport_sockets/tls/v3"
	upstreamhttp "github.com/envoyproxy/go-control-plane/envoy/extensions/upstreams/http/v3"
	cache "github.com/envoyproxy/go-control-plane/pkg/cache/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
)

func tracingSnapshot(t *testing.T, c Config) (*cache.Snapshot, *hcm.HttpConnectionManager) {
	t.Helper()
	s, err := BuildSnapshot(c, routes())
	if err != nil {
		t.Fatal(err)
	}
	l := s.GetResources(resource.ListenerType)["listener"].(*listener.Listener)
	manager := &hcm.HttpConnectionManager{}
	if err := l.FilterChains[0].Filters[0].GetTypedConfig().UnmarshalTo(manager); err != nil {
		t.Fatal(err)
	}
	return s, manager
}

func TestRegressionCAB1977TracingDisabledByDefault(t *testing.T) {
	// Captured from config() and routes() before tracing was added (f21422cd).
	const historical = "46f6d77e41d63f602d57504f9d0a9db6"
	ignored := config()
	ignored.TracingServiceName = "ignored"
	ignored.TracingSamplePercent = new(25.5)
	ignored.TracingEnvironment = "ignored"
	for _, c := range []Config{config(), ignored} {
		s, manager := tracingSnapshot(t, c)
		clusters := s.GetResources(resource.ClusterType)
		if len(clusters) != 3 || clusters["authorization"] == nil || clusters["backend/a"] == nil || clusters["backend/b"] == nil || manager.Tracing != nil {
			t.Fatal("unexpected default clusters or tracing")
		}
		for _, typ := range []resource.Type{resource.ListenerType, resource.ClusterType, resource.RouteType} {
			if v := s.GetVersion(typ); v != historical {
				t.Fatalf("snapshot version = %s", v)
			}
		}
	}
}

func TestTracingCollector(t *testing.T) {
	for _, tt := range []struct {
		address, host string
		kind          cluster.Cluster_DiscoveryType
	}{
		{"otel.example.org:4317", "otel.example.org", cluster.Cluster_STRICT_DNS},
		{"127.0.0.1:4317", "127.0.0.1", cluster.Cluster_STATIC},
		{"[2001:db8::1]:4317", "2001:db8::1", cluster.Cluster_STATIC},
	} {
		t.Run(tt.address, func(t *testing.T) {
			c := config()
			c.TracingAddress = tt.address
			s, manager := tracingSnapshot(t, c)
			clusters := s.GetResources(resource.ClusterType)
			collector, ok := clusters["otel_collector"].(*cluster.Cluster)
			if !ok || len(clusters) != 4 || collector.GetType() != tt.kind || collector.ConnectTimeout.AsDuration() != 5*time.Second {
				t.Fatalf("unexpected collector: %v", collector)
			}
			addr := collector.LoadAssignment.Endpoints[0].LbEndpoints[0].GetEndpoint().Address.GetSocketAddress()
			if addr.Address != tt.host || addr.GetPortValue() != 4317 {
				t.Fatalf("collector address = %v", addr)
			}
			opts := &upstreamhttp.HttpProtocolOptions{}
			cfg := collector.TypedExtensionProtocolOptions["envoy.extensions.upstreams.http.v3.HttpProtocolOptions"]
			if err := cfg.UnmarshalTo(opts); err != nil || opts.GetExplicitHttpConfig().GetHttp2ProtocolOptions() == nil {
				t.Fatalf("expected HTTP/2, got %v (error %v)", opts, err)
			}
			filters := manager.HttpFilters
			if len(filters) != 2 || filters[0].Name != "envoy.filters.http.ext_authz" || filters[1].Name != "envoy.filters.http.router" {
				t.Fatal("tracing changed HTTP filters")
			}
			az := &auth.ExtAuthz{}
			if err := filters[0].GetTypedConfig().UnmarshalTo(az); err != nil {
				t.Fatal(err)
			}
			if az.FailureModeAllow || az.GetGrpcService().GetEnvoyGrpc().GetClusterName() != c.AuthCluster {
				t.Fatalf("unexpected authorization: %v", az)
			}
		})
	}
}

func TestTracingCollectorTransport(t *testing.T) {
	for _, tt := range []struct {
		address, sni, identity string
		sanType                tls.SubjectAltNameMatcher_SanType
	}{
		{address: "localhost:4317"},
		{address: "127.0.0.1:4317"},
		{address: "127.0.0.42:4317"},
		{address: "[::1]:4317"},
		{"otel.example.com:4317", "otel.example.com", "otel.example.com", tls.SubjectAltNameMatcher_DNS},
		{"otel.example.com.:4317", "otel.example.com", "otel.example.com", tls.SubjectAltNameMatcher_DNS},
		{"192.0.2.1:4317", "", "192.0.2.1", tls.SubjectAltNameMatcher_IP_ADDRESS},
		{"[2001:db8::1]:4317", "", "2001:db8::1", tls.SubjectAltNameMatcher_IP_ADDRESS},
		{"[2001:0db8:0:0:0:0:0:1]:4317", "", "2001:db8::1", tls.SubjectAltNameMatcher_IP_ADDRESS},
	} {
		t.Run(tt.address, func(t *testing.T) {
			c := config()
			c.TracingAddress = tt.address
			s, _ := tracingSnapshot(t, c)
			if err := s.Consistent(); err != nil {
				t.Fatal(err)
			}
			collector := s.GetResources(resource.ClusterType)["otel_collector"].(*cluster.Cluster)
			socket := collector.GetTransportSocket()
			if tt.identity == "" {
				if socket != nil {
					t.Fatalf("unexpected loopback transport socket: %v", socket)
				}
				return
			}
			if socket.GetName() != "envoy.transport_sockets.tls" {
				t.Fatalf("expected TLS transport socket, got %v", socket)
			}
			ctx := &tls.UpstreamTlsContext{}
			if err := socket.GetTypedConfig().UnmarshalTo(ctx); err != nil {
				t.Fatal(err)
			}
			if err := ctx.ValidateAll(); err != nil {
				t.Fatal(err)
			}
			common := ctx.GetCommonTlsContext()
			if ctx.GetSni() != tt.sni || !slices.Equal(common.GetAlpnProtocols(), []string{"h2"}) {
				t.Fatalf("unexpected SNI %q or ALPN %v", ctx.GetSni(), common.GetAlpnProtocols())
			}
			validation := common.GetValidationContext()
			if validation.GetTrustedCa().GetFilename() != "/etc/ssl/certs/ca-certificates.crt" ||
				validation.GetTrustChainVerification() != tls.CertificateValidationContext_VERIFY_TRUST_CHAIN {
				t.Fatalf("expected system CA chain verification, got %v", validation)
			}
			sans := validation.GetMatchTypedSubjectAltNames()
			if len(sans) != 1 || sans[0].GetSanType() != tt.sanType || sans[0].GetMatcher().GetExact() != tt.identity {
				t.Fatalf("expected exact %v SAN %q, got %v", tt.sanType, tt.identity, sans)
			}
		})
	}
}

func TestTracingProviderAndVersion(t *testing.T) {
	disabled, _ := tracingSnapshot(t, config())
	seen := map[string]bool{disabled.GetVersion(resource.ListenerType): true}
	for _, tt := range []struct {
		address, service string
		percent          *float64
	}{
		{"otel:4317", "", nil},
		{"otel:4318", "", nil},
		{"otel:4317", "proxy", nil},
		{"otel:4317", "proxy", new(0.0)},
		{"otel:4317", "proxy", new(2.75)},
		{"otel:4317", "proxy", new(100.0)},
	} {
		c := config()
		c.TracingAddress, c.TracingServiceName, c.TracingSamplePercent = tt.address, tt.service, tt.percent
		s, manager := tracingSnapshot(t, c)
		provider := manager.Tracing.GetProvider()
		if provider.GetName() != "envoy.tracers.opentelemetry" {
			t.Fatalf("unexpected provider: %v", provider)
		}
		otel := &trace.OpenTelemetryConfig{}
		if err := provider.GetTypedConfig().UnmarshalTo(otel); err != nil {
			t.Fatal(err)
		}
		if otel.GetGrpcService().GetEnvoyGrpc().GetClusterName() != "otel_collector" || otel.ServiceName != tt.service {
			t.Fatalf("unexpected provider config: %v", otel)
		}
		got := manager.Tracing.RandomSampling
		if (got == nil) != (tt.percent == nil) || got != nil && got.Value != *tt.percent {
			t.Fatalf("unexpected sampling: %v", got)
		}
		v := s.GetVersion(resource.ListenerType)
		again, _ := tracingSnapshot(t, c)
		if seen[v] || again.GetVersion(resource.ListenerType) != v {
			t.Fatalf("duplicate or unstable tracing version %s", v)
		}
		seen[v] = true
	}
}

func TestTracingSamplingOwnership(t *testing.T) {
	c := config()
	c.TracingAddress, c.TracingSamplePercent = "otel:65535", new(12.5)
	n, err := normalize(c)
	if err != nil || *c.TracingSamplePercent != 12.5 || n.TracingSamplePercent == c.TracingSamplePercent {
		t.Fatalf("expected an independent sample percentage, got %+v, %v", n, err)
	}
}

func TestTracingValidation(t *testing.T) {
	check := func(c Config, field string) {
		t.Helper()
		if s, err := BuildSnapshot(c, nil); s != nil || err == nil || !strings.Contains(err.Error(), field) {
			t.Errorf("expected %s error for %+v, got %v", field, c, err)
		}
	}
	c := config()
	for _, addr := range []string{
		":4317", "otel", "otel:", "otel:no", "otel:+1", "otel:0", "otel:65536",
		"ot el:1", "otel\t:1", "otel:1 ", "http://otel:4317", "otel/path:1", "user@otel:1",
		"::1:4317", "[not:ipv6]:1", "[otel]:1",
	} {
		c.TracingAddress = addr
		check(c, "TracingAddress")
	}
	for _, addr := range []string{"", "otel:4317"} {
		c.TracingAddress = addr
		for _, invalid := range []float64{-0.1, 100.1, math.NaN(), math.Inf(-1), math.Inf(1)} {
			c.TracingSamplePercent = &invalid
			check(c, "TracingSamplePercent")
		}
	}
	c.TracingSamplePercent = nil
	c.AuthCluster = "otel_collector"
	check(c, "otel_collector")
	c.TracingAddress = ""
	tracingSnapshot(t, c)
}
