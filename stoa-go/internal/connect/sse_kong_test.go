package connect

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

func TestRegressionSSEEventKeepsTheOtherKongRoutes(t *testing.T) {
	// A Kong without a database gives back what was loaded last. JSON is YAML.
	config := `{"_format_version":"3.0","consumers":[{"id":"c1","username":"alice"}],"plugins":[{"id":"p1","name":"key-auth"}],
"services":[{"id":"s1","name":"stoa-first","tags":["stoa-managed","stoa-route-cat-1"]},{"id":"s2","name":"billing"}],
"routes":[{"id":"r1","name":"stoa-first-route","service":"s1","tags":["stoa-managed","stoa-route-cat-1"]},{"id":"r2","name":"billing-route","service":"s2"}]}`
	addIDs := strings.NewReplacer( // Kong gives an id to the new entities
		`"name":"stoa-orders"`, `"id":"stoa-orders","name":"stoa-orders"`,
		`"name":"stoa-orders-route"`, `"id":"r3","name":"stoa-orders-route"`)
	kong := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost {
			body, _ := io.ReadAll(r.Body)
			config = addIDs.Replace(string(body))
		}
		_ = json.NewEncoder(w).Encode(map[string]string{"config": config})
	}))
	defer kong.Close()
	var acks []string
	routes := `[]`
	pending := "" // catalog id of the removal that the control plane still waits for
	controlPlane := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodGet {
			if strings.HasSuffix(r.URL.Path, "/config") {
				_, _ = fmt.Fprintf(w, `{"gateway_id":"gw-1","pending_deployments":[{"id":"dep","api_catalog_id":%q,"sync_status":"deleting"}]}`, pending)
			} else {
				_, _ = fmt.Fprint(w, routes)
			}
			return
		}
		var ack struct {
			Routes []SyncedRouteResult `json:"synced_routes"`
		}
		_ = json.NewDecoder(r.Body).Decode(&ack)
		for _, result := range ack.Routes {
			acks = append(acks, result.DeploymentID+" "+result.Status)
		}
	}))
	defer controlPlane.Close()

	agent := New(Config{ControlPlaneURL: controlPlane.URL, GatewayAPIKey: "key"})
	agent.state.SetGatewayID("gw-1")
	dispatcher := agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), kong.URL)

	// The desired state as the control plane sends it: no id, name or path_prefix.
	// An event that does not tell whether the route is active is refused.
	const state = `{"api_name":"orders","api_id":"orders-v1","backend_url":"%s","methods":["GET"],"tenant_id":"acme","activated":true}`
	for _, step := range []struct{ event, status, catalogID, state, ack, routes string }{
		{"sync-deployment", "pending", "cat-2", fmt.Sprintf(state, "http://orders.internal"), "applied", "stoa-first-route billing-route stoa-orders-route"},
		{"sync-deployment", "pending", "cat-2", `{"api_name":"orders","api_id":"orders-v1","backend_url":"http://orders.internal","methods":["GET"]}`, "failed", "stoa-first-route billing-route stoa-orders-route"},
		{"sync-deployment", "pending", "cat-2", fmt.Sprintf(state, ""), "failed", "stoa-first-route billing-route stoa-orders-route"},
		{"sync-deployment", "pending", "", fmt.Sprintf(state, "http://orders.internal"), "failed", "stoa-first-route billing-route stoa-orders-route"},
		{"undeploy", "deleting", "", `{}`, "failed", "stoa-first-route billing-route stoa-orders-route"},
		{"undeploy", "deleting", "cat-2", `{}`, "removed", "stoa-first-route billing-route"},
		{"undeploy", "deleting", "cat-2", `{}`, "removed", "stoa-first-route billing-route"},
		{"undeploy", "deleting", "cat-1", `{}`, "removed", "billing-route"},
	} {
		acks, pending, routes = nil, step.catalogID, `[]`
		if step.ack == "applied" {
			routes = `[{"id":"cat-2","deployment_id":"dep","gateway_instance_id":"gw-1","name":"orders","tenant_id":"acme",` +
				`"path_prefix":"/apis/orders-v1","backend_url":"http://orders.internal","methods":["GET"],"activated":true}]`
		}
		data := fmt.Sprintf(`{"deployment_id":"dep","api_catalog_id":%q,"gateway_instance_id":"gw-1","sync_status":%q,"desired_state":%s}`,
			step.catalogID, step.status, step.state)
		dispatcher.Dispatch(context.Background(), rawEvent{Type: step.event, Data: []byte(data)})

		var loaded struct {
			Consumers, Services []struct{ Name, Username string }
			Routes              []struct {
				Name  string
				Paths []string
			}
		}
		if err := json.Unmarshal([]byte(config), &loaded); err != nil {
			t.Fatal(err)
		}
		var names []string
		for _, route := range loaded.Routes {
			names = append(names, route.Name)
			if route.Name == "stoa-orders-route" && strings.Join(route.Paths, " ") != "/apis/orders-v1" {
				t.Errorf("the route should have the path of the route table: %v", route.Paths)
			}
		}
		if got := strings.Join(names, " "); got != step.routes || len(loaded.Services) != len(names) || len(loaded.Consumers) != 1 {
			t.Fatalf("%s %s: got %s\nwant %s\nin %s", step.event, step.catalogID, got, step.routes, config)
		}
		if got := strings.Join(acks, ", "); got != "dep "+step.ack {
			t.Errorf("%s %s: got ack %q, want %q", step.event, step.catalogID, got, step.ack)
		}
	}
}

