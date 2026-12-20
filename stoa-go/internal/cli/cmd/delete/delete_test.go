// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package delete

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/spf13/cobra"

	"github.com/stoa-platform/stoa-go/pkg/client"
)

func TestNewDeleteCmd_HasAllSubcommands(t *testing.T) {
	cmd := NewDeleteCmd()

	expected := []string{
		"api",
		"tenant",
		"gateway",
		"subscription",
		"consumer",
		"contract",
		"service-account",
		"plan",
		"webhook",
		"mcpserver",
	}

	commands := make(map[string]bool)
	for _, sub := range cmd.Commands() {
		// Use field may include args (e.g., "api <name> [name...]"), extract first word
		use := sub.Use
		for i, ch := range use {
			if ch == ' ' {
				use = use[:i]
				break
			}
		}
		commands[use] = true
	}

	for _, name := range expected {
		if !commands[name] {
			t.Errorf("delete command missing %q subcommand", name)
		}
	}
}

func TestDeleteResources_AllSucceed(t *testing.T) {
	deleted := []string{}
	deleteFn := func(id string) error {
		deleted = append(deleted, id)
		return nil
	}

	err := deleteResources([]string{"a", "b", "c"}, "test", deleteFn)
	if err != nil {
		t.Fatalf("deleteResources() error = %v, want nil", err)
	}
	if len(deleted) != 3 {
		t.Errorf("deleteResources() deleted %d items, want 3", len(deleted))
	}
}

func TestDeleteResources_SomeFail(t *testing.T) {
	deleteFn := func(id string) error {
		if id == "bad" {
			return fmt.Errorf("not found")
		}
		return nil
	}

	err := deleteResources([]string{"good", "bad", "also-good"}, "test", deleteFn)
	if err == nil {
		t.Error("deleteResources() error = nil, want error when some fail")
	}
}

func TestDeleteResources_AllFail(t *testing.T) {
	deleteFn := func(id string) error {
		return fmt.Errorf("fail")
	}

	err := deleteResources([]string{"a", "b"}, "test", deleteFn)
	if err == nil {
		t.Error("deleteResources() error = nil, want error when all fail")
	}
}

func TestDeleteTenantCmd_RequiresArgs(t *testing.T) {
	cmd := newDeleteTenantCmd()
	err := cmd.Args(cmd, []string{})
	if err == nil {
		t.Error("delete tenant should require at least 1 argument")
	}
}

func TestDeleteConsumerCmd_RequiresArgs(t *testing.T) {
	cmd := newDeleteConsumerCmd()
	err := cmd.Args(cmd, []string{})
	if err == nil {
		t.Error("delete consumer should require at least 1 argument")
	}
}

func TestDeleteContractCmd_Aliases(t *testing.T) {
	cmd := newDeleteContractCmd()
	aliases := make(map[string]bool)
	for _, a := range cmd.Aliases {
		aliases[a] = true
	}
	if !aliases["contracts"] {
		t.Error("delete contract missing 'contracts' alias")
	}
	if !aliases["uac"] {
		t.Error("delete contract missing 'uac' alias")
	}
}

func TestDeleteGatewayCmd_Aliases(t *testing.T) {
	cmd := newDeleteGatewayCmd()
	aliases := make(map[string]bool)
	for _, a := range cmd.Aliases {
		aliases[a] = true
	}
	if !aliases["gw"] {
		t.Error("delete gateway missing 'gw' alias")
	}
}

// TestRegressionCAB3130DeleteMCPServer pins `stoactl delete mcpserver`: the
// client sends DELETE /v1/admin/mcp/servers/<id> (200 or 204 is success,
// 404 is "not found", anything else is an API error) and the delete command
// exposes the mcpserver subcommand with its aliases and min-args check.
func TestRegressionCAB3130DeleteMCPServer(t *testing.T) {
	t.Run("client", func(t *testing.T) {
		statuses := map[string]int{
			"srv-204": http.StatusNoContent,
			"srv-200": http.StatusOK,
			"srv-404": http.StatusNotFound,
			"srv-500": http.StatusInternalServerError,
		}
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Method != http.MethodDelete {
				t.Errorf("method = %s, want DELETE", r.Method)
			}
			if r.Header.Get("Authorization") != "Bearer test-token" {
				t.Errorf("Authorization = %q, want %q", r.Header.Get("Authorization"), "Bearer test-token")
			}
			id := strings.TrimPrefix(r.URL.Path, "/v1/admin/mcp/servers/")
			status, ok := statuses[id]
			if !ok || id == r.URL.Path {
				t.Errorf("unexpected path %s", r.URL.Path)
				w.WriteHeader(http.StatusTeapot)
				return
			}
			w.WriteHeader(status)
		}))
		defer server.Close()

		c := client.NewWithConfig(server.URL, "test-tenant", "test-token")

		for _, id := range []string{"srv-204", "srv-200"} {
			if err := c.DeleteMCPServer(id); err != nil {
				t.Errorf("DeleteMCPServer(%q) error = %v, want nil", id, err)
			}
		}

		err := c.DeleteMCPServer("srv-404")
		if err == nil || !strings.Contains(err.Error(), "not found") {
			t.Errorf("DeleteMCPServer(404) error = %v, want it to contain %q", err, "not found")
		}

		err = c.DeleteMCPServer("srv-500")
		if err == nil || !strings.Contains(err.Error(), "API error (500)") {
			t.Errorf("DeleteMCPServer(500) error = %v, want it to contain %q", err, "API error (500)")
		}
	})

	t.Run("command", func(t *testing.T) {
		root := NewDeleteCmd()
		var sub *cobra.Command
		for _, name := range []string{"mcpserver", "mcpservers", "mcp-server"} {
			found, _, err := root.Find([]string{name})
			if err != nil || found == root || found.Name() != "mcpserver" {
				t.Fatalf("delete %s does not resolve to the mcpserver subcommand (err = %v)", name, err)
			}
			sub = found
		}

		if err := sub.Args(sub, []string{}); err == nil {
			t.Error("delete mcpserver should require at least 1 argument")
		}
		if err := sub.Args(sub, []string{"srv-1", "srv-2"}); err != nil {
			t.Errorf("delete mcpserver with 2 IDs: Args() error = %v, want nil", err)
		}
	})
}
