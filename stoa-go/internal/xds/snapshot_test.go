package xds

import (
	"reflect"
	"strings"
	"testing"
	"time"

	cluster "github.com/envoyproxy/go-control-plane/envoy/config/cluster/v3"
	listener "github.com/envoyproxy/go-control-plane/envoy/config/listener/v3"
	route "github.com/envoyproxy/go-control-plane/envoy/config/route/v3"
	auth "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/ext_authz/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	tls "github.com/envoyproxy/go-control-plane/envoy/extensions/transport_sockets/tls/v3"
	upstreamhttp "github.com/envoyproxy/go-control-plane/envoy/extensions/upstreams/http/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
)

func config() Config {
	return Config{NodeID: "own", ListenerPort: 10000, AuthCluster: "authorization", AuthAddress: "127.0.0.1:9000", AuthTimeout: time.Second, AckTimeout: time.Second}
}
func routes() []Route {
	return []Route{{TenantID: "tenant", APIID: "catalog-a", ID: "a", Path: "/a", Methods: []string{"POST", "GET"}, Backend: "https://example.com"}, {TenantID: "tenant", APIID: "catalog-b", ID: "b", Path: "/b", Backend: "http://127.0.0.1:8080"}}
}
func TestSnapshot(t *testing.T) {
	input := routes()
	original := routes()
	s, err := BuildSnapshot(config(), input)
	if err != nil {
		t.Fatal(err)
	}
	if err = s.Consistent(); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(input, original) {
		t.Fatal("mutated input")
	}
	reversed := []Route{input[1], input[0]}
	reversed[1].Methods = []string{"GET", "POST", "GET"}
	other, err := BuildSnapshot(config(), reversed)
	if err != nil {
		t.Fatal(err)
	}
	if s.GetVersion(resource.ClusterType) != other.GetVersion(resource.ClusterType) {
		t.Fatal("order changed version")
	}
	changed := routes()
	changed[0].Path = "/new"
	next, _ := BuildSnapshot(config(), changed)
	if s.GetVersion(resource.ClusterType) == next.GetVersion(resource.ClusterType) {
		t.Fatal("change did not change version")
	}
	l := s.GetResources(resource.ListenerType)["listener"].(*listener.Listener)
	if l.Address.GetSocketAddress().Address != "127.0.0.1" {
		t.Fatal("unsafe default")
	}
	manager := &hcm.HttpConnectionManager{}
	if err = l.FilterChains[0].Filters[0].GetTypedConfig().UnmarshalTo(manager); err != nil {
		t.Fatal(err)
	}
	if len(manager.HttpFilters) != 2 || manager.HttpFilters[0].Name != "envoy.filters.http.ext_authz" || manager.HttpFilters[1].Name != "envoy.filters.http.router" {
		t.Fatal("filter order")
	}
	authorization := &auth.ExtAuthz{}
	if err = manager.HttpFilters[0].GetTypedConfig().UnmarshalTo(authorization); err != nil {
		t.Fatal(err)
	}
	if authorization.FailureModeAllow || authorization.GetGrpcService().GetEnvoyGrpc().ClusterName != "authorization" || authorization.GetGrpcService().Timeout.AsDuration() != time.Second {
		t.Fatal("authorization configuration")
	}
	rc := s.GetResources(resource.RouteType)["routes"].(*route.RouteConfiguration)
	rr := rc.VirtualHosts[0].Routes
	if len(rr) != 3 || rr[0].Match.GetPrefix() != "/a" || rr[0].Match.Headers[0].GetStringMatch().GetExact() != "GET" || rr[1].Match.Headers[0].GetStringMatch().GetExact() != "POST" || len(rr[2].Match.Headers) != 0 {
		t.Fatal("routes or methods")
	}
	cc := s.GetResources(resource.ClusterType)
	if len(cc) != 3 {
		t.Fatal("clusters")
	}
	https := cc["backend/a"].(*cluster.Cluster)
	static := cc["backend/b"].(*cluster.Cluster)
	ac := cc["authorization"].(*cluster.Cluster)
	if ac.TransportSocket != nil {
		t.Fatal("unexpected TLS on loopback")
	}
	if https.GetType() != cluster.Cluster_STRICT_DNS || https.TransportSocket == nil || https.LoadAssignment.Endpoints[0].LbEndpoints[0].GetEndpoint().Address.GetSocketAddress().GetPortValue() != 443 || static.GetType() != cluster.Cluster_STATIC {
		t.Fatal("upstream configuration")
	}
	protocolOptions := &upstreamhttp.HttpProtocolOptions{}
	httpOptions := ac.TypedExtensionProtocolOptions["envoy.extensions.upstreams.http.v3.HttpProtocolOptions"]
	if httpOptions == nil {
		t.Fatal("missing authorization HTTP protocol options")
	}
	if err := httpOptions.UnmarshalTo(protocolOptions); err != nil {
		t.Fatal(err)
	}
	if protocolOptions.GetExplicitHttpConfig().GetHttp2ProtocolOptions() == nil {
		t.Fatal("authorization upstream must use HTTP/2")
	}
	empty, err := BuildSnapshot(config(), nil)
	if err != nil {
		t.Fatal(err)
	}
	if err = empty.Consistent(); err != nil {
		t.Fatal(err)
	}
}
func TestInvalidSnapshot(t *testing.T) {
	tests := []struct {
		name string
		c    Config
		r    []Route
	}{
		{"empty path", config(), []Route{{TenantID: "tenant", APIID: "catalog-a", ID: "a", Backend: "http://example.com"}}},
		{"relative path", config(), []Route{{TenantID: "tenant", APIID: "catalog-a", ID: "a", Path: "a", Backend: "http://example.com"}}},
		{"duplicate", config(), []Route{routes()[0], routes()[0]}},
		{"empty ID", config(), []Route{{TenantID: "tenant", APIID: "catalog-a", Path: "/a", Backend: "http://example.com"}}},
	}
	for _, backend := range []string{"", "://", "ftp://example.com", "http://", "http://example.com:0", "http://example.com:99999", "http://user@example.com", "https://example.com/path", "https://example.com?q=1"} {
		r := routes()
		r[0].Backend = backend
		tests = append(tests, struct {
			name string
			c    Config
			r    []Route
		}{"backend " + backend, config(), r})
	}
	for _, addr := range []string{"bad", "localhost:no", "localhost:0", ":9000", "bad host:9000", "[bad]:443", "auth.invalid:65536"} {
		c := config()
		c.AuthAddress = addr
		tests = append(tests, struct {
			name string
			c    Config
			r    []Route
		}{"auth " + addr, c, nil})
	}
	for _, field := range []string{"node", "port", "cluster", "timeout", "ack", "listener"} {
		c := config()
		switch field {
		case "node":
			c.NodeID = ""
		case "port":
			c.ListenerPort = 65536
		case "cluster":
			c.AuthCluster = ""
		case "timeout":
			c.AuthTimeout = 0
		case "ack":
			c.AckTimeout = 0
		case "listener":
			c.ListenerAddress = "localhost"
		}
		tests = append(tests, struct {
			name string
			c    Config
			r    []Route
		}{field, c, nil})
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if _, err := BuildSnapshot(tt.c, tt.r); err == nil {
				t.Fatal("expected error")
			}
		})
	}
	c := config()
	c.AuthAddress = "example.com:9000"
	r := routes()
	r[0].Backend = "http://example.com:8081"
	if _, err := BuildSnapshot(c, r); err != nil {
		t.Fatal(err)
	}
	if _, err := NewServer(Config{}, nil, nil); err == nil {
		t.Fatal("invalid server config")
	}
	c = config()
	c.AuthAddress = "bad"
	if _, err := NewServer(c, nil, nil); err == nil || !strings.Contains(err.Error(), "authorization") {
		t.Fatal("invalid authorization config")
	}
}

