package adapters

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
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
		case strings.HasSuffix(r.URL.Path, "/oauth2"):
			w.WriteHeader(http.StatusInternalServerError)
		case r.Method == http.MethodPost: // the credential already exists
			w.WriteHeader(http.StatusConflict)
		}
	}))
	defer server.Close()

	err := NewKongAdapter(AdapterConfig{}).InjectCredentials(context.Background(), server.URL, []Credential{
		{ConsumerID: "refused", AuthType: "key-auth", Key: "k0"},
		{ConsumerID: "c1", AuthType: "key-auth", Key: "k1"},
		{ConsumerID: "c2", AuthType: "basic-auth", Key: "user", Secret: "new", TenantID: "acme"},
		{ConsumerID: "c3", AuthType: "oauth2", APIName: "app", Key: "client", Secret: "new"},
	})

	if err == nil || strings.Contains(err.Error(), "must-not-be-logged") {
		t.Fatalf("want an error with Kong's message only, got: %v", err)
	}
	for _, want := range []string{"consumer refused", "schema violation", "consumer c3"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("error does not mention %q: %v", want, err)
		}
	}
	for _, consumer := range []string{"consumer c1", "consumer c2"} {
		if strings.Contains(err.Error(), consumer) {
			t.Errorf("%s should be up to date: %v", consumer, err)
		}
	}
	for _, want := range []string{
		`PUT /consumers/stoa-c2 {"tags":["stoa-managed","stoa-tenant-acme"],"username":"stoa-c2"}`,
		`POST /consumers/stoa-c2/basic-auth {"password":"new","username":"user"}`,
	} {
		if !slices.Contains(calls, want) {
			t.Errorf("missing call %s\nin %s", want, strings.Join(calls, "\n   "))
		}
	}
}
