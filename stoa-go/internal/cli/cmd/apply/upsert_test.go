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
			_, _ = w.Write([]byte(`{"id":"acme-corp","status":"active","display_name":"Payments_ API!"}`))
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

// TestRegressionApplyGatewayOfAnother refuses an update when the gateway with
// this name has another owner or type: the API ignores both fields and would
// give the address of one gateway to the other.
func TestRegressionApplyGatewayOfAnother(t *testing.T) {
	for name, tc := range map[string]struct {
		spec map[string]any
		want string // field in the error, empty when the update is right
	}{
		"same":         {map[string]any{"tenant_id": "acme", "gateway_type": "kong"}, ""},
		"other tenant": {map[string]any{"tenant_id": "beta", "gateway_type": "kong"}, "tenant_id"},
		"no tenant":    {map[string]any{"gateway_type": "kong"}, "tenant_id"},
		"other type":   {map[string]any{"tenant_id": "acme", "gateway_type": "stoa"}, "gateway_type"},
	} {
		t.Run(name, func(t *testing.T) {
			api := &fakeCollection{key: "name", duplicate: http.StatusBadRequest, items: []map[string]any{
				{"id": "id-0", "name": "edge", "tenant_id": "acme", "gateway_type": "kong", "base_url": "http://old.example.com"},
			}}
			c := client.NewWithConfig(testutil.NewContractServer(t, api.ServeHTTP).URL, "acme", "test")
			tc.spec["base_url"] = "http://new.example.com"
			err := applyResource(c, "test.yaml", types.Resource{Kind: "Gateway", Metadata: types.Metadata{Name: "edge"}, Spec: tc.spec})
			if tc.want == "" {
				if err != nil || api.items[0]["base_url"] != "http://new.example.com" {
					t.Errorf("applyResource() error = %v, gateway %v", err, api.items[0])
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), "cannot change them: "+tc.want) {
				t.Errorf("applyResource() error = %v, want one about %s", err, tc.want)
			}
			if api.items[0]["base_url"] != "http://old.example.com" {
				t.Errorf("the gateway was changed: %v", api.items[0])
			}
		})
	}
}

