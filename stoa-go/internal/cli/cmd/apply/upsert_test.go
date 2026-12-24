// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
	"strconv"
	"strings"
	"testing"

	"github.com/stoa-platform/stoa-go/internal/cli/cmdflags"
	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/client/testutil"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// fakeCollection behaves like one collection of the API: paginated, and with
// its own way to answer when the resource exists.
type fakeCollection struct {
	key       string // unique field
	duplicate int    // status for a duplicate, 0 when the API accepts it
	bareList  bool   // the list is an array, without pagination
	items     []map[string]any
	writes    []string
}

func (f *fakeCollection) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	var body map[string]any
	_ = json.NewDecoder(r.Body).Decode(&body)
	if r.Method != http.MethodGet {
		f.writes = append(f.writes, r.Method)
	}
	switch r.Method {
	case http.MethodGet:
		if f.bareList {
			_ = json.NewEncoder(w).Encode(f.items)
			return
		}
		page, _ := strconv.Atoi(r.URL.Query().Get("page"))
		size, _ := strconv.Atoi(r.URL.Query().Get("page_size"))
		from := min((page-1)*size, len(f.items))
		_ = json.NewEncoder(w).Encode(map[string]any{"items": f.items[from:min(from+size, len(f.items))], "total": len(f.items)})
	case http.MethodPost:
		for _, item := range f.items {
			if f.duplicate != 0 && item["status"] != "revoked" && item[f.key] == body[f.key] {
				w.WriteHeader(f.duplicate)
				_, _ = w.Write([]byte(`{"detail":"already exists"}`))
				return
			}
		}
		body["id"], body["status"] = fmt.Sprintf("id-%d", len(f.items)), "active"
		f.items = append(f.items, body)
		w.WriteHeader(http.StatusCreated)
	default: // PUT and PATCH
		for _, item := range f.items {
			if strings.HasSuffix(r.URL.Path, "/"+item["id"].(string)) {
				maps.Copy(item, body)
				return
			}
		}
		w.WriteHeader(http.StatusNotFound)
	}
}

// TestRegressionApplyTwice applies a resource, applies it again with another
// description, and expects one object that carries the last description.
func TestRegressionApplyTwice(t *testing.T) {
	for kind, tc := range map[string]struct {
		api    fakeCollection
		update string
	}{
		"Gateway":  {fakeCollection{key: "name", duplicate: http.StatusBadRequest}, "PUT"},
		"Consumer": {fakeCollection{key: "external_id", duplicate: http.StatusConflict}, "PUT"},
		"Plan":     {fakeCollection{key: "slug", duplicate: http.StatusConflict}, "PUT"},
		"Contract": {fakeCollection{key: "name", duplicate: http.StatusConflict}, "PATCH"},
		"Webhook":  {fakeCollection{key: "name"}, "PATCH"},
	} {
		t.Run(kind, func(t *testing.T) {
			api := &tc.api
			for i := range 130 { // the resource is not on the first page
				api.items = append(api.items, map[string]any{"id": fmt.Sprintf("id-%d", i), api.key: fmt.Sprintf("other-%d", i)})
			}
			c := client.NewWithConfig(testutil.NewContractServer(t, api.ServeHTTP).URL, "acme", "test")

			for _, description := range []string{"first", "second"} {
				resource := types.Resource{Kind: kind, Metadata: types.Metadata{Name: "sample"}, Spec: map[string]any{
					"external_id": "sample", "slug": "sample", "description": description,
				}}
				if err := applyResource(c, "test.yaml", resource); err != nil {
					t.Fatalf("applyResource(%s) error = %v", description, err)
				}
			}
			if len(api.items) != 131 || api.items[130]["description"] != "second" {
				t.Errorf("%d objects, last one %v", len(api.items), api.items[len(api.items)-1])
			}
			if last := api.writes[len(api.writes)-1]; last != tc.update {
				t.Errorf("last write = %s, want %s", last, tc.update)
			}
		})
	}
}

