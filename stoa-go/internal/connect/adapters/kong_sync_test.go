package adapters

import (
	"context"
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"

	"gopkg.in/yaml.v3"
)

// fakeDBLess answers like the /config endpoint of a Kong without a database: it
// gives YAML text, takes plain entities and refuses unknown references.
type fakeDBLess struct {
	mu     sync.Mutex
	config kongConfig
	answer string // forced answer to GET
	status int
	loads  int
	posts  int // with the refused ones
	other  []string
}

func (f *fakeDBLess) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if r.URL.Path != "/config" {
		f.other = append(f.other, r.Method+" "+r.URL.Path)
	}
	if f.status != 0 { // forced answer
		w.WriteHeader(f.status)
		_, _ = w.Write([]byte(`{"message":"refused","flattened_errors":[{"entity":{"key":"must-not-be-logged"}}]}`))
		return
	}
	if r.Method == http.MethodGet && f.answer != "" {
		_, _ = w.Write([]byte(f.answer))
		return
	}
	if r.Method == http.MethodGet {
		current := map[string]interface{}{"_format_version": "3.0"} // Kong always gives it
		maps.Copy(current, f.config)
		text, _ := yaml.Marshal(current)
		_ = json.NewEncoder(w).Encode(map[string]string{"config": string(text)})
		return
	}
	f.posts++
	config := map[string]interface{}{}
	_ = json.NewDecoder(r.Body).Decode(&config)
	known := map[string]bool{"<nil>": true}
	if strings.Contains(fmt.Sprint(config["services"]), "name:stoa-with space") {
		w.WriteHeader(http.StatusBadRequest)
		_, _ = w.Write([]byte(`{"message":"declarative config is invalid"}`))
		return
	}
	for _, e := range append(kongConfig(config).entities("services"), kongConfig(config).entities("routes")...) {
		if e["id"] == nil {
			e["id"] = e["name"]
		}
		known[fmt.Sprint(e["name"])], known[fmt.Sprint(e["id"])] = true, true
	}
	for kind := range config {
		for _, e := range kongConfig(config).entities(kind) {
			if !known[fmt.Sprint(e["service"])] || !known[fmt.Sprint(e["route"])] {
				w.WriteHeader(http.StatusBadRequest)
				_, _ = fmt.Fprintf(w, `{"message":"unknown reference in %s: %v"}`, kind, e["name"])
				return
			}
		}
	}
	f.loads++
	f.config = config
	w.WriteHeader(http.StatusCreated)
}