// The control plane requires authentication: an event must not publish a route
// that no plugin of Kong protects.
func TestRegressionSSEEventNeedsAProtectedRoute(t *testing.T) {
	for plugins, want := range map[string]string{"": "failed", "plugins: [{id: p1, name: key-auth}]": "applied"} {
		f := newKongFixture(t, publishedKongConfig+plugins)
		f.routes = `[{"id":"cat-9","deployment_id":"dep-9","gateway_instance_id":"own","name":"new","tenant_id":"acme",` +
			`"path_prefix":"/apis/new-v1","backend_url":"http://new.internal","activated":true}]`
		before := f.kongConfig
		f.agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL).Dispatch(context.Background(), rawEvent{
			Type: "sync-deployment", Data: []byte(`{"deployment_id":"dep-9","api_catalog_id":"cat-9","gateway_instance_id":"own","sync_status":"pending",` +
				`"desired_state":{"api_name":"new","api_id":"new-v1","backend_url":"http://new.internal","tenant_id":"acme","activated":true}}`)})
		if got := f.ack("dep-9").Status; got != want || (f.kongConfig == before) != (want == "failed") {
			t.Errorf("plugins %q: got ack %q, want %q, configuration %s", plugins, got, want, f.kongConfig)
		}
	}
}

// TestRegressionSSEEventWithoutActivationIsNotPublishedOnEnvoy: only Kong checks
// the field by itself, so the default must stay inactive for the others.
func TestRegressionSSEEventWithoutActivationIsNotPublishedOnEnvoy(t *testing.T) {
	for _, state := range []string{`{"api_id":"orders-v1"}`, `{"api_id":"orders-v1","activated":null}`} {
		var acks strings.Builder
		controlPlane := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
			_, _ = io.Copy(&acks, r.Body)
		}))
		agent := New(Config{ControlPlaneURL: controlPlane.URL, GatewayAPIKey: "key"})
		agent.state.SetGatewayID("gw-1")
		agent.newSSEDispatcher(&adapters.EnvoyAdapter{}, "").Dispatch(context.Background(), rawEvent{Type: "sync-deployment", Data: []byte(
			`{"deployment_id":"dep","api_catalog_id":"cat-1","gateway_instance_id":"gw-1","sync_status":"pending","desired_state":` + state + `}`)})
		controlPlane.Close()
		if got := acks.String(); !strings.Contains(got, `"failed"`) || !strings.Contains(got, "refusing route loss") {
			t.Errorf("%s: the route must be refused as inactive: %s", state, got)
		}
	}
}

// TestRegressionSSEEventIsNamedForKongOnly: with the name of the event, an adapter
// that finds an API by its name could change the one of another tenant.
func TestRegressionSSEEventIsNamedForKongOnly(t *testing.T) {
	controlPlane := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {}))
	defer controlPlane.Close()
	agent := New(Config{ControlPlaneURL: controlPlane.URL, GatewayAPIKey: "key"})
	agent.state.SetGatewayID("gw-1")
	adapter := &mockSyncAdapter{}
	agent.newSSEDispatcher(adapter, "http://gateway.internal").Dispatch(context.Background(), rawEvent{Type: "sync-deployment", Data: []byte(
		`{"deployment_id":"dep","api_catalog_id":"cat-1","gateway_instance_id":"gw-1","sync_status":"pending",` +
			`"desired_state":{"api_name":"orders","api_id":"orders-v1","tenant_id":"acme","activated":true}}`)})
	if len(adapter.syncedRoutes) != 1 {
		t.Fatalf("want one route, got %+v", adapter.syncedRoutes)
	}
	if route := adapter.syncedRoutes[0]; route.ID != "" || route.Name != "" || route.PathPrefix != "" {
		t.Errorf("the event was completed for another gateway than Kong: %+v", route)
	}
}
