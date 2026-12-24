package connect

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
)

func TestVaultConfigFromEnv(t *testing.T) {
	cfg := VaultConfigFromEnv()
	if cfg.Path != "stoa" {
		t.Errorf("expected default path 'stoa', got %s", cfg.Path)
	}

	t.Setenv("VAULT_ADDR", "http://vault:8200")
	t.Setenv("VAULT_KV_PATH", "secret")
	cfg = VaultConfigFromEnv()
	if cfg.Addr != "http://vault:8200" {
		t.Errorf("expected addr http://vault:8200, got %s", cfg.Addr)
	}
	if cfg.Path != "secret" {
		t.Errorf("expected path 'secret', got %s", cfg.Path)
	}
}

func TestNewVaultClientNoAddr(t *testing.T) {
	_, err := NewVaultClient(VaultConfig{})
	if err == nil {
		t.Fatal("expected error when no VAULT_ADDR")
	}
}

func TestNewVaultClientNoAuth(t *testing.T) {
	_, err := NewVaultClient(VaultConfig{Addr: "http://vault:8200"})
	if err == nil {
		t.Fatal("expected error when no auth configured")
	}
}

func TestNewVaultClientWithToken(t *testing.T) {
	vc, err := NewVaultClient(VaultConfig{
		Addr:  "http://vault:8200",
		Token: "test-token",
	})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if vc == nil {
		t.Fatal("expected non-nil client")
	}
}

func TestReadCredentials(t *testing.T) {
	vaultServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/v1/stoa/data/consumers/tenant-a" {
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(map[string]interface{}{
				"data": map[string]interface{}{
					"data": map[string]interface{}{
						"credentials": []interface{}{
							map[string]interface{}{
								"consumer_id": "consumer-1",
								"api_name":    "petstore",
								"auth_type":   "key-auth",
								"key":         "api-key-123",
							},
							map[string]interface{}{
								"consumer_id": "consumer-2",
								"api_name":    "users",
								"auth_type":   "basic-auth",
								"key":         "admin",
								"secret":      "password123",
							},
						},
					},
				},
			})
			return
		}
		w.WriteHeader(http.StatusNotFound)
	}))
	defer vaultServer.Close()

	vc, err := NewVaultClient(VaultConfig{
		Addr:  vaultServer.URL,
		Token: "test-token",
		Path:  "stoa",
	})
	if err != nil {
		t.Fatalf("create vault client: %v", err)
	}

	creds, err := vc.ReadCredentials(context.Background(), "tenant-a")
	if err != nil {
		t.Fatalf("read credentials: %v", err)
	}
	if len(creds) != 2 {
		t.Fatalf("expected 2 credentials, got %d", len(creds))
	}
	if creds[0].ConsumerID != "consumer-1" {
		t.Errorf("expected consumer-1, got %s", creds[0].ConsumerID)
	}
	if creds[0].AuthType != "key-auth" {
		t.Errorf("expected key-auth, got %s", creds[0].AuthType)
	}
	if creds[1].Secret != "password123" {
		t.Errorf("expected password123, got %s", creds[1].Secret)
	}
}

