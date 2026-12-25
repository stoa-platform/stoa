// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package client

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
	"strings"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/config"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// seedTestContext writes a minimal stoactl config in a temp HOME so that
// config.Load + GetCurrentContext succeed without touching the user's real
// ~/.stoa directory. Returns the context name, which is unique per test so
// that keychain lookups against "<name>-admin" reliably miss.
func seedTestContext(t *testing.T) string {
	t.Helper()
	tmpDir := t.TempDir()
	t.Setenv("HOME", tmpDir)

	name := "test-ctx-" + t.Name()
	cfg := &config.Config{
		APIVersion:     "stoa.io/v1",
		Kind:           "Config",
		CurrentContext: name,
		Contexts: []config.Context{
			{
				Name: name,
				Context: config.ContextDetail{
					Server: "https://api.test.invalid",
					Tenant: "test-tenant",
				},
			},
		},
	}
	if err := cfg.Save(); err != nil {
		t.Fatalf("seed config: %v", err)
	}
	return name
}

// TestNewForMode_User routes to New() when admin=false and honours STOA_API_KEY.
func TestNewForMode_User(t *testing.T) {
	seedTestContext(t)
	t.Setenv("STOA_API_KEY", "user-env-token")
	t.Setenv("STOA_ADMIN_KEY", "")

	c, err := NewForMode(false)
	if err != nil {
		t.Fatalf("NewForMode(false) error = %v", err)
	}
	if !c.IsAuthenticated() {
		t.Error("NewForMode(false) should load STOA_API_KEY")
	}
	if c.token != "user-env-token" {
		t.Errorf("token = %q, want %q", c.token, "user-env-token")
	}
}

// TestNewForMode_Admin routes to NewAdmin() when admin=true and honours STOA_ADMIN_KEY.
func TestNewForMode_Admin(t *testing.T) {
	seedTestContext(t)
	t.Setenv("STOA_API_KEY", "")
	t.Setenv("STOA_ADMIN_KEY", "admin-env-token")

	c, err := NewForMode(true)
	if err != nil {
		t.Fatalf("NewForMode(true) error = %v", err)
	}
	if c.token != "admin-env-token" {
		t.Errorf("token = %q, want %q", c.token, "admin-env-token")
	}
}

// TestNewForMode_Admin_MissingToken surfaces the explicit "no admin token
// found" error instead of falling through to an unauthenticated 401.
// regression for CAB-2107
func TestNewForMode_Admin_MissingToken(t *testing.T) {
	seedTestContext(t)
	t.Setenv("STOA_API_KEY", "")
	t.Setenv("STOA_ADMIN_KEY", "")

	_, err := NewForMode(true)
	if err == nil {
		t.Fatal("NewForMode(true) without admin token: want error, got nil")
	}
	if !strings.Contains(err.Error(), "no admin token found") {
		t.Errorf("error = %v, want to mention 'no admin token found'", err)
	}
}

// TestNewWithConfig tests client creation with specific config
func TestNewWithConfig(t *testing.T) {
	client := NewWithConfig("https://api.stoa.io", "test-tenant", "test-token")

	if client == nil {
		t.Fatal("NewWithConfig() returned nil")
	}

	if client.GetBaseURL() != "https://api.stoa.io" {
		t.Errorf("GetBaseURL() = %q, want %q", client.GetBaseURL(), "https://api.stoa.io")
	}

	if client.TenantID() != "test-tenant" {
		t.Errorf("TenantID() = %q, want %q", client.TenantID(), "test-tenant")
	}

	if !client.IsAuthenticated() {
		t.Error("IsAuthenticated() = false, want true when token is set")
	}
}

// TestNewWithConfigNoToken tests client with no token
func TestNewWithConfigNoToken(t *testing.T) {
	client := NewWithConfig("https://api.stoa.io", "test-tenant", "")

	if client.IsAuthenticated() {
		t.Error("IsAuthenticated() = true, want false when no token")
	}
}

