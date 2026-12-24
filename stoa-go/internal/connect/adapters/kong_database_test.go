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
	"testing"
)

// fakeKongDatabase mimics the Admin API of a Kong with a database: /config is
// not available, a list can be filtered by tags, and a name is unique.
type fakeKongDatabase struct {
	entities map[string]map[string]map[string]interface{} // kind, id
	writes   int
}

func (f *fakeKongDatabase) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	refuse := func(status int, message string) {
		w.WriteHeader(status)
		_, _ = fmt.Fprintf(w, `{"message":%q,"fields":{"key":"must-not-be-logged"}}`, message)
	}
	kind, key, _ := strings.Cut(strings.TrimPrefix(r.URL.Path, "/"), "/")
	entities := f.entities[kind]
	id := ""
	for candidate, entity := range entities {
		if key != "" && (key == candidate || key == entity["name"]) {
			id = candidate
		}
	}
	var body map[string]interface{}
	_ = json.NewDecoder(r.Body).Decode(&body)
	switch {
	case entities == nil:
		refuse(http.StatusBadRequest, "this endpoint is only available when Kong is configured to not use a database")
	case r.Method == http.MethodGet && key == "":
		data := []interface{}{}
		for _, entity := range entities {
			tags, _ := entity["tags"].([]interface{})
			if !slices.ContainsFunc(strings.Split(r.URL.Query().Get("tags"), ","), func(tag string) bool { return !containsTag(tags, tag) }) {
				data = append(data, entity)
			}
		}
		_ = json.NewEncoder(w).Encode(map[string]interface{}{"data": data})
	case r.Method != http.MethodPost && id == "":
		refuse(http.StatusNotFound, "Not found")
	case r.Method == http.MethodGet:
		_ = json.NewEncoder(w).Encode(entities[id])
	case kind == "services" && body["host"] == "refused.internal":
		refuse(http.StatusBadRequest, "schema violation")
	case kind == "routes" && body["paths"].([]interface{})[0] == "/broken":
		refuse(http.StatusInternalServerError, "database is down")
	default:
		for other, entity := range entities {
			if other != id && entity["name"] == body["name"] {
				refuse(http.StatusConflict, "UNIQUE violation detected")
				return
			}
		}
		f.writes++
		if r.Method == http.MethodPost {
			id = fmt.Sprint("id-", f.writes)
			entities[id] = map[string]interface{}{"id": id}
		}
		maps.Copy(entities[id], body)
		_ = json.NewEncoder(w).Encode(entities[id])
	}
}

func TestRegressionKongDatabaseSync(t *testing.T) {
	entity := func(name string, fields map[string]interface{}, tags ...interface{}) map[string]interface{} {
		fields["id"], fields["name"], fields["tags"] = "seed-"+name, name, tags
		return fields
	}
	service := func(name string) map[string]interface{} {
		return map[string]interface{}{"service": map[string]string{"name": name}}
	}
	host := func(name string) map[string]interface{} {
		return map[string]interface{}{"host": name + ".internal", "retries": 9}
	}
	fake := &fakeKongDatabase{entities: map[string]map[string]map[string]interface{}{"services": {}, "routes": {}}}
	for kind, seeds := range map[string][]map[string]interface{}{
		"services": {
			entity("billing", host("billing")),
			entity("stoa-taken", host("by-hand")),
			entity("stoa-legacy", host("old"), "stoa-managed"), // written by an earlier version
			entity("stoa-before", host("old"), "stoa-managed", "stoa-route-r7"),
			entity("stoa-unlisted", host("unlisted"), "stoa-managed", "stoa-route-r9"),
		},
		"routes": {
			entity("billing-route", service("billing")),
			entity("stoa-before-route", service("stoa-before"), "stoa-managed", "stoa-route-r7"),
		},
	} {
		for _, seed := range seeds {
			fake.entities[kind][seed["id"].(string)] = seed
		}
	}
	server := httptest.NewServer(fake)
	defer server.Close()
	adapter := NewKongAdapter(AdapterConfig{})

	routes := []Route{
		{ID: "r1", DeploymentID: "d1", Name: "refused", PathPrefix: "/a", BackendURL: "http://refused.internal", Activated: true},
		{ID: "r2", DeploymentID: "d2", Name: "noroute", PathPrefix: "/broken", BackendURL: "http://b.internal", Activated: true},
		{ID: "r3", DeploymentID: "d3", Name: "taken", PathPrefix: "/c", BackendURL: "http://c.internal", Activated: true},
		{ID: "r8", DeploymentID: "d8", Name: "unlisted", PathPrefix: "/h", BackendURL: "http://twin.internal", Activated: true},
		{ID: "r4", DeploymentID: "d4", Name: "legacy", PathPrefix: "/d", BackendURL: "https://d.internal/v1", Methods: []string{"PUT", "GET"}, Activated: true},
		{ID: "r7", DeploymentID: "d7", Name: "renamed", PathPrefix: "/g", BackendURL: "http://g.internal", Activated: true},
	}
	result, err := adapter.SyncRoutes(context.Background(), server.URL, routes)
	if err != nil {
		t.Fatalf("each failure belongs to its route: %v", err)
	}
	for id, message := range map[string]string{"d1": "HTTP 400", "d2": "HTTP 500", "d3": "already taken", "d8": "already taken"} {
		if !strings.Contains(result.FailedRoutes[id], message) || strings.Contains(result.FailedRoutes[id], "schema violation") || strings.Contains(result.FailedRoutes[id], "database is down") {
			t.Errorf("%s: want %q, got %q", id, message, result.FailedRoutes[id])
		}
	}
	if len(result.FailedRoutes) != 4 {
		t.Errorf("only four routes should fail: %v", result.FailedRoutes)
	}

	for kind, want := range map[string]string{
		"services": "billing stoa-legacy stoa-noroute stoa-renamed stoa-taken stoa-unlisted",
		"routes":   "billing-route stoa-legacy-route stoa-renamed-route",
	} {
		var names []string
		for _, entity := range fake.entities[kind] {
			names = append(names, entity["name"].(string))
		}
		slices.Sort(names)
		if got := strings.Join(names, " "); got != want {
			t.Errorf("%s:\n got %s\nwant %s", kind, got, want)
		}
	}
	if got := fmt.Sprint(fake.entities["services"]["seed-stoa-legacy"]); got !=
		"map[enabled:true host:d.internal id:seed-stoa-legacy name:stoa-legacy path:/v1 port:443 protocol:https retries:9 tags:[stoa-managed stoa-route-r4]]" {
		t.Errorf("unexpected service: %s", got)
	}

	fake.writes = 0
	if _, err := adapter.SyncRoutes(context.Background(), server.URL, routes[4:]); err != nil || fake.writes != 0 {
		t.Errorf("unchanged routes were written again: %d writes, %v", fake.writes, err)
	}
}
