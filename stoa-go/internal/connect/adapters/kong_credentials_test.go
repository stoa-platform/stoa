package adapters

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"
)

func TestRegressionKongInjectCredentials(t *testing.T) {
	var calls []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		calls = append(calls, fmt.Sprintf("%s %s %s", r.Method, r.URL.Path, body))
		switch {
		case r.URL.Path == "/consumers/stoa-refused":
			w.WriteHeader(http.StatusBadRequest)
			_, _ = w.Write([]byte(`{"message":"schema violation","fields":{"key":"must-not-be-logged"}}`))
		case r.Method == http.MethodPost: // every credential already exists
			w.WriteHeader(http.StatusConflict)
		case r.Method == http.MethodGet: // k1 belongs to another consumer
			_, _ = w.Write([]byte(`{"data":[{"id":"id-k4","key":"k4"},{"id":"id-user","username":"user"},{"id":"id-client","client_id":"client"}]}`))
		}
	}))
	defer server.Close()

	err := NewKongAdapter(AdapterConfig{}).InjectCredentials(context.Background(), server.URL, []Credential{
		{ConsumerID: "refused", AuthType: "key-auth", Key: "k0"},
		{ConsumerID: "c1", AuthType: "key-auth", Key: "k1"},
		{ConsumerID: "c2", AuthType: "basic-auth", Key: "user", Secret: "new", TenantID: "acme"},
		{ConsumerID: "c3", AuthType: "oauth2", APIName: "app", Key: "client", Secret: "new"},
		{ConsumerID: "c4", AuthType: "key-auth", Key: "k4"},
	})

	if err == nil || strings.Contains(err.Error(), "must-not-be-logged") {
		t.Fatalf("want an error with Kong's message only, got: %v", err)
	}
	for _, want := range []string{"consumer refused", "schema violation", "consumer c1"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("error does not mention %q: %v", want, err)
		}
	}
	for _, consumer := range []string{"consumer c2", "consumer c3", "consumer c4"} {
		if strings.Contains(err.Error(), consumer) {
			t.Errorf("%s should be up to date: %v", consumer, err)
		}
	}
	for _, want := range []string{
		`PUT /consumers/stoa-c2 {"tags":["stoa-managed","stoa-tenant-acme"],"username":"stoa-c2"}`,
		`PATCH /consumers/stoa-c2/basic-auth/id-user {"password":"new","username":"user"}`,
		`PATCH /consumers/stoa-c3/oauth2/id-client {"client_id":"client","client_secret":"new","hash_secret":false,"name":"app"}`,
	} {
		if !slices.Contains(calls, want) {
			t.Errorf("missing call %s\nin %s", want, strings.Join(calls, "\n   "))
		}
	}
}

func TestRegressionKongErrorsHideTheKeys(t *testing.T) {
	var mu sync.Mutex // a dropped connection can still be handled during the next call
	var paths []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		paths = append(paths, r.URL.Path)
		mu.Unlock()
		if r.Method == http.MethodGet {
			panic(http.ErrAbortHandler) // the connection drops
		}
		w.WriteHeader(map[string]int{http.MethodPut: 200, http.MethodPost: 409}[r.Method])
	}))
	err := NewKongAdapter(AdapterConfig{}).InjectCredentials(context.Background(), server.URL, []Credential{{ConsumerID: "c1", AuthType: "key-auth", Key: "must-not-be-logged"}})
	server.Close() // waits for the calls in progress
	mu.Lock()
	defer mu.Unlock()
	if err == nil || strings.Contains(fmt.Sprint(err, paths), "must-not-be-logged") {
		t.Errorf("want an error, and no key in it or in an address: %v, %v", err, paths)
	}
}
