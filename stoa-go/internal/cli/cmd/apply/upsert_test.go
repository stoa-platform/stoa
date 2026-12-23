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

	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/client/testutil"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// fakeCollection behaves like one collection of the API: paginated, and with
// its own way to answer when the resource exists.
type fakeCollection struct {
	key       string // unique field
	duplicate int    // status for a duplicate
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
		page, _ := strconv.Atoi(r.URL.Query().Get("page"))
		size, _ := strconv.Atoi(r.URL.Query().Get("page_size"))
		from := min((page-1)*size, len(f.items))
		_ = json.NewEncoder(w).Encode(map[string]any{"items": f.items[from:min(from+size, len(f.items))], "total": len(f.items)})
	case http.MethodPost:
		for _, item := range f.items {
			if item[f.key] == body[f.key] {
				w.WriteHeader(f.duplicate)
				_, _ = w.Write([]byte(`{"detail":"already exists"}`))
				return
			}
		}
		body["id"] = fmt.Sprintf("id-%d", len(f.items))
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
