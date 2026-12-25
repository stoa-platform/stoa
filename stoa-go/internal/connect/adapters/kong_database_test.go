package adapters

import (
	"context"
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
	"net/http/httptest"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"testing"
)

// fakeKongDatabase mimics the Admin API of a Kong with a database: /config is
// not available, a list can be filtered by tags, a name is unique, a route needs
// its service and a used service cannot go.
type fakeKongDatabase struct {
	entities map[string]map[string]map[string]interface{} // kind, id
	writes   int
	plugins  map[string]string // by path, as JSON
}

func (f *fakeKongDatabase) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	refuse := func(status int, message string) {
		w.WriteHeader(status)
		_, _ = fmt.Fprintf(w, `{"message":%q,"fields":{"key":"must-not-be-logged"}}`, message)
	}
	if r.URL.Path == "/plugins" { // with the plugins of every scope
		data := []map[string]interface{}{}
		for _, path := range slices.Sorted(maps.Keys(f.plugins)) {
			var plugins []map[string]interface{}
			_ = json.Unmarshal([]byte("["+f.plugins[path]+"]"), &plugins)
			for _, plugin := range plugins {
				if scope := strings.Split(path, "/"); len(scope) == 4 { // /services/id/plugins
					plugin[strings.TrimSuffix(scope[1], "s")] = map[string]interface{}{"id": scope[2]}
				}
				data = append(data, plugin)
			}
		}
		// One by page, to check that all of them are read.
		page, _ := strconv.Atoi(r.URL.Query().Get("offset"))
		answer := map[string]interface{}{"data": data[min(page, len(data)):min(page+1, len(data))]}
		if page+1 < len(data) {
			answer["next"] = fmt.Sprint("/plugins?offset=", page+1)
		}
		_ = json.NewEncoder(w).Encode(answer)
		return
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
			if wanted := r.URL.Query().Get("tags"); wanted == "" || !slices.ContainsFunc(strings.Split(wanted, ","), func(tag string) bool { return !containsTag(tags, tag) }) {
				data = append(data, entity)
			}
		}
		_ = json.NewEncoder(w).Encode(map[string]interface{}{"data": data})
	case r.Method != http.MethodPost && id == "":
		refuse(http.StatusNotFound, "Not found")
	case r.Method == http.MethodGet:
		_ = json.NewEncoder(w).Encode(entities[id])
	case r.Method == http.MethodDelete:
		for _, route := range f.entities["routes"] {
			service := fmt.Sprint(route["service"]) // by name or by id
			if kind == "services" && (service == fmt.Sprint(map[string]string{"name": fmt.Sprint(entities[id]["name"])}) || service == fmt.Sprint(map[string]string{"id": id})) {
				refuse(http.StatusBadRequest, "an existing 'routes' entity references this 'services' entity")
				return
			}
		}
		delete(entities, id)
		w.WriteHeader(http.StatusNoContent)
	case kind == "services" && body["host"] == "refused.internal":
		refuse(http.StatusBadRequest, "schema violation")
	case kind == "routes" && body["paths"].([]interface{})[0] == kongSegmentPath("/broken"):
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
		return map[string]interface{}{"service": map[string]string{"id": "seed-" + name}}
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
			entity("stoa-off", host("off"), "stoa-managed", "stoa-route-r5"),
			entity("stoa-shared", host("shared"), "stoa-managed", "stoa-route-r6"),
		},
		"routes": {
			entity("billing-route", service("billing")),
			entity("stoa-before-route", service("stoa-before"), "stoa-managed", "stoa-route-r7"),
			entity("stoa-off-route", service("stoa-off"), "stoa-managed", "stoa-route-r5"),
			entity("stoa-shared-route", service("stoa-shared"), "stoa-managed", "stoa-route-r6"),
			entity("by-hand", service("stoa-shared"), "stoa-route-r6"),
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
		{DeploymentID: "d0", Name: "off"},
		{ID: "r4", DeploymentID: "d4", Name: "legacy", PathPrefix: "/d", BackendURL: "https://d.internal/v1", Methods: []string{"PUT", "GET"}, Activated: true},
		{ID: "r7", DeploymentID: "d7", Name: "renamed", PathPrefix: "/g", BackendURL: "http://g.internal", Activated: true},
		{ID: "r5", DeploymentID: "d5", Name: "any"},
		{ID: "r6", DeploymentID: "d6"},
	}
	public := false // the protection has its own tests
	for i := range routes {
		routes[i].RequireAuth = &public
	}
	result, err := adapter.SyncRoutes(context.Background(), server.URL, routes)
	if err != nil {
		t.Fatalf("each failure belongs to its route: %v", err)
	}
	for id, message := range map[string]string{"d1": "HTTP 400", "d2": "HTTP 500", "d3": "already taken", "d8": "already taken", "d0": "has no id"} {
		if !strings.Contains(result.FailedRoutes[id], message) || strings.Contains(result.FailedRoutes[id], "schema violation") || strings.Contains(result.FailedRoutes[id], "database is down") {
			t.Errorf("%s: want %q, got %q", id, message, result.FailedRoutes[id])
		}
	}
	if len(result.FailedRoutes) != 5 {
		t.Errorf("only five routes should fail: %v", result.FailedRoutes)
	}

	for kind, want := range map[string]string{
		"services": "billing stoa-legacy stoa-noroute stoa-renamed stoa-shared stoa-taken stoa-unlisted",
		"routes":   "billing-route by-hand stoa-legacy-route stoa-renamed-route",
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

// Removing the entities would also drop their plugins, so a removal that a newer
// publication replaces only updates them. An older publication does not come back.
func TestRegressionKongDatabaseRemovalAndPublicationInOneSync(t *testing.T) {
	for name, tc := range map[string]struct {
		published Route
		host      string // empty when the entities are gone
		fails     bool
	}{
		"newer publication":   {Route{DeploymentID: "d2", Generation: 1, BackendURL: "http://new.internal"}, "new.internal", false},
		"refused publication": {Route{DeploymentID: "d2", Generation: 1, BackendURL: "http://refused.internal"}, "old.internal", true},
		"older publication":   {Route{DeploymentID: "d1", Generation: 1, BackendURL: "http://new.internal"}, "", false},
	} {
		t.Run(name, func(t *testing.T) {
			tags := []interface{}{"stoa-managed", "stoa-route-cat-1"}
			fake := &fakeKongDatabase{entities: map[string]map[string]map[string]interface{}{
				"services": {"s1": {"id": "s1", "name": "stoa-orders", "host": "old.internal", "tags": tags}},
				"routes":   {"r1": {"id": "r1", "name": "stoa-orders-route", "service": map[string]string{"name": "stoa-orders"}, "tags": tags}},
			}, plugins: map[string]string{
				"/plugins":             `{"name":"key-auth","enabled":true}`,
				"/services/s1/plugins": `{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme"]}}`,
			}}
			server := httptest.NewServer(fake)
			defer server.Close()
			published := tc.published
			published.ID, published.TenantID, published.Name, published.PathPrefix, published.Activated = "cat-1", "acme", "orders", "/orders", true
			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL,
				[]Route{{APICatalogID: "cat-1", DeploymentID: "d1", Generation: 2, Removing: true}, published})
			if err != nil {
				t.Fatal(err)
			}
			if _, failed := result.FailedRoutes["d1"]; failed != tc.fails {
				t.Errorf("removal failed: %v, want %v: %v", failed, tc.fails, result.FailedRoutes)
			}
			host := ""
			if service := fake.entities["services"]["s1"]; service != nil {
				host = service["host"].(string)
			}
			if host != tc.host || len(fake.entities["services"]) != len(fake.entities["routes"]) {
				t.Errorf("got host %q, want %q: %v", host, tc.host, fake.entities)
			}
		})
	}
}

