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

const (
	publishedKongConfig = `
services:
- {id: s1, name: stoa-orders, host: orders.internal, tags: [stoa-managed, stoa-route-cat-1]}
- {id: s2, name: partner, host: partner.internal}
routes:
- {id: r1, name: stoa-orders-route, service: s1, paths: [/apis/orders], tags: [stoa-managed, stoa-route-cat-1]}
- {id: r2, name: partner-route, service: s2, paths: [/partner]}
`
	// The control plane sends the desired state without an "id" field.
	deletingDeployment = `"api_catalog_id":"cat-1","sync_status":"deleting","desired_generation":2,` +
		`"desired_state":{"api_catalog_id":"cat-1","api_id":"orders","api_name":"orders","activated":true}`
	undeployEvent = `{"deployment_id":"dep-1","gateway_instance_id":"own",` + deletingDeployment + `}`
	configAnswer  = `{"pending_deployments":[{"id":"dep-1",` + deletingDeployment + `},` +
		`{"id":"dep-2","api_catalog_id":"cat-2","sync_status":"error","desired_state":{}}]}`
)

// kongFixture is a control plane, without any live route by default, and a Kong gateway.
type kongFixture struct {
	agent        *Agent
	adminURL     string
	kongConfig   string // as last loaded; empty for a Kong with a database
	kongWrites   int
	acks         []SyncedRouteResult
	configStatus int
	routes       string // live routes, as JSON
}

func newKongFixture(t *testing.T, kongConfig string) *kongFixture {
	t.Helper()
	f := &kongFixture{kongConfig: kongConfig, configStatus: http.StatusOK, routes: `[]`}
	kong := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			f.kongWrites++
		}
		switch {
		case r.URL.Path == "/config" && f.kongConfig == "":
			w.WriteHeader(http.StatusBadRequest)
		case r.URL.Path == "/config" && r.Method == http.MethodGet:
			_ = json.NewEncoder(w).Encode(map[string]string{"config": f.kongConfig})
		case r.URL.Path == "/config":
			body, _ := io.ReadAll(r.Body)
			f.kongConfig = string(body) // JSON is also YAML
			w.WriteHeader(http.StatusCreated)
		}
	}))
	t.Cleanup(kong.Close)
	cp := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v1/internal/gateways/routes":
			_, _ = io.WriteString(w, f.routes)
		case "/v1/internal/gateways/own/config":
			w.WriteHeader(f.configStatus)
			_, _ = io.WriteString(w, configAnswer)
		case "/v1/internal/gateways/own/route-sync-ack":
			var payload RouteSyncAckPayload
			_ = json.NewDecoder(r.Body).Decode(&payload)
			f.acks = append(f.acks, payload.SyncedRoutes...)
		}
	}))
	t.Cleanup(cp.Close)
	f.adminURL = kong.URL
	f.agent = New(Config{ControlPlaneURL: cp.URL})
	f.agent.state.SetGatewayID("own")
	return f
}

func (f *kongFixture) undeploy() {
	d := f.agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL)
	d.Dispatch(context.Background(), rawEvent{Type: "undeploy", Data: []byte(undeployEvent)})
}

func (f *kongFixture) poll() {
	f.agent.RunRouteSync(context.Background(), adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL)
}

func TestRegressionKongRemovesUnpublishedRoute(t *testing.T) {
	for name, remove := range map[string]func(*kongFixture){"event": (*kongFixture).undeploy, "last route by polling": (*kongFixture).poll} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig)
			remove(f)
			if strings.Contains(f.kongConfig, "orders") || !strings.Contains(f.kongConfig, "partner-route") {
				t.Errorf("only the unpublished route should go: %s", f.kongConfig)
			}
			if len(f.acks) != 1 || f.acks[0].DeploymentID != "dep-1" || f.acks[0].Status != "removed" || f.acks[0].Generation != 2 {
				t.Errorf("want one removal of generation 2, got %+v", f.acks)
			}
		})
	}
}

func TestRegressionKongWithDatabaseReportsFailedRemoval(t *testing.T) {
	for name, remove := range map[string]func(*kongFixture){"event": (*kongFixture).undeploy, "polling": (*kongFixture).poll} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, "")
			remove(f)
			if len(f.acks) != 1 || f.acks[0].DeploymentID != "dep-1" || f.acks[0].Status != "failed" || f.acks[0].Error == "" {
				t.Errorf("a route left in place must be a failure, got %+v", f.acks)
			}
			if f.kongWrites != 0 {
				t.Errorf("nothing should be written: %d writes", f.kongWrites)
			}
		})
	}
}

func TestRegressionKongRouteSyncNeedsRemovals(t *testing.T) {
	f := newKongFixture(t, publishedKongConfig)
	f.configStatus = http.StatusInternalServerError
	f.poll()
	if _, _, ok := f.agent.state.streamContext(context.Background()); ok || len(f.acks) != 0 {
		t.Errorf("a cycle that cannot read the removals is not a complete sync: %+v", f.acks)
	}
}

func TestRegressionKongRepublicationKeepsPlugins(t *testing.T) {
	f := newKongFixture(t, publishedKongConfig+`
plugins:
- {id: p1, name: key-auth, service: s1}
- {id: p2, name: acl, route: r1}
`)
	// Published again after the removals were read.
	f.routes = `[{"id":"cat-1","deployment_id":"dep-1","name":"orders","path_prefix":"/apis/orders",` +
		`"backend_url":"http://new.internal","activated":true,"generation":3}]`
	f.poll()
	for _, want := range []string{"new.internal", `"r1"`, `"s1"`, "key-auth", "acl"} {
		if !strings.Contains(f.kongConfig, want) {
			t.Errorf("%s is missing after the publication: %s", want, f.kongConfig)
		}
	}
}