func TestRegressionKongDBLessSync(t *testing.T) {
	seed, _ := parseKongConfig(foreignEntities + `
services:
- {id: s4, name: stoa-off, host: off.internal, tags: [stoa-managed, stoa-route-r4]}
- {id: s6, name: stoa-unlisted, host: unlisted.internal, tags: [stoa-managed, stoa-route-r6]}
routes:
- {id: rt4, name: stoa-off-route, service: s4, paths: [/off], tags: [stoa-managed, stoa-route-r4]}
- {id: rt6, name: stoa-unlisted-route, service: s6, paths: [/unlisted], tags: [stoa-managed, stoa-route-r6]}
`)
	seed["plugins"] = []interface{}{map[string]interface{}{"id": "p1", "name": "key-auth"}}
	fake := &fakeDBLess{config: seed}
	server := httptest.NewServer(fake)
	defer server.Close()
	adapter := NewKongAdapter(AdapterConfig{})
	routes := []Route{
		{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", TenantID: "acme", BackendURL: "http://a.internal", Activated: true},
		{ID: "r2", DeploymentID: "d2", Name: "nohost", PathPrefix: "/b", Activated: true},
		{ID: "r5", DeploymentID: "d5", Name: "with space", PathPrefix: "/c", BackendURL: "http://c.internal", Activated: true},
		{ID: "r4", DeploymentID: "d4", Name: "off", PathPrefix: "/off", BackendURL: "http://off.internal"},
	}
	for range 2 {
		result, err := adapter.SyncRoutes(context.Background(), server.URL, routes)
		if err != nil {
			t.Fatalf("sync: %v", err)
		}
		if len(result.FailedRoutes) != 2 || result.FailedRoutes["d2"] == "" || !strings.Contains(result.FailedRoutes["d5"], "HTTP 400") {
			t.Errorf("only the routes without backend or with a bad name should fail: %v", result.FailedRoutes)
		}
	}
	if fake.loads != 2 { // one for each route that Kong accepts
		t.Errorf("an unchanged configuration was loaded again: %d loads", fake.loads)
	}
	foreign, _ := parseKongConfig(foreignEntities)
	for kind := range foreign {
		if got, want := fmt.Sprint(fake.config[kind]), fmt.Sprint(foreign[kind]); got != want {
			t.Errorf("%s: got %s, want %s", kind, got, want)
		}
	}
	// The table does not list a deployment in error, whose route is still in use.
	if left := fake.config.entities("routes"); len(left) != 2 || left[0]["name"] != "stoa-unlisted-route" || left[1]["name"] != "stoa-a-route" {
		t.Errorf("only the route that is not active should go: %v", left)
	}
}

func TestRegressionKongDBLessSyncOneAtATime(t *testing.T) {
	fake := &fakeDBLess{config: kongConfig{"plugins": []interface{}{map[string]interface{}{"id": "p1", "name": "key-auth"}}}}
	server := httptest.NewServer(fake)
	defer server.Close()
	adapter := NewKongAdapter(AdapterConfig{})
	var wait sync.WaitGroup
	for i := range 20 {
		wait.Go(func() { // the polling and the events write at the same time
			route := Route{ID: fmt.Sprint("r", i), Name: fmt.Sprint("a", i), PathPrefix: "/a", BackendURL: "http://a.internal", Activated: true}
			if _, err := adapter.SyncRoutes(context.Background(), server.URL, []Route{route}); err != nil {
				t.Error(err)
			}
		})
	}
	wait.Wait()
	if routes := fake.config.entities("routes"); len(routes) != 20 {
		t.Errorf("%d routes left out of 20", len(routes))
	}
}

func TestRegressionKongDBLessSyncReportsRefusals(t *testing.T) {
	fake := &fakeDBLess{status: http.StatusInternalServerError}
	server := httptest.NewServer(fake)
	defer server.Close()

	result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
		{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", TenantID: "acme", BackendURL: "http://a.internal", Activated: true},
	})
	if err == nil || strings.Contains(err.Error(), "must-not-be-logged") || len(result.FailedRoutes) != 0 {
		t.Errorf("want a global error without Kong's details, got %v, %v", result, err)
	}
	if len(fake.other) != 0 {
		t.Errorf("a failed read does not mean that Kong has a database: %v", fake.other)
	}
}

func TestRegressionKongRemovalWithoutIDFails(t *testing.T) {
	server := httptest.NewServer(&fakeDBLess{config: kongConfig{"plugins": []interface{}{map[string]interface{}{"id": "p1", "name": "key-auth"}}, "_format_version": "3.0"}})
	defer server.Close()

	result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{{DeploymentID: "d1", Removing: true}})
	if err != nil || result.FailedRoutes["d1"] == "" {
		t.Errorf("a removal that matches nothing by design must fail: %v, %v", result, err)
	}
}

func TestRegressionKongWithDatabaseKeepsGlobalError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/config" { // cut the connection
			panic(http.ErrAbortHandler)
		}
		w.WriteHeader(http.StatusBadRequest)
	}))
	defer server.Close()

	// With an entry in FailedRoutes, the other routes would be reported as applied.
	result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
		{ID: "r1", DeploymentID: "d1", Removing: true},
		{ID: "r2", DeploymentID: "d2", Name: "b", BackendURL: "http://b.internal", Activated: true},
	})
	if err == nil || len(result.FailedRoutes) != 0 {
		t.Errorf("want a global error only, got %v, %v", result, err)
	}
}