func TestRegressionKongDatabasePublishesOnlyProtectedRoutes(t *testing.T) {
	const service, global = "/services/id-1/plugins", "/plugins"
	no, yes := false, true
	for name, tc := range map[string]struct {
		plugins   map[string]string
		required  *bool
		published bool
	}{
		"no plugin, not told":      {nil, nil, false},
		"no plugin, required":      {nil, &yes, false},
		"no plugin, not required":  {nil, &no, true},
		"service plugin":           {map[string]string{service: `{"name":"jwt","enabled":true}`}, &yes, false},
		"service plugin and group": {map[string]string{service: `{"name":"jwt","enabled":true},{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme"]}}`}, &yes, true},
		"group of another tenant":  {map[string]string{service: `{"name":"jwt","enabled":true},{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-beta"]}}`}, &yes, false},
		"groups of two tenants":    {map[string]string{service: `{"name":"jwt","enabled":true},{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme","stoa-tenant-beta"]}}`}, &yes, false},
		"global plugin":            {map[string]string{global: `{"name":"key-auth","enabled":true,"service":null}`}, &yes, false},
		"global plugin and groups": {map[string]string{global: `{"name":"key-auth","enabled":true}`, service: `{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme"]}}`}, &yes, true},
		"groups that are refused":  {map[string]string{global: `{"name":"key-auth","enabled":true}`, service: `{"name":"acl","enabled":true,"config":{"deny":["beta"]}}`}, &yes, false},
		"global plugin and group":  {map[string]string{global: `{"name":"key-auth","enabled":true},{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme"]}}`}, &yes, true},
		"groups without a plugin":  {map[string]string{service: `{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme"]}}`}, &yes, false},
		"plugin of another one":    {map[string]string{global: `{"name":"key-auth","enabled":true,"service":{"id":"other"}}`}, &yes, false},
		"plugin of a consumer":     {map[string]string{service: `{"name":"key-auth","enabled":true,"consumer":{"id":"c"}}`}, &yes, false},
		"plugin of a route":        {map[string]string{global: `{"name":"key-auth","enabled":true,"route":{"id":"r"}}`}, &yes, false},
		"disabled plugin":          {map[string]string{service: `{"name":"key-auth","enabled":false}`}, &yes, false},
		"other plugin":             {map[string]string{service: `{"name":"rate-limiting","enabled":true}`}, &yes, false},
		"anonymous fallback":       {map[string]string{service: `{"name":"key-auth","enabled":true,"config":{"anonymous":"guest"}}`}, &yes, false},
		"global plugin replaced":   {map[string]string{service: `{"name":"key-auth","enabled":true,"config":{"anonymous":"guest"}}`, global: `{"name":"key-auth","enabled":true}`}, &yes, false},
		"other global plugin kept": {map[string]string{service: `{"name":"key-auth","enabled":true,"config":{"anonymous":"guest"}},{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme"]}}`, global: `{"name":"jwt","enabled":true}`}, &yes, true},
	} {
		t.Run(name, func(t *testing.T) {
			fake := &fakeKongDatabase{plugins: tc.plugins, entities: map[string]map[string]map[string]interface{}{"services": {}, "routes": {}}}
			server := httptest.NewServer(fake)
			defer server.Close()
			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
				{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", TenantID: "acme", BackendURL: "http://a.internal", Activated: true, RequireAuth: tc.required},
			})
			if err != nil {
				t.Fatal(err)
			}
			if published := len(fake.entities["routes"]) == 1; published != tc.published || (result.FailedRoutes["d1"] == "") != tc.published {
				t.Errorf("published: %v, want %v: %v", published, tc.published, result.FailedRoutes)
			}
		})
	}
}

