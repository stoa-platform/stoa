package connect

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

type fakeWMAPI struct {
	ID       string `json:"id"`
	Name     string `json:"apiName"`
	IsActive bool   `json:"isActive"`
	usedBy   int    // applications associated with the API
}

// webMethodsFixture is a control plane and a webMethods gateway. The gateway follows the
// published API Gateway Service Management specification: it only deletes an inactive API,
// needs forceDelete when an application uses it, and answers 200 when it did not delete it.
type webMethodsFixture struct {
	agent        *Agent
	adapter      *adapters.WebMethodsAdapter
	adminURL     string
	apis         []*fakeWMAPI
	calls        []string // writes received by the gateway
	deleteStatus int      // forced answer to DELETE
	writeStatus  int      // forced answer to POST and PUT of an API
	configStatus int
	config       string
	routes       string
	acks         []SyncedRouteResult
	registered   RegistrationPayload
}

func deployment(id, catalogID, name, status string, generation int) string {
	return fmt.Sprintf(`{"id":%q,"api_catalog_id":%q,"sync_status":%q,"desired_generation":%d,"desired_state":{"api_catalog_id":%q,"api_name":%q,"activated":true}}`,
		id, catalogID, status, generation, catalogID, name)
}

func gatewayConfig(deployments ...string) string {
	return `{"gateway_id":"own","pending_deployments":[` + strings.Join(deployments, ",") + `]}`
}

func liveRoute(id, name string, generation int) string {
	return fmt.Sprintf(`{"id":"cat-%s","deployment_id":%q,"gateway_instance_id":"own","name":%q,"path_prefix":"/apis/x","backend_url":"http://backend.internal","spec_hash":"h1","activated":true,"generation":%d}`,
		id, id, name, generation)
}

func newWebMethodsFixture(t *testing.T) *webMethodsFixture {
	t.Helper()
	f := &webMethodsFixture{
		adapter:      adapters.NewWebMethodsAdapter(adapters.AdapterConfig{}),
		apis:         []*fakeWMAPI{{"wm-1", "stoa-Orders-API", true, 1}, {"wm-2", "stoa-Billing", true, 0}, {"wm-3", "Orders API", true, 0}},
		configStatus: http.StatusOK,
		config:       gatewayConfig(deployment("dep-1", "cat-1", "Orders API", "deleting", 2), deployment("dep-2", "cat-2", "Billing", "synced", 1)),
		routes:       "[]",
	}
	gateway := httptest.NewServer(http.HandlerFunc(f.serveGateway))
	t.Cleanup(gateway.Close)
	cp := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v1/internal/gateways/register":
			_ = json.NewDecoder(r.Body).Decode(&f.registered)
			_, _ = io.WriteString(w, `{"id":"own"}`)
		case "/v1/internal/gateways/routes":
			_, _ = io.WriteString(w, f.routes)
		case "/v1/internal/gateways/own/config":
			w.WriteHeader(f.configStatus)
			_, _ = io.WriteString(w, f.config)
		case "/v1/internal/gateways/own/route-sync-ack":
			var payload RouteSyncAckPayload
			_ = json.NewDecoder(r.Body).Decode(&payload)
			f.acks = append(f.acks, payload.SyncedRoutes...)
		}
	}))
	t.Cleanup(cp.Close)
	f.adminURL = gateway.URL
	f.agent = New(Config{ControlPlaneURL: cp.URL})
	f.agent.state.SetGatewayID("own")
	return f
}