func TestRegressionKongWithDatabaseReportsRefusedWrites(t *testing.T) {
	for _, tc := range []struct {
		status  int
		refused bool
	}{
		{http.StatusOK, false}, {http.StatusCreated, false}, {http.StatusBadRequest, true},
		{http.StatusUnauthorized, true}, {http.StatusForbidden, true}, {http.StatusInternalServerError, true},
	} {
		t.Run(fmt.Sprint(tc.status), func(t *testing.T) {
			var written []string
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/config" {
					w.WriteHeader(http.StatusBadRequest)
					return
				}
				if r.URL.Path == "/plugins" {
					_, _ = w.Write([]byte(`{"data":[{"name":"key-auth","service":{"id":"stoa-a"}},{"name":"acl","service":{"id":"stoa-a"},"config":{"allow":["stoa-tenant-acme"]}},{"name":"key-auth","service":{"id":"stoa-b"}},{"name":"acl","service":{"id":"stoa-b"},"config":{"allow":["stoa-tenant-acme"]}}]}`))
					return
				}
				if r.Method == http.MethodGet { // nothing exists yet
					if !strings.HasSuffix(r.URL.Path, "/plugins") && r.URL.Path != "/services" && r.URL.Path != "/routes" {
						w.WriteHeader(http.StatusNotFound)
					}
					_, _ = w.Write([]byte(`{"data":[]}`))
					return
				}
				var entity struct{ Name string }
				_ = json.NewDecoder(r.Body).Decode(&entity)
				written = append(written, r.Method+" "+entity.Name+" "+r.Header.Get("Kong-Admin-Token"))
				if entity.Name == "stoa-a" {
					w.WriteHeader(tc.status)
				}
				_, _ = fmt.Fprintf(w, `{"id":%q,"message":"remote-marker"}`, entity.Name)
			}))
			defer server.Close()

			result, err := NewKongAdapter(AdapterConfig{Token: "tok"}).SyncRoutes(context.Background(), server.URL, []Route{
				{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", TenantID: "acme", BackendURL: "http://a.internal", Activated: true},
				{ID: "r2", DeploymentID: "d2", Name: "b", PathPrefix: "/b", TenantID: "acme", BackendURL: "http://b.internal", Activated: true},
			})
			if err != nil {
				t.Fatalf("sync: %v", err)
			}
			want := map[string]string{}
			wantWritten := "[POST stoa-a tok POST stoa-a-route tok POST stoa-b tok POST stoa-b-route tok]"
			if tc.refused { // a route needs its service
				want["d1"] = fmt.Sprintf("create stoa-a: request refused (HTTP %d)", tc.status)
				wantWritten = "[POST stoa-a tok POST stoa-b tok POST stoa-b-route tok]"
			}
			if got := fmt.Sprint(written); got != wantWritten {
				t.Errorf("written: got %s, want %s", got, wantWritten)
			}
			if fmt.Sprint(result.FailedRoutes) != fmt.Sprint(want) {
				t.Errorf("failed routes: got %v, want %v", result.FailedRoutes, want)
			}
		})
	}
}

// A refusal followed by a global error must not leave a partial result.
func TestRegressionKongWithDatabaseRefusalThenGlobalError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/config":
			w.WriteHeader(http.StatusBadRequest)
		case r.URL.Query().Get("tags") == "stoa-managed,stoa-route-r1":
			w.WriteHeader(http.StatusForbidden)
		default: // cut the connection
			panic(http.ErrAbortHandler)
		}
	}))
	defer server.Close()

	result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
		{ID: "r1", DeploymentID: "d1", Name: "a", BackendURL: "http://a.internal", Activated: true},
		{ID: "r2", DeploymentID: "d2", Name: "b", BackendURL: "http://b.internal", Activated: true},
	})
	if err == nil || len(result.FailedRoutes) != 0 {
		t.Errorf("want a global error only, got %v, %v", result, err)
	}
}

