package connect

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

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