// A plugin of the route replaces the one of its service or of the gateway, and a
// route that was moved to another service comes back to the one that was checked.
func TestRegressionKongDatabaseChecksTheExistingRoute(t *testing.T) {
	const strict, open = `{"name":"key-auth","enabled":true}`, `{"name":"key-auth","enabled":true,"config":{"anonymous":"guest"}}`
	const acl = `{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-acme"]}}`
	for name, tc := range map[string]struct {
		route, service, global string // plugins
		published              bool
	}{
		"open route, protected gateway":  {open, "", strict, false},
		"open route, protected service":  {open, strict, "", false},
		"protected route, open service":  {strict, open + "," + acl, "", true},
		"protected route only":           {strict + "," + acl, "", "", true},
		"protected, for every tenant":    {strict, strict, "", false},
		"acl of the route comes first":   {`{"name":"acl","enabled":true,"config":{"allow":["stoa-tenant-beta"]}}`, strict + "," + acl, "", false},
		"disabled plugin of the route":   {`{"name":"key-auth","enabled":false,"config":{"anonymous":"guest"}}`, acl, strict, true},
		"other plugin type on the route": {`{"name":"jwt","enabled":true,"config":{"anonymous":"guest"}}`, acl, strict, true},
		"open route and service":         {strict, strict, `{"name":"key-auth","enabled":true,"route":{"id":"rt"},"service":{"id":"s"},"config":{"anonymous":"guest"}}`, false},
		"plugin for the other service":   {"", "", `{"name":"key-auth","enabled":true,"route":{"id":"rt"},"service":{"id":"other"}}`, false},
	} {
		t.Run(name, func(t *testing.T) {
			tags := []interface{}{"stoa-managed", "stoa-route-r1"}
			fake := &fakeKongDatabase{
				plugins: map[string]string{"/routes/rt/plugins": tc.route, "/services/s/plugins": tc.service, "/plugins": tc.global},
				entities: map[string]map[string]map[string]interface{}{
					"services": {"s": {"id": "s", "name": "stoa-a", "host": "old.internal", "tags": tags}},
					"routes": {"rt": {"id": "rt", "name": "stoa-a-route", "tags": tags, "methods": nil,
						"paths": []interface{}{"/a"}, "service": map[string]interface{}{"id": "other"}}},
				},
			}
			server := httptest.NewServer(fake)
			defer server.Close()
			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
				{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", TenantID: "acme", BackendURL: "http://a.internal", Activated: true},
			})
			if err != nil {
				t.Fatal(err)
			}
			want, host := "map[id:other]", "old.internal" // the service may be in use
			if tc.published {
				want, host = "map[id:s]", "a.internal"
			}
			if got := fake.entities["services"]["s"]["host"]; got != host {
				t.Errorf("host of the service: %v, want %s", got, host)
			}
			if got := fmt.Sprint(fake.entities["routes"]["rt"]["service"]); got != want || (result.FailedRoutes["d1"] == "") != tc.published {
				t.Errorf("service of the route: %s, want %s: %v", got, want, result.FailedRoutes)
			}
		})
	}
}