func TestRegressionKongRemovalAndPublicationInOneSync(t *testing.T) {
	const config = `
_format_version: '3.0'
services:
- {id: s1, name: stoa-orders, host: old.internal, tags: [stoa-managed, stoa-route-cat-1]}
routes:
- {id: rt1, name: stoa-orders-route, service: s1, paths: [/orders], tags: [stoa-managed, stoa-route-cat-1]}
plugins:
- {id: p1, name: key-auth, service: s1}
- {id: p2, name: acl, route: rt1}
- {id: p3, name: rate-limiting, service: s1}
`
	removal := Route{APICatalogID: "cat-1", DeploymentID: "d1", Generation: 2, Removing: true}
	published := func(deploymentID string, generation int) Route {
		return Route{ID: "cat-1", DeploymentID: deploymentID, Generation: generation, Name: "orders",
			PathPrefix: "/orders", BackendURL: "http://new.internal", Activated: true}
	}
	for name, tc := range map[string]struct {
		routes []Route
		kept   bool
	}{
		"newer publication":                {[]Route{published("d1", 3), removal}, true},
		"newer publication, removal first": {[]Route{removal, published("d1", 3)}, true},
		// Generations start again at 1 with a new deployment.
		"publication by a new deployment": {[]Route{published("d2", 1), removal}, true},
		"older publication":               {[]Route{published("d1", 1), removal}, false},
		"same generation":                 {[]Route{published("d1", 2), removal}, false},
		"last route":                      {[]Route{removal}, false},
	} {
		t.Run(name, func(t *testing.T) {
			seed, err := parseKongConfig(config)
			if err != nil {
				t.Fatal(err)
			}
			fake := &fakeDBLess{config: seed}
			server := httptest.NewServer(fake)
			defer server.Close()

			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, tc.routes)
			if err != nil || len(result.FailedRoutes) != 0 {
				t.Fatalf("sync: %v, %v", result, err)
			}
			services, routes, plugins := fake.config.entities("services"), fake.config.entities("routes"), fake.config.entities("plugins")
			if !tc.kept {
				if len(services)+len(routes)+len(plugins) != 0 {
					t.Errorf("the API should be removed: %v", fake.config)
				}
				return
			}
			if len(services) != 1 || services[0]["id"] != "s1" || services[0]["host"] != "new.internal" ||
				len(routes) != 1 || routes[0]["id"] != "rt1" {
				t.Errorf("the API should be updated in place: %v", fake.config)
			}
			before, _ := parseKongConfig(config)
			if got, want := fmt.Sprint(plugins), fmt.Sprint(before.entities("plugins")); got != want {
				t.Errorf("plugins: got %s, want %s", got, want)
			}
		})
	}
}

func TestRegressionKongRemovalRefusesContradictoryIDs(t *testing.T) {
	const config = `
_format_version: '3.0'
services:
- {id: s1, name: stoa-a, host: a.internal, tags: [stoa-managed, stoa-route-cat-1]}
- {id: s2, name: stoa-b, host: b.internal, tags: [stoa-managed, stoa-route-cat-2]}
routes:
- {id: rt2, name: stoa-b-route, service: s2, paths: [/b], tags: [stoa-managed, stoa-route-cat-2]}
plugins:
- {id: p2, name: key-auth, service: s2}
`
	for name, removal := range map[string]Route{
		"other API":      {ID: "cat-2", APICatalogID: "cat-1", DeploymentID: "d1", Removing: true},
		"no catalog id":  {ID: "cat-2", DeploymentID: "d1", Removing: true},
		"inactive route": {ID: "cat-2", APICatalogID: "cat-1", DeploymentID: "d1"},
	} {
		t.Run(name, func(t *testing.T) {
			seed, err := parseKongConfig(config)
			if err != nil {
				t.Fatal(err)
			}
			fake := &fakeDBLess{config: seed}
			server := httptest.NewServer(fake)
			defer server.Close()

			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{removal})
			if err != nil || result.FailedRoutes["d1"] == "" || fake.posts != 0 {
				t.Errorf("want a refused removal and no write, got %v, %v, %d writes", result, err, fake.posts)
			}
		})
	}
}