// TestListAPIs tests the ListAPIs method (CAB-2095: tenant-scoped path).
func TestListAPIs(t *testing.T) {
	// Create mock server
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Verify request
		if r.Method != http.MethodGet {
			t.Errorf("Expected GET request, got %s", r.Method)
		}
		if r.URL.Path != "/v1/tenants/test-tenant/apis" {
			t.Errorf("Expected path /v1/tenants/test-tenant/apis, got %s", r.URL.Path)
		}

		// Check headers
		if r.Header.Get("X-Tenant-ID") != "test-tenant" {
			t.Errorf("Expected X-Tenant-ID header 'test-tenant', got %q", r.Header.Get("X-Tenant-ID"))
		}
		if r.Header.Get("Authorization") != "Bearer test-token" {
			t.Errorf("Expected Authorization header 'Bearer test-token', got %q", r.Header.Get("Authorization"))
		}
		if r.Header.Get("Accept") != "application/json" {
			t.Errorf("Expected Accept header 'application/json', got %q", r.Header.Get("Accept"))
		}

		// Send response — backend PaginatedResponse shape (total, not totalCount)
		response := map[string]any{
			"items": []types.API{
				{ID: "1", Name: "api-1", Version: "v1", Status: "active"},
				{ID: "2", Name: "api-2", Version: "v2", Status: "inactive"},
			},
			"total":     2,
			"page":      1,
			"page_size": 20,
		}

		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(response)
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	result, err := client.ListAPIs()
	if err != nil {
		t.Fatalf("ListAPIs() error = %v", err)
	}

	if result.Total != 2 {
		t.Errorf("ListAPIs() TotalCount = %d, want 2", result.Total)
	}

	if len(result.Items) != 2 {
		t.Fatalf("ListAPIs() Items length = %d, want 2", len(result.Items))
	}

	if result.Items[0].Name != "api-1" {
		t.Errorf("ListAPIs() Items[0].Name = %q, want %q", result.Items[0].Name, "api-1")
	}
}

// TestListAPIsError tests error handling for ListAPIs
func TestListAPIsError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
		_, _ = w.Write([]byte("internal server error"))
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	_, err := client.ListAPIs()
	if err == nil {
		t.Error("ListAPIs() error = nil, want error for 500 response")
	}
}

// TestGetAPI tests the GetAPI method
func TestGetAPI(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			t.Errorf("Expected GET request, got %s", r.Method)
		}
		if r.URL.Path != "/v1/tenants/test-tenant/apis/my-api" {
			t.Errorf("Expected path /v1/tenants/test-tenant/apis/my-api, got %s", r.URL.Path)
		}

		response := types.API{
			ID:          "123",
			Name:        "my-api",
			Version:     "v1",
			Description: "My test API",
			Status:      "active",
			BackendURL:  "https://backend.example.com",
		}

		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(response)
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	api, err := client.GetAPI("my-api")
	if err != nil {
		t.Fatalf("GetAPI() error = %v", err)
	}

	if api.Name != "my-api" {
		t.Errorf("GetAPI() Name = %q, want %q", api.Name, "my-api")
	}
	if api.ID != "123" {
		t.Errorf("GetAPI() ID = %q, want %q", api.ID, "123")
	}
	if api.Status != "active" {
		t.Errorf("GetAPI() Status = %q, want %q", api.Status, "active")
	}
}

// TestGetAPINotFound tests 404 handling for GetAPI
func TestGetAPINotFound(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNotFound)
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	_, err := client.GetAPI("nonexistent")
	if err == nil {
		t.Error("GetAPI() error = nil, want error for 404 response")
	}
}