// Two tenants can have an API with the same id, which gives the same path.
func TestRegressionKongDatabaseRefusesATakenPath(t *testing.T) {
	public := false
	route := func(id string, methods ...string) Route {
		return Route{ID: id, DeploymentID: "d-" + id, Name: id, PathPrefix: "/apis/orders", BackendURL: "http://" + id + ".internal", Methods: methods, Activated: true, RequireAuth: &public}
	}
	taken := func(path string, methods ...interface{}) map[string]interface{} {
		return map[string]interface{}{"id": "by-hand", "name": "by-hand", "paths": []interface{}{path}, "methods": methods}
	}
	limited := func(criterion string, value interface{}, paths ...interface{}) map[string]interface{} {
		return map[string]interface{}{"id": "by-hand", "name": "by-hand", "paths": paths, criterion: value}
	}
	list, header := []interface{}{"x"}, map[string]interface{}{"x-tenant": []interface{}{"beta"}}
	for name, tc := range map[string]struct {
		existing map[string]interface{}
		routes   []Route
		failed   string
	}{
		"default for a host":    {limited("hosts", list, "/"), []Route{route("a", "GET")}, "d-a"},
		"host, without a path":  {limited("hosts", list), []Route{route("a", "GET")}, "d-a"},
		"header":                {limited("headers", header), []Route{route("a", "GET")}, "d-a"},
		"server name":           {limited("snis", list, "/"), []Route{route("a", "GET")}, "d-a"},
		"source":                {limited("sources", []interface{}{map[string]interface{}{"ip": "192.0.2.1"}}), []Route{route("a", "GET")}, "d-a"},
		"host, other path":      {limited("hosts", list, "/billing"), []Route{route("a", "GET")}, ""},
		"no criterion":          {limited("hosts", []interface{}{}), []Route{route("a", "GET")}, ""},
		"not http":              {limited("protocols", []interface{}{"tcp", "tls"}), []Route{route("a")}, ""},
		"method, without path":  {limited("methods", []interface{}{"GET"}), []Route{route("a")}, "d-a"},
		"in one sync":           {nil, []Route{route("a", "GET"), route("b", "GET", "POST")}, "d-b"},
		"every method":          {nil, []Route{route("a"), route("b", "GET")}, "d-b"},
		"other methods":         {nil, []Route{route("a", "GET"), route("b", "POST")}, ""},
		"route of kong":         {taken("/apis/orders/"), []Route{route("a", "GET")}, "d-a"},
		"longer segment":        {taken("/apis/orders-v2"), []Route{route("a", "GET")}, ""},
		"start of the segment":  {taken("/apis/ord"), []Route{route("a", "GET")}, "d-a"},
		"path below":            {taken("/apis/orders/admin"), []Route{route("a", "GET")}, "d-a"},
		"path above":            {taken("/apis"), []Route{route("a", "GET")}, "d-a"},
		"other method above":    {taken("/apis", "PUT"), []Route{route("a", "GET")}, ""},
		"default route":         {taken("/"), []Route{route("a", "GET")}, ""},
		"default with a method": {taken("/", "GET"), []Route{route("a")}, "d-a"},
		"other method of kong":  {taken("/apis/orders", "PUT"), []Route{route("a", "GET")}, ""},
		"segment of kong":       {taken("~/apis/orders(?:/|$)"), []Route{route("a", "GET")}, "d-a"},
		"segment above":         {taken("~/apis(?:/|$)"), []Route{route("a", "GET")}, "d-a"},
		"segment below":         {taken("~/apis/orders/v1\\.0(?:/|$)"), []Route{route("a", "GET")}, "d-a"},
		"other segment":         {taken("~/apis/orders-v2(?:/|$)"), []Route{route("a", "GET")}, ""},
		"start of a segment":    {taken("~/apis/ord(?:/|$)"), []Route{route("a", "GET")}, ""},
		"expression, elsewhere": {taken(`~/billing/\d+`), []Route{route("a", "GET")}, ""},
		"expression, below":     {taken(`~/apis/orders/\d+$`), []Route{route("a", "GET")}, "d-a"},
		"expression, above":     {taken("~/apis/[a-z]+"), []Route{route("a", "GET")}, "d-a"},
		"expression, anything":  {taken("~/.*"), []Route{route("a", "GET")}, "d-a"},
		"expression, no case":   {taken("~(?i)/APIS/orders"), []Route{route("a", "GET")}, "d-a"},
		"expression, choice":    {taken("~/billing/a|/apis/orders"), []Route{route("a", "GET")}, "d-a"},
		"expression, not read":  {taken("~/billing(?=/)"), []Route{route("a", "GET")}, "d-a"},
		"encoded path":          {taken("~/apis/%6Frders"), []Route{route("a", "GET")}, "d-a"},
	} {
		t.Run(name, func(t *testing.T) {
			fake := &fakeKongDatabase{entities: map[string]map[string]map[string]interface{}{"services": {}, "routes": {}}}
			if tc.existing != nil {
				fake.entities["routes"]["by-hand"] = tc.existing
			}
			server := httptest.NewServer(fake)
			defer server.Close()
			for range 2 { // a route does not conflict with itself
				result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, tc.routes)
				if err != nil {
					t.Fatal(err)
				}
				if tc.failed == "" && len(result.FailedRoutes) != 0 || tc.failed != "" && (len(result.FailedRoutes) != 1 || !strings.Contains(result.FailedRoutes[tc.failed], "already taken")) {
					t.Errorf("failed routes: %v, want %q", result.FailedRoutes, tc.failed)
				}
			}
		})
	}
}