func TestRegressionKongUnusableConfigIsNotOverwritten(t *testing.T) {
	text := func(config string) string {
		answer, _ := json.Marshal(map[string]string{"config": config})
		return string(answer)
	}
	for name, answer := range map[string]string{
		"missing":       `{}`,
		"null":          `{"config":null}`,
		"empty":         text(""),
		"blank":         text(" \n"),
		"comment":       text("# must-not-be-logged"),
		"YAML null":     text("null"),
		"empty mapping": text("{}"),
		"scalar":        text("must-not-be-logged"),
		"list":          text("- must-not-be-logged"),
		"invalid YAML":  text("a: [must-not-be-logged"),
		"not a string":  `{"config":{"key":"must-not-be-logged"}}`,
		"invalid JSON":  `must-not-be-logged`,
		"JSON list":     `[]`,

		"no version":            text("services: []"),
		"empty version":         text("{_format_version: '', services: []}"),
		"unrelated mapping":     text("message: must-not-be-logged"),
		"routes not a list":     text("{_format_version: '3.0', routes: must-not-be-logged}"),
		"routes as a mapping":   text("{_format_version: '3.0', routes: {r: {name: must-not-be-logged}}}"),
		"route not a mapping":   text("{_format_version: '3.0', routes: [must-not-be-logged]}"),
		"service without id":    text("{_format_version: '3.0', services: [{name: must-not-be-logged}]}"),
		"route tags not a list": text("{_format_version: '3.0', routes: [{id: r, tags: must-not-be-logged}]}"),
		"plugins not a list":    text("{_format_version: '3.0', plugins: must-not-be-logged}"),
	} {
		t.Run(name, func(t *testing.T) {
			fake := &fakeDBLess{answer: answer}
			server := httptest.NewServer(fake)
			defer server.Close()

			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
				{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", TenantID: "acme", BackendURL: "http://a.internal", Activated: true},
				{APICatalogID: "r2", DeploymentID: "d2", Removing: true},
			})
			// A global error without FailedRoutes fails every route.
			if err == nil || len(result.FailedRoutes) != 0 || strings.Contains(err.Error(), "must-not-be-logged") {
				t.Errorf("want a global error without the answer, got %v, %v", result, err)
			}
			if fake.posts != 0 {
				t.Errorf("the configuration was overwritten")
			}
		})
	}
}

func TestRegressionKongConfigErrorsOmitRemoteMessage(t *testing.T) {
	for _, refused := range []string{http.MethodGet, http.MethodPost} {
		t.Run(refused, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Method == refused {
					w.WriteHeader(http.StatusInternalServerError)
					_, _ = w.Write([]byte(`{"message":"remote-marker"}`))
					return
				}
				_, _ = w.Write([]byte(`{"config":"{_format_version: '3.0', plugins: [{id: p1, name: key-auth}]}"}`))
			}))
			defer server.Close()

			_, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
				{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", TenantID: "acme", BackendURL: "http://a.internal", Activated: true},
			})
			if err == nil || strings.Contains(err.Error(), "remote-marker") || !strings.Contains(err.Error(), "HTTP 500") {
				t.Errorf("want the HTTP status only, got %v", err)
			}
		})
	}
}

