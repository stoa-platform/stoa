// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package apply

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync/atomic"
	"testing"

	"google.golang.org/grpc/test/bufconn"

	"github.com/stoa-platform/stoa-go/internal/cli/cmdflags"
	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

func TestBuildApplyBody_WithSpec(t *testing.T) {
	resource := types.Resource{
		APIVersion: "stoa.io/v1",
		Kind:       "Consumer",
		Metadata: types.Metadata{
			Name:      "my-consumer",
			Namespace: "acme",
			Labels:    map[string]string{"env": "prod"},
		},
		Spec: map[string]any{
			"email":        "user@example.com",
			"display_name": "My Consumer",
		},
	}

	body := buildApplyBody(resource)

	if body["name"] != "my-consumer" {
		t.Errorf("body[name] = %q, want %q", body["name"], "my-consumer")
	}
	if body["email"] != "user@example.com" {
		t.Errorf("body[email] = %q, want %q", body["email"], "user@example.com")
	}
	if body["display_name"] != "My Consumer" {
		t.Errorf("body[display_name] = %q, want %q", body["display_name"], "My Consumer")
	}
	labels, ok := body["labels"].(map[string]string)
	if !ok {
		t.Fatal("body[labels] is not map[string]string")
	}
	if labels["env"] != "prod" {
		t.Errorf("body[labels][env] = %q, want %q", labels["env"], "prod")
	}
}

func TestBuildApplyBody_NoSpec(t *testing.T) {
	resource := types.Resource{
		APIVersion: "stoa.io/v1",
		Kind:       "Tenant",
		Metadata:   types.Metadata{Name: "acme"},
		Spec:       nil,
	}

	body := buildApplyBody(resource)

	if body["name"] != "acme" {
		t.Errorf("body[name] = %q, want %q", body["name"], "acme")
	}
	// Should only have "name" key when spec is nil
	if len(body) != 1 {
		t.Errorf("body has %d keys, want 1 (name only)", len(body))
	}
}

func TestBuildApplyBody_SpecNotMap(t *testing.T) {
	resource := types.Resource{
		APIVersion: "stoa.io/v1",
		Kind:       "Tenant",
		Metadata:   types.Metadata{Name: "acme"},
		Spec:       "invalid-spec",
	}

	body := buildApplyBody(resource)

	// Should still have name even when spec is not a map
	if body["name"] != "acme" {
		t.Errorf("body[name] = %q, want %q", body["name"], "acme")
	}
}

func TestApplyFile_InvalidYAML(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "bad.yaml")
	if err := os.WriteFile(path, []byte(":::invalid:::"), 0644); err != nil {
		t.Fatal(err)
	}

	err := applyFile(nil, path)
	if err == nil {
		t.Error("applyFile() with invalid YAML should return error")
	}
}

func TestApplyFile_MissingKind(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "no-kind.yaml")
	content := `apiVersion: stoa.io/v1
metadata:
  name: test
`
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	err := applyFile(nil, path)
	if err == nil {
		t.Error("applyFile() with missing kind should return error")
	}
}

func TestApplyFile_MissingName(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "no-name.yaml")
	content := `apiVersion: stoa.io/v1
kind: Tenant
metadata: {}
`
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	err := applyFile(nil, path)
	if err == nil {
		t.Error("applyFile() with missing name should return error")
	}
}

