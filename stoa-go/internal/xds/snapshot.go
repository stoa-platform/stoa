// Package xds builds and serves single-node state-of-the-world snapshots.
package xds

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	cluster "github.com/envoyproxy/go-control-plane/envoy/config/cluster/v3"
	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	endpoint "github.com/envoyproxy/go-control-plane/envoy/config/endpoint/v3"
	listener "github.com/envoyproxy/go-control-plane/envoy/config/listener/v3"
	route "github.com/envoyproxy/go-control-plane/envoy/config/route/v3"
	auth "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/ext_authz/v3"
	authn "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/jwt_authn/v3"
	router "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/router/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	upstreamhttp "github.com/envoyproxy/go-control-plane/envoy/extensions/upstreams/http/v3"
	matcher "github.com/envoyproxy/go-control-plane/envoy/type/matcher/v3"
	cachetypes "github.com/envoyproxy/go-control-plane/pkg/cache/types"
	cache "github.com/envoyproxy/go-control-plane/pkg/cache/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/anypb"
	"google.golang.org/protobuf/types/known/durationpb"
)

// Route describes a prefix route and its upstream URL.
type Route struct {
	TenantID string
	APIID    string
	ID       string
	Path     string
	Methods  []string
	Backend  string
	Policies []Policy
}

// Config contains the single-node listener, authorization and optional tracing settings.
// ListenerAddress defaults to loopback.
type Config struct {
	NodeID          string
	ListenerAddress string
	ListenerPort    uint32
	AuthCluster     string
	AuthAddress     string // host:port
	AuthTLS         bool   `json:",omitempty"`
	AuthCAFile      string `json:",omitempty"`
	AuthSNI         string `json:",omitempty"`
	AuthTimeout     time.Duration
	AckTimeout      time.Duration

	// Omit unset tracing fields to preserve the original snapshot version.
	TracingAddress       string   `json:",omitempty"` // OTLP gRPC host:port, empty disables tracing
	TracingServiceName   string   `json:",omitempty"`
	TracingSamplePercent *float64 `json:",omitempty"` // [0, 100], nil uses Envoy's default
	TracingEnvironment   string   `json:",omitempty"`
}

// Determinism must start at the innermost Any. Outer marshaling treats its
// already serialized contents as opaque bytes.
func pack(m proto.Message) (*anypb.Any, error) {
	a := new(anypb.Any)
	if err := anypb.MarshalFrom(a, m, proto.MarshalOptions{Deterministic: true}); err != nil {
		return nil, fmt.Errorf("encode %T: %w", m, err)
	}
	return a, nil
}

// typed is reserved for constants and validated inputs, including tracing.
func typed(m proto.Message) *anypb.Any {
	a, err := pack(m)
	if err != nil {
		panic(err)
	}
	return a
}

func address(host string, port uint32) *core.Address {
	return &core.Address{Address: &core.Address_SocketAddress{SocketAddress: &core.SocketAddress{Address: host, PortSpecifier: &core.SocketAddress_PortValue{PortValue: port}}}}
}
func upstream(name, host string, port uint32) *cluster.Cluster {
	kind := cluster.Cluster_STRICT_DNS
	if net.ParseIP(host) != nil {
		kind = cluster.Cluster_STATIC
	}
	return &cluster.Cluster{Name: name, ConnectTimeout: durationpb.New(5 * time.Second), ClusterDiscoveryType: &cluster.Cluster_Type{Type: kind}, LoadAssignment: &endpoint.ClusterLoadAssignment{ClusterName: name, Endpoints: []*endpoint.LocalityLbEndpoints{{LbEndpoints: []*endpoint.LbEndpoint{{HostIdentifier: &endpoint.LbEndpoint_Endpoint{Endpoint: &endpoint.Endpoint{Address: address(host, port)}}}}}}}}
}
func grpcUpstream(name, host string, port uint32) *cluster.Cluster {
	cl := upstream(name, host, port)
	cl.TypedExtensionProtocolOptions = map[string]*anypb.Any{
		"envoy.extensions.upstreams.http.v3.HttpProtocolOptions": typed(&upstreamhttp.HttpProtocolOptions{
			UpstreamProtocolOptions: &upstreamhttp.HttpProtocolOptions_ExplicitHttpConfig_{
				ExplicitHttpConfig: &upstreamhttp.HttpProtocolOptions_ExplicitHttpConfig{
					ProtocolConfig: &upstreamhttp.HttpProtocolOptions_ExplicitHttpConfig_Http2ProtocolOptions{Http2ProtocolOptions: &core.Http2ProtocolOptions{}},
				},
			},
		}),
	}
	return cl
}

