package adapters

import (
	"encoding/json"
	"fmt"
	"strings"
	"testing"
)

const foreignEntities = `
_format_version: '3.0'
_transform: false
consumers: [{id: c1, username: alice, tags: [2026-01-01]}]
keyauth_credentials: [{id: k1, consumer: c1, key: placeholder}]
upstreams: [{id: u1, name: pool}]
certificates: [{id: x1, cert: placeholder}]
`

func TestRegressionKongConfigKeepsWhatItDoesNotManage(t *testing.T) {
	config, err := parseKongConfig(foreignEntities + `
services:
- {id: s1, name: billing, host: pool, tags: [ops]}
- {id: s2, name: stoa-before, host: old.internal, port: 80, protocol: http, path: null, enabled: true, tags: [stoa-managed, stoa-route-r2], retries: 9}
- {id: s3, name: stoa-gone, host: gone.internal, tags: [stoa-managed, stoa-route-r3]}
- {id: s4, name: stoa-shared, host: shared.internal, tags: [stoa-managed, stoa-route-r4]}
- {id: s5, name: stoa-unlisted, host: unlisted.internal, tags: [stoa-managed, stoa-route-r6]}
routes:
- {id: rt1, name: billing-route, service: s1, paths: [/billing], tags: null}
- {id: rt2, name: stoa-before-route, service: s2, paths: [/old], methods: null, tags: [stoa-managed, stoa-route-r2], strip_path: false}
- {id: rt3, name: stoa-gone-route, service: s3, paths: [/gone], tags: [stoa-managed, stoa-route-r3]}
- {id: rt4, name: by-hand, service: s4, paths: [/hand]}
plugins:
- {id: p1, name: cors, service: s1, route: null}
- {id: p2, name: key-auth, service: s2, route: null}
- {id: p5, name: jwt, service: null, route: null}
- {id: p3, name: rate-limiting, service: s3, route: null}
- {id: p4, name: acl, service: null, route: rt3}
`)
	if err != nil {
		t.Fatal(err)
	}
	want, err := parseKongConfig(foreignEntities + `
services:
- {id: s1, name: billing, host: pool, tags: [ops]}
- {id: s2, name: stoa-kept, host: new.internal, port: 443, protocol: https, path: /v1, enabled: true, tags: [stoa-managed, stoa-route-r2], retries: 9}
- {id: s4, name: stoa-shared, host: shared.internal, tags: [stoa-managed, stoa-route-r4]}
- {id: s5, name: stoa-unlisted, host: unlisted.internal, tags: [stoa-managed, stoa-route-r6]}
- {id: added, name: stoa-new, host: new.internal, port: 8080, protocol: http, path: null, enabled: true, tags: [stoa-managed, stoa-route-r5]}
routes:
- {id: rt1, name: billing-route, service: s1, paths: [/billing], tags: null}
- {id: rt2, name: stoa-kept-route, service: s2, paths: [/kept], methods: null, tags: [stoa-managed, stoa-route-r2], strip_path: false}
- {id: rt4, name: by-hand, service: s4, paths: [/hand]}
- {id: added, name: stoa-new-route, service: stoa-new, paths: [/new], methods: [GET], tags: [stoa-managed, stoa-route-r5]}
plugins:
- {id: p1, name: cors, service: s1, route: null}
- {id: p2, name: key-auth, service: s2, route: null}
- {id: p5, name: jwt, service: null, route: null}
`)
	if err != nil {
		t.Fatal(err)
	}

	// Kong gives an id to the entities added here, once they are loaded.
	for _, entity := range append(want.entities("services"), want.entities("routes")...) {
		if entity["id"] == "added" {
			delete(entity, "id")
		}
	}

	routes := []Route{
		{ID: "r2", Name: "kept", PathPrefix: "/kept", BackendURL: "https://new.internal/v1"},
		{ID: "r5", Name: "new", PathPrefix: "/new", BackendURL: "http://new.internal:8080", Methods: []string{"GET"}},
	}
	for range 2 { // the second pass changes nothing
		config.retire("r3")
		config.retire("r4")
		for _, route := range routes {
			if err := config.apply(route); err != nil {
				t.Errorf("apply %s: %v", route.Name, err)
			}
		}
		got, _ := json.MarshalIndent(config, "", " ")
		expected, _ := json.MarshalIndent(want, "", " ")
		if string(got) != string(expected) || !strings.Contains(string(got), `"2026-01-01"`) {
			t.Fatalf("got %s\nwant %s", got, expected)
		}
	}
}

func TestKongConfigRefusesWhatItCannotWrite(t *testing.T) {
	config, err := parseKongConfig(`
_format_version: '3.0'
services:
- {id: s1, name: stoa-taken, host: by-hand.internal}
- {id: s2, name: stoa-twin, host: twin.internal, tags: [stoa-managed, stoa-route-r2]}
routes: [{id: rt1, name: stoa-half-route, service: s1}]
`)
	if err != nil {
		t.Fatal(err)
	}
	before := fmt.Sprint(config)
	for _, route := range []Route{
		{ID: "r1", Name: "taken", BackendURL: "http://a.internal"},
		{ID: "r9", Name: "twin", BackendURL: "http://a.internal"},
		{ID: "r2", Name: "taken", BackendURL: "http://a.internal"},
		{ID: "r8", Name: "half", BackendURL: "http://a.internal"},
		{ID: "r3", Name: "nohost", BackendURL: ""},
		{ID: "r4", Name: "scheme", BackendURL: "ftp://a.internal"},
		{ID: "r5", Name: "port", BackendURL: "http://a.internal:99999"},
		{Name: "noid", BackendURL: "http://a.internal"},
	} {
		if err := config.apply(route); err == nil {
			t.Errorf("%s should be refused", route.Name)
		}
	}
	if after := fmt.Sprint(config); after != before {
		t.Errorf("a refused route changed the configuration: %s", after)
	}
}
