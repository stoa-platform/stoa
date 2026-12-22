package main

import (
	"context"
	"crypto/x509"
	"encoding/json"
	"encoding/pem"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	discovery "github.com/envoyproxy/go-control-plane/envoy/service/discovery/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	"github.com/stoa-platform/stoa-go/internal/connect"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/test/bufconn"
)

type cpTransport func(*http.Request) (*http.Response, error)

func (f cpTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestRegressionCAB3308EnvoyRuntime(t *testing.T) {
	serverTLS, clientTLS := envoyTLS(t)
	cert := serverTLS.Certificates[0]
	key, err := x509.MarshalPKCS8PrivateKey(cert.PrivateKey)
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	write := func(name, kind string, der []byte) {
		path := filepath.Join(dir, name)
		if err := os.WriteFile(path, pem.EncodeToMemory(&pem.Block{Type: kind, Bytes: der}), 0600); err != nil {
			t.Fatal(err)
		}
		t.Setenv(name, path)
	}
	write("STOA_ENVOY_TLS_CERT", "CERTIFICATE", cert.Certificate[0])
	write("STOA_ENVOY_TLS_KEY", "PRIVATE KEY", key)
	write("STOA_ENVOY_CLIENT_CA", "CERTIFICATE", cert.Certificate[1])
	for k, v := range map[string]string{
		"STOA_GATEWAY_TYPE": "envoy", "STOA_ENVOY_NODE_URI": "spiffe://example.org/envoy",
		"STOA_ENVOY_LISTENER_PORT": "8080", "STOA_ENVOY_AUTH_ADDRESS": "127.0.0.1:9000",
		"STOA_ENVOY_AUTH_TLS": "", "STOA_ENVOY_ADS_ADDR": "127.0.0.1:18000",
		"STOA_CONNECT_PORT": "8090", "STOA_WEBHOOK_ADDR": ":8091", "STOA_WEBHOOK_SECRET": "test-only",
		"OTEL_EXPORTER_OTLP_ENDPOINT": "", "VAULT_ADDR": "", "STOA_SSE_ENABLED": "true",
		"STOA_DISCOVERY_INTERVAL": "1h", "STOA_ENVOY_AUTH_CA_FILE": "", "STOA_ENVOY_AUTH_SNI": "",
	} {
		t.Setenv(k, v)
	}
	register := make(chan struct{})
	events := make(chan struct{}, 1)
	old := http.DefaultTransport
	http.DefaultTransport = cpTransport(func(r *http.Request) (*http.Response, error) {
		w := httptest.NewRecorder()
		switch r.URL.Path {
		case "/v1/internal/gateways/register":
			select {
			case <-register:
			case <-r.Context().Done():
				return nil, r.Context().Err()
			}
			_, _ = io.WriteString(w, `{"id":"gw"}`)
		case "/v1/internal/gateways/gw/config":
			_, _ = io.WriteString(w, `{"pending_policies":[],"pending_deployments":[]}`)
		case "/v1/internal/gateways/gw/events":
			events <- struct{}{}
			<-r.Context().Done()
			return nil, r.Context().Err()
		default:
			t.Errorf("unexpected CP request %s", r.URL.Path)
		}
		return w.Result(), nil
	})
	defer func() { http.DefaultTransport = old }()
	admin, webhook, ads := bufconn.Listen(1<<20), bufconn.Listen(1<<20), bufconn.Listen(1<<20)
	listeners := map[string]*bufconn.Listener{":8090": admin, ":8091": webhook, "127.0.0.1:18000": ads}
	listen := func(_, addr string) (net.Listener, error) { return listeners[addr], nil }
	ctx, cancel := context.WithTimeout(t.Context(), 8*time.Second)
	done := make(chan error, 1)
	go func() {
		done <- run(ctx, connect.Config{ControlPlaneURL: "http://cp", GatewayAPIKey: "test", HeartbeatInterval: time.Hour}, listen)
	}()
	defer func() {
		cancel()
		select {
		case err := <-done:
			if err != nil {
				t.Error(err)
			}
		case <-time.After(3 * time.Second):
			t.Error("runtime did not stop")
		}
		for addr, l := range listeners {
			probe, stop := context.WithTimeout(t.Context(), time.Second)
			c, err := l.DialContext(probe)
			if probe.Err() != nil {
				t.Errorf("%s listener did not close", addr)
			}
			stop()
			if err == nil {
				_ = c.Close()
				t.Errorf("%s still open", addr)
			}
		}
	}()
	client := http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, addr string) (net.Conn, error) {
		if addr == "admin:80" {
			return admin.DialContext(ctx)
		}
		return webhook.DialContext(ctx)
	}}}
	request := func(url, key, value string, want int) int {
		t.Helper()
		method := "GET"
		if strings.HasSuffix(url, "/webhook/events") {
			method = "POST"
		}
		req, err := http.NewRequestWithContext(ctx, method, "http://"+url, strings.NewReader(`{"events":[]}`))
		if err != nil {
			t.Fatal(err)
		}
		if key != "" {
			req.Header.Set(key, value)
		}
		resp, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer func() { _ = resp.Body.Close() }()
		body, err := io.ReadAll(resp.Body)
		if err != nil || want != 0 && resp.StatusCode != want {
			t.Fatalf("%s: %d %s %v", url, resp.StatusCode, body, err)
		}
		if url == "admin/metrics" && !strings.Contains(string(body), "stoa_xds_streams_active") {
			t.Fatal("missing xDS metrics")
		}
		if strings.Contains(url, "health") || strings.Contains(url, "readyz") {
			var data map[string]any
			if json.Unmarshal(body, &data) != nil || data["status"] == nil {
				t.Fatalf("invalid probe %s", body)
			}
			if url == "admin/healthz" && data["status"] != "alive" {
				t.Fatalf("liveness: %s", body)
			}
			if url == "admin/readyz" {
				switch resp.StatusCode {
				case 503:
					if data["initial_sync"] != false || data["status"] != "not_ready" || data["reason"] == "" {
						t.Fatalf("premature readiness: %s", body)
					}
				case 200:
					if data["registered"] != true || data["initial_sync"] != true || data["xds_ready"] != true {
						t.Fatalf("incomplete readiness: %s", body)
					}
				default:
					t.Fatalf("unexpected readiness response: %s", body)
				}
			}
			if url == "admin/health" && (data["registered"] != true || data["ready"] != true || data["gateway_id"] != "gw") {
				t.Fatalf("health: %s", body)
			}
		}
		return resp.StatusCode
	}
	request("admin/healthz", "", "", 200)
	request("admin/readyz", "", "", 503)
	request("admin/metrics", "", "", 200)
	request("admin/webhook/events", "", "", 404)
	request("webhook/metrics", "", "", 404)
	request("webhook/webhook/events", "", "", 401)
	request("webhook/webhook/events", "Authorization", "Bearer incorrect", 401)
	request("webhook/webhook/events", "Authorization", "Bearer test-only", 200)
	request("webhook/webhook/events", "X-Stoa-Webhook-Secret", "test-only", 200)
	close(register)
	conn, err := grpc.NewClient("passthrough:///ads", grpc.WithTransportCredentials(credentials.NewTLS(clientTLS)), grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) { return ads.DialContext(ctx) }))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = conn.Close() }()
	stream, err := discovery.NewAggregatedDiscoveryServiceClient(conn).StreamAggregatedResources(ctx)
	if err != nil {
		t.Fatal(err)
	}
	for _, kind := range []string{resource.ClusterType, resource.ListenerType, resource.RouteType} {
		if err := stream.Send(&discovery.DiscoveryRequest{Node: &core.Node{Id: "envoy"}, TypeUrl: kind}); err != nil {
			t.Fatal(err)
		}
		resp, err := stream.Recv()
		if err != nil {
			t.Fatal(err)
		}
		request("admin/readyz", "", "", 503)
		if err := stream.Send(&discovery.DiscoveryRequest{TypeUrl: kind, VersionInfo: resp.VersionInfo, ResponseNonce: resp.Nonce}); err != nil {
			t.Fatal(err)
		}
	}
	select {
	case <-events:
	case <-ctx.Done():
		t.Fatal("SSE did not start")
	}
	for request("admin/readyz", "", "", 0) != 200 {
		time.Sleep(time.Millisecond)
	}
	request("admin/health", "", "", 200)
	cancel()
}

