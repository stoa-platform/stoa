// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package mcp

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/client"
)

// --- AC1: list-servers subcommand exists ---

func TestNewMCPCmd_HasListServersSubcommand(t *testing.T) {
	cmd := NewMCPCmd()
	found := false
	for _, sub := range cmd.Commands() {
		if sub.Use == "list-servers" {
			found = true
			break
		}
	}
	if !found {
		t.Error("mcp command missing 'list-servers' subcommand")
	}
}

// --- AC5: list-tools subcommand exists ---

func TestNewMCPCmd_HasListToolsSubcommand(t *testing.T) {
	cmd := NewMCPCmd()
	found := false
	for _, sub := range cmd.Commands() {
		if sub.Use == "list-tools" {
			found = true
			break
		}
	}
	if !found {
		t.Error("mcp command missing 'list-tools' subcommand")
	}
}

// --- AC8: call subcommand exists ---

func TestNewMCPCmd_HasCallSubcommand(t *testing.T) {
	cmd := NewMCPCmd()
	found := false
	for _, sub := range cmd.Commands() {
		if sub.Name() == "call" {
			found = true
			break
		}
	}
	if !found {
		t.Error("mcp command missing 'call' subcommand")
	}
}

// --- AC11: health subcommand exists ---

func TestNewMCPCmd_HasHealthSubcommand(t *testing.T) {
	cmd := NewMCPCmd()
	found := false
	for _, sub := range cmd.Commands() {
		if sub.Use == "health" {
			found = true
			break
		}
	}
	if !found {
		t.Error("mcp command missing 'health' subcommand")
	}
}

// --- AC9: call without tool name prints usage error ---

func TestCallCmd_RequiresToolName(t *testing.T) {
	cmd := NewMCPCmd()
	buf := new(bytes.Buffer)
	cmd.SetOut(buf)
	cmd.SetErr(buf)
	cmd.SetArgs([]string{"call"})

	err := cmd.Execute()
	if err == nil {
		t.Error("Expected error when calling 'mcp call' without tool name")
	}
}

// --- AC13: --gateway flag exists on mcp command ---

func TestMCPCmd_HasGatewayFlag(t *testing.T) {
	cmd := NewMCPCmd()
	flag := cmd.PersistentFlags().Lookup("gateway")
	if flag == nil {
		t.Error("mcp command missing --gateway persistent flag")
	}
}

// --- AC13: --output flag exists on mcp command ---

func TestMCPCmd_HasOutputFlag(t *testing.T) {
	cmd := NewMCPCmd()
	flag := cmd.PersistentFlags().Lookup("output")
	if flag == nil {
		t.Error("mcp command missing --output persistent flag")
	}
}

// TestRegressionCallToolOnGateway checks the body that the gateway accepts
// ("tool" and "arguments") and that a refusal is not printed as a result.
func TestRegressionCallToolOnGateway(t *testing.T) {
	status, answer, request := http.StatusOK, `{"content":[]}`, ""
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		request = r.URL.Path + " " + string(body)
		w.WriteHeader(status)
		_, _ = w.Write([]byte(answer))
	}))
	defer server.Close()

	if err := callToolOnGateway(server.URL, "echo", json.RawMessage(`{"a":1}`)); err != nil {
		t.Fatalf("callToolOnGateway() error = %v", err)
	}
	if want := `/mcp/v1/tools/invoke {"arguments":{"a":1},"tool":"echo"}`; request != want {
		t.Errorf("request = %s, want %s", request, want)
	}
	for _, refusal := range []struct {
		status int
		answer string
	}{{http.StatusUnauthorized, `{"error":"missing token"}`}, {http.StatusOK, `{"content":[{"type":"text","text":"boom"}],"isError":true}`}} {
		status, answer = refusal.status, refusal.answer
		if err := callToolOnGateway(server.URL, "echo", nil); err == nil {
			t.Errorf("callToolOnGateway() = nil for %d %s", status, answer)
		}
	}
}

