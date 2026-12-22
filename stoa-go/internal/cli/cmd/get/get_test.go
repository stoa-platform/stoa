// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package get

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"reflect"
	"slices"
	"strings"
	"testing"

	"google.golang.org/grpc/test/bufconn"
	"gopkg.in/yaml.v3"

	"github.com/stoa-platform/stoa-go/pkg/config"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

func TestNewGetCmd_HasAllSubcommands(t *testing.T) {
	cmd := NewGetCmd()

	expected := []string{
		"apis",
		"tenants",
		"subscriptions",
		"gateways",
		"consumers",
		"contracts",
		"service-accounts",
		"environments",
		"plans",
		"webhooks",
		"mcpservers",
	}

	commands := make(map[string]bool)
	for _, sub := range cmd.Commands() {
		commands[sub.Use] = true
	}

	for _, name := range expected {
		// Commands may have args in Use (e.g., "apis [name]"), check prefix
		found := false
		for use := range commands {
			if len(use) >= len(name) && use[:len(name)] == name {
				found = true
				break
			}
		}
		if !found {
			t.Errorf("get command missing %q subcommand", name)
		}
	}
}

func TestNewGetCmd_HasOutputFlag(t *testing.T) {
	cmd := NewGetCmd()
	flag := cmd.PersistentFlags().Lookup("output")
	if flag == nil {
		t.Fatal("get command missing --output persistent flag")
	}
	if flag.DefValue != "table" {
		t.Errorf("--output default = %q, want %q", flag.DefValue, "table")
	}
}

func TestGetConsumersCmd_Aliases(t *testing.T) {
	cmd := newGetConsumersCmd()
	if len(cmd.Aliases) == 0 {
		t.Error("consumers command has no aliases, want 'consumer'")
	}
	found := false
	for _, a := range cmd.Aliases {
		if a == "consumer" {
			found = true
		}
	}
	if !found {
		t.Error("consumers command missing 'consumer' alias")
	}
}

func TestGetContractsCmd_Aliases(t *testing.T) {
	cmd := newGetContractsCmd()
	aliases := make(map[string]bool)
	for _, a := range cmd.Aliases {
		aliases[a] = true
	}
	if !aliases["contract"] {
		t.Error("contracts command missing 'contract' alias")
	}
	if !aliases["uac"] {
		t.Error("contracts command missing 'uac' alias")
	}
}

func TestGetServiceAccountsCmd_Aliases(t *testing.T) {
	cmd := newGetServiceAccountsCmd()
	aliases := make(map[string]bool)
	for _, a := range cmd.Aliases {
		aliases[a] = true
	}
	if !aliases["sa"] {
		t.Error("service-accounts command missing 'sa' alias")
	}
}

func TestGetEnvironmentsCmd_Aliases(t *testing.T) {
	cmd := newGetEnvironmentsCmd()
	aliases := make(map[string]bool)
	for _, a := range cmd.Aliases {
		aliases[a] = true
	}
	if !aliases["env"] {
		t.Error("environments command missing 'env' alias")
	}
	if !aliases["envs"] {
		t.Error("environments command missing 'envs' alias")
	}
}

