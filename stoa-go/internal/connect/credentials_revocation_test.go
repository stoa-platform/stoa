package connect

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"sort"
	"strings"
	"testing"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

type fakeConsumer struct {
	tags  []interface{}
	creds map[string]string // "key-auth/<key>" -> secret
}

// fakeKong mimics the Admin API of a Kong with a database: consumers are listed
// one per page, and deleting a consumer drops its credentials.
type fakeKong struct {
	t           *testing.T
	consumers   map[string]*fakeConsumer
	noTagFilter bool // what Kong 3.9 does without a database
}

func (k *fakeKong) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	reply := func(status int, body interface{}) {
		w.WriteHeader(status)
		_ = json.NewEncoder(w).Encode(body)
	}
	keyField := map[string]string{"key-auth": "key", "basic-auth": "username", "oauth2": "client_id"}
	var body map[string]interface{}
	_ = json.NewDecoder(r.Body).Decode(&body)
	parts := strings.Split(strings.Trim(r.URL.Path, "/"), "/")

	if len(parts) == 1 { // GET /consumers
		if k.noTagFilter && r.URL.Query().Has("tags") {
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		var names []string
		for name, c := range k.consumers {
			if strings.Contains(fmt.Sprint(c.tags), r.URL.Query().Get("tags")) && name > r.URL.Query().Get("offset") {
				names = append(names, name)
			}
		}
		sort.Strings(names)
		page := map[string]interface{}{"data": []interface{}{}, "next": nil}
		if len(names) > 0 {
			page["data"] = []interface{}{map[string]interface{}{"id": names[0], "username": names[0], "tags": k.consumers[names[0]].tags}}
		}
		if len(names) > 1 {
			page["next"] = "/consumers?" + strings.Split(r.URL.RawQuery, "&offset")[0] + "&offset=" + names[0]
		}
		reply(http.StatusOK, page)
		return
	}

	consumer := k.consumers[parts[1]]
	switch {
	case len(parts) == 2 && r.Method == http.MethodPut:
		if consumer == nil {
			consumer = &fakeConsumer{creds: map[string]string{}}
			k.consumers[parts[1]] = consumer
		}
		consumer.tags, _ = body["tags"].([]interface{})
		reply(http.StatusOK, body)
	case len(parts) == 2 && r.Method == http.MethodDelete:
		delete(k.consumers, parts[1])
		w.WriteHeader(http.StatusNoContent)
	case len(parts) == 3 && r.Method == http.MethodGet:
		data := []interface{}{}
		for id := range consumer.creds {
			if kind, key, _ := strings.Cut(id, "/"); kind == parts[2] {
				data = append(data, map[string]interface{}{"id": key, keyField[kind]: key})
			}
		}
		reply(http.StatusOK, map[string]interface{}{"data": data, "next": nil})
	case len(parts) == 3 && r.Method == http.MethodPost:
		id := parts[2] + "/" + fmt.Sprint(body[keyField[parts[2]]])
		for _, c := range k.consumers {
			if _, exists := c.creds[id]; exists {
				w.WriteHeader(http.StatusConflict)
				return
			}
		}
		consumer.creds[id] = fmt.Sprint(body["password"])
		reply(http.StatusCreated, body)
	case len(parts) == 4 && consumer.creds[parts[2]+"/"+parts[3]] == "": // someone else's
		w.WriteHeader(http.StatusNotFound)
	case len(parts) == 4 && r.Method == http.MethodPatch:
		consumer.creds[parts[2]+"/"+parts[3]] = fmt.Sprint(body["password"])
		reply(http.StatusOK, body)
	case len(parts) == 4 && r.Method == http.MethodDelete:
		delete(consumer.creds, parts[2]+"/"+parts[3])
		w.WriteHeader(http.StatusNoContent)
	default:
		k.t.Errorf("unexpected Kong call: %s %s", r.Method, r.URL)
		w.WriteHeader(http.StatusNotFound)
	}
}

func (k *fakeKong) state() string {
	var lines []string
	for name, c := range k.consumers {
		lines = append(lines, name)
		for id, secret := range c.creds {
			lines = append(lines, strings.TrimSuffix(name+":"+id+"="+secret, "=<nil>"))
		}
	}
	sort.Strings(lines)
	return strings.Join(lines, " ")
}