// TestRegressionApplyTwiceWithoutUpdateRoute covers the kinds that the API can
// create but not change: the same content passes, another one is an error.
func TestRegressionApplyTwiceWithoutUpdateRoute(t *testing.T) {
	for kind, api := range map[string]*fakeCollection{
		"ServiceAccount": {key: "name", bareList: true},
		"Subscription":   {key: "api_id", duplicate: http.StatusConflict},
	} {
		t.Run(kind, func(t *testing.T) {
			// A revoked subscription does not count as the existing one.
			api.items = []map[string]any{{"id": "id-old", "name": "other", "api_id": "api-1", "application_id": "app-1", "description": "old", "status": "revoked"}}
			server := testutil.NewContractServer(t, func(w http.ResponseWriter, r *http.Request) {
				if strings.HasSuffix(r.URL.Path, "/tenant/context-tenant") {
					t.Error("the list must be the one of the tenant in the manifest")
				}
				api.ServeHTTP(w, r)
			})
			c := client.NewWithConfig(server.URL, "context-tenant", "test")
			resource := types.Resource{Kind: kind, Metadata: types.Metadata{Name: "sample"}, Spec: map[string]any{
				"api_id": "api-1", "application_id": "app-1", "tenant_id": "acme", "description": "first", "rank": 3,
			}}
			for range 2 {
				if err := applyResource(c, "test.yaml", resource); err != nil {
					t.Fatalf("applyResource() error = %v", err)
				}
			}
			if len(api.items) != 2 {
				t.Errorf("%d objects, want 2", len(api.items))
			}
			api.items[1]["description"] = "changed on the server"
			if err := applyResource(c, "test.yaml", resource); err == nil || !strings.Contains(err.Error(), "description") {
				t.Errorf("applyResource() error = %v, want one about the description", err)
			}
		})
	}
}

// TestRegressionApplyTenantAndAPITwice covers the kinds whose identifier in the
// URL is made from the name.
func TestRegressionApplyTenantAndAPITwice(t *testing.T) {
	tenant := types.Resource{Kind: "Tenant", Metadata: types.Metadata{Name: "Acme Corp"}}
	api := types.Resource{Kind: "API", Metadata: types.Metadata{Name: "Payments_ API!"}, Spec: map[string]any{"upstream": map[string]any{"url": "https://backend.example.com"}}}
	for _, tc := range []struct {
		resource types.Resource
		refusal  int
		want     string
	}{
		{tenant, http.StatusConflict, "PUT /v1/tenants/acme-corp"},
		{api, http.StatusConflict, "PUT /v1/tenants/acme/apis/payments-api"},
		{api, http.StatusTooManyRequests, "PUT /v1/tenants/acme/apis/payments-api"}, // full tenant
	} {
		update := http.StatusOK
		var last string
		server := testutil.NewContractServer(t, func(w http.ResponseWriter, r *http.Request) {
			last = r.Method + " " + r.URL.Path
			if r.Method == http.MethodPost {
				w.WriteHeader(tc.refusal)
				_, _ = w.Write([]byte("the original refusal"))
				return
			}
			w.WriteHeader(update)
			_, _ = w.Write([]byte(`{"display_name":"Payments_ API!"}`))
		})
		c := client.NewWithConfig(server.URL, "acme", "test")
		if err := applyResource(c, "test.yaml", tc.resource); err != nil || last != tc.want {
			t.Errorf("applyResource() error = %v, last request %s, want %s", err, last, tc.want)
		}
		update = http.StatusNotFound
		if err := applyResource(c, "test.yaml", tc.resource); err == nil || !strings.Contains(err.Error(), "the original refusal") {
			t.Errorf("applyResource() error = %v, want the refusal of the creation", err)
		}
	}
}