// TestDeleteAPI tests the DeleteAPI method
func TestDeleteAPI(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodDelete {
			t.Errorf("Expected DELETE request, got %s", r.Method)
		}
		if r.URL.Path != "/v1/tenants/test-tenant/apis/my-api" {
			t.Errorf("Expected path /v1/tenants/test-tenant/apis/my-api, got %s", r.URL.Path)
		}

		w.WriteHeader(http.StatusNoContent)
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	err := client.DeleteAPI("my-api")
	if err != nil {
		t.Errorf("DeleteAPI() error = %v, want nil", err)
	}
}

// TestDeleteAPINotFound tests 404 handling for DeleteAPI
func TestDeleteAPINotFound(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNotFound)
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	err := client.DeleteAPI("nonexistent")
	if err == nil {
		t.Error("DeleteAPI() error = nil, want error for 404 response")
	}
}

// TestCreateOrUpdateAPI — tenant-scoped path and flat backend payload (CAB-2095).
func TestCreateOrUpdateAPI(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			t.Errorf("Expected POST request, got %s", r.Method)
		}
		if r.URL.Path != "/v1/tenants/test-tenant/apis" {
			t.Errorf("Expected path /v1/tenants/test-tenant/apis, got %s", r.URL.Path)
		}
		if r.Header.Get("Content-Type") != "application/json" {
			t.Errorf("Expected Content-Type 'application/json', got %q", r.Header.Get("Content-Type"))
		}

		// Decode and verify the flat APICreate payload (not the CLI Resource shape)
		var body map[string]any
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("Failed to decode request body: %v", err)
		}

		if body["name"] != "test-api" {
			t.Errorf("Expected name 'test-api', got %v", body["name"])
		}
		if body["backend_url"] != "https://upstream.example.com" {
			t.Errorf("Expected backend_url set, got %v", body["backend_url"])
		}

		w.WriteHeader(http.StatusCreated)
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	resource := &types.Resource{
		APIVersion: "gostoa.dev/v1beta1",
		Kind:       "API",
		Metadata: types.Metadata{
			Name: "test-api",
		},
		Spec: map[string]any{
			"version":  "v1",
			"upstream": map[string]any{"url": "https://upstream.example.com"},
		},
	}

	err := client.CreateOrUpdateAPI(resource)
	if err != nil {
		t.Errorf("CreateOrUpdateAPI() error = %v, want nil", err)
	}
}

// TestValidateResource — now client-side only, no HTTP call.
func TestValidateResource(t *testing.T) {
	client := NewWithConfig("http://unused", "test-tenant", "test-token")

	resource := &types.Resource{
		APIVersion: "gostoa.dev/v1beta1",
		Kind:       "API",
		Metadata: types.Metadata{
			Name: "test-api",
		},
		Spec: map[string]any{
			"upstream": map[string]any{"url": "https://upstream.example.com"},
		},
	}

	err := client.ValidateResource(resource)
	if err != nil {
		t.Errorf("ValidateResource() error = %v, want nil", err)
	}
}

// TestValidateResourceError — client-side validation fails on missing backend_url.
func TestValidateResourceError(t *testing.T) {
	client := NewWithConfig("http://unused", "test-tenant", "test-token")

	resource := &types.Resource{
		APIVersion: "gostoa.dev/v1beta1",
		Kind:       "API",
		Metadata:   types.Metadata{Name: "invalid-api"},
		Spec:       map[string]any{"version": "v1"},
	}

	err := client.ValidateResource(resource)
	if err == nil {
		t.Error("ValidateResource() error = nil, want error for missing backend_url")
	}
}

