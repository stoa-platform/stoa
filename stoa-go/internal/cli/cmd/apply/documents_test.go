// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

const planDocument = `apiVersion: gostoa.dev/v1beta1
kind: Plan
metadata:
  name: %NAME%
  namespace: acme
spec:
  slug: %NAME%
`

func plan(name string) string { return strings.ReplaceAll(planDocument, "%NAME%", name) }

// TestRegressionApplyEveryDocument checks that all the documents of a file are
// applied, and none when one of them is not valid.
func TestRegressionApplyEveryDocument(t *testing.T) {
	for name, tc := range map[string]struct {
		manifest string
		want     []string
		wantErr  string
	}{
		"single":            {manifest: plan("gold"), want: []string{"gold"}},
		"several":           {manifest: plan("gold") + "---\n" + plan("silver") + "---\n" + plan("bronze"), want: []string{"gold", "silver", "bronze"}},
		"empty documents":   {manifest: "---\n# comment\n---\n" + plan("gold") + "---\n---\n" + plan("silver") + "---\n", want: []string{"gold", "silver"}},
		"last has no name":  {manifest: plan("gold") + "---\n" + plan(`""`), wantErr: "document 2"},
		"last is not YAML":  {manifest: plan("gold") + "---\nkind: [", wantErr: "document 2"},
		"last kind unknown": {manifest: plan("gold") + "---\n" + strings.Replace(plan("silver"), "Plan", "Planet", 1), wantErr: "unsupported resource kind: Planet"},
		"nothing to apply":  {manifest: "---\n# comment only\n", wantErr: "no resource"},
	} {
		t.Run(name, func(t *testing.T) {
			var applied []string
			c := newTenantTestClient(t, func(w http.ResponseWriter, r *http.Request) {
				applied = append(applied, readBody(t, r)["slug"].(string))
				w.WriteHeader(http.StatusCreated)
			})
			path := filepath.Join(t.TempDir(), "plans.yaml")
			if err := os.WriteFile(path, []byte(tc.manifest), 0600); err != nil {
				t.Fatal(err)
			}

			err := applyFile(c, path)
			if tc.wantErr == "" && err != nil {
				t.Errorf("applyFile() error = %v", err)
			}
			if tc.wantErr != "" && (err == nil || !strings.Contains(err.Error(), tc.wantErr)) {
				t.Errorf("applyFile() error = %v, want one with %q", err, tc.wantErr)
			}
			if !slices.Equal(applied, tc.want) {
				t.Errorf("applied %v, want %v", applied, tc.want)
			}
		})
	}
}

func readBody(t *testing.T, r *http.Request) map[string]any {
	t.Helper()
	var body map[string]any
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		t.Error(err)
	}
	return body
}