// TestRegressionApplyToolTwice applies a tool twice on a server that is not on
// the first page of the list, then a tool with another description.
func TestRegressionApplyToolTwice(t *testing.T) {
	servers := make([]types.MCPServerSummary, 130)
	for i := range servers {
		servers[i] = types.MCPServerSummary{ID: fmt.Sprintf("srv-%d", i), Name: fmt.Sprintf("server-%d", i)}
	}
	tools := &fakeCollection{key: "name", duplicate: http.StatusConflict}
	c := client.NewWithConfig(testutil.NewContractServer(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.Method + " " + r.URL.Path {
		case "GET /v1/admin/mcp/servers":
			page, _ := strconv.Atoi(r.URL.Query().Get("page"))
			size, _ := strconv.Atoi(r.URL.Query().Get("page_size"))
			size, page = max(size, 20), max(page, 1)
			from := min((page-1)*size, len(servers))
			_ = json.NewEncoder(w).Encode(types.MCPServerListResponse{Servers: servers[from:min(from+size, len(servers))], TotalCount: len(servers)})
		case "GET /v1/mcp/servers/srv-129":
			_ = json.NewEncoder(w).Encode(map[string]any{"name": "server-129", "tools": tools.items})
		case "POST /v1/admin/mcp/servers/srv-129/tools":
			tools.ServeHTTP(w, r)
		default:
			t.Errorf("unexpected request %s %s", r.Method, r.URL)
			w.WriteHeader(http.StatusInternalServerError)
		}
	}).URL, "acme", "test")

	tool := func(description string) types.Resource {
		return types.Resource{Kind: "Tool", Metadata: types.Metadata{Name: "forecast", Labels: map[string]string{"mcp-server": "server-129"}}, Spec: map[string]any{
			"displayName": "Forecast", "description": description,
			"inputSchema": map[string]any{"type": "object", "properties": map[string]any{"days": map[string]any{"type": "integer", "maximum": 7}}},
		}}
	}
	for range 2 {
		if err := applyResource(c, "test.yaml", tool("first")); err != nil {
			t.Fatalf("applyResource() error = %v", err)
		}
	}
	if err := applyResource(c, "test.yaml", tool("second")); err == nil || !strings.Contains(err.Error(), "cannot change them: description") {
		t.Errorf("applyResource() error = %v, want one about the description", err)
	}
	if len(tools.items) != 1 {
		t.Errorf("%d tools, want 1", len(tools.items))
	}
}

// TestRegressionApplyRefusesHomonyms checks that no webhook is changed when
// several have the name of the manifest, even on different pages.
func TestRegressionApplyRefusesHomonyms(t *testing.T) {
	api := &fakeCollection{key: "name"}
	for i := range 130 {
		api.items = append(api.items, map[string]any{"id": fmt.Sprintf("id-%d", i), "name": fmt.Sprintf("other-%d", i)})
	}
	api.items[0]["name"], api.items[129]["name"] = "sample", "sample"
	c := client.NewWithConfig(testutil.NewContractServer(t, api.ServeHTTP).URL, "acme", "test")

	err := applyResource(c, "test.yaml", types.Resource{Kind: "Webhook", Metadata: types.Metadata{Name: "sample"}, Spec: map[string]any{"description": "new"}})
	if err == nil || !strings.Contains(err.Error(), "several existing resources") || len(api.writes) != 0 {
		t.Errorf("applyResource() error = %v, writes %v", err, api.writes)
	}
}

// TestRegressionApplyAPIUsesTheTenantOfTheFlag: --tenant wins over the tenant
// of the manifest, as for the other kinds.
func TestRegressionApplyAPIUsesTheTenantOfTheFlag(t *testing.T) {
	defer func(previous string) { cmdflags.TenantOverride = previous }(cmdflags.TenantOverride)
	for flag, want := range map[string]string{"": "/v1/tenants/manifest/apis", "acme": "/v1/tenants/acme/apis"} {
		cmdflags.TenantOverride = flag
		var path string
		server := testutil.NewContractServer(t, func(w http.ResponseWriter, r *http.Request) {
			path = r.URL.Path
			w.WriteHeader(http.StatusCreated)
		})
		api := types.Resource{Kind: "API", Metadata: types.Metadata{Name: "payments", Namespace: "manifest"}, Spec: map[string]any{"upstream": map[string]any{"url": "https://backend.example.com"}}}
		if err := applyResource(client.NewWithConfig(server.URL, "acme", "test"), "test.yaml", api); err != nil || path != want {
			t.Errorf("--tenant %q: error = %v, path %s, want %s", flag, err, path, want)
		}
	}
}