func (f *webMethodsFixture) serveGateway(w http.ResponseWriter, r *http.Request) {
	const base = "/rest/apigateway/apis"
	id, action, _ := strings.Cut(strings.TrimPrefix(strings.TrimPrefix(r.URL.Path, base), "/"), "/")
	if r.Method != http.MethodGet {
		f.calls = append(f.calls, strings.TrimSpace(r.Method+" "+id+" "+action))
	}
	if r.Method == http.MethodGet && id == "" {
		_ = json.NewEncoder(w).Encode(map[string]any{"apiResponse": f.apis})
		return
	}
	if f.writeStatus != 0 && action == "" && (r.Method == http.MethodPost || r.Method == http.MethodPut) {
		w.WriteHeader(f.writeStatus)
		return
	}
	if r.Method == http.MethodPost {
		var body struct {
			Name string `json:"apiName"`
		}
		_ = json.NewDecoder(r.Body).Decode(&body)
		api := &fakeWMAPI{ID: fmt.Sprintf("wm-%d", len(f.calls)+100), Name: body.Name}
		f.apis = append(f.apis, api)
		w.WriteHeader(http.StatusCreated)
		_ = json.NewEncoder(w).Encode(api)
		return
	}
	i := slices.IndexFunc(f.apis, func(api *fakeWMAPI) bool { return api.ID == id })
	if i < 0 {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	api := f.apis[i]
	switch {
	case r.Method == http.MethodDelete && f.deleteStatus != 0:
		w.WriteHeader(f.deleteStatus)
	case r.Method == http.MethodDelete && api.IsActive:
		w.WriteHeader(http.StatusBadRequest)
	case r.Method == http.MethodDelete && api.usedBy > 0 && r.URL.Query().Get("forceDelete") != "true":
		_, _ = io.WriteString(w, `{"apiResponse":[{"apiId":"`+id+`","error":"used by an application"}]}`)
	case r.Method == http.MethodDelete:
		f.apis = slices.Delete(f.apis, i, i+1)
		w.WriteHeader(http.StatusNoContent)
	case action == "activate" || action == "deactivate":
		api.IsActive = action == "activate"
	default:
		_ = json.NewEncoder(w).Encode(api)
	}
}

func (f *webMethodsFixture) poll() {
	f.agent.RunRouteSync(context.Background(), f.adapter, f.adminURL)
}

func (f *webMethodsFixture) undeployEvent() {
	f.agent.newSSEDispatcher(f.adapter, f.adminURL).Dispatch(context.Background(), rawEvent{Type: "undeploy", Data: []byte(undeployEvent)})
}

// served names the APIs that can be called on the gateway.
func (f *webMethodsFixture) served() string {
	var names []string
	for _, api := range f.apis {
		if api.IsActive {
			names = append(names, api.Name)
		}
	}
	return strings.Join(names, ", ")
}

func (f *webMethodsFixture) lastAck(t *testing.T, deploymentID string) SyncedRouteResult {
	t.Helper()
	for _, ack := range slices.Backward(f.acks) {
		if ack.DeploymentID == deploymentID {
			return ack
		}
	}
	t.Fatalf("no acknowledgement for %s: %+v", deploymentID, f.acks)
	return SyncedRouteResult{}
}

func TestRegressionWebMethodsRemovesUnpublishedRoute(t *testing.T) {
	for name, remove := range map[string]func(*webMethodsFixture){"polling": (*webMethodsFixture).poll, "event": (*webMethodsFixture).undeployEvent} {
		t.Run(name, func(t *testing.T) {
			f := newWebMethodsFixture(t)
			remove(f)
			if got := f.served(); got != "stoa-Billing, Orders API" || len(f.apis) != 2 {
				t.Errorf("only the removed API should go, still served: %s", got)
			}
			if ack := f.lastAck(t, "dep-1"); ack.Status != "removed" || ack.Generation != 2 || len(f.acks) != 1 {
				t.Errorf("want one removal of generation 2, got %+v", f.acks)
			}
		})
	}
}

func TestRegressionWebMethodsConfirmsAnAPIAlreadyGone(t *testing.T) {
	f := newWebMethodsFixture(t)
	f.apis = f.apis[1:]
	f.poll()
	if ack := f.lastAck(t, "dep-1"); ack.Status != "removed" || len(f.calls) != 0 {
		t.Errorf("want a confirmation without any write, got %+v, %v", ack, f.calls)
	}
}

func TestRegressionWebMethodsRetriesARefusedRemoval(t *testing.T) {
	// 200 carries the error of an API that was not deleted.
	for _, status := range []int{http.StatusOK, http.StatusBadRequest, http.StatusUnauthorized, http.StatusInternalServerError} {
		t.Run(fmt.Sprint(status), func(t *testing.T) {
			f := newWebMethodsFixture(t)
			f.agent.state.markSynced("own", routesSynced)
			f.deleteStatus = status
			f.poll()
			if ack := f.lastAck(t, "dep-1"); ack.Status != "failed" || !strings.Contains(ack.Error, fmt.Sprint(status)) {
				t.Errorf("a refused removal must be a failure: %+v", ack)
			}
			if _, _, ok := f.agent.state.streamContext(context.Background()); ok {
				t.Error("nothing announces a refused removal again: the stream must stop for a new sync")
			}
			f.deleteStatus = 0
			f.poll()
			if ack := f.lastAck(t, "dep-1"); ack.Status != "removed" || len(f.apis) != 2 {
				t.Errorf("want the removal at the next sync, got %+v", ack)
			}
		})
	}
}

// webMethods finds an API by its name, which another deployment can share.
func TestRegressionWebMethodsRemovalKeepsTheAPIOfAnotherDeployment(t *testing.T) {
	removal := deployment("dep-1", "cat-1", "Orders API", "deleting", 2)
	for name, tc := range map[string]struct {
		other, routes string
		writeStatus   int
		want          string
	}{
		"published":            {deployment("dep-9", "cat-9", "Orders API", "synced", 1), liveRoute("dep-9", "Orders API", 1), 0, "removed"},
		"same webMethods name": {deployment("dep-9", "cat-9", "Orders/API", "synced", 1), liveRoute("dep-9", "Orders/API", 1), 0, "removed"},
		"published again":      {deployment("dep-2", "cat-2", "Billing", "synced", 1), liveRoute("dep-1", "Orders API", 3), 0, "removed"},
		"not written":          {deployment("dep-9", "cat-9", "Orders API", "synced", 1), liveRoute("dep-9", "Orders API", 1), http.StatusInternalServerError, "failed"},
		"in error":             {deployment("dep-9", "cat-9", "Orders API", "error", 1), "", 0, "failed"}, // not in the route table
	} {
		t.Run(name, func(t *testing.T) {
			f := newWebMethodsFixture(t)
			f.config, f.routes, f.writeStatus = gatewayConfig(removal, tc.other), "["+tc.routes+"]", tc.writeStatus
			f.poll()
			if !strings.Contains(f.served(), "stoa-Orders-API") || slices.Contains(f.calls, "PUT wm-1 deactivate") {
				t.Errorf("the API of the other deployment was touched: %s, %v", f.served(), f.calls)
			}
			i := slices.IndexFunc(f.acks, func(ack SyncedRouteResult) bool { return ack.Generation == 2 })
			if i < 0 || f.acks[i].DeploymentID != "dep-1" || f.acks[i].Status != tc.want {
				t.Errorf("want the removal %s, got %+v", tc.want, f.acks)
			}
		})
	}
}

func TestRegressionWebMethodsPublishesAgainARemovedAPI(t *testing.T) {
	f := newWebMethodsFixture(t)
	removal := f.config
	f.config, f.routes = gatewayConfig(), "["+liveRoute("dep-1", "Orders API", 1)+"]"
	f.poll()
	f.config, f.routes = removal, "[]"
	f.poll()
	if strings.Contains(f.served(), "stoa-Orders-API") {
		t.Fatalf("the API should be removed: %s", f.served())
	}
	f.config, f.routes = gatewayConfig(), "["+liveRoute("dep-1", "Orders API", 3)+"]" // the same specification
	f.poll()
	if !strings.Contains(f.served(), "stoa-Orders-API") {
		t.Errorf("the API should be published again: %s", f.served())
	}
}

func TestRegressionWebMethodsRemovalNeedsAName(t *testing.T) {
	f := newWebMethodsFixture(t)
	f.config = gatewayConfig(deployment("dep-1", "cat-1", "", "deleting", 2))
	f.poll()
	if ack := f.lastAck(t, "dep-1"); ack.Status != "failed" || len(f.calls) != 0 {
		t.Errorf("want a failure without any write, got %+v, %v", ack, f.calls)
	}
}

func TestRegressionWebMethodsRouteSyncNeedsRemovals(t *testing.T) {
	f := newWebMethodsFixture(t)
	f.configStatus = http.StatusInternalServerError
	f.poll()
	if _, _, ok := f.agent.state.streamContext(context.Background()); ok || len(f.acks) != 0 {
		t.Errorf("a cycle that cannot read the removals is not a complete sync: %+v", f.acks)
	}
}

// The control plane reports the removals that an agent without this capability ignores.
func TestRegressionAgentAnnouncesRouteRemoval(t *testing.T) {
	f := newWebMethodsFixture(t)
	if err := f.agent.Register(context.Background(), "8090"); err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(f.registered.Capabilities, "route_removal") {
		t.Errorf("missing capability: %v", f.registered.Capabilities)
	}
}