// Kong compares plain paths character by character: only an expression stops at the
// end of the segment.
func TestRegressionKongDatabasePathStopsAtTheSegment(t *testing.T) {
	public := false
	for path, want := range map[string]string{
		"/apis/orders":     `~/apis/orders(?:/|$)`,
		"/apis/orders/":    `~/apis/orders(?:/|$)`,
		"/apis/v1.0":       `~/apis/v1\.0(?:/|$)`,
		"/apis/%6Frders":   "",
		"/apis/{id}":       "",
		"/apis/../billing": "",
		"/apis//orders":    "",
		"apis":             "",
		"/":                "",
	} {
		fake := &fakeKongDatabase{entities: map[string]map[string]map[string]interface{}{"services": {}, "routes": {}}}
		server := httptest.NewServer(fake)
		result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
			{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: path, BackendURL: "http://a.internal", Activated: true, RequireAuth: &public},
		})
		server.Close()
		if err != nil {
			t.Fatal(err)
		}
		got := ""
		for _, entity := range fake.entities["routes"] {
			got = entity["paths"].([]interface{})[0].(string)
		}
		if got != want || (result.FailedRoutes["d1"] == "") != (want != "") {
			t.Errorf("%s: got %q, want %q: %v", path, got, want, result.FailedRoutes)
		}
	}
	expression := regexp.MustCompile("^" + strings.TrimPrefix(kongSegmentPath("/apis/orders"), "~"))
	for path, want := range map[string]bool{"/apis/orders": true, "/apis/orders/": true, "/apis/orders/1": true, "/apis/orders-v2": false, "/x/apis/orders": false} {
		if expression.MatchString(path) != want {
			t.Errorf("%s: want a match: %v", path, want)
		}
	}
}