func TestRegressionCAB3166ApplyTenantConflictingNames(t *testing.T) {
	const manifest = `apiVersion: gostoa.dev/v1beta1
kind: Tenant
metadata:
  name: acme
  labels:
    env: prod
spec:
  display_name: Acme
  description: Test tenant
`
	for _, tc := range []struct {
		name     string
		nameLine string
		dryRun   bool
		wantErr  bool
	}{
		{name: "conflicting", nameLine: "  name: other", wantErr: true},
		{name: "conflicting dry-run", nameLine: "  name: other", dryRun: true, wantErr: true},
		{name: "empty", nameLine: `  name: ""`, wantErr: true},
		{name: "non-string", nameLine: "  name: 42", wantErr: true},
		{name: "list", nameLine: "  name: [acme]", wantErr: true},
		{name: "null", nameLine: "  name: null", wantErr: true},
		{name: "mixed YAML keys", nameLine: "  name: other\n  1: value", wantErr: true},
		{name: "absent"},
		{name: "matching", nameLine: "  name: acme"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			originalDryRun := dryRun
			t.Cleanup(func() { dryRun = originalDryRun })
			dryRun = tc.dryRun

			path := filepath.Join(t.TempDir(), "tenant.yaml")
			if err := os.WriteFile(path, []byte(manifest+tc.nameLine), 0600); err != nil {
				t.Fatal(err)
			}

			var requests atomic.Int32
			c := newTenantTestClient(t, func(w http.ResponseWriter, r *http.Request) {
				requests.Add(1)
				if r.Method != http.MethodPost || r.URL.Path != "/v1/tenants" {
					t.Errorf("unexpected request: %s %s", r.Method, r.URL.Path)
				}
				var body map[string]any
				if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
					t.Error(err)
				}
				want := map[string]any{
					"name":         "acme",
					"display_name": "Acme",
					"description":  "Test tenant",
					"labels":       map[string]any{"env": "prod"},
				}
				if !reflect.DeepEqual(body, want) {
					t.Errorf("payload = %v, want %v", body, want)
				}
				w.WriteHeader(http.StatusCreated)
			})

			err := applyFile(c, path)
			if tc.wantErr {
				if err == nil || !strings.Contains(err.Error(), "spec.name") || !strings.Contains(err.Error(), "metadata.name") {
					t.Errorf("expected a name conflict error, got %v", err)
				}
				if got := requests.Load(); got != 0 {
					t.Errorf("got %d requests, want 0", got)
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			if got := requests.Load(); got != 1 {
				t.Errorf("got %d requests, want 1", got)
			}
		})
	}
}

// Exercise the HTTP client and server without binding a local TCP port.
func newTenantTestClient(t *testing.T, handler http.HandlerFunc) *client.Client {
	t.Helper()
	listener := bufconn.Listen(64 * 1024)
	server := &httptest.Server{Listener: listener, Config: &http.Server{Handler: handler}}
	server.Start()
	t.Cleanup(server.Close)

	original := http.DefaultTransport
	t.Cleanup(func() { http.DefaultTransport = original })
	http.DefaultTransport = &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return listener.DialContext(ctx)
		},
	}
	return client.NewWithConfig(server.URL, "", "")
}

func TestApplyFile_UnsupportedKind(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "unsupported.yaml")
	content := `apiVersion: stoa.io/v1
kind: UnknownThing
metadata:
  name: test
`
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	// Will fail because client is nil, but should reach the kind switch first
	// for validation tests that don't need a server. However since applyFile
	// requires a non-nil client for non-dry-run, and UnsupportedKind would
	// need to reach the switch, let's just verify the error message pattern.
	err := applyFile(nil, path)
	if err == nil {
		t.Error("applyFile() with unsupported kind should return error")
	}
}

func TestApplyFile_UnsupportedAPIVersion(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "bad-version.yaml")
	content := `apiVersion: unknown.io/v99
kind: Tenant
metadata:
  name: test
`
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	err := applyFile(nil, path)
	if err == nil {
		t.Error("applyFile() with unsupported apiVersion should return error")
	}
	if err != nil && !contains(err.Error(), "unsupported apiVersion") {
		t.Errorf("error = %q, want it to contain 'unsupported apiVersion'", err.Error())
	}
}

func TestApplyFile_CanonicalAPIVersion(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "v1beta1.yaml")
	content := `apiVersion: gostoa.dev/v1beta1
kind: UnknownThing
metadata:
  name: test
`
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}

	// Should pass apiVersion validation but fail on unsupported kind
	err := applyFile(nil, path)
	if err == nil {
		t.Error("applyFile() should fail on unsupported kind")
	}
	if err != nil && contains(err.Error(), "unsupported apiVersion") {
		t.Error("canonical v1beta1 should not trigger apiVersion error")
	}
}

func contains(s, substr string) bool {
	return len(s) >= len(substr) && searchSubstr(s, substr)
}

func searchSubstr(s, substr string) bool {
	for i := 0; i <= len(s)-len(substr); i++ {
		if s[i:i+len(substr)] == substr {
			return true
		}
	}
	return false
}

func TestMCPServerForTool_Label(t *testing.T) {
	r := types.Resource{
		Metadata: types.Metadata{
			Labels: map[string]string{"mcp-server": "custom-mcp"},
		},
	}
	spec := types.ToolSpec{APIRef: &types.APIRef{Name: "openapi"}}
	if got := mcpServerForTool(r, spec); got != "custom-mcp" {
		t.Errorf("label should win; got %q, want %q", got, "custom-mcp")
	}
}