func TestWebhookRequiresSecret(t *testing.T) {
	w := httptest.NewRecorder()
	webhookHandler("", nil).ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/webhook/events", nil))
	if w.Code != http.StatusUnauthorized {
		t.Fatal("empty secret accepted")
	}
	t.Setenv("STOA_WEBHOOK_ADDR", ":8091")
	t.Setenv("STOA_WEBHOOK_SECRET", "")
	if err := run(t.Context(), connect.Config{}, net.Listen); err == nil || !strings.Contains(err.Error(), "STOA_WEBHOOK_SECRET") {
		t.Fatalf("expected secret error, got %v", err)
	}
}

func TestAuthorizationEnvironment(t *testing.T) {
	t.Setenv("STOA_ENVOY_LISTENER_PORT", "8080")
	t.Setenv("STOA_ENVOY_AUTH_CA_FILE", "")
	t.Setenv("STOA_ENVOY_AUTH_SNI", "")
	for _, tt := range []struct {
		addr, override string
		want           bool
	}{
		{"127.0.0.1:9000", "", false},
		{"localhost:9000", "", false},
		{"[::1]:9000", "", false},
		{"auth.internal:443", "", true},
		{"192.0.2.1:443", "", true},
		{"localhost:9000", "true", true},
		{"auth.internal:443", "false", false},
	} {
		t.Setenv("STOA_ENVOY_AUTH_ADDRESS", tt.addr)
		t.Setenv("STOA_ENVOY_AUTH_TLS", tt.override)
		cfg, err := envoyConfigFromEnv()
		if err != nil || cfg.AuthTLS != tt.want {
			t.Errorf("%+v: %v %v", tt, cfg.AuthTLS, err)
		}
	}
	t.Setenv("STOA_ENVOY_AUTH_ADDRESS", "")
	t.Setenv("STOA_ENVOY_AUTH_ADDR", "auth.internal:443")
	t.Setenv("STOA_ENVOY_AUTH_TLS", "")
	if cfg, err := envoyConfigFromEnv(); err != nil || !cfg.AuthTLS || cfg.AuthAddress != "auth.internal:443" {
		t.Fatal("missing legacy address support")
	}
	t.Setenv("STOA_ENVOY_AUTH_ADDRESS", "bad host:443")
	if _, err := envoyConfigFromEnv(); err == nil {
		t.Fatal("accepted invalid authorization address")
	}
	t.Setenv("STOA_ENVOY_AUTH_ADDRESS", "auth.internal:443")
	t.Setenv("STOA_ENVOY_AUTH_TLS", "invalid")
	if _, err := envoyConfigFromEnv(); err == nil {
		t.Fatal("accepted invalid TLS setting")
	}
	t.Setenv("STOA_ENVOY_AUTH_TLS", "true")
	t.Setenv("STOA_ENVOY_AUTH_CA_FILE", filepath.Join(t.TempDir(), "missing"))
	if _, err := envoyConfigFromEnv(); err == nil {
		t.Fatal("accepted missing CA")
	}
}