// The backend of a service only changes for its own route, and only with it.
func TestRegressionKongDatabaseKeepsTheBackendOfOtherRoutes(t *testing.T) {
	public := false
	for name, tc := range map[string]struct {
		path  string
		other map[string]interface{}
		host  string
	}{
		"own route":     {"/a", nil, "new.internal"},
		"shared":        {"/a", map[string]interface{}{"id": "by-hand", "name": "by-hand", "paths": []interface{}{"/b"}, "service": map[string]interface{}{"id": "s"}}, "old.internal"},
		"route refused": {"/broken", nil, "old.internal"},
	} {
		t.Run(name, func(t *testing.T) {
			tags := []interface{}{"stoa-managed", "stoa-route-r1"}
			fake := &fakeKongDatabase{entities: map[string]map[string]map[string]interface{}{
				"services": {"s": {"id": "s", "name": "stoa-before", "host": "old.internal", "path": "/v1", "tags": tags}},
				"routes":   {"rt": {"id": "rt", "name": "stoa-before-route", "tags": tags, "paths": []interface{}{"/a"}, "service": map[string]interface{}{"id": "s"}}},
			}}
			if tc.other != nil {
				fake.entities["routes"]["by-hand"] = tc.other
			}
			server := httptest.NewServer(fake)
			defer server.Close()
			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
				{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: tc.path, BackendURL: "http://new.internal", Activated: true, RequireAuth: &public},
			})
			if err != nil {
				t.Fatal(err)
			}
			service, published := fake.entities["services"]["s"], tc.host == "new.internal"
			if service["host"] != tc.host || (service["path"] == nil) != published || (service["name"] == "stoa-a") != published || (result.FailedRoutes["d1"] == "") != published {
				t.Errorf("service: %v, want the host %s: %v", service, tc.host, result.FailedRoutes)
			}
		})
	}
}