func TestRegressionCAB3158GetEnvironments(t *testing.T) {
	const environments = `[
		{"name":"production","label":"Production","mode":"read-only","color":"red","is_current":false,"endpoints":null},
		{"name":"dev","label":"Development","mode":"full","color":"green","is_current":true,
		 "endpoints":{"api_url":"https://api.example.com","keycloak_url":"https://auth.example.com",
		              "keycloak_realm":"stoa","mcp_url":"https://mcp.example.com"}}
	]`
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.WriteString(w, `{"environments":`+environments+`,"current":"dev"}`)
	}))
	defer server.Close()

	out, err := runGetCommand(t, server.URL, "environments")
	if err != nil {
		t.Fatal(err)
	}
	want := "CURRENT NAME LABEL MODE API URL production Production read-only - * dev Development full https://api.example.com"
	if strings.Join(strings.Fields(out), " ") != want {
		t.Errorf("unexpected table:\n%s", out)
	}

	var expected []map[string]any
	if err := json.Unmarshal([]byte(environments), &expected); err != nil {
		t.Fatal(err)
	}
	for format, decode := range map[string]func([]byte, any) error{"json": json.Unmarshal, "yaml": yaml.Unmarshal} {
		t.Run(format, func(t *testing.T) {
			out, err := runGetCommand(t, server.URL, "environments", "-o", format)
			if err != nil {
				t.Fatal(err)
			}
			var got []map[string]any
			if err := decode([]byte(out), &got); err != nil {
				t.Fatal(err)
			}
			if !reflect.DeepEqual(got, expected) {
				t.Errorf("unexpected environments:\n%s", out)
			}
		})
	}
}

func TestGetEnvironmentsEmptyList(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.WriteString(w, `{"environments":[],"current":"dev"}`)
	}))
	defer server.Close()
	out, err := runGetCommand(t, server.URL, "environments")
	if err != nil {
		t.Fatal(err)
	}
	if out != "No environments found.\n" {
		t.Errorf("unexpected empty list output: %q", out)
	}
}

func TestGetPlansCmd_Aliases(t *testing.T) {
	cmd := newGetPlansCmd()
	found := false
	for _, a := range cmd.Aliases {
		if a == "plan" {
			found = true
		}
	}
	if !found {
		t.Error("plans command missing 'plan' alias")
	}
}

func TestGetWebhooksCmd_Aliases(t *testing.T) {
	cmd := newGetWebhooksCmd()
	aliases := make(map[string]bool)
	for _, a := range cmd.Aliases {
		aliases[a] = true
	}
	if !aliases["webhook"] {
		t.Error("webhooks command missing 'webhook' alias")
	}
	if !aliases["wh"] {
		t.Error("webhooks command missing 'wh' alias")
	}
}

func TestRegressionCAB3146GetMCPServersCommandRegistration(t *testing.T) {
	root := NewGetCmd()
	for _, name := range []string{"mcpservers", "mcpserver", "mcp"} {
		cmd, _, err := root.Find([]string{name})
		if err != nil || cmd.Use != "mcpservers" {
			t.Errorf("get %s did not resolve to mcpservers (err = %v)", name, err)
		}
	}
}

func runGetCommand(t *testing.T, serverURL string, args ...string) (string, error) {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("USERPROFILE", home)
	t.Setenv("STOA_API_KEY", "test-token")
	cfg := config.Config{CurrentContext: "test"}
	cfg.SetContext("test", serverURL, "test-tenant")
	if err := cfg.Save(); err != nil {
		t.Fatal(err)
	}

	// The shared output printer writes directly to stdout.
	out, err := os.CreateTemp(home, "stdout")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = out.Close() }()
	stdout, format := os.Stdout, outputFormat
	defer func() { os.Stdout, outputFormat = stdout, format }()
	os.Stdout = out
	cmd := NewGetCmd()
	cmd.SilenceUsage = true
	cmd.SilenceErrors = true
	cmd.SetArgs(args)
	cmdErr := cmd.Execute()
	data, err := os.ReadFile(out.Name())
	if err != nil {
		t.Fatal(err)
	}
	return string(data), cmdErr
}

