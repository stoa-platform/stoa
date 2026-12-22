package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"log"
	"net"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/stoa-platform/stoa-go/internal/xds"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/peer"
)

// verifiedEnvoyIdentity accepts only a URI SAN from a verified client chain.
// The discovery request's node.id is never an authentication input.
func verifiedEnvoyIdentity(ctx context.Context) (string, error) {
	p, ok := peer.FromContext(ctx)
	if !ok {
		return "", fmt.Errorf("verified client certificate required")
	}
	info, ok := p.AuthInfo.(credentials.TLSInfo)
	if !ok || len(info.State.VerifiedChains) == 0 || len(info.State.VerifiedChains[0]) == 0 {
		return "", fmt.Errorf("verified client certificate required")
	}
	uris := info.State.VerifiedChains[0][0].URIs
	if len(uris) != 1 {
		return "", fmt.Errorf("exactly one client URI SAN required")
	}
	return uris[0].String(), nil
}

type listenFunc func(network, address string) (net.Listener, error)

func serveEnvoy(ctx context.Context, listen listenFunc, addr string, cfg xds.Config, tlsConfig *tls.Config) (*xds.Server, net.Listener, error) {
	host, _, err := net.SplitHostPort(addr)
	if err != nil || net.ParseIP(host) == nil || !net.ParseIP(host).IsLoopback() {
		return nil, nil, fmt.Errorf("ADS address must use a loopback IP")
	}
	if tlsConfig == nil || tlsConfig.ClientAuth != tls.RequireAndVerifyClientCert || tlsConfig.ClientCAs == nil {
		return nil, nil, fmt.Errorf("ADS requires mutual TLS")
	}
	g := grpc.NewServer(grpc.Creds(credentials.NewTLS(tlsConfig)))
	s, err := xds.NewServer(cfg, g, verifiedEnvoyIdentity)
	if err != nil {
		g.Stop()
		return nil, nil, err
	}
	l, err := listen("tcp", addr)
	if err != nil {
		s.Close()
		return nil, nil, err
	}
	stop := context.AfterFunc(ctx, s.Close)
	go func() {
		defer stop()
		if err := g.Serve(l); err != nil && ctx.Err() == nil {
			log.Printf("ADS serve: %v", err)
		}
		s.Close()
	}()
	return s, l, nil
}

func envoyConfigFromEnv() (xds.Config, error) {
	port, err := strconv.ParseUint(os.Getenv("STOA_ENVOY_LISTENER_PORT"), 10, 16)
	if err != nil || port == 0 {
		return xds.Config{}, fmt.Errorf("STOA_ENVOY_LISTENER_PORT must be in [1, 65535]")
	}
	cfg := xds.Config{
		NodeID: os.Getenv("STOA_ENVOY_NODE_URI"), ListenerPort: uint32(port),
		AuthCluster: "authorization", AuthAddress: os.Getenv("STOA_ENVOY_AUTH_ADDRESS"),
		AuthTimeout: time.Second, AckTimeout: 5 * time.Second,
		AuthCAFile: os.Getenv("STOA_ENVOY_AUTH_CA_FILE"), AuthSNI: os.Getenv("STOA_ENVOY_AUTH_SNI"),
	}
	if cfg.AuthAddress == "" {
		cfg.AuthAddress = os.Getenv("STOA_ENVOY_AUTH_ADDR")
	}
	host, _, err := cfg.AuthEndpoint()
	if err != nil {
		return cfg, err
	}
	cfg.AuthTLS = !net.ParseIP(host).IsLoopback() && !strings.EqualFold(host, "localhost")
	if v := os.Getenv("STOA_ENVOY_AUTH_TLS"); v != "" {
		cfg.AuthTLS, err = strconv.ParseBool(v)
		if err != nil {
			return cfg, fmt.Errorf("STOA_ENVOY_AUTH_TLS must be a boolean")
		}
	}
	if cfg.AuthTLS && cfg.AuthCAFile != "" {
		data, err := os.ReadFile(cfg.AuthCAFile)
		if err != nil {
			return cfg, fmt.Errorf("load STOA_ENVOY_AUTH_CA_FILE: %w", err)
		}
		if !x509.NewCertPool().AppendCertsFromPEM(data) {
			return cfg, fmt.Errorf("invalid STOA_ENVOY_AUTH_CA_FILE")
		}
	}
	return cfg, nil
}

func startEnvoy(ctx context.Context, listen listenFunc) (*xds.Server, error) {
	addr := os.Getenv("STOA_ENVOY_ADS_ADDR")
	if addr == "" {
		addr = "127.0.0.1:18000"
	}
	cfg, err := envoyConfigFromEnv()
	if err != nil {
		return nil, err
	}
	cert, err := tls.LoadX509KeyPair(os.Getenv("STOA_ENVOY_TLS_CERT"), os.Getenv("STOA_ENVOY_TLS_KEY"))
	if err != nil {
		return nil, fmt.Errorf("load ADS server TLS certificate: %w", err)
	}
	ca, err := os.ReadFile(os.Getenv("STOA_ENVOY_CLIENT_CA"))
	if err != nil {
		return nil, fmt.Errorf("load ADS client CA: %w", err)
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(ca) {
		return nil, fmt.Errorf("invalid ADS client CA")
	}
	s, _, err := serveEnvoy(ctx, listen, addr, cfg, &tls.Config{MinVersion: tls.VersionTLS13, Certificates: []tls.Certificate{cert}, ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: pool})
	return s, err
}