// TestRegressionCallToolChecksTheServer checks that --server still selects the
// tool, although the invocation route only takes the tool name.
func TestRegressionCallToolChecksTheServer(t *testing.T) {
	invoked := false
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v1/admin/mcp/servers":
			_, _ = w.Write([]byte(`{"servers":[{"id":"srv-1","name":"petstore"}]}`))
		case "/v1/mcp/servers/srv-1":
			_, _ = w.Write([]byte(`{"tools":[{"name":"list-pets"}]}`))
		case "/v1/mcp/tools/list-pets/invoke":
			invoked = true
			_, _ = w.Write([]byte(`{"content":[]}`))
		default:
			t.Errorf("unexpected request %s", r.URL.Path)
		}
	}))
	defer server.Close()
	c := client.NewWithConfig(server.URL, "acme", "test")

	if err := callToolOnServer(c, "petstore", "other-tool", nil); err == nil || invoked {
		t.Errorf("callToolOnServer() = %v for a tool of another server, invoked %v", err, invoked)
	}
	if err := callToolOnServer(c, "petstore", "list-pets", nil); err != nil || !invoked {
		t.Errorf("callToolOnServer() = %v, invoked %v", err, invoked)
	}
}

// TestRegressionCallToolRefusesAnAmbiguousName checks that a tool is not invoked
// when its name does not lead to the selected server only.
func TestRegressionCallToolRefusesAnAmbiguousName(t *testing.T) {
	for name, tc := range map[string]struct {
		total   int
		status  int
		other   string
		tenant  string // of the other server
		me      string // identity of the caller, whose configuration says acme
		invoked bool
	}{
		"other tools":                   {2, http.StatusOK, `{"tools":[{"name":"forecast"}]}`, "", "", true},
		"same tool":                     {2, http.StatusOK, `{"tools":[{"name":"list-pets"}]}`, "", "", false},
		"same tool, other tenant":       {2, http.StatusOK, `{"tools":[{"name":"list-pets"}]}`, "globex", `{"tenant_id":"acme"}`, false},
		"servers not all given":         {3, http.StatusOK, `{"tools":[]}`, "", "", false},
		"unreadable server":             {2, http.StatusForbidden, `{}`, "", `{"tenant_id":"acme"}`, false},
		"unreadable, same tenant":       {2, http.StatusForbidden, `{}`, "acme", `{"tenant_id":"acme"}`, false},
		"unreadable, other tenant":      {2, http.StatusForbidden, `{}`, "globex", `{"tenant_id":"acme"}`, true},
		"unreadable, other than config": {2, http.StatusForbidden, `{}`, "initech", `{"tenant_id":"initech"}`, false},
		"unreadable, no tenant":         {2, http.StatusForbidden, `{}`, "globex", `{"tenant_id":null}`, false},
		"unreadable, unknown caller":    {2, http.StatusForbidden, `{}`, "globex", "", false},
		"other tenant, other failure":   {2, http.StatusInternalServerError, `{}`, "globex", `{"tenant_id":"acme"}`, false},
	} {
		t.Run(name, func(t *testing.T) {
			invoked := false
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch r.URL.Path {
				case "/v1/admin/mcp/servers":
					servers := []map[string]any{
						{"id": "srv-1", "name": "petstore"}, {"id": "srv-2", "name": "weather", "tenant_id": tc.tenant}}
					if page := r.URL.Query().Get("page"); page != "" && page != "1" {
						servers = nil
					}
					_ = json.NewEncoder(w).Encode(map[string]any{"total_count": tc.total, "servers": servers})
				case "/v1/mcp/servers/srv-1":
					_, _ = w.Write([]byte(`{"tools":[{"name":"list-pets"}]}`))
				case "/v1/me":
					if tc.me == "" {
						w.WriteHeader(http.StatusServiceUnavailable)
					}
					_, _ = w.Write([]byte(tc.me))
				case "/v1/mcp/servers/srv-2":
					w.WriteHeader(tc.status)
					_, _ = w.Write([]byte(tc.other))
				case "/v1/mcp/tools/list-pets/invoke":
					invoked = true
					_, _ = w.Write([]byte(`{"content":[]}`))
				default:
					t.Errorf("unexpected request %s", r.URL.Path)
				}
			}))
			defer server.Close()

			err := callToolOnServer(client.NewWithConfig(server.URL, "acme", "test"), "petstore", "list-pets", nil)
			if invoked != tc.invoked || (err == nil) != tc.invoked {
				t.Errorf("invoked = %v, want %v: %v", invoked, tc.invoked, err)
			}
		})
	}
}