func TestReadCredentialsNoData(t *testing.T) {
	vaultServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"errors":[]}`))
	}))
	defer vaultServer.Close()

	vc, err := NewVaultClient(VaultConfig{
		Addr:  vaultServer.URL,
		Token: "test-token",
	})
	if err != nil {
		t.Fatalf("create vault client: %v", err)
	}

	creds, err := vc.ReadCredentials(context.Background(), "nonexistent")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(creds) != 0 {
		t.Errorf("expected 0 credentials, got %d", len(creds))
	}
}

// vaultWithToken serves lookup-self with the given data and counts renewals.
func vaultWithToken(t *testing.T, status int, data map[string]interface{}) (*VaultClient, *atomic.Int32) {
	t.Helper()
	var renewals atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch r.URL.Path {
		case "/v1/auth/token/lookup-self":
			w.WriteHeader(status)
			_ = json.NewEncoder(w).Encode(map[string]interface{}{"data": data})
		case "/v1/auth/token/renew-self":
			renewals.Add(1)
			_, _ = w.Write([]byte(`{"auth":{"client_token":"test-token","lease_duration":3600,"renewable":true}}`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	t.Cleanup(server.Close)

	vc, err := NewVaultClient(VaultConfig{Addr: server.URL, Token: "test-token", Path: "stoa"})
	if err != nil {
		t.Fatalf("create vault client: %v", err)
	}
	return vc, &renewals
}

func TestRegressionTokenTTLReadsVaultResponse(t *testing.T) {
	tests := []struct {
		name   string
		status int
		data   map[string]interface{}
		want   int
	}{
		{"remaining ttl", http.StatusOK, map[string]interface{}{"ttl": 240}, 240},
		{"expired or non-expiring token", http.StatusOK, map[string]interface{}{"ttl": 0}, 0},
		{"missing ttl", http.StatusOK, map[string]interface{}{}, 0},
		{"unreadable ttl", http.StatusOK, map[string]interface{}{"ttl": "soon"}, 0},
		{"lookup refused", http.StatusForbidden, nil, 0},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			vc, _ := vaultWithToken(t, tc.status, tc.data)
			if got := vc.TokenTTL(context.Background()); got != tc.want {
				t.Errorf("TokenTTL() = %d, want %d", got, tc.want)
			}
		})
	}
}

func TestRegressionCredentialSyncRenewsExpiringToken(t *testing.T) {
	for _, tc := range []struct {
		name string
		ttl  int
		want int32
	}{
		{"about to expire", 120, 1},
		{"still valid", 3600, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			vc, renewals := vaultWithToken(t, http.StatusOK, map[string]interface{}{"ttl": tc.ttl})
			agent := New(Config{ControlPlaneURL: "http://localhost", GatewayAPIKey: "key"})
			agent.RunCredentialSync(context.Background(), vc, &mockSyncAdapter{}, "http://gateway:8001", "tenant-a")
			if got := renewals.Load(); got != tc.want {
				t.Errorf("token renewals = %d, want %d", got, tc.want)
			}
		})
	}
}

// A token past its max TTL can no longer be looked up or renewed: only a new
// AppRole login brings the sync back.
func TestRegressionExpiredTokenLogsInAgain(t *testing.T) {
	var logins atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch {
		case r.URL.Path == "/v1/auth/approle/login":
			token := fmt.Sprintf("token-%d", logins.Add(1))
			_ = json.NewEncoder(w).Encode(map[string]interface{}{"auth": map[string]interface{}{"client_token": token}})
		case r.Header.Get("X-Vault-Token") != "token-2":
			w.WriteHeader(http.StatusForbidden)
		case r.URL.Path == "/v1/stoa/data/consumers/tenant-a":
			_, _ = w.Write([]byte(`{"data":{"data":{"credentials":[{"consumer_id":"c1","auth_type":"key-auth","key":"k1"}]}}}`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer server.Close()

	vc, err := NewVaultClient(VaultConfig{Addr: server.URL, RoleID: "role", SecretID: "id", Path: "stoa"})
	if err != nil {
		t.Fatalf("create vault client: %v", err)
	}
	adapter := &mockSyncAdapter{}
	agent := New(Config{ControlPlaneURL: "http://localhost", GatewayAPIKey: "key"})
	agent.RunCredentialSync(context.Background(), vc, adapter, "http://gateway:8001", "tenant-a")

	if got := logins.Load(); got != 2 {
		t.Errorf("approle logins = %d, want 2", got)
	}
	if len(adapter.injectedCreds) != 1 {
		t.Errorf("injected credentials = %d, want 1", len(adapter.injectedCreds))
	}
}

func TestRegressionReadCredentialsTellsEmptyFromUnreadable(t *testing.T) {
	list := func(items string) string { return `{"data":{"data":{"credentials":` + items + `}}}` }
	const valid = `{"consumer_id":"c1","auth_type":"key-auth","key":"k1"}`
	for name, tc := range map[string]struct {
		status, creds int
		body          string
		failed        bool
	}{
		"never written":    {status: 404, body: `{"errors":[]}`},
		"deleted":          {status: 404, body: `{"data":{"data":null,"metadata":{"deletion_time":"2026-01-01T00:00:00Z"}}}`},
		"empty secret":     {status: 200, body: `{"data":{"data":{}}}`},
		"empty list":       {status: 200, body: list(`[]`)},
		"null list":        {status: 200, body: list(`null`)},
		"valid":            {status: 200, body: list(`[` + valid + `]`), creds: 1},
		"unknown mount":    {status: 404, body: `{"errors":["no handler for route \"stoa/data/consumers/acme\""]}`, failed: true},
		"not a vault":      {status: 404, body: `not found`, failed: true},
		"forbidden":        {status: 403, body: `{"errors":["permission denied"]}`, failed: true},
		"list is a string": {status: 200, body: list(`"oops"`), failed: true},
		"no list":          {status: 200, body: `{"data":{"data":{"consumers":[]}}}`, failed: true},
		"unreadable entry": {status: 200, body: list(`[` + valid + `,{"consumer_id":"c2"}]`), creds: 1, failed: true},
		"entry not a map":  {status: 200, body: list(`["oops",` + valid + `]`), creds: 1, failed: true},
	} {
		t.Run(name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				w.WriteHeader(tc.status)
				_, _ = w.Write([]byte(tc.body))
			}))
			defer server.Close()
			vc, err := NewVaultClient(VaultConfig{Addr: server.URL, Token: "test-token", Path: "stoa"})
			if err != nil {
				t.Fatalf("create vault client: %v", err)
			}

			creds, err := vc.ReadCredentials(context.Background(), "acme")
			if len(creds) != tc.creds || (err != nil) != tc.failed {
				t.Fatalf("got %d credentials, error %v", len(creds), err)
			}
			for _, cred := range creds {
				if cred.TenantID != "acme" {
					t.Errorf("credential read for tenant %q", cred.TenantID)
				}
			}
		})
	}
}