// TestCreateMCPServer tests the CreateMCPServer method
func TestCreateMCPServer(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			t.Errorf("Expected POST request, got %s", r.Method)
		}
		if r.URL.Path != "/v1/admin/mcp/servers" {
			t.Errorf("Expected path /v1/admin/mcp/servers, got %s", r.URL.Path)
		}

		// Verify request body
		var body map[string]any
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("Failed to decode request body: %v", err)
		}
		if body["name"] != "petstore-mcp" {
			t.Errorf("Expected name 'petstore-mcp', got %v", body["name"])
		}
		if body["display_name"] != "Petstore MCP" {
			t.Errorf("Expected display_name 'Petstore MCP', got %v", body["display_name"])
		}

		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusCreated)
		_ = json.NewEncoder(w).Encode(map[string]string{"id": "srv-123"})
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	id, err := client.CreateMCPServer("petstore-mcp", "Petstore MCP", "Auto-bridged from petstore.yaml")
	if err != nil {
		t.Fatalf("CreateMCPServer() error = %v", err)
	}
	if id != "srv-123" {
		t.Errorf("CreateMCPServer() id = %q, want %q", id, "srv-123")
	}
}

// TestCreateMCPServerError tests error handling for CreateMCPServer
func TestCreateMCPServerError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusBadRequest)
		_, _ = w.Write([]byte(`{"detail": "Server with this name already exists"}`))
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	_, err := client.CreateMCPServer("duplicate", "Duplicate", "desc")
	if err == nil {
		t.Error("CreateMCPServer() error = nil, want error for 400 response")
	}
}

// TestAddToolToServer tests the AddToolToServer method
func TestAddToolToServer(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			t.Errorf("Expected POST request, got %s", r.Method)
		}
		if r.URL.Path != "/v1/admin/mcp/servers/srv-123/tools" {
			t.Errorf("Expected path /v1/admin/mcp/servers/srv-123/tools, got %s", r.URL.Path)
		}

		var body map[string]any
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("Failed to decode request body: %v", err)
		}
		if body["name"] != "list-pets" {
			t.Errorf("Expected name 'list-pets', got %v", body["name"])
		}
		if body["display_name"] != "List Pets" {
			t.Errorf("Expected display_name 'List Pets', got %v", body["display_name"])
		}
		if body["enabled"] != true {
			t.Errorf("Expected enabled true, got %v", body["enabled"])
		}
		if body["input_schema"] == nil {
			t.Error("Expected input_schema to be set")
		}

		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusCreated)
		_ = json.NewEncoder(w).Encode(map[string]string{"id": "tool-456"})
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	enabled := true
	spec := types.ToolSpec{
		DisplayName: "List Pets",
		Description: "List all pets in the store",
		Enabled:     &enabled,
		InputSchema: map[string]any{
			"type":       "object",
			"properties": map[string]any{"limit": map[string]any{"type": "integer"}},
		},
	}

	err := client.AddToolToServer("srv-123", "list-pets", spec)
	if err != nil {
		t.Errorf("AddToolToServer() error = %v, want nil", err)
	}
}

// TestAddToolToServerError tests error handling for AddToolToServer
func TestAddToolToServerError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
		_, _ = w.Write([]byte("internal server error"))
	}))
	defer server.Close()

	client := NewWithConfig(server.URL, "test-tenant", "test-token")

	spec := types.ToolSpec{
		DisplayName: "Fail Tool",
		Description: "Will fail",
	}

	err := client.AddToolToServer("srv-123", "fail-tool", spec)
	if err == nil {
		t.Error("AddToolToServer() error = nil, want error for 500 response")
	}
}

// TestClientWithoutTenant — post-CAB-2095, API operations require a tenant.
// Without one, ListAPIs returns a clear error before any HTTP call.
func TestClientWithoutTenant(t *testing.T) {
	// Create client without tenant
	client := NewWithConfig("http://unused", "", "test-token")

	_, err := client.ListAPIs()
	if err == nil {
		t.Error("ListAPIs() error = nil, want 'no tenant' error")
	}
}

// TestClientWithoutToken tests requests without auth header
func TestClientWithoutToken(t *testing.T) {
	var receivedAuthHeader string

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		receivedAuthHeader = r.Header.Get("Authorization")

		response := types.APIListResponse{Items: []types.API{}, Total: 0}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(response)
	}))
	defer server.Close()

	// Create client without token
	client := NewWithConfig(server.URL, "test-tenant", "")

	_, err := client.ListAPIs()
	if err != nil {
		t.Fatalf("ListAPIs() error = %v", err)
	}

	// Auth header should be empty
	if receivedAuthHeader != "" {
		t.Errorf("Expected no Authorization header, got %q", receivedAuthHeader)
	}
}