// A tenant chooses its backend: Kong must not open its own Admin API to it.
func TestRegressionKongDatabaseRefusesItsOwnHostAsBackend(t *testing.T) {
	const admin = "http://kong-admin.internal:8001"
	for backend, allowed := range map[string]bool{
		"http://orders.internal:8080/v1":   true,
		"http://10.0.0.8":                  true,
		"https://[2001:db8::1]:8443":       true,
		"http://localhost:8001":            false,
		"http://LOCALHOST.":                false,
		"http://127.0.0.1:8001":            false,
		"http://127.1":                     false,
		"http://0x7f000001":                false,
		"http://0.0.0.0:8001":              false,
		"http://[::1]:8001":                false,
		"http://[fe80::1%25eth0]:8001":     false,
		"http://[::ffff:127.0.0.1]:8001":   false,
		"http://169.254.169.254/latest":    false,
		"http://metadata.google.internal":  false,
		"http://Kong-Admin.internal:8001/": false,
		"http://kong-admin.internal./":     false,
	} {
		if err := checkKongBackend(Route{Name: "a", BackendURL: backend}, admin); (err == nil) != allowed {
			t.Errorf("%s: allowed %v, got %v", backend, allowed, err)
		}
	}
	public := false
	fake := &fakeKongDatabase{entities: map[string]map[string]map[string]interface{}{"services": {}, "routes": {}}}
	server := httptest.NewServer(fake)
	defer server.Close()
	result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
		{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", BackendURL: server.URL, Activated: true, RequireAuth: &public},
	})
	if err != nil || fake.writes != 0 || !strings.Contains(result.FailedRoutes["d1"], "not allowed") {
		t.Errorf("want a refusal and no write, got %v, %d writes, %v", err, fake.writes, result.FailedRoutes)
	}
}

// Without the plugins of Kong, no route can be checked.
func TestRegressionKongDatabaseNeedsThePlugins(t *testing.T) {
	writes := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			writes++
		}
		status := http.StatusBadRequest // /config
		if r.URL.Path == "/plugins" {
			status = http.StatusForbidden
		}
		if r.URL.Path == "/routes" {
			_, _ = w.Write([]byte(`{"data":[]}`))
			return
		}
		w.WriteHeader(status)
	}))
	defer server.Close()
	result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
		{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", BackendURL: "http://a.internal", Activated: true},
	})
	if err == nil || writes != 0 || len(result.FailedRoutes) != 0 {
		t.Errorf("want a global error and no write, got %v, %d writes, %v", err, writes, result)
	}
}

// A removal is only done when Kong tells everything that is left to remove.
func TestRegressionKongDatabaseRemovalNeedsTheWholeList(t *testing.T) {
	const route = `{"id":"rt","name":"stoa-a-route","tags":["stoa-managed","stoa-route-r1"]}`
	for name, tc := range map[string]struct {
		pages   []string // of the routes
		deleted string
		fails   bool
	}{
		"nothing left":  {[]string{`{"data":[]}`}, "", false},
		"no list":       {[]string{`{}`}, "", true},
		"null list":     {[]string{`{"data":null}`}, "", true},
		"no id":         {[]string{`{"data":[{"tags":["stoa-managed","stoa-route-r1"]}]}`}, "", true},
		"second page":   {[]string{`{"data":[],"next":"/routes?offset=1"}`, `{"data":[` + route + `]}`}, "/routes/rt", false},
		"no second one": {[]string{`{"data":[` + route + `],"next":"/routes?offset=1"}`, `{}`}, "", true},
	} {
		t.Run(name, func(t *testing.T) {
			deleted := ""
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch {
				case r.URL.Path == "/config":
					w.WriteHeader(http.StatusBadRequest)
				case r.Method == http.MethodDelete:
					deleted += r.URL.Path
					w.WriteHeader(http.StatusNoContent)
				case r.URL.Path == "/routes":
					page, _ := strconv.Atoi(r.URL.Query().Get("offset"))
					_, _ = w.Write([]byte(tc.pages[page]))
				default:
					_, _ = w.Write([]byte(`{"data":[]}`))
				}
			}))
			defer server.Close()
			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{{APICatalogID: "r1", DeploymentID: "d1", Removing: true}})
			if err != nil || deleted != tc.deleted || (result.FailedRoutes["d1"] != "") != tc.fails {
				t.Errorf("deleted %q, want %q; failures %v, want one: %v; %v", deleted, tc.deleted, result.FailedRoutes, tc.fails, err)
			}
		})
	}
}
