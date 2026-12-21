package xds

import (
	"fmt"
	"math"
	"net"
	"regexp"
	"strconv"
	"strings"

	cluster "github.com/envoyproxy/go-control-plane/envoy/config/cluster/v3"
	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	trace "github.com/envoyproxy/go-control-plane/envoy/config/trace/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	typev3 "github.com/envoyproxy/go-control-plane/envoy/type/v3"
)

const collectorCluster = "otel_collector"

var dnsLabel = regexp.MustCompile(`^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$`)

func validCollectorHost(host, address string) bool {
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
		return c, nil
	}
	host, rawPort, err := net.SplitHostPort(c.TracingAddress)
	if err != nil || !validCollectorHost(host, c.TracingAddress) {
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
	if c.TracingSamplePercent != nil {
		tracing.RandomSampling = &typev3.Percent{Value: *c.TracingSamplePercent}
	}
	return grpcUpstream(collectorCluster, host, uint32(port)), tracing
}