// TestRegressionCAB3150ListSubscriptionsRoutesByTenant verifies that
// ListSubscriptions routes to /v1/subscriptions/tenant/{tenant} when a tenant
// is configured, falls back to /v1/subscriptions/my when empty or whitespace,
// preserves and encodes query parameters, escapes tenant path segments, and
// rejects path traversal attempts without calling the server.
// regression for CAB-3150
func TestRegressionCAB3150ListSubscriptionsRoutesByTenant(t *testing.T) {
	routeCases := []struct {
		name            string
		tenant          string
		status          string
		page            int
		pageSize        int
		wantEscapedPath string
	}{
		{
			name:            "tenant routes to tenant endpoint",
			tenant:          "acme",
			status:          "active",
			page:            2,
			pageSize:        25,
			wantEscapedPath: "/v1/subscriptions/tenant/acme",
		},
		{
			name:            "tenant with surrounding whitespace is trimmed",
			tenant:          "  acme  ",
			status:          "active",
			page:            2,
			pageSize:        25,
			wantEscapedPath: "/v1/subscriptions/tenant/acme",
		},
		{
			name:            "empty tenant routes to my endpoint",
			tenant:          "",
			status:          "active",
			page:            2,
			pageSize:        25,
			wantEscapedPath: "/v1/subscriptions/my",
		},
		{
			name:            "whitespace-only tenant routes to my endpoint",
			tenant:          "   \t\n  ",
			status:          "active",
			page:            2,
			pageSize:        25,
			wantEscapedPath: "/v1/subscriptions/my",
		},
		{
			name:            "tenant with space is path escaped",
			tenant:          "acme corp",
			status:          "active",
			page:            2,
			pageSize:        25,
			wantEscapedPath: "/v1/subscriptions/tenant/" + url.PathEscape("acme corp"),
		},
		{
			name:            "tenant with hash is path escaped",
			tenant:          "acme#team",
			status:          "active",
			page:            2,
			pageSize:        25,
			wantEscapedPath: "/v1/subscriptions/tenant/" + url.PathEscape("acme#team"),
		},
		{
			name:            "empty status omits status query parameter",
			tenant:          "acme",
			status:          "",
			page:            1,
			pageSize:        50,
			wantEscapedPath: "/v1/subscriptions/tenant/acme",
		},
	}

	for _, tc := range routeCases {
		t.Run(tc.name, func(t *testing.T) {
			called := false
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				called = true

				if r.URL.Path == "/v1/subscriptions" || r.URL.EscapedPath() == "/v1/subscriptions" {
					t.Errorf("unexpected call to root /v1/subscriptions endpoint")
				}
				if r.Method != http.MethodGet {
					t.Errorf("method = %s, want %s", r.Method, http.MethodGet)
				}
				if got := r.URL.EscapedPath(); got != tc.wantEscapedPath {
					t.Errorf("EscapedPath() = %q, want %q", got, tc.wantEscapedPath)
				}

				q := r.URL.Query()
				if got := q.Get("page"); got != strconv.Itoa(tc.page) {
					t.Errorf("query page = %q, want %q", got, strconv.Itoa(tc.page))
				}
				if got := q.Get("page_size"); got != strconv.Itoa(tc.pageSize) {
					t.Errorf("query page_size = %q, want %q", got, strconv.Itoa(tc.pageSize))
				}
				if tc.status != "" {
					if got := q.Get("status"); got != tc.status {
						t.Errorf("query status = %q, want %q", got, tc.status)
					}
				} else if q.Has("status") {
					t.Errorf("expected status query param to be omitted, got %q", q.Get("status"))
				}

				resp := types.SubscriptionListResponse{
					Items: []types.Subscription{
						{
							ID:           "sub-1",
							APIID:        "api-1",
							APIName:      "payments-api",
							PlanID:       "plan-gold",
							PlanName:     "Gold",
							TenantID:     strings.TrimSpace(tc.tenant),
							Status:       "active",
							SubscriberID: "user-1",
						},
					},
					Total:    1,
					Page:     tc.page,
					PageSize: tc.pageSize,
				}
				w.Header().Set("Content-Type", "application/json")
				_ = json.NewEncoder(w).Encode(resp)
			}))
			defer server.Close()

			c := NewWithConfig(server.URL, tc.tenant, "test-token")
			got, err := c.ListSubscriptions(tc.status, tc.page, tc.pageSize)
			if err != nil {
				t.Fatalf("ListSubscriptions() error = %v", err)
			}
			if !called {
				t.Fatal("expected HTTP server to be called")
			}
			if got.Total != 1 || got.Page != tc.page || got.PageSize != tc.pageSize {
				t.Errorf("pagination = (total=%d, page=%d, page_size=%d), want (1, %d, %d)",
					got.Total, got.Page, got.PageSize, tc.page, tc.pageSize)
			}
			if len(got.Items) != 1 {
				t.Fatalf("len(Items) = %d, want 1", len(got.Items))
			}
			if got.Items[0].ID != "sub-1" || got.Items[0].APIName != "payments-api" || got.Items[0].Status != "active" {
				t.Errorf("Items[0] = %+v, want ID=sub-1 APIName=payments-api Status=active", got.Items[0])
			}
		})
	}

	traversalCases := []struct {
		name   string
		tenant string
	}{
		{name: "parent traversal with slash", tenant: "../other"},
		{name: "double dot", tenant: ".."},
		{name: "single dot", tenant: "."},
		{name: "embedded forward slash", tenant: "acme/other"},
		{name: "embedded backslash", tenant: `acme\other`},
		{name: "whitespace padded double dot", tenant: " .. "},
	}

	for _, tc := range traversalCases {
		t.Run("reject "+tc.name, func(t *testing.T) {
			called := false
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				called = true
				t.Errorf("server must not be called for invalid tenant %q (got %s %s)", tc.tenant, r.Method, r.URL.EscapedPath())
				w.WriteHeader(http.StatusInternalServerError)
			}))
			defer server.Close()

			c := NewWithConfig(server.URL, tc.tenant, "test-token")
			_, err := c.ListSubscriptions("active", 1, 20)
			if err == nil {
				t.Fatalf("ListSubscriptions() with tenant %q returned nil error, want error", tc.tenant)
			}
			if called {
				t.Errorf("server was called for invalid tenant %q", tc.tenant)
			}
		})
	}
}