func normalize(c Config) (Config, error) {
	if c.ListenerAddress == "" {
		c.ListenerAddress = "127.0.0.1"
	}
	if c.NodeID == "" || c.ListenerPort == 0 || c.ListenerPort > 65535 || c.AuthCluster == "" || c.AuthTimeout <= 0 || c.AckTimeout <= 0 {
		return c, fmt.Errorf("node, ports, cluster and positive timeouts are required")
	}
	if net.ParseIP(c.ListenerAddress) == nil {
		return c, fmt.Errorf("listener address must be an IP literal")
	}
	return normalizeTracing(c)
}

// AuthEndpoint validates the gRPC endpoint before selecting its TLS defaults.
func (c Config) AuthEndpoint() (string, uint32, error) {
	host, p, err := net.SplitHostPort(c.AuthAddress)
	if err != nil || !validGRPCHost(host, c.AuthAddress) {
		return "", 0, fmt.Errorf("invalid authorization address")
	}
	port, err := strconv.ParseUint(p, 10, 16)
	if err != nil || port == 0 {
		return "", 0, fmt.Errorf("invalid authorization port")
	}
	return host, uint32(port), nil
}

// BuildSnapshot returns a deterministic, internally consistent snapshot.
func BuildSnapshot(config Config, routes []Route) (*cache.Snapshot, error) {
	c, err := normalize(config)
	if err != nil {
		return nil, err
	}
	host, port, err := c.AuthEndpoint()
	if err != nil {
		return nil, err
	}
	if !utf8.ValidString(c.AuthCluster) || !utf8.ValidString(c.TracingServiceName) || (c.AuthTLS && !utf8.ValidString(c.AuthCAFile)) {
		return nil, fmt.Errorf("invalid UTF-8 in cluster or tracing configuration")
	}
	ac := grpcUpstream(c.AuthCluster, host, port)
	if c.AuthTLS {
		identity := c.AuthSNI
		if identity == "" {
			identity = host
		}
		if net.ParseIP(identity) == nil && !validGRPCHost(identity, identity) {
			return nil, fmt.Errorf("invalid authorization server identity")
		}
		identity = strings.TrimSuffix(identity, ".")
		ca := c.AuthCAFile
		if ca == "" {
			ca = defaultCAFile
		}
		ac.TransportSocket = grpcTLSSocket(identity, identity, ca)
	}
	clusters := []cachetypes.Resource{ac}
	jwt := &authn.JwtAuthentication{Providers: map[string]*authn.JwtProvider{}, RequirementMap: map[string]*authn.JwtRequirement{}}
	hasOtherPolicies := false
	rc := &route.RouteConfiguration{Name: "routes", VirtualHosts: []*route.VirtualHost{{Name: "default", Domains: []string{"*"}}}}
	profiles, err := routeProfiles(routes, jwt)
	if err != nil {
		return nil, err
	}
	for _, r := range profiles {
		clusters = append(clusters, r.cluster)
		if r.filters[corsFilter] != nil || r.filters[limitFilter] != nil || r.filters[rbacFilter] != nil {
			hasOtherPolicies = true
		}
		for _, m := range r.matchMethods {
			match := &route.RouteMatch{PathSpecifier: &route.RouteMatch_Prefix{Prefix: r.Path}}
			if m != "" {
				match.Headers = []*route.HeaderMatcher{{Name: ":method", HeaderMatchSpecifier: &route.HeaderMatcher_StringMatch{StringMatch: &matcher.StringMatcher{MatchPattern: &matcher.StringMatcher_Exact{Exact: m}}}}}
			}
			if m == "OPTIONS" && r.implicitPreflight {
				for _, name := range []string{"origin", "access-control-request-method"} {
					match.Headers = append(match.Headers, &route.HeaderMatcher{Name: name, HeaderMatchSpecifier: &route.HeaderMatcher_PresentMatch{PresentMatch: true}})
				}
			}
			rc.VirtualHosts[0].Routes = append(rc.VirtualHosts[0].Routes, &route.Route{Name: r.ID, Match: match, TypedPerFilterConfig: r.filters, Action: &route.Route_Route{Route: &route.RouteAction{ClusterSpecifier: &route.RouteAction_Cluster{Cluster: r.cluster.Name}}}})
		}
	}
	source := &core.ConfigSource{ResourceApiVersion: core.ApiVersion_V3, ConfigSourceSpecifier: &core.ConfigSource_Ads{Ads: &core.AggregatedConfigSource{}}}
	manager := &hcm.HttpConnectionManager{StatPrefix: "xds", RouteSpecifier: &hcm.HttpConnectionManager_Rds{Rds: &hcm.Rds{RouteConfigName: "routes", ConfigSource: source}}, HttpFilters: []*hcm.HttpFilter{
		{Name: "envoy.filters.http.ext_authz", ConfigType: &hcm.HttpFilter_TypedConfig{TypedConfig: typed(&auth.ExtAuthz{TransportApiVersion: core.ApiVersion_V3, FailureModeAllow: false, Services: &auth.ExtAuthz_GrpcService{GrpcService: &core.GrpcService{TargetSpecifier: &core.GrpcService_EnvoyGrpc_{EnvoyGrpc: &core.GrpcService_EnvoyGrpc{ClusterName: c.AuthCluster}}, Timeout: durationpb.New(c.AuthTimeout)}}})}},
		{Name: "envoy.filters.http.router", ConfigType: &hcm.HttpFilter_TypedConfig{TypedConfig: typed(&router.Router{})}},
	}}
	if c.TracingAddress != "" {
		collector, tracing := buildTracing(c)
		clusters = append(clusters, collector)
		manager.Tracing = tracing
	}
	if hasOtherPolicies {
		manager.HttpFilters = slices.Insert(manager.HttpFilters, 1, policyHTTPFilters()...)
	}
	if len(jwt.Providers) > 0 {
		if err := jwt.ValidateAll(); err != nil {
			return nil, fmt.Errorf("invalid JWT projection")
		}
		jwtConfig, err := pack(jwt)
		if err != nil {
			return nil, err
		}
		manager.HttpFilters = slices.Insert(manager.HttpFilters, 1, &hcm.HttpFilter{
			Name: jwtFilter, ConfigType: &hcm.HttpFilter_TypedConfig{TypedConfig: jwtConfig},
		})
	}
	managerConfig, err := pack(manager)
	if err != nil {
		return nil, err
	}
	l := &listener.Listener{Name: "listener", Address: address(c.ListenerAddress, c.ListenerPort), FilterChains: []*listener.FilterChain{{Filters: []*listener.Filter{{Name: "envoy.filters.network.http_connection_manager", ConfigType: &listener.Filter_TypedConfig{TypedConfig: managerConfig}}}}}}
	data, err := json.Marshal(struct {
		Config Config
		Routes []routeProfile
	}{c, profiles})
	if err != nil {
		return nil, fmt.Errorf("encode snapshot version: %w", err)
	}
	hash := sha256.Sum256(data)
	s, err := cache.NewSnapshot(hex.EncodeToString(hash[:16]), map[resource.Type][]cachetypes.Resource{resource.ClusterType: clusters, resource.RouteType: {rc}, resource.ListenerType: {l}})
	if err != nil {
		return nil, err
	}
	if err = s.Consistent(); err != nil {
		return nil, err
	}
	return s, nil
}