func TestRegressionCAB3146GetMCPServersOutput(t *testing.T) {
	servers := []types.MCPServerSummary{
		{ID: "srv-1", Name: "pets", DisplayName: "Pet Store", Category: "platform", Status: "active", ToolCount: 3},
		{ID: "srv-2", Name: "books", DisplayName: "Books", Category: "catalog", Status: "inactive"},
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/v1/admin/mcp/servers" {
			t.Errorf("unexpected request: %s %s", r.Method, r.URL.Path)
		}
		_ = json.NewEncoder(w).Encode(types.MCPServerListResponse{Servers: servers, TotalCount: len(servers)})
	}))
	defer server.Close()

	t.Run("table", func(t *testing.T) {
		out, err := runGetCommand(t, server.URL, "mcpservers")
		if err != nil {
			t.Fatal(err)
		}
		want := "ID NAME DISPLAY NAME CATEGORY STATUS TOOLS srv-1 pets Pet Store platform active 3 srv-2 books Books catalog inactive 0"
		if got := strings.Join(strings.Fields(out), " "); got != want {
			t.Errorf("unexpected table:\n%s", out)
		}
	})

	for _, tc := range []struct {
		name   string
		args   []string
		decode func([]byte, any) error
	}{
		{"json", []string{"mcpserver", "--output", "json"}, json.Unmarshal},
		{"yaml", []string{"mcp", "-o", "yaml"}, yaml.Unmarshal},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out, err := runGetCommand(t, server.URL, tc.args...)
			if err != nil {
				t.Fatal(err)
			}
			var got []types.MCPServerSummary
			if err := tc.decode([]byte(out), &got); err != nil {
				t.Fatal(err)
			}
			if !slices.Equal(got, servers) {
				t.Errorf("servers = %+v, want %+v", got, servers)
			}
		})
	}
}

func TestRegressionCAB3146GetMCPServersEmptyList(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.WriteString(w, `{"servers":[],"total_count":0}`)
	}))
	defer server.Close()
	out, err := runGetCommand(t, server.URL, "mcpservers")
	if err != nil {
		t.Fatal(err)
	}
	if out != "No MCP servers found.\n" {
		t.Errorf("unexpected empty list output: %q", out)
	}
}

func TestRegressionCAB3146GetMCPServersErrors(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "unavailable", http.StatusServiceUnavailable)
	}))
	_, err := runGetCommand(t, server.URL, "mcpservers")
	server.Close()
	if err == nil || !strings.Contains(err.Error(), "failed to list MCP servers: API error (503): unavailable") {
		t.Errorf("unexpected HTTP error: %v", err)
	}

	_, err = runGetCommand(t, server.URL, "mcpservers")
	var requestErr *url.Error
	if !errors.As(err, &requestErr) || !strings.Contains(err.Error(), "failed to list MCP servers") {
		t.Errorf("expected a wrapped network error, got %v", err)
	}
}

// Run a real HTTP server without opening a TCP port.
func newTraceTestServer(t *testing.T, handler http.HandlerFunc) string {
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
	return server.URL
}

func TestRegressionCAB3297GetTraces(t *testing.T) {
	server := newTraceTestServer(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/v1/traces" {
			t.Errorf("unexpected request: %s %s", r.Method, r.URL.Path)
		}
		want := url.Values{"limit": {"1"}, "environment": {"qa & dev"}, "source": {"envoy"}}
		if got := r.URL.Query(); !reflect.DeepEqual(got, want) {
			t.Errorf("query = %v, want %v", got, want)
		}
		// PipelineTraceDB.to_summary omits environment even when filtered.
		_, _ = io.WriteString(w, `{"traces":[{"id":"trace-1","status":"success","trigger_source":"envoy","created_at":"2026-05-01T10:00:00Z"}],"total":1}`)
	})
	out, err := runGetCommand(t, server, "traces", "--limit", "1", "--environment", "qa & dev", "--source", "envoy")
	if err != nil {
		t.Fatal(err)
	}
	want := "ID STATUS ENVIRONMENT SOURCE CREATED trace-1 success qa & dev envoy 2026-05-01T10:00:00Z"
	if got := strings.Join(strings.Fields(out), " "); got != want {
		t.Errorf("table = %q, want %q", got, want)
	}
}