// TestRegressionCAB3154ListDeploymentsQueryEncoding verifies that
// ListDeployments encodes query parameters with url.Values so special
// characters and Unicode are preserved without parameter injection, empty
// filters are omitted, and pagination parameters are preserved.
// regression for CAB-3154
func TestRegressionCAB3154ListDeploymentsQueryEncoding(t *testing.T) {
	testCases := []struct {
		name        string
		apiID       string
		environment string
		status      string
		page        int
		pageSize    int
	}{
		{
			name:        "special characters and unicode in all filters",
			apiID:       "api+v1 &injected=1#frag café",
			environment: "prod+eu &admin=true#sec 日本語",
			status:      "in progress+ok&extra=2#end résumé",
			page:        3,
			pageSize:    25,
		},
		{
			name:        "special characters without spaces prevent query injection",
			apiID:       "api+v1&injected=1#frag-café",
			environment: "prod+eu&admin=true#sec-日本語",
			status:      "running+ok&extra=2#end-résumé",
			page:        4,
			pageSize:    15,
		},
		{
			name:        "empty filters omitted",
			apiID:       "",
			environment: "",
			status:      "",
			page:        1,
			pageSize:    50,
		},
		{
			name:        "partial filters with special characters",
			apiID:       "orders+2 &foo=bar#top naïve",
			environment: "",
			status:      "deployed+v2 #1&x=y 東京",
			page:        2,
			pageSize:    10,
		},
	}

	for _, tc := range testCases {
		t.Run(tc.name, func(t *testing.T) {
			called := false
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				called = true

				if r.Method != http.MethodGet {
					t.Errorf("method = %s, want %s", r.Method, http.MethodGet)
				}
				if r.URL.Path != "/v1/tenants/test-tenant/deployments" {
					t.Errorf("path = %q, want %q", r.URL.Path, "/v1/tenants/test-tenant/deployments")
				}

				q := r.URL.Query()
				wantParams := map[string]string{
					"page":      strconv.Itoa(tc.page),
					"page_size": strconv.Itoa(tc.pageSize),
				}
				if tc.apiID != "" {
					wantParams["api_id"] = tc.apiID
				}
				if tc.environment != "" {
					wantParams["environment"] = tc.environment
				}
				if tc.status != "" {
					wantParams["status"] = tc.status
				}

				if len(q) != len(wantParams) {
					t.Errorf("query param count = %d (%v), want %d (%v)", len(q), q, len(wantParams), wantParams)
				}
				for key := range q {
					if _, ok := wantParams[key]; !ok {
						t.Errorf("unexpected injected query param %q = %v", key, q[key])
					}
				}
				for key, want := range wantParams {
					vals, ok := q[key]
					if !ok {
						t.Errorf("missing query param %q, want %q", key, want)
						continue
					}
					if len(vals) != 1 || vals[0] != want {
						t.Errorf("query[%q] = %q, want [%q]", key, vals, want)
					}
				}

				for _, filter := range []struct {
					key string
					val string
				}{
					{"api_id", tc.apiID},
					{"environment", tc.environment},
					{"status", tc.status},
				} {
					if filter.val == "" && q.Has(filter.key) {
						t.Errorf("expected empty filter %q to be omitted, got %q", filter.key, q.Get(filter.key))
					}
				}

				resp := types.DeploymentListResponse{
					Items: []types.Deployment{
						{
							ID:          "dep-1",
							TenantID:    "test-tenant",
							APIID:       tc.apiID,
							Environment: tc.environment,
							Status:      tc.status,
						},
					},
					Total:    1,
					Page:     tc.page,
					PageSize: tc.pageSize,
				}
				w.Header().Set("Content-Type", "application/json")
				_ = json.NewEncoder(w).Encode(resp)
			}))
			defer server.Close()

			c := NewWithConfig(server.URL, "test-tenant", "test-token")
			got, err := c.ListDeployments(tc.apiID, tc.environment, tc.status, tc.page, tc.pageSize)
			if err != nil {
				t.Fatalf("ListDeployments() error = %v", err)
			}
			if !called {
				t.Fatal("expected HTTP server to be called")
			}
			if got.Total != 1 || got.Page != tc.page || got.PageSize != tc.pageSize {
				t.Errorf("pagination = (total=%d, page=%d, page_size=%d), want (1, %d, %d)",
					got.Total, got.Page, got.PageSize, tc.page, tc.pageSize)
			}
		})
	}
}

// TestRegressionGatewayHealthRequest checks the method: the route triggers a
// check, so the API only serves it as POST.
func TestRegressionGatewayHealthRequest(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if got := r.Method + " " + r.URL.Path; got != "POST /v1/admin/gateways/gw-1/health" {
			t.Errorf("request = %s", got)
		}
		_, _ = w.Write([]byte(`{"status":"online"}`))
	}))
	defer server.Close()

	if health, err := NewWithConfig(server.URL, "acme", "test").GatewayHealth("gw-1"); err != nil || health.Status != "online" {
		t.Errorf("GatewayHealth() = %+v, %v", health, err)
	}
}
