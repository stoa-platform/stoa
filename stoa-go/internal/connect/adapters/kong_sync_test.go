package adapters

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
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
	status int
	loads  int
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
	if r.Method == http.MethodGet {
		text, _ := yaml.Marshal(map[string]interface{}(f.config))
		_ = json.NewEncoder(w).Encode(map[string]string{"config": string(text)})
		return
	}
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
	fake := &fakeDBLess{config: seed}
	server := httptest.NewServer(fake)
	defer server.Close()
	adapter := NewKongAdapter(AdapterConfig{})
	routes := []Route{
		{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", BackendURL: "http://a.internal", Activated: true},
		{ID: "r2", DeploymentID: "d2", Name: "nohost", PathPrefix: "/b", Activated: true},
		{ID: "r5", DeploymentID: "d5", Name: "with space", PathPrefix: "/c", BackendURL: "http://c.internal", Activated: true},
		{ID: "r4", DeploymentID: "d4", Name: "off", PathPrefix: "/off", BackendURL: "http://off.internal"},
	}
	for range 2 {
		result, err := adapter.SyncRoutes(context.Background(), server.URL, routes)
		if err != nil {
			t.Fatalf("sync: %v", err)
		}
		if len(result.FailedRoutes) != 2 || result.FailedRoutes["d2"] == "" || !strings.Contains(result.FailedRoutes["d5"], "config is invalid") {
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
	fake := &fakeDBLess{config: kongConfig{}}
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
		{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", BackendURL: "http://a.internal", Activated: true},
	})
	if err == nil || strings.Contains(err.Error(), "must-not-be-logged") || len(result.FailedRoutes) != 0 {
		t.Errorf("want a global error without Kong's details, got %v, %v", result, err)
	}
	if len(fake.other) != 0 {
		t.Errorf("a failed read does not mean that Kong has a database: %v", fake.other)
	}
}
