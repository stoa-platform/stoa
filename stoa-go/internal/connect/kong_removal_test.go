package connect

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

const (
	publishedKongConfig = `
_format_version: "3.0"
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
	configAnswer  = `{"gateway_id":"own","pending_deployments":[{"id":"dep-1",` + deletingDeployment + `},` +
		`{"id":"dep-2","api_catalog_id":"cat-2","sync_status":"error","desired_state":{}}]}`
)

// kongFixture is a control plane, without any live route by default, and a Kong gateway.
type kongFixture struct {
	agent        *Agent
	adminURL     string
	kongConfig   string // as last loaded; empty for a Kong with a database
	kongLoads    string // all the loaded configurations
	kongWrites   int
	acks         []SyncedRouteResult
	configStatus int
	routesStatus int
	routes       string // live routes, as JSON
	events       string // stream of the control plane, sent at once
	config       string // gateway configuration of the control plane, as JSON
	kongAnswer   string // forced answer to GET /config
	kongRefusal  string // forced refusal of POST /config

	kongServiceStatus int // forced refusal of the writes of services
	kongDeleteStatus  int // with a database: answer to the removal of the entities of cat-1
}

func newKongFixture(t *testing.T, kongConfig string) *kongFixture {
	t.Helper()
	f := &kongFixture{kongConfig: kongConfig, configStatus: http.StatusOK, routesStatus: http.StatusOK, routes: `[]`, config: configAnswer}
	kong := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			f.kongWrites++
		}
		switch {
		case r.Method == http.MethodGet && f.kongAnswer != "":
			_, _ = io.WriteString(w, f.kongAnswer)
		case r.Method == http.MethodPost && f.kongRefusal != "":
			w.WriteHeader(http.StatusBadRequest)
			_, _ = io.WriteString(w, f.kongRefusal)
		case r.Method == http.MethodDelete:
			w.WriteHeader(f.kongDeleteStatus)
			_, _ = io.WriteString(w, `{"message":"remote-marker"}`)
		case r.Method == http.MethodGet && r.URL.Query().Get("tags") == "stoa-managed,stoa-route-cat-1" && f.kongDeleteStatus != 0:
			_, _ = io.WriteString(w, `{"data":[{"id":"e1","name":"stoa-orders","tags":["stoa-managed","stoa-route-cat-1"]}]}`)
		case r.Method == http.MethodGet && (r.URL.Path == "/services" || r.URL.Path == "/routes" || r.URL.Path == "/plugins"): // none yet
			_, _ = io.WriteString(w, `{"data":[]}`)
		case r.Method == http.MethodGet && (strings.HasPrefix(r.URL.Path, "/services/") || strings.HasPrefix(r.URL.Path, "/routes/")):
			w.WriteHeader(http.StatusNotFound)
		case r.Method == http.MethodPost && r.URL.Path == "/services" && f.kongServiceStatus != 0:
			w.WriteHeader(f.kongServiceStatus)
			_, _ = io.WriteString(w, `{"message":"remote-marker"}`)
		case r.URL.Path == "/config" && f.kongConfig == "":
			w.WriteHeader(http.StatusBadRequest)
		case r.URL.Path == "/config" && r.Method == http.MethodGet:
			_ = json.NewEncoder(w).Encode(map[string]string{"config": f.kongConfig})
		case r.URL.Path == "/config":
			body, _ := io.ReadAll(r.Body)
			f.kongConfig = string(body) // JSON is also YAML
			f.kongLoads += f.kongConfig
			w.WriteHeader(http.StatusCreated)
		}
	}))
	t.Cleanup(kong.Close)
	cp := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v1/internal/gateways/routes":
			w.WriteHeader(f.routesStatus)
			_, _ = io.WriteString(w, f.routes)
		case "/v1/internal/gateways/own/events":
			_, _ = io.WriteString(w, f.events)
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
	f.adminURL = kong.URL
	f.agent = New(Config{ControlPlaneURL: cp.URL})
	f.agent.state.SetGatewayID("own")
	return f
}

func (f *kongFixture) undeploy() { f.event(undeployEvent) }

func (f *kongFixture) event(data string) {
	d := f.agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL)
	d.Dispatch(context.Background(), rawEvent{Type: "undeploy", Data: []byte(data)})
}

// stream receives the events as after a connection, until the stream ends.
func (f *kongFixture) stream(t *testing.T, events string) {
	t.Helper()
	f.events = events
	if err := f.agent.streamEvents(context.Background(), adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL); !errors.Is(err, io.EOF) {
		t.Fatal(err)
	}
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

// A Kong with a database reports what really happened to the route.
func TestRegressionKongWithDatabaseReportsRemoval(t *testing.T) {
	deactivate := func(f *kongFixture) {
		f.config = noPendingRemoval
		f.routes = strings.Replace(liveOrders("dep-1", 2, "http://orders.internal"), `"activated":true`, `"activated":false`, 1)
		d := f.agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL)
		d.Dispatch(context.Background(), rawEvent{Type: "sync-deployment", Data: []byte(
			`{"deployment_id":"dep-1","api_catalog_id":"cat-1","gateway_instance_id":"own","desired_generation":2,"desired_state":{"activated":false}}`)})
	}
	for _, tc := range []struct {
		name   string
		remove func(*kongFixture)
		done   string
	}{
		{"event", (*kongFixture).undeploy, "removed"}, {"polling", (*kongFixture).poll, "removed"}, {"deactivation", deactivate, "applied"},
	} {
		for _, answer := range []struct{ status, writes int }{
			{http.StatusNoContent, 2}, {http.StatusNotFound, 2}, {http.StatusForbidden, 1}, {http.StatusInternalServerError, 1},
		} {
			t.Run(fmt.Sprint(tc.name, " ", answer.status), func(t *testing.T) {
				var logs bytes.Buffer
				log.SetOutput(&logs)
				defer log.SetOutput(os.Stderr)
				f := newKongFixture(t, "")
				f.kongDeleteStatus = answer.status
				tc.remove(f)
				want := tc.done
				if answer.writes == 1 { // the service of a route that is still there is not removed
					want = "failed"
				}
				if len(f.acks) != 1 || f.acks[0].DeploymentID != "dep-1" || f.acks[0].Status != want {
					t.Fatalf("want %s, got %+v", want, f.acks)
				}
				if f.kongWrites != answer.writes {
					t.Errorf("want %d writes, got %d", answer.writes, f.kongWrites)
				}
				if want == "failed" && (!strings.Contains(f.acks[0].Error, fmt.Sprintf("HTTP %d", answer.status)) || strings.Contains(logs.String(), "dep-1 applied")) {
					t.Errorf("a refused removal must be a failure: %+v, %s", f.acks, logs.String())
				}
				if strings.Contains(fmt.Sprint(f.acks)+logs.String(), "remote-marker") {
					t.Errorf("the answer of Kong was reported: %+v, %s", f.acks, logs.String())
				}
			})
		}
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
	f.routes = `[{"id":"cat-1","deployment_id":"dep-1","gateway_instance_id":"own","name":"orders","path_prefix":"/apis/orders",` +
		`"backend_url":"http://new.internal","activated":true,"generation":3}]`
	f.poll()
	for _, want := range []string{"new.internal", `"r1"`, `"s1"`, "key-auth", "acl"} {
		if !strings.Contains(f.kongConfig, want) {
			t.Errorf("%s is missing after the publication: %s", want, f.kongConfig)
		}
	}
}

const (
	orderPlugins = `
plugins:
- {id: p1, name: key-auth, service: s1}
- {id: p2, name: acl, route: r1}
`
	noPendingRemoval = `{"gateway_id":"own","pending_deployments":[]}`
)

func liveOrders(deploymentID string, generation int, backend string) string {
	return fmt.Sprintf(`[{"id":"cat-1","deployment_id":%q,"gateway_instance_id":"own","name":"orders","path_prefix":"/apis/orders","backend_url":%q,"activated":true,"generation":%d}]`,
		deploymentID, backend, generation)
}

func (f *kongFixture) ack(deploymentID string) (found SyncedRouteResult) {
	for _, ack := range f.acks {
		if ack.DeploymentID == deploymentID {
			found = ack
		}
	}
	return found
}

func TestRegressionKongLateUndeployKeepsRepublishedRoute(t *testing.T) {
	const republishedInError = `{"gateway_id":"own","pending_deployments":[{"id":"dep-1","api_catalog_id":"cat-1","sync_status":"error","desired_generation":3}]}`
	for name, tc := range map[string]struct{ routes, config string }{
		"same deployment":              {liveOrders("dep-1", 3, "http://orders.internal"), noPendingRemoval},
		"new deployment":               {liveOrders("dep-9", 1, "http://orders.internal"), noPendingRemoval},
		"published between both reads": {liveOrders("dep-1", 3, "http://orders.internal"), configAnswer},
		"publication in error":         {`[]`, republishedInError}, // not in the route table
		"removal already done":         {`[]`, noPendingRemoval},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+orderPlugins)
			f.routes, f.config = tc.routes, tc.config
			f.undeploy()
			for _, want := range []string{"stoa-orders-route", "key-auth", "acl", "partner-route"} {
				if !strings.Contains(f.kongConfig, want) {
					t.Errorf("%s was removed by a late event: %s", want, f.kongConfig)
				}
			}
			if tc.routes == `[]` && (f.kongWrites != 0 || len(f.acks) != 1 || f.acks[0].Status != "failed") {
				t.Errorf("want no write and a failed removal, got %d writes, %+v", f.kongWrites, f.acks)
			}
		})
	}
}

func TestRegressionKongUndeployNeedsCurrentState(t *testing.T) {
	for name, fail := range map[string]func(*kongFixture){
		"removals": func(f *kongFixture) {
			f.configStatus, f.config = http.StatusBadGateway, `{"detail":"body-marker"}`
		},
		"routes": func(f *kongFixture) {
			f.routesStatus, f.routes = http.StatusBadGateway, `{"detail":"body-marker"}`
		},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+orderPlugins)
			fail(f)
			f.undeploy()
			if f.kongWrites != 0 || f.kongConfig != publishedKongConfig+orderPlugins {
				t.Errorf("nothing should be written: %d writes", f.kongWrites)
			}
			if len(f.acks) != 1 || f.acks[0].Status != "failed" || f.acks[0].Error == "" || strings.Contains(fmt.Sprint(f.acks), "body-marker") {
				t.Errorf("want one failed removal without the response body, got %+v", f.acks)
			}
		})
	}
}

func TestRegressionKongUndeployRefusesContradictoryIDs(t *testing.T) {
	const event = `{"deployment_id":"dep-1","gateway_instance_id":"own","sync_status":"deleting","desired_generation":2,`
	for name, data := range map[string]string{
		"route id":           event + `"api_catalog_id":"cat-1","desired_state":{"id":"cat-2"}}`,
		"catalog id":         event + `"api_catalog_id":"cat-1","desired_state":{"api_catalog_id":"cat-2"}}`,
		"none in the event":  event + `"desired_state":{"id":"cat-2","api_catalog_id":"cat-2"}}`,
		"other in the event": event + `"api_catalog_id":"cat-2","desired_state":{"api_catalog_id":"cat-1"}}`,
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+`
plugins:
- {id: p9, name: key-auth, service: s9}
`)
			f.event(data)
			if f.kongWrites != 0 {
				t.Errorf("nothing should be written: %s", f.kongConfig)
			}
			if len(f.acks) != 1 || f.acks[0].Status != "failed" {
				t.Errorf("want one failed removal, got %+v", f.acks)
			}
		})
	}
}

func TestRegressionKongUnusableConfigIsNotARemoval(t *testing.T) {
	for _, answer := range []string{`{}`, `{"config":""}`, `{"config":null}`, `{"config":"- a"}`, `not json`} {
		for name, remove := range map[string]func(*kongFixture){"event": (*kongFixture).undeploy, "polling": (*kongFixture).poll} {
			t.Run(name+" "+answer, func(t *testing.T) {
				f := newKongFixture(t, publishedKongConfig)
				f.kongAnswer = answer
				remove(f)
				if f.kongWrites != 0 || len(f.acks) != 1 || f.acks[0].Status != "failed" {
					t.Errorf("want no write and a failed removal, got %d writes, %+v", f.kongWrites, f.acks)
				}
			})
		}
	}
}

func TestRegressionKongMessageStaysOutOfReports(t *testing.T) {
	for name, remove := range map[string]func(*kongFixture){"event": (*kongFixture).undeploy, "polling": (*kongFixture).poll} {
		t.Run(name, func(t *testing.T) {
			var logs bytes.Buffer
			log.SetOutput(&logs)
			defer log.SetOutput(os.Stderr)
			recorder := tracetest.NewSpanRecorder()
			tp := sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(recorder))
			defer func() { _ = tp.Shutdown(context.Background()) }()

			f := newKongFixture(t, publishedKongConfig)
			f.agent.SetTracer(tp.Tracer("test"))
			f.kongRefusal = `{"message":"remote-marker"}`
			remove(f)

			var spans strings.Builder
			for _, span := range recorder.Ended() {
				fmt.Fprintln(&spans, span.Name(), span.Status(), span.Attributes(), span.Events())
			}
			for where, text := range map[string]string{"log": logs.String(), "spans": spans.String(), "acks": fmt.Sprintf("%+v", f.acks)} {
				if strings.Contains(text, "remote-marker") {
					t.Errorf("%s contains the message of Kong: %s", where, text)
				}
				if !strings.Contains(text, "HTTP 400") {
					t.Errorf("%s does not give the HTTP status: %s", where, text)
				}
			}
			if f.ack("dep-1").Status != "failed" {
				t.Errorf("a refused load removes nothing: %+v", f.acks)
			}
		})
	}
}

func TestRegressionKongSupersededRemovalFollowsPublication(t *testing.T) {
	for name, tc := range map[string]struct{ backend, refusal, status string }{
		"applied":      {"http://new.internal", "", "removed"},
		"not applied":  {"", "", "failed"},
		"load refused": {"http://new.internal", `{"message":"no"}`, "failed"},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+orderPlugins)
			f.routes, f.kongRefusal = liveOrders("dep-9", 1, tc.backend), tc.refusal
			f.poll()
			if got := f.ack("dep-1"); got.Status != tc.status {
				t.Errorf("removal: got %+v, want %s", got, tc.status)
			}
			if !strings.Contains(f.kongConfig, "key-auth") {
				t.Errorf("the plugins should stay: %s", f.kongConfig)
			}
		})
	}
}

func TestRegressionKongUndeployOnlyCountsPublicationsOfItsGateway(t *testing.T) {
	for name, tc := range map[string]struct {
		gateway string // the field of the live route, as JSON
		kept    bool
	}{
		"same gateway":            {`"gateway_instance_id":"own",`, true},
		"other gateway":           {`"gateway_instance_id":"other",`, false},
		"no gateway on the route": {``, false},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+orderPlugins)
			f.routes = strings.Replace(liveOrders("dep-9", 1, "http://new.internal"), `"gateway_instance_id":"own",`, tc.gateway, 1)
			f.undeploy()
			if kept := strings.Contains(f.kongConfig, "stoa-orders-route"); kept != tc.kept {
				t.Errorf("route kept: got %t, want %t: %s", kept, tc.kept, f.kongConfig)
			}
			if !tc.kept && strings.Contains(f.kongConfig, "new.internal") {
				t.Errorf("the route of another gateway was published: %s", f.kongConfig)
			}
			if got := f.ack("dep-1").Status; got != "removed" {
				t.Errorf("removal: got %q, want removed", got)
			}
		})
	}
}

func TestRegressionKongRefusesEventsWithoutGateway(t *testing.T) {
	for name, event := range map[string]rawEvent{
		"removal": {Type: "undeploy", Data: []byte(`{"deployment_id":"dep-1",` + deletingDeployment + `}`)},
		"publication": {Type: "sync-deployment", Data: []byte(`{"deployment_id":"dep-9","api_catalog_id":"cat-1","sync_status":"pending",` +
			`"desired_state":{"id":"cat-1","name":"orders","path_prefix":"/apis/orders","backend_url":"http://new.internal",` +
			`"gateway_instance_id":"own","activated":true}}`)},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig)
			d := f.agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL)
			d.Dispatch(context.Background(), event)
			if f.kongWrites != 0 || len(f.acks) != 0 {
				t.Errorf("want no write and no ack, got %d writes, %+v", f.kongWrites, f.acks)
			}
		})
	}
}

func TestRegressionKongRemovalNeedsItsGateway(t *testing.T) {
	f := newKongFixture(t, publishedKongConfig)
	removal := adapters.Route{APICatalogID: "cat-1", DeploymentID: "dep-1", Generation: 2, Removing: true}
	if batch, err := f.agent.reconcileRemoval(context.Background(), "cat-1", removal); err == nil || len(batch) != 0 {
		t.Errorf("want a refused removal, got %+v, %v", batch, err)
	}
}

func TestRegressionKongPollingNeedsRegistration(t *testing.T) {
	for name, routes := range map[string]string{
		"route with a gateway":    liveOrders("dep-9", 1, "http://new.internal"),
		"route without a gateway": strings.Replace(liveOrders("dep-9", 1, "http://new.internal"), `"gateway_instance_id":"own",`, "", 1),
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig)
			f.routes = routes
			f.agent.state.ClearGatewayID()
			f.poll()
			if f.kongWrites != 0 || len(f.acks) != 0 {
				t.Errorf("want no write and no ack, got %d writes, %+v", f.kongWrites, f.acks)
			}
		})
	}
}

// A refused write must reach the control plane as a failure.
func TestRegressionKongWithDatabaseReportsRefusedWrite(t *testing.T) {
	var logs bytes.Buffer
	log.SetOutput(&logs)
	defer log.SetOutput(os.Stderr)
	f := newKongFixture(t, "")
	f.config, f.routes = noPendingRemoval, liveOrders("dep-9", 1, "http://new.internal")
	f.kongServiceStatus = http.StatusForbidden
	f.poll()
	got := f.ack("dep-9")
	if got.Status != "failed" || !strings.Contains(got.Error, "HTTP 403") {
		t.Errorf("want a failed publication with the HTTP status, got %+v", f.acks)
	}
	if strings.Contains(fmt.Sprint(f.acks)+logs.String(), "remote-marker") {
		t.Errorf("the answer of Kong was reported: %+v, %s", f.acks, logs.String())
	}
	if _, _, ok := f.agent.state.streamContext(context.Background()); ok {
		t.Error("a refused write is not a complete sync")
	}
}

func TestRegressionKongPollingIgnoresRoutesOfAnotherGateway(t *testing.T) {
	for name, tc := range map[string]struct {
		gateway   string
		published bool
	}{
		"same gateway":  {`"gateway_instance_id":"own",`, true},
		"other gateway": {`"gateway_instance_id":"other",`, false},
		"no gateway":    {``, false},
		"empty gateway": {`"gateway_instance_id":"",`, false},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+orderPlugins)
			f.routes = strings.Replace(liveOrders("dep-9", 1, "http://new.internal"), `"gateway_instance_id":"own",`, tc.gateway, 1)
			f.poll()
			if got := strings.Contains(f.kongConfig, "new.internal"); got != tc.published {
				t.Errorf("published: got %t, want %t: %s", got, tc.published, f.kongConfig)
			}
			if got := f.ack("dep-9").Status == "applied"; got != tc.published {
				t.Errorf("acknowledged: got %t, want %t: %+v", got, tc.published, f.acks)
			}
			if f.ack("dep-1").Status != "removed" {
				t.Errorf("the removal should be done: %+v", f.acks)
			}
		})
	}
}

func TestRegressionKongRefusesRemovalsOfAnotherGateway(t *testing.T) {
	for name, gateway := range map[string]string{
		"other gateway": `"gateway_id":"other",`,
		"empty gateway": `"gateway_id":"",`,
		"no gateway":    ``,
	} {
		for how, remove := range map[string]func(*kongFixture){"event": (*kongFixture).undeploy, "polling": (*kongFixture).poll} {
			t.Run(name+" by "+how, func(t *testing.T) {
				f := newKongFixture(t, publishedKongConfig+orderPlugins)
				f.config = strings.Replace(configAnswer, `"gateway_id":"own",`, gateway, 1)
				remove(f)
				if f.kongWrites != 0 {
					t.Errorf("nothing should be written: %s", f.kongConfig)
				}
				if got := f.ack("dep-1").Status; got == "removed" || got == "applied" {
					t.Errorf("the removal should not be done: %+v", f.acks)
				}
				if _, _, ok := f.agent.state.streamContext(context.Background()); ok {
					t.Error("a refused configuration is not a complete sync")
				}
			})
		}
	}
}

func TestRegressionKongPublicationEventNeedsConfirmedDeactivation(t *testing.T) {
	inactive := strings.Replace(liveOrders("dep-1", 2, "http://orders.internal"), `"activated":true`, `"activated":false`, 1)
	for name, tc := range map[string]struct {
		activated string // the field of the desired state, as JSON
		routes    string
		status    string
		removed   bool
	}{
		"missing":                  {``, inactive, "failed", false},
		"null":                     {`"activated":null,`, inactive, "failed", false},
		"not a boolean":            {`"activated":"no",`, inactive, "failed", false},
		"active":                   {`"activated":true,`, liveOrders("dep-1", 2, "http://orders.internal"), "applied", false},
		"inactive, confirmed":      {`"activated":false,`, inactive, "applied", true},
		"inactive, not listed":     {`"activated":false,`, `[]`, "failed", false},
		"inactive, listed active":  {`"activated":false,`, liveOrders("dep-1", 2, "http://orders.internal"), "failed", false},
		"inactive, other gateway":  {`"activated":false,`, strings.Replace(inactive, `"own"`, `"other"`, 1), "failed", false},
		"inactive, older state":    {`"activated":false,`, strings.Replace(inactive, `"generation":2`, `"generation":1`, 1), "failed", false},
		"inactive, new deployment": {`"activated":false,`, strings.Replace(inactive, `"dep-1"`, `"dep-9"`, 1), "failed", false},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+orderPlugins)
			f.routes = tc.routes
			d := f.agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL)
			d.Dispatch(context.Background(), rawEvent{Type: "sync-deployment", Data: []byte(
				`{"deployment_id":"dep-1","api_catalog_id":"cat-1","gateway_instance_id":"own","sync_status":"pending","desired_generation":2,` +
					`"desired_state":{` + tc.activated + `"id":"cat-1","name":"orders","path_prefix":"/apis/orders","backend_url":"http://orders.internal"}}`)})
			if len(f.acks) != 1 || f.acks[0].Status != tc.status {
				t.Errorf("want one ack %q, got %+v", tc.status, f.acks)
			}
			for _, entity := range []string{"stoa-orders-route", "key-auth", "acl"} {
				if strings.Contains(f.kongConfig, entity) == tc.removed {
					t.Errorf("%s: want removed=%t: %s", entity, tc.removed, f.kongConfig)
				}
			}
			if tc.status == "failed" && f.kongWrites != 0 {
				t.Errorf("a refused event should write nothing: %d writes", f.kongWrites)
			}
		})
	}
}

func TestRegressionKongDeactivationNeedsCurrentRoutes(t *testing.T) {
	f := newKongFixture(t, publishedKongConfig)
	f.routesStatus, f.routes = http.StatusBadGateway, `{"detail":"body-marker"}`
	d := f.agent.newSSEDispatcher(adapters.NewKongAdapter(adapters.AdapterConfig{}), f.adminURL)
	d.Dispatch(context.Background(), rawEvent{Type: "sync-deployment", Data: []byte(
		`{"deployment_id":"dep-1","api_catalog_id":"cat-1","gateway_instance_id":"own","desired_state":{"activated":false}}`)})
	if f.kongWrites != 0 || len(f.acks) != 1 || f.acks[0].Status != "failed" || strings.Contains(fmt.Sprint(f.acks), "body-marker") {
		t.Errorf("want no write and one failure without the response body, got %d writes, %+v", f.kongWrites, f.acks)
	}
}

// A publication can wait in the stream while its API is removed: it must not bring
// the route back, not even until the removal that follows is received.
func TestRegressionKongLatePublicationDoesNotRestoreARoute(t *testing.T) {
	const publication = "event: sync-deployment\ndata: " + `{"deployment_id":"dep-1","api_catalog_id":"cat-1","gateway_instance_id":"own",` +
		`"sync_status":"pending","desired_generation":1,"desired_state":{"api_name":"orders","api_id":"orders",` +
		`"backend_url":"http://old.internal","activated":true}}` + "\n\n"
	const removal = "event: undeploy\ndata: " + undeployEvent + "\n\n"
	other := strings.Replace(liveOrders("dep-1", 1, "http://orders.internal"), `"own"`, `"other"`, 1)
	for name, tc := range map[string]struct {
		routes, config, events string
		status, backend        string // of dep-1 at the end; no backend once removed
	}{
		"removal pending":       {`[]`, configAnswer, publication, "failed", ""},
		"then its removal":      {`[]`, configAnswer, publication + removal, "removed", ""},
		"removal done":          {`[]`, noPendingRemoval, publication, "failed", ""},
		"other gateway":         {other, noPendingRemoval, publication, "failed", ""},
		"newer deployment only": {liveOrders("dep-9", 1, "http://new.internal"), noPendingRemoval, publication, "failed", "new.internal"},
		"newer generation":      {liveOrders("dep-1", 3, "http://new.internal"), noPendingRemoval, publication, "applied", "new.internal"},
	} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig+orderPlugins)
			f.routes, f.config = tc.routes, tc.config
			f.stream(t, publication+tc.events) // the first one triggers the synchronization at connection
			if got := f.ack("dep-1").Status; got != tc.status {
				t.Errorf("got %q, want %q: %+v", got, tc.status, f.acks)
			}
			if strings.Contains(f.kongLoads, "old.internal") {
				t.Errorf("the late publication was written: %s", f.kongLoads)
			}
			if tc.backend != "" && !strings.Contains(f.kongConfig, tc.backend) {
				t.Errorf("want the current route: %s", f.kongConfig)
			}
		})
	}
}

// A route that could not be removed can still be called. Nothing announces its
// removal again, so it is retried until it works, without waiting for an event.
func TestRegressionKongRetriesARefusedRemoval(t *testing.T) {
	for name, remove := range map[string]func(*kongFixture){"event": (*kongFixture).undeploy, "polling": (*kongFixture).poll} {
		t.Run(name, func(t *testing.T) {
			f := newKongFixture(t, publishedKongConfig)
			f.agent.state.markSynced("own", routesSynced)
			stream, cancel, ok := f.agent.state.streamContext(context.Background())
			if !ok {
				t.Fatal("the stream should start")
			}
			defer cancel()
			f.kongRefusal = `{"message":"refused"}`
			for range maxRouteFailures + 1 {
				remove(f)
			}
			if _, _, ok := f.agent.state.streamContext(context.Background()); ok || stream.Err() == nil {
				t.Errorf("the removal is not retried while the stream is open: %v, %v", ok, stream.Err())
			}
			if got := f.ack("dep-1").Status; got != "failed" {
				t.Errorf("got %q, want failed", got)
			}
			f.kongRefusal = ""
			f.poll()
			if _, _, ok := f.agent.state.streamContext(context.Background()); !ok || f.ack("dep-1").Status != "removed" {
				t.Errorf("the stream should start once the route is removed: %+v", f.acks)
			}
		})
	}
}