// TestRegressionApplyTenantReportsWhatIsSaved covers two answers of the tenant
// routes that are a success without being one.
func TestRegressionApplyTenantReportsWhatIsSaved(t *testing.T) {
	for name, tc := range map[string]struct{ status, saved, want string }{
		"saved":     {"active", "new@example.com", ""},
		"not saved": {"active", "old@example.com", "did not save: owner_email"},
		"archived":  {"archived", "new@example.com", "already exists"},
	} {
		t.Run(name, func(t *testing.T) {
			server := testutil.NewContractServer(t, func(w http.ResponseWriter, r *http.Request) {
				switch r.Method {
				case http.MethodPost:
					w.WriteHeader(http.StatusConflict)
					_, _ = w.Write([]byte("already exists"))
				case http.MethodPut:
					if tc.status == "archived" {
						t.Error("an archived tenant must not be updated")
					}
					fallthrough
				default:
					_ = json.NewEncoder(w).Encode(map[string]any{"id": "acme", "status": tc.status, "owner_email": tc.saved})
				}
			})
			tenant := types.Resource{Kind: "Tenant", Metadata: types.Metadata{Name: "acme"}, Spec: map[string]any{"owner_email": "new@example.com"}}
			err := applyResource(client.NewWithConfig(server.URL, "acme", "test"), "test.yaml", tenant)
			if tc.want == "" && err != nil || tc.want != "" && (err == nil || !strings.Contains(err.Error(), tc.want)) {
				t.Errorf("applyResource() error = %v, want %q", err, tc.want)
			}
		})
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

// TestRegressionApplyDoesNotSendCredentialsToANewAddress: the API keeps the
// credentials that an update does not name, and would send them there.
func TestRegressionApplyDoesNotSendCredentialsToANewAddress(t *testing.T) {
	webhook := func(fields map[string]any) map[string]any {
		return merged(map[string]any{"id": "id-0", "name": "sample", "url": "https://old.example.com", "has_secret": false, "headers": nil}, fields)
	}
	gateway := func(auth map[string]any) map[string]any {
		return map[string]any{"id": "id-0", "name": "sample", "base_url": "https://old.example.com", "auth_config": auth}
	}
	headers, auth := map[string]any{"X-Key": "placeholder"}, map[string]any{"type": "basic"}
	for name, tc := range map[string]struct {
		kind           string
		existing, spec map[string]any
		want           string // credential in the error, empty when the update is right
	}{
		"webhook without credentials": {"Webhook", webhook(nil), map[string]any{"url": "https://new.example.com"}, ""},
		"webhook with headers":        {"Webhook", webhook(map[string]any{"headers": headers}), map[string]any{"url": "https://new.example.com"}, "headers"},
		"webhook with a secret":       {"Webhook", webhook(map[string]any{"has_secret": true}), map[string]any{"url": "https://new.example.com"}, "secret"},
		"webhook, headers removed":    {"Webhook", webhook(map[string]any{"headers": headers}), map[string]any{"url": "https://new.example.com", "headers": map[string]any{}}, ""},
		"webhook, null headers":       {"Webhook", webhook(map[string]any{"headers": headers}), map[string]any{"url": "https://new.example.com", "headers": nil}, "headers"},
		"webhook, same address":       {"Webhook", webhook(map[string]any{"headers": headers}), map[string]any{"url": "https://old.example.com"}, ""},
		"gateway":                     {"Gateway", gateway(auth), map[string]any{"base_url": "https://new.example.com"}, "auth_config"},
		"gateway, other endpoints":    {"Gateway", gateway(auth), map[string]any{"base_url": "https://old.example.com", "endpoints": map[string]any{"admin_url": "https://new.example.com"}}, "auth_config"},
		"gateway, new credentials":    {"Gateway", gateway(auth), map[string]any{"base_url": "https://new.example.com", "auth_config": auth}, ""},
		"gateway without credentials": {"Gateway", gateway(map[string]any{}), map[string]any{"base_url": "https://new.example.com"}, ""},
	} {
		t.Run(name, func(t *testing.T) {
			api := &fakeCollection{key: "name", duplicate: http.StatusBadRequest, items: []map[string]any{tc.existing}}
			c := client.NewWithConfig(testutil.NewContractServer(t, api.ServeHTTP).URL, "acme", "test")
			before := fmt.Sprint(tc.existing)
			err := applyResource(c, "test.yaml", types.Resource{Kind: tc.kind, Metadata: types.Metadata{Name: "sample"}, Spec: tc.spec})
			if tc.want == "" {
				if err != nil {
					t.Errorf("applyResource() error = %v", err)
				}
				return
			}
			if err == nil || !strings.HasSuffix(err.Error(), ": "+tc.want) || fmt.Sprint(api.items[0]) != before {
				t.Errorf("applyResource() error = %v, want one about %s, resource %v", err, tc.want, api.items[0])
			}
		})
	}
}

func merged(base, fields map[string]any) map[string]any {
	maps.Copy(base, fields)
	return base
}

// TestRegressionApplyUpdatesAnArchivedPlan: only the name of an archived tenant is
// reserved, an archived plan can be put back into service.
func TestRegressionApplyUpdatesAnArchivedPlan(t *testing.T) {
	plan := map[string]any{"id": "id-1", "slug": "gold", "name": "Gold", "status": "archived"}
	server := testutil.NewContractServer(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.Method {
		case http.MethodPost:
			w.WriteHeader(http.StatusConflict)
			_, _ = w.Write([]byte("already exists"))
		case http.MethodPut:
			_ = json.NewDecoder(r.Body).Decode(&plan)
			_ = json.NewEncoder(w).Encode(plan)
		default:
			_ = json.NewEncoder(w).Encode(map[string]any{"items": []any{plan}, "total": 1, "page": 1, "page_size": 100})
		}
	})
	manifest := types.Resource{Kind: "Plan", Metadata: types.Metadata{Name: "gold"}, Spec: map[string]any{"slug": "gold", "name": "Gold", "status": "active"}}
	if err := applyResource(client.NewWithConfig(server.URL, "acme", "test"), "test.yaml", manifest); err != nil || plan["status"] != "active" {
		t.Errorf("applyResource() error = %v, plan %v", err, plan)
	}
}
