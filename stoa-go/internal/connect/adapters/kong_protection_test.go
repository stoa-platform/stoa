package adapters

import (
	"context"
	"fmt"
	"net/http/httptest"
	"strings"
	"testing"
)

// The control plane requires authentication on every route: Kong must not serve
// one that anonymous requests can reach.
func TestRegressionKongDBLessNeedsAnEffectiveAuthentication(t *testing.T) {
	no, yes := false, true
	const existing = `
services:
- {id: s1, name: stoa-a, host: old.internal, tags: [stoa-managed, stoa-route-r1]}
- {id: s2, name: other, host: other.internal}
routes:
- {id: rt1, name: stoa-a-route, service: s1, paths: [/a], tags: [stoa-managed, stoa-route-r1]}
- {id: rt2, name: other-route, service: s2, paths: [/other]}
`
	for name, tc := range map[string]struct {
		plugins   string
		created   bool // the API is not in Kong yet
		required  *bool
		published bool
	}{
		"no plugin":                         {plugins: ``},
		"no plugin, new api":                {plugins: ``, created: true},
		"no plugin, required":               {plugins: ``, required: &yes},
		"no plugin, public api":             {plugins: ``, required: &no, published: true},
		"another kind of plugin":            {plugins: `{id: p1, name: cors}`},
		"global":                            {plugins: `{id: p1, name: key-auth}`, published: true},
		"global, new api":                   {plugins: `{id: p1, name: key-auth}`, created: true, published: true},
		"service":                           {plugins: `{id: p1, name: key-auth, service: s1}`, published: true},
		"service by name":                   {plugins: `{id: p1, name: key-auth, service: stoa-a}`, published: true},
		"route":                             {plugins: `{id: p1, name: jwt, route: rt1}`, published: true},
		"route and service":                 {plugins: `{id: p1, name: jwt, route: rt1, service: s1}`, published: true},
		"route with another service":        {plugins: `{id: p1, name: jwt, route: rt1, service: s2}`},
		"another service":                   {plugins: `{id: p1, name: key-auth, service: s2}`},
		"another route":                     {plugins: `{id: p1, name: key-auth, route: rt2}`},
		"disabled":                          {plugins: `{id: p1, name: key-auth, enabled: false}`},
		"one consumer":                      {plugins: `{id: p1, name: key-auth, consumer: c1}`},
		"one consumer group":                {plugins: `{id: p1, name: key-auth, consumer_group: g1}`},
		"anonymous":                         {plugins: `{id: p1, name: key-auth, config: {anonymous: c1}}`},
		"no anonymous":                      {plugins: `{id: p1, name: key-auth, config: {anonymous: null}}`, published: true},
		"preflight without credential":      {plugins: `{id: p1, name: key-auth, config: {run_on_preflight: false}}`},
		"https only":                        {plugins: `{id: p1, name: key-auth, protocols: [https]}`},
		"http and https":                    {plugins: `{id: p1, name: key-auth, protocols: [http, https]}`, published: true},
		"on condition":                      {plugins: `{id: p1, name: key-auth, condition: some-expression}`},
		"anonymous service over global":     {plugins: `{id: p1, name: key-auth}, {id: p2, name: key-auth, service: s1, config: {anonymous: c1}}`},
		"anonymous pair over route":         {plugins: `{id: p1, name: key-auth, route: rt1}, {id: p2, name: key-auth, route: rt1, service: s1, config: {anonymous: c1}}`},
		"strict route over anonymous":       {plugins: `{id: p1, name: key-auth, config: {anonymous: c1}}, {id: p2, name: key-auth, route: rt1}`, published: true},
		"disabled does not hide the global": {plugins: `{id: p1, name: key-auth}, {id: p2, name: key-auth, service: s1, enabled: false}`, published: true},
		"strict of another type":            {plugins: `{id: p1, name: key-auth, config: {anonymous: c1}}, {id: p2, name: jwt}`, published: true},
	} {
		t.Run(name, func(t *testing.T) {
			text := "_format_version: '3.0'\nplugins: [" + tc.plugins + "]\n"
			if !tc.created {
				text += existing
			}
			seed, err := parseKongConfig(text)
			if err != nil {
				t.Fatal(err)
			}
			before := fmt.Sprint(seed)
			fake := &fakeDBLess{config: seed, answer: ""}
			server := httptest.NewServer(fake)
			defer server.Close()

			result, err := NewKongAdapter(AdapterConfig{}).SyncRoutes(context.Background(), server.URL, []Route{
				{ID: "r1", DeploymentID: "d1", Name: "a", PathPrefix: "/a", BackendURL: "http://new.internal", Activated: true, RequireAuth: tc.required},
			})
			if err != nil {
				t.Fatal(err)
			}
			if tc.published {
				if len(result.FailedRoutes) != 0 || !strings.Contains(fmt.Sprint(fake.config), "new.internal") {
					t.Errorf("the route should be published: %v", result.FailedRoutes)
				}
				return
			}
			if !strings.Contains(result.FailedRoutes["d1"], "requires authentication") {
				t.Errorf("the route should be refused: %v", result.FailedRoutes)
			}
			if fake.posts != 0 || fmt.Sprint(fake.config) != before {
				t.Errorf("a refused route changed the configuration: %v", fake.config)
			}
		})
	}
}
