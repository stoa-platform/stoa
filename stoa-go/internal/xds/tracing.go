package xds

import (
	"fmt"
	"math"
	"net"
	"regexp"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	cluster "github.com/envoyproxy/go-control-plane/envoy/config/cluster/v3"
	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	trace "github.com/envoyproxy/go-control-plane/envoy/config/trace/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	tls "github.com/envoyproxy/go-control-plane/envoy/extensions/transport_sockets/tls/v3"
	matcher "github.com/envoyproxy/go-control-plane/envoy/type/matcher/v3"
	tracingv3 "github.com/envoyproxy/go-control-plane/envoy/type/tracing/v3"
	typev3 "github.com/envoyproxy/go-control-plane/envoy/type/v3"
)

const collectorCluster = "otel_collector"

var dnsLabel = regexp.MustCompile(`^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$`)

func validGRPCHost(host, address string) bool {
	if strings.HasPrefix(address, "[") {
		return strings.Contains(host, ":") && net.ParseIP(host) != nil
	}
	host = strings.TrimSuffix(host, ".")
	if len(host) > 253 {
		return false
	}
	for label := range strings.SplitSeq(host, ".") {
		if !dnsLabel.MatchString(label) {
			return false
		}
	}
	return true
}

func normalizeTracing(c Config) (Config, error) {
	if !utf8.ValidString(c.TracingEnvironment) || utf8.RuneCountInString(c.TracingEnvironment) > 64 ||
		strings.IndexFunc(c.TracingEnvironment, unicode.IsControl) >= 0 {
		return c, fmt.Errorf("TracingEnvironment must be valid UTF-8 with at most 64 characters and no control characters")
	}
	if p := c.TracingSamplePercent; p != nil {
		if math.IsNaN(*p) || *p < 0 || *p > 100 {
			return c, fmt.Errorf("TracingSamplePercent must be a finite percentage in [0, 100]")
		}
		// NewServer retains the config for future snapshots.
		c.TracingSamplePercent = new(*p)
	}
	if c.TracingAddress == "" {
		c.TracingServiceName = ""
		c.TracingSamplePercent = nil
		c.TracingEnvironment = ""
		tracingEnabled.Set(0)
		tracingSamplePercent.Set(0)
		return c, nil
	}
	host, rawPort, err := net.SplitHostPort(c.TracingAddress)
	if err != nil || !validGRPCHost(host, c.TracingAddress) {
		return c, fmt.Errorf("TracingAddress must be host:port with a DNS name, IPv4 or bracketed IPv6 address")
	}
	if port, err := strconv.ParseUint(rawPort, 10, 16); err != nil || port == 0 {
		return c, fmt.Errorf("TracingAddress port must be decimal in [1, 65535]")
	}
	if c.AuthCluster == collectorCluster {
		return c, fmt.Errorf("AuthCluster %q conflicts with the tracing collector", collectorCluster)
	}
	return c, nil
}

func buildTracing(c Config) (*cluster.Cluster, *hcm.HttpConnectionManager_Tracing) {
	// normalizeTracing has already validated the address and port.
	host, rawPort, _ := net.SplitHostPort(c.TracingAddress)
	port, _ := strconv.ParseUint(rawPort, 10, 16)
	otel := &trace.OpenTelemetryConfig{
		GrpcService: &core.GrpcService{TargetSpecifier: &core.GrpcService_EnvoyGrpc_{
			EnvoyGrpc: &core.GrpcService_EnvoyGrpc{ClusterName: collectorCluster},
		}},
		ServiceName: c.TracingServiceName,
	}
	tracing := &hcm.HttpConnectionManager_Tracing{
		Provider: &trace.Tracing_Http{
			Name:       "envoy.tracers.opentelemetry",
			ConfigType: &trace.Tracing_Http_TypedConfig{TypedConfig: typed(otel)},
		},
	}
	// Envoy defaults random_sampling to 100% when the field is omitted.
	samplePercent := 100.0
	if c.TracingSamplePercent != nil {
		samplePercent = *c.TracingSamplePercent
		tracing.RandomSampling = &typev3.Percent{Value: samplePercent}
	}
	if c.TracingEnvironment != "" {
		tracing.CustomTags = []*tracingv3.CustomTag{{
			Tag: "deployment.environment",
			Type: &tracingv3.CustomTag_Literal_{
				Literal: &tracingv3.CustomTag_Literal{Value: c.TracingEnvironment},
			},
		}}
	}
	collector := grpcUpstream(collectorCluster, host, uint32(port))
	collector.TransportSocket = collectorTransportSocket(host)
	tracingEnabled.Set(1)
	tracingSamplePercent.Set(samplePercent)
	return collector, tracing
}

func collectorTransportSocket(host string) *core.TransportSocket {
	ip := net.ParseIP(host)
	if strings.EqualFold(host, "localhost") || ip.IsLoopback() {
		return nil
	}

	// SNI only accepts DNS names without a trailing dot (RFC 6066 §3).
	sni := strings.TrimSuffix(host, ".")
	identity := sni
	if ip != nil {
		sni = ""
		identity = ip.String()
	}
	return grpcTLSSocket(sni, identity, defaultCAFile)
}

const defaultCAFile = "/etc/ssl/certs/ca-certificates.crt"

func grpcTLSSocket(sni, identity, caFile string) *core.TransportSocket {
	sanType := tls.SubjectAltNameMatcher_DNS
	if ip := net.ParseIP(identity); ip != nil {
		identity, sanType = ip.String(), tls.SubjectAltNameMatcher_IP_ADDRESS
	}
	validation := &tls.CertificateValidationContext{
		TrustedCa: &core.DataSource{
			Specifier: &core.DataSource_Filename{Filename: caFile},
		},
		MatchTypedSubjectAltNames: []*tls.SubjectAltNameMatcher{{
			SanType: sanType,
			Matcher: &matcher.StringMatcher{MatchPattern: &matcher.StringMatcher_Exact{Exact: identity}},
		}},
	}
	ctx := &tls.UpstreamTlsContext{
		Sni: sni,
		CommonTlsContext: &tls.CommonTlsContext{
			AlpnProtocols:         []string{"h2"},
			ValidationContextType: &tls.CommonTlsContext_ValidationContext{ValidationContext: validation},
		},
	}
	return &core.TransportSocket{
		Name:       "envoy.transport_sockets.tls",
		ConfigType: &core.TransportSocket_TypedConfig{TypedConfig: typed(ctx)},
	}
}
