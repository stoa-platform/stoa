package adapters

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"gopkg.in/yaml.v3"
)

// fakeDBLess answers like the /config endpoint of a Kong without a database: it
// gives YAML text, takes plain entities and refuses unknown references.
type fakeDBLess struct {
	config kongConfig
	status int
	posts  int
	other  []string
}

func (f *fakeDBLess) ServeHTTP(w http.ResponseWriter, r *http.Request) {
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
	f.posts++
	config := map[string]interface{}{}
	_ = json.NewDecoder(r.Body).Decode(&config)
	known := map[string]bool{"<nil>": true}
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
		{ID: "r4", DeploymentID: "d4", Name: "off", PathPrefix: "/off", BackendURL: "http://off.internal"},
	}
	for range 2 {
		result, err := adapter.SyncRoutes(context.Background(), server.URL, routes)
		if err != nil {
			t.Fatalf("sync: %v", err)
		}
		if len(result.FailedRoutes) != 1 || result.FailedRoutes["d2"] == "" {
			t.Errorf("only the route without backend should fail: %v", result.FailedRoutes)
		}
	}
	if fake.posts != 1 {
		t.Errorf("an unchanged configuration was loaded again: %d writes", fake.posts)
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

func TestRegressionKongRemovalWithoutIDFails(t *testing.T) {
	server := httptest.NewServer(&fakeDBLess{})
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
