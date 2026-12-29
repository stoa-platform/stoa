// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"maps"
	"net/http"
	"strings"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/client/testutil"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// complete has, for each kind, the route that creates it and a spec with the
// required fields only.
var complete = map[string]struct {
	route string
	spec  map[string]any
}{
	"API":            {"/v1/tenants/acme/apis", map[string]any{"upstream": map[string]any{"url": "https://backend.example.com"}}},
	"Tenant":         {"/v1/tenants", map[string]any{"display_name": "Acme", "owner_email": "owner@example.com"}},
	"Gateway":        {"/v1/admin/gateways", map[string]any{"display_name": "Edge", "gateway_type": "kong", "environment": "dev", "base_url": "https://gw.example.com"}},
	"Consumer":       {"/v1/consumers/acme", map[string]any{"external_id": "app-1", "email": "app@example.com"}},
	"Plan":           {"/v1/plans/acme", map[string]any{"slug": "gold"}},
	"Contract":       {"/v1/tenants/acme/contracts", map[string]any{}},
	"Webhook":        {"/tenants/acme/webhooks", map[string]any{"url": "https://hooks.example.com", "events": []any{"api.created"}}},
	"ServiceAccount": {"/v1/service-accounts", map[string]any{}},
	"Subscription": {"/v1/subscriptions", map[string]any{
		"application_id": "app-1", "application_name": "App", "api_id": "api-1", "api_name": "API", "api_version": "1.0.0", "tenant_id": "acme",
	}},
	"MCPServer": {"/v1/admin/mcp/servers", map[string]any{"displayName": "Pets", "description": "Pet store"}},
	"Tool":      {"/v1/admin/mcp/servers/srv-1/tools", map[string]any{"displayName": "List", "description": "List the pets"}},
}

func dryRunOf(t *testing.T, tenant, kind string, labels map[string]string, spec map[string]any) error {
	t.Helper()
	original := dryRun
	t.Cleanup(func() { dryRun = original })
	dryRun = true
	server := testutil.NewContractServer(t, func(_ http.ResponseWriter, r *http.Request) {
		t.Errorf("a dry run sent %s %s", r.Method, r.URL.Path)
	})
	resource := types.Resource{Kind: kind, Metadata: types.Metadata{Name: "sample", Labels: labels}, Spec: spec}
	return applyResource(client.NewWithConfig(server.URL, tenant, "test"), "test.yaml", resource)
}

// TestRegressionDryRunEveryKind checks that a dry run accepts a complete
// manifest of every kind, and refuses it without one of the fields that the API
// requires. It used to look for the fields of an API in every kind.
func TestRegressionDryRunEveryKind(t *testing.T) {
	inManifest := map[string]string{"display_name": "displayName"} // for the kinds of the MCP catalog
	labels := map[string]string{"mcp-server": "pets"}
	for _, kind := range supportedKinds {
		t.Run(kind, func(t *testing.T) {
			manifest, ok := complete[kind]
			if !ok {
				t.Fatal("no complete manifest for this kind")
			}
			if err := dryRunOf(t, "acme", kind, labels, manifest.spec); err != nil {
				t.Errorf("a complete manifest is refused: %v", err)
			}
			if kind == "API" { // its manifest has another shape than the request
				return
			}
			for _, field := range testutil.RequiredFields(t, manifest.route) {
				if name := inManifest[field]; name != "" && manifest.spec[name] != nil {
					field = name
				}
				if field == "name" { // comes from metadata.name
					continue
				}
				spec := maps.Clone(manifest.spec)
				delete(spec, field)
				if err := dryRunOf(t, "acme", kind, labels, spec); err == nil || !strings.Contains(err.Error(), field) {
					t.Errorf("without %s: error = %v", field, err)
				}
			}
		})
	}
}

func TestRegressionDryRunRefusesWhatApplyCannotSend(t *testing.T) {
	webhook := func(events any) map[string]any {
		return map[string]any{"url": "https://hooks.example.com", "events": events}
	}
	for name, tc := range map[string]struct {
		tenant, kind string
		spec         map[string]any
		wantErr      string
	}{
		"API without upstream": {"acme", "API", map[string]any{"version": "1.0.0"}, "spec.upstream.url"},
		"tool without server":  {"acme", "Tool", complete["Tool"].spec, "mcp-server"},
		"plan without tenant":  {"", "Plan", complete["Plan"].spec, "tenant"},
		"empty text":           {"acme", "Plan", map[string]any{"slug": ""}, "slug"},
		"empty list":           {"acme", "Webhook", webhook([]any{}), "events"},
		"null":                 {"acme", "Webhook", webhook(nil), "events"},
	} {
		t.Run(name, func(t *testing.T) {
			err := dryRunOf(t, tc.tenant, tc.kind, nil, tc.spec)
			if err == nil || !strings.Contains(err.Error(), tc.wantErr) || !strings.Contains(err.Error(), tc.kind+"/sample") {
				t.Errorf("error = %v, want one about %s/sample and %q", err, tc.kind, tc.wantErr)
			}
		})
	}
}