func TestRegressionKongSupersededRemovalNeedsItsPublication(t *testing.T) {
	seed, err := parseKongConfig(`
_format_version: '3.0'
services:
- {id: s1, name: stoa-orders, host: old.internal, tags: [stoa-managed, stoa-route-cat-1]}
plugins:
- {id: p1, name: key-auth, service: s1}
`)
	if err != nil {
		t.Fatal(err)
	}
	for name, deploymentID := range map[string]string{"other deployment": "d2", "same deployment": "d1"} {
		t.Run(name, func(t *testing.T) {
			fake := &fakeDBLess{config: seed}
			server := httptest.NewServer(fake)
			defer server.Close()

			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
				{APICatalogID: "cat-1", DeploymentID: "d1", Generation: 2, Removing: true},
				{ID: "cat-1", DeploymentID: deploymentID, Generation: 3, Name: "orders", Activated: true}, // no backend
			})
			if err != nil || result.FailedRoutes["d1"] == "" || result.FailedRoutes[deploymentID] == "" {
				t.Errorf("neither the publication nor the removal is done: %v, %v", result, err)
			}
			if fake.posts != 0 {
				t.Errorf("nothing should be written: %d writes", fake.posts)
			}
		})
	}
}

// The id of a route is the one of its API in the catalog, and deployment_id the
// one of its deployment: they always differ, so that is not a contradiction.
func TestRegressionKongInactiveRouteHasItsOwnDeploymentID(t *testing.T) {
	seed, err := parseKongConfig(`
_format_version: '3.0'
services:
- {id: s1, name: stoa-a, host: a.internal, tags: [stoa-managed, stoa-route-cat-1]}
- {id: s2, name: stoa-b, host: b.internal, tags: [stoa-managed, stoa-route-cat-2]}
plugins:
- {id: p2, name: key-auth, service: s2}
`)
	if err != nil {
		t.Fatal(err)
	}
	fake := &fakeDBLess{config: seed}
	server := httptest.NewServer(fake)
	defer server.Close()

	result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{{ID: "cat-1", DeploymentID: "d1"}})
	if err != nil || len(result.FailedRoutes) != 0 {
		t.Fatalf("sync: %v, %v", result, err)
	}
	services := fake.config.entities("services")
	if len(services) != 1 || services[0]["id"] != "s2" || len(fake.config.entities("plugins")) != 1 {
		t.Errorf("only the inactive API should go: %v", fake.config)
	}
}

// Once a route is loaded on its own, a later error must not report it as failed.
func TestRegressionKongKeepsTheLoadedRoutesOfABrokenBatch(t *testing.T) {
	for name, tc := range map[string]struct {
		loads  int // accepted before the error
		broken string
		failed []string // nil for a global error
	}{
		"first route":           {0, http.MethodPost, nil},
		"reading after a route": {1, http.MethodGet, []string{"d2", "d3", "d4"}},
		"second route":          {1, http.MethodPost, []string{"d2", "d3", "d4"}},
	} {
		t.Run(name, func(t *testing.T) {
			fake := &fakeDBLess{config: kongConfig{}}
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if fake.posts > 0 && fake.loads == tc.loads && r.Method == tc.broken {
					w.WriteHeader(http.StatusBadGateway)
					return
				}
				fake.ServeHTTP(w, r)
			}))
			defer server.Close()
			public := false
			var routes []Route
			for i, name := range []string{"a", "b", "with space", "c"} {
				id := fmt.Sprint(i + 1)
				routes = append(routes, Route{ID: "r" + id, DeploymentID: "d" + id, Name: name, PathPrefix: "/" + id, BackendURL: "http://a.internal", Activated: true, RequireAuth: &public})
			}
			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, routes)
			if (err != nil) != (tc.failed == nil) {
				t.Errorf("unexpected error: %v", err)
			}
			if got := slices.Sorted(maps.Keys(result.FailedRoutes)); !slices.Equal(got, tc.failed) {
				t.Errorf("failed routes: got %v, want %v", result.FailedRoutes, tc.failed)
			}
		})
	}
}