func TestRouteAuthorizationContext(t *testing.T) {
	input := routes()
	input[0].TenantID = "acme"
	input[0].APIID = "catalog-a"
	snapshot, err := BuildSnapshot(config(), input)
	if err != nil {
		t.Fatal(err)
	}
	rc := snapshot.GetResources(resource.RouteType)["routes"].(*route.RouteConfiguration)
	for _, r := range rc.VirtualHosts[0].Routes {
		settings := &auth.ExtAuthzPerRoute{}
		if err := r.TypedPerFilterConfig["envoy.filters.http.ext_authz"].UnmarshalTo(settings); err != nil {
			t.Fatal(err)
		}
		if r.Name == "a" && !reflect.DeepEqual(settings.GetCheckSettings().ContextExtensions, map[string]string{"tenant_id": "acme", "api_id": "catalog-a"}) {
			t.Fatal("lost route identity")
		}
	}
	for _, tenant := range []string{"", " ", "\t"} {
		input[1].TenantID = tenant
		snapshot, err = BuildSnapshot(config(), input)
		if err == nil || snapshot != nil {
			t.Fatal("missing tenant must reject the entire snapshot")
		}
	}
}

func TestRegressionCAB2256SnapshotRejectsMissingAPIIdentity(t *testing.T) {
	for _, api := range []string{"", " ", "\t"} {
		input := routes()
		input[1].APIID = api
		snapshot, err := BuildSnapshot(config(), input)
		if err == nil || snapshot != nil || !strings.Contains(err.Error(), "api_id") {
			t.Fatal("missing api_id must reject the entire snapshot")
		}
	}
}

func TestAuthorizationTLS(t *testing.T) {
	for _, tc := range []struct {
		addr, sni, ca, identity, file string
		kind                          tls.SubjectAltNameMatcher_SanType
	}{
		{"auth.internal:443", "", "", "auth.internal", "/etc/ssl/certs/ca-certificates.crt", tls.SubjectAltNameMatcher_DNS},
		{"[2001:db8::1]:443", "", "", "2001:db8::1", "/etc/ssl/certs/ca-certificates.crt", tls.SubjectAltNameMatcher_IP_ADDRESS},
		{"127.0.0.1:443", "auth.example.org", "/ca.pem", "auth.example.org", "/ca.pem", tls.SubjectAltNameMatcher_DNS},
	} {
		c := config()
		c.AuthAddress, c.AuthSNI, c.AuthCAFile, c.AuthTLS = tc.addr, tc.sni, tc.ca, true
		snapshot, err := BuildSnapshot(c, nil)
		if err != nil {
			t.Fatal(err)
		}
		socket := snapshot.GetResources(resource.ClusterType)[c.AuthCluster].(*cluster.Cluster).TransportSocket
		var upstream tls.UpstreamTlsContext
		if socket.GetName() != "envoy.transport_sockets.tls" || socket.GetTypedConfig().UnmarshalTo(&upstream) != nil {
			t.Fatal("missing authorization TLS")
		}
		common := upstream.GetCommonTlsContext()
		validation := common.GetValidationContext()
		sans := validation.GetMatchTypedSubjectAltNames()
		if err := upstream.ValidateAll(); err != nil || upstream.Sni != tc.identity || !reflect.DeepEqual(common.AlpnProtocols, []string{"h2"}) || validation.GetTrustedCa().GetFilename() != tc.file || len(sans) != 1 || sans[0].SanType != tc.kind || sans[0].Matcher.GetExact() != tc.identity {
			t.Fatalf("unexpected TLS context %v (%v)", &upstream, err)
		}
	}
}
