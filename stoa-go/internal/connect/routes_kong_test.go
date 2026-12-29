package connect

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

// TestRegressionKongRemovesOnlyWhatIsBeingDeleted: the route table has neither
// the deployments that are being deleted nor those in error. The first ones go,
// also when their event was lost; the others are still in use.
func TestRegressionKongRemovesOnlyWhatIsBeingDeleted(t *testing.T) {
	config := `{"_format_version":"3.0","services":[{"id":"s1","name":"stoa-a","tags":["stoa-managed","stoa-route-cat-1"]},{"id":"s2","name":"stoa-b","tags":["stoa-managed","stoa-route-cat-2"]}]}`
	kong := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost {
			body, _ := io.ReadAll(r.Body)
			config = string(body)
		}
		_ = json.NewEncoder(w).Encode(map[string]string{"config": config})
	}))
	defer kong.Close()
	var acks strings.Builder
	controlPlane := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method == http.MethodPost:
			_, _ = io.Copy(&acks, r.Body)
		case r.URL.Path == "/v1/internal/gateways/gw-1/config":
			_, _ = w.Write([]byte(`{"gateway_id":"gw-1","pending_deployments":[
				{"id":"dep-1","api_catalog_id":"cat-1","sync_status":"deleting","desired_generation":4},
				{"id":"dep-2","api_catalog_id":"cat-2","sync_status":"error","desired_generation":2}]}`))
		default:
			_, _ = w.Write([]byte(`[]`)) // the route table
		}
	}))
	defer controlPlane.Close()

	agent := New(Config{ControlPlaneURL: controlPlane.URL, GatewayAPIKey: "key"})
	agent.state.SetGatewayID("gw-1")
	agent.RunRouteSync(context.Background(), adapters.NewKongAdapter(adapters.AdapterConfig{}), kong.URL)

	if strings.Contains(config, "stoa-a") || !strings.Contains(config, "stoa-b") {
		t.Errorf("only the deployment that is being deleted should go: %s", config)
	}
	if got := acks.String(); !strings.Contains(got, `"dep-1"`) || !strings.Contains(got, `"removed"`) || !strings.Contains(got, `"generation":4`) || strings.Contains(got, "dep-2") {
		t.Errorf("unexpected acknowledgement: %s", got)
	}
}

// TestRegressionRefusedRouteDoesNotHoldBackTheStream: the control plane knows
// which route fails, so the events of the others must arrive in the end.
func TestRegressionRefusedRouteDoesNotHoldBackTheStream(t *testing.T) {
	kong := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(`{"config":"{_format_version: '3.0'}"}`))
	}))
	defer kong.Close()
	registered := ""
	controlPlane := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/v1/internal/gateways/routes" {
			_, _ = fmt.Fprintf(w, `[{"id":"cat-1","deployment_id":"dep-1","gateway_instance_id":%q,"name":"no-backend","activated":true}]`, registered)
			return
		}
		_, _ = fmt.Fprintf(w, `{"gateway_id":%q}`, registered)
	}))
	defer controlPlane.Close()

	agent := New(Config{ControlPlaneURL: controlPlane.URL, GatewayAPIKey: "key"})
	for _, id := range []string{"gw-1", "gw-2"} { // a new registration starts again
		registered = id
		agent.state.SetGatewayID(id)
		for attempt := 1; attempt <= 3; attempt++ {
			if _, _, ok := agent.state.streamContext(context.Background()); ok {
				t.Errorf("%s: the stream started before attempt %d", id, attempt)
			}
			agent.RunRouteSync(context.Background(), adapters.NewKongAdapter(adapters.AdapterConfig{}), kong.URL)
		}
		if _, _, ok := agent.state.streamContext(context.Background()); !ok {
			t.Errorf("%s: the stream never starts", id)
		}
	}
}

// A route that Kong refuses for a while comes back without any event: the control
// plane still sees it as synced, and announces nothing.
func TestRegressionRefusedRouteIsRetriedWhileStreaming(t *testing.T) {
	var refuse atomic.Bool
	refuse.Store(true)
	loaded := make(chan struct{}, 100)
	kong := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method == http.MethodGet:
			_, _ = w.Write([]byte(`{"config":"{_format_version: '3.0'}"}`))
		case refuse.Load():
			w.WriteHeader(http.StatusBadRequest)
		default:
			w.WriteHeader(http.StatusCreated)
			loaded <- struct{}{}
		}
	}))
	defer kong.Close()
	controlPlane := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/v1/internal/gateways/routes":
			_, _ = w.Write([]byte(`[{"id":"cat-1","deployment_id":"dep-1","gateway_instance_id":"gw-1","name":"orders","path_prefix":"/orders","backend_url":"http://orders.internal","activated":true,"require_auth":false}]`))
		case strings.HasSuffix(r.URL.Path, "/events"): // open and silent
			refuse.Store(false)
			w.Header().Set("Content-Type", "text/event-stream")
			w.WriteHeader(http.StatusOK)
			w.(http.Flusher).Flush()
			<-r.Context().Done()
		default:
			_, _ = w.Write([]byte(`{"gateway_id":"gw-1"}`))
		}
	}))
	defer controlPlane.Close()

	agent := New(Config{ControlPlaneURL: controlPlane.URL, GatewayAPIKey: "key"})
	agent.state.SetGatewayID("gw-1")
	agent.state.refusedRetry = 50 * time.Millisecond
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		defer close(done)
		runSSEStream(ctx, agent, adapters.NewKongAdapter(adapters.AdapterConfig{}), kong.URL, backoffPolicy{Initial: time.Millisecond, Max: time.Millisecond, Multiplier: 1})
	}()
	select {
	case <-loaded:
	case <-time.After(10 * time.Second):
		t.Error("the refused route is not retried while the stream is open")
	}
	cancel()
	<-done

	agent.RunRouteSync(context.Background(), adapters.NewKongAdapter(adapters.AdapterConfig{}), kong.URL)
	stream, stop, ok := agent.state.streamContext(context.Background())
	if !ok {
		t.Fatal("the stream should start")
	}
	defer stop()
	if _, limited := stream.Deadline(); limited {
		t.Error("the stream is still limited after a complete sync")
	}
}