func TestGetTracesDefaultsAndOutput(t *testing.T) {
	const traces = `[
		{"id":"a","status":"failed","environment":"prod","trigger_source":"envoy","created_at":"2026-05-01T10:00:00Z","api_name":"pets"},
		{"id":"b","status":"success","trigger_source":"pipeline","created_at":null}
	]`
	server := newTraceTestServer(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RawQuery != "limit=50" {
			t.Errorf("default query = %q, want limit=50", r.URL.RawQuery)
		}
		_, _ = io.WriteString(w, `{"traces":`+traces+`,"total":2}`)
	})
	out, err := runGetCommand(t, server, "traces")
	if err != nil {
		t.Fatal(err)
	}
	want := "ID STATUS ENVIRONMENT SOURCE CREATED a failed prod envoy 2026-05-01T10:00:00Z b success - pipeline -"
	if got := strings.Join(strings.Fields(out), " "); got != want {
		t.Errorf("table = %q, want %q", got, want)
	}

	var expected []map[string]any
	if err := json.Unmarshal([]byte(traces), &expected); err != nil {
		t.Fatal(err)
	}
	for format, decode := range map[string]func([]byte, any) error{"json": json.Unmarshal, "yaml": yaml.Unmarshal} {
		t.Run(format, func(t *testing.T) {
			out, err := runGetCommand(t, server, "traces", "-o", format)
			if err != nil {
				t.Fatal(err)
			}
			var got []map[string]any
			if err := decode([]byte(out), &got); err != nil {
				t.Fatal(err)
			}
			if !reflect.DeepEqual(got, expected) {
				t.Errorf("unexpected traces:\n%s", out)
			}
		})
	}
}

func TestGetTracesInvalidFlags(t *testing.T) {
	server := newTraceTestServer(t, func(w http.ResponseWriter, r *http.Request) {
		t.Errorf("invalid flags caused a request to %s", r.URL)
	})
	for _, tc := range []struct{ flag, value string }{
		{"--source", "other"}, {"--source", "Envoy"}, {"--source", ""},
		{"--limit", "0"}, {"--limit", "201"}, {"--limit", "-1"},
	} {
		_, err := runGetCommand(t, server, "traces", tc.flag, tc.value)
		if err == nil || !strings.Contains(err.Error(), tc.flag) {
			t.Errorf("%s %q: expected a flag error, got %v", tc.flag, tc.value, err)
		}
	}
}

func TestGetTracesEmptyList(t *testing.T) {
	server := newTraceTestServer(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RawQuery != "limit=200" {
			t.Errorf("query = %q, want limit=200", r.URL.RawQuery)
		}
		_, _ = io.WriteString(w, `{"traces":[],"total":0}`)
	})
	for format, want := range map[string]string{"table": "No traces found.\n", "json": "[]\n", "yaml": "[]\n"} {
		out, err := runGetCommand(t, server, "traces", "--limit=200", "-o", format)
		if err != nil || out != want {
			t.Errorf("%s: got %q, %v, want %q", format, out, err, want)
		}
	}
}

func TestGetTracesHTTPError(t *testing.T) {
	server := newTraceTestServer(t, func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "unavailable", http.StatusServiceUnavailable)
	})
	out, err := runGetCommand(t, server, "traces")
	if out != "" || err == nil || !strings.Contains(err.Error(), "failed to list traces: API error (503): unavailable") {
		t.Errorf("unexpected output %q or HTTP error %v", out, err)
	}
}

func TestGetTracesInvalidResponse(t *testing.T) {
	for _, body := range []string{`{"total":1}`, `{"traces":null}`, `{"traces":`} {
		t.Run(body, func(t *testing.T) {
			server := newTraceTestServer(t, func(w http.ResponseWriter, r *http.Request) {
				_, _ = io.WriteString(w, body)
			})
			out, err := runGetCommand(t, server, "traces")
			if err == nil || !strings.Contains(err.Error(), "failed to list traces") || out != "" {
				t.Errorf("expected a trace list error, got output %q and error %v", out, err)
			}
		})
	}
}