func TestRegressionCredentialSyncReconcilesWithVault(t *testing.T) {
	// None of these is a consumer that STOA made for this tenant.
	kong := &fakeKong{t: t, consumers: map[string]*fakeConsumer{
		"alice":      {tags: []interface{}{"ops"}, creds: map[string]string{"key-auth/a": "<nil>"}},
		"stoa-hand":  {tags: []interface{}{"stoa-tenant-acme"}, creds: map[string]string{}},
		"stoa-older": {tags: []interface{}{"stoa-managed"}, creds: map[string]string{}},
		"stoa-other": {tags: []interface{}{"stoa-managed", "stoa-tenant-globex"}, creds: map[string]string{}},
	}}
	gateway := httptest.NewServer(kong)
	defer gateway.Close()
	status, body := http.StatusOK, ""
	vaultServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	defer vaultServer.Close()
	vc, err := NewVaultClient(VaultConfig{Addr: vaultServer.URL, Token: "test-token", Path: "stoa"})
	if err != nil {
		t.Fatalf("create vault client: %v", err)
	}
	agent := New(Config{ControlPlaneURL: "http://localhost", GatewayAPIKey: "key"})
	creds := func(items string) string { return `{"data":{"data":{"credentials":[` + items + `]}}}` }
	const c1 = `{"consumer_id":"c1","auth_type":"key-auth","key":"k1"}`
	const c2 = `{"consumer_id":"c2","auth_type":"basic-auth","key":"u2","secret":"old"}`
	for i, step := range []struct {
		name       string
		status     int
		body, want string
	}{
		{"add", 200, creds(c1 + "," + c2), "stoa-c1 stoa-c1:key-auth/k1 stoa-c2 stoa-c2:basic-auth/u2=old stoa-hand stoa-older stoa-other"},
		{"rotate", 200, creds(strings.ReplaceAll(c1, "k1", "k9") + "," + strings.ReplaceAll(c2, "old", "new")),
			"stoa-c1 stoa-c1:key-auth/k9 stoa-c2 stoa-c2:basic-auth/u2=new stoa-hand stoa-older stoa-other"},
		{"remove one", 200, creds(c2), "stoa-c2 stoa-c2:basic-auth/u2=old stoa-hand stoa-older stoa-other"},
		{"vault unavailable keeps everything", 400, `{"errors":["down"]}`, "stoa-c2 stoa-c2:basic-auth/u2=old stoa-hand stoa-older stoa-other"},
		{"unknown mount keeps everything", 404, `{"errors":["no handler for route"]}`, "stoa-c2 stoa-c2:basic-auth/u2=old stoa-hand stoa-older stoa-other"},
		{"unreadable entry revokes nothing", 200, creds(c1 + `,{"consumer_id":"c2"}`), "stoa-c1 stoa-c1:key-auth/k1 stoa-c2 stoa-c2:basic-auth/u2=old stoa-hand stoa-older stoa-other"},
		{"unknown type keeps the key", 200, creds(strings.ReplaceAll(c1, "key-auth", "apikey") + "," + c2), "stoa-c1 stoa-c1:key-auth/k1 stoa-c2 stoa-c2:basic-auth/u2=old stoa-hand stoa-older stoa-other"},
		{"key moved, first cycle", 200, creds(strings.ReplaceAll(c1, "c1", "c3") + "," + c2), "stoa-c2 stoa-c2:basic-auth/u2=old stoa-c3 stoa-hand stoa-older stoa-other"},
		{"key moved, next cycle", 200, creds(strings.ReplaceAll(c1, "c1", "c3") + "," + c2), "stoa-c2 stoa-c2:basic-auth/u2=old stoa-c3 stoa-c3:key-auth/k1 stoa-hand stoa-older stoa-other"},
		{"empty list", 200, creds(""), "stoa-hand stoa-older stoa-other"},
		{"add again", 200, creds(c1), "stoa-c1 stoa-c1:key-auth/k1 stoa-hand stoa-older stoa-other"},
		{"deleted secret", 404, `{"data":{"data":null,"metadata":{"deletion_time":"2026-01-01T00:00:00Z","version":2}}}`, "stoa-hand stoa-older stoa-other"},
	} {
		status, body, kong.noTagFilter = step.status, step.body, i%2 == 1
		agent.RunCredentialSync(context.Background(), vc, adapters.NewKongAdapter(adapters.AdapterConfig{}), gateway.URL, "acme")
		if got := kong.state(); got != "alice alice:key-auth/a "+step.want {
			t.Fatalf("%s:\n got %s\nwant %s", step.name, got, "alice alice:key-auth/a "+step.want)
		}
	}
}