func TestReadinessRequiresBothCycles(t *testing.T) {
	old := http.DefaultTransport
	defer func() { http.DefaultTransport = old }()
	allowRoutes := false
	id := "first"
	http.DefaultTransport = cpTransport(func(r *http.Request) (*http.Response, error) {
		w := httptest.NewRecorder()
		switch r.URL.Path {
		case "/v1/internal/gateways/register":
			_ = json.NewEncoder(w).Encode(map[string]string{"id": id})
		case "/v1/internal/gateways/first/config":
			_, _ = io.WriteString(w, `{}`)
		case "/v1/internal/gateways/routes":
			if !allowRoutes {
				w.WriteHeader(503)
			} else {
				_, _ = io.WriteString(w, `[]`)
			}
		default:
			t.Fatalf("unexpected %s", r.URL.Path)
		}
		return w.Result(), nil
	})
	agent := connect.New(connect.Config{ControlPlaneURL: "http://cp", GatewayAPIKey: "test"})
	handler := adminHandler(agent, false, nil)
	check := func(want int) {
		t.Helper()
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest("GET", "/readyz", nil))
		if w.Code != want {
			t.Fatalf("want %d got %d %s", want, w.Code, w.Body)
		}
	}
	ctx := t.Context()
	if err := agent.Register(ctx, "8090"); err != nil {
		t.Fatal(err)
	}
	agent.RunSync(ctx, nil, "")
	agent.RunRouteSync(ctx, nil, "")
	check(503)
	allowRoutes = true
	agent.RunRouteSync(ctx, nil, "")
	check(200)
	id = "second"
	if err := agent.Register(ctx, "8090"); err != nil {
		t.Fatal(err)
	}
	agent.RunRouteSync(ctx, nil, "")
	check(503)
}

func TestStandaloneReadiness(t *testing.T) {
	agent := connect.New(connect.Config{})
	w := httptest.NewRecorder()
	adminHandler(agent, true, nil).ServeHTTP(w, httptest.NewRequest("GET", "/readyz", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), `"registered":false`) {
		t.Fatalf("standalone: %s", w.Body)
	}
}

func TestDeploymentStreamRetriesInitialSync(t *testing.T) {
	t.Setenv("STOA_SSE_RECONNECT_INTERVAL", "1ms")
	old := http.DefaultTransport
	defer func() { http.DefaultTransport = old }()
	attempts := 0
	subscribed := make(chan int, 1)
	http.DefaultTransport = cpTransport(func(r *http.Request) (*http.Response, error) {
		w := httptest.NewRecorder()
		switch r.URL.Path {
		case "/v1/internal/gateways/register":
			_, _ = io.WriteString(w, `{"id":"gw"}`)
		case "/v1/internal/gateways/routes":
			attempts++
			if attempts == 1 {
				w.WriteHeader(503)
			} else {
				_, _ = io.WriteString(w, `[]`)
			}
		case "/v1/internal/gateways/gw/events":
			subscribed <- attempts
			<-r.Context().Done()
			return nil, r.Context().Err()
		default:
			t.Errorf("unexpected %s", r.URL.Path)
		}
		return w.Result(), nil
	})
	agent := connect.New(connect.Config{ControlPlaneURL: "http://cp", GatewayAPIKey: "test"})
	ctx, cancel := context.WithTimeout(t.Context(), 2*time.Second)
	defer func() { cancel(); agent.Wait() }()
	if err := agent.Register(ctx, "8090"); err != nil {
		t.Fatal(err)
	}
	agent.StartDeploymentStream(ctx, nil, "gateway", connect.SSEConfigFromEnv())
	select {
	case count := <-subscribed:
		if count != 2 {
			t.Fatalf("subscribed after %d attempts", count)
		}
	case <-ctx.Done():
		t.Fatal("did not recover from initial fetch failure")
	}
}