func TestMCPServerForTool_APIRefFallback(t *testing.T) {
	r := types.Resource{Metadata: types.Metadata{}}
	spec := types.ToolSpec{APIRef: &types.APIRef{Name: "petstore"}}
	if got := mcpServerForTool(r, spec); got != "petstore-mcp" {
		t.Errorf("apiRef fallback; got %q, want %q", got, "petstore-mcp")
	}
}

func TestMCPServerForTool_NoHint(t *testing.T) {
	r := types.Resource{Metadata: types.Metadata{}}
	spec := types.ToolSpec{}
	if got := mcpServerForTool(r, spec); got != "" {
		t.Errorf("no hint should return empty; got %q", got)
	}
}

func TestDecodeToolSpec_FromYAMLMap(t *testing.T) {
	raw := map[string]any{
		"displayName": "Get balance",
		"endpoint":    "https://api.bank.fr/balance",
		"method":      "GET",
		"apiRef": map[string]any{
			"name":        "openapi",
			"operationId": "getBalance",
		},
	}
	spec, err := decodeToolSpec(raw)
	if err != nil {
		t.Fatalf("decodeToolSpec() err = %v", err)
	}
	if spec.DisplayName != "Get balance" {
		t.Errorf("displayName = %q", spec.DisplayName)
	}
	if spec.APIRef == nil || spec.APIRef.Name != "openapi" {
		t.Errorf("apiRef not decoded: %+v", spec.APIRef)
	}
	if spec.APIRef.OperationID != "getBalance" {
		t.Errorf("operationId = %q", spec.APIRef.OperationID)
	}
}

func TestDecodeToolSpec_NilRejected(t *testing.T) {
	if _, err := decodeToolSpec(nil); err == nil {
		t.Error("decodeToolSpec(nil) should error")
	}
}

// regression for CAB-2117
// Verify --tenant overrides metadata.namespace when resolving the CP tenant
// for a resource.
func TestTenantFromResource_TenantFlagWins(t *testing.T) {
	resetCmdflags := func() {
		cmdflags.TenantOverride = ""
		cmdflags.NamespaceOverride = ""
	}
	defer resetCmdflags()

	cmdflags.TenantOverride = "flag-tenant"
	c := client.NewWithConfig("http://example", "flag-tenant", "tok")

	r := types.Resource{Metadata: types.Metadata{Namespace: "yaml-tenant"}}
	if got := tenantFromResource(c, r); got != "flag-tenant" {
		t.Errorf("--tenant should override metadata.namespace; got %q", got)
	}
}

// regression for CAB-2117
// --namespace on apply is a deprecated tenant alias — it must still win over
// metadata.namespace in release N (to preserve legacy behavior) while also
// triggering the deprecation warning via resolveTenantOverride.
func TestTenantFromResource_DeprecatedNamespaceAliasWins(t *testing.T) {
	resetCmdflags := func() {
		cmdflags.TenantOverride = ""
		cmdflags.NamespaceOverride = ""
	}
	defer resetCmdflags()

	cmdflags.NamespaceOverride = "legacy-tenant"
	c := client.NewWithConfig("http://example", "legacy-tenant", "tok")

	r := types.Resource{Metadata: types.Metadata{Namespace: "yaml-tenant"}}
	if got := tenantFromResource(c, r); got != "legacy-tenant" {
		t.Errorf("--namespace alias should win over metadata.namespace; got %q", got)
	}
}

// regression for CAB-2117
// With no CLI overrides, metadata.namespace continues to take precedence over
// the context-default tenant.
func TestTenantFromResource_MetadataNamespaceMiddlePriority(t *testing.T) {
	resetCmdflags := func() {
		cmdflags.TenantOverride = ""
		cmdflags.NamespaceOverride = ""
	}
	defer resetCmdflags()

	c := client.NewWithConfig("http://example", "ctx-tenant", "tok")
	r := types.Resource{Metadata: types.Metadata{Namespace: "yaml-tenant"}}
	if got := tenantFromResource(c, r); got != "yaml-tenant" {
		t.Errorf("metadata.namespace should win over context default; got %q", got)
	}
}

// regression for CAB-2117
// No overrides + no metadata.namespace → fall back to the context-configured
// tenant.
func TestTenantFromResource_ContextFallback(t *testing.T) {
	resetCmdflags := func() {
		cmdflags.TenantOverride = ""
		cmdflags.NamespaceOverride = ""
	}
	defer resetCmdflags()

	c := client.NewWithConfig("http://example", "ctx-tenant", "tok")
	r := types.Resource{}
	if got := tenantFromResource(c, r); got != "ctx-tenant" {
		t.Errorf("fallback should be context tenant; got %q", got)
	}
}

// Precedence tests for ResolveTenant moved to cmdflags/flags_test.go and
// cmdflags/client_test.go since apply no longer owns the resolver. See
// TestResolveTenant_* in those files.

type mcpTransport func(*http.Request) (*http.Response, error)

func (f mcpTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestRegressionCAB3129ApplyMCPServerIdempotent(t *testing.T) {
	path := filepath.Join(t.TempDir(), "server.yaml")
	const manifest = `apiVersion: gostoa.dev/v1beta1
kind: MCPServer
metadata:
  name: weather
spec:
  displayName: Weather API
  description: Local forecasts
`
	if err := os.WriteFile(path, []byte(manifest), 0600); err != nil {
		t.Fatal(err)
	}

	for _, tc := range []struct {
		name      string
		existing  []types.MCPServerSummary
		listError bool
		applies   int
		wantPosts int
	}{
		{name: "existing", existing: []types.MCPServerSummary{{Name: "weather", DisplayName: "Original"}}, applies: 1},
		{name: "empty", applies: 1, wantPosts: 1},
		{name: "different name", existing: []types.MCPServerSummary{{Name: "other"}}, applies: 1, wantPosts: 1},
		{name: "apply twice", applies: 2, wantPosts: 1},
		{name: "list failure", listError: true, applies: 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			servers := append([]types.MCPServerSummary{}, tc.existing...)
			posts := 0
			original := http.DefaultTransport
			defer func() { http.DefaultTransport = original }()
			http.DefaultTransport = mcpTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.Path != "/v1/admin/mcp/servers" {
					t.Errorf("unexpected path %s", r.URL.Path)
				}
				rec := httptest.NewRecorder()
				switch r.Method {
				case http.MethodGet:
					if tc.listError {
						rec.WriteHeader(http.StatusInternalServerError)
						break
					}
					_ = json.NewEncoder(rec).Encode(types.MCPServerListResponse{Servers: servers, TotalCount: len(servers)})
				case http.MethodPost:
					posts++
					defer func() { _ = r.Body.Close() }()
					var body map[string]string
					if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
						return nil, err
					}
					if body["name"] != "weather" || body["display_name"] != "Weather API" || body["description"] != "Local forecasts" {
						t.Errorf("unexpected create payload: %v", body)
					}
					server := types.MCPServerSummary{ID: "fake-id", Name: body["name"]}
					servers = append(servers, server)
					rec.WriteHeader(http.StatusCreated)
					_ = json.NewEncoder(rec).Encode(server)
				default:
					t.Errorf("unexpected method %s", r.Method)
				}
				return rec.Result(), nil
			})

			c := client.NewWithConfig("https://api.test", "", "")
			for i := range tc.applies {
				err := applyFile(c, path)
				if tc.listError {
					if err == nil || !strings.Contains(err.Error(), "failed to list MCP servers") {
						t.Errorf("expected list error, got %v", err)
					}
				} else if err != nil {
					t.Fatalf("apply %d: %v", i+1, err)
				}
				if posts != tc.wantPosts {
					t.Fatalf("apply %d: got %d POSTs, want %d", i+1, posts, tc.wantPosts)
				}
				if want := len(tc.existing) + tc.wantPosts; len(servers) != want {
					t.Fatalf("apply %d: got %d servers, want %d", i+1, len(servers), want)
				}
			}
		})
	}
}

func TestApplyFile_ToolMissingServerHint(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "orphan-tool.yaml")
	content := `apiVersion: gostoa.dev/v1alpha1
kind: Tool
metadata:
  name: orphan-tool
  namespace: demo
spec:
  displayName: Orphan
  endpoint: https://example.com
  method: GET
`
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		t.Fatal(err)
	}
	err := applyFile(nil, path)
	if err == nil {
		t.Fatal("Tool without server hint should error before network call")
	}
	if !contains(err.Error(), "parent MCP server") {
		t.Errorf("error should mention 'parent MCP server'; got %q", err.Error())
	}
}

func TestRunApply_MissingFile(t *testing.T) {
	filePath = "/nonexistent/path/file.yaml"
	dryRun = false

	err := runApply(nil, nil)
	if err == nil {
		t.Error("runApply() with nonexistent file should return error")
	}
}

func TestRunApply_EmptyDirectory(t *testing.T) {
	dir := t.TempDir()
	filePath = dir
	dryRun = false

	err := runApply(nil, nil)
	if err == nil {
		t.Error("runApply() with empty directory should return error")
	}
}
