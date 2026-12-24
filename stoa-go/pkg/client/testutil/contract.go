// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package testutil

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// NewContractServer starts a server that fails the test for every request the
// Control Plane API does not serve, according to its committed OpenAPI schema.
// Requests that are part of the contract go to next.
func NewContractServer(t *testing.T, next http.HandlerFunc) *httptest.Server {
	t.Helper()
	paths := controlPlanePaths(t)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if template, ok := matchOperation(paths, r.Method, r.URL.Path); !ok {
			t.Errorf("%s %s is not served by the Control Plane API (closest path: %q)", r.Method, r.URL.Path, template)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		next(w, r)
	}))
	t.Cleanup(server.Close)
	return server
}

type apiSchema struct {
	Paths      map[string]map[string]json.RawMessage `json:"paths"`
	Components struct {
		Schemas map[string]struct {
			Required []string `json:"required"`
		} `json:"schemas"`
	} `json:"components"`
}

func controlPlanePaths(t *testing.T) map[string]map[string]json.RawMessage {
	t.Helper()
	return readSchema(t).Paths
}

func readSchema(t *testing.T) apiSchema {
	t.Helper()
	_, file, _, _ := runtime.Caller(0)
	raw, err := os.ReadFile(filepath.Join(filepath.Dir(file), "../../../../control-plane-api/openapi-snapshot.json"))
	if err != nil {
		t.Fatalf("read the API schema: %v", err)
	}
	var schema apiSchema
	if err := json.Unmarshal(raw, &schema); err != nil || len(schema.Paths) == 0 {
		t.Fatalf("parse the API schema: %d paths, error %v", len(schema.Paths), err)
	}
	return schema
}

// matchOperation finds the path template that serves a request. As several
// templates can match, one that has the method is enough.
func matchOperation(paths map[string]map[string]json.RawMessage, method, path string) (string, bool) {
	closest := ""
	for template, operations := range paths {
		if !matchTemplate(template, path) {
			continue
		}
		closest = template
		if _, ok := operations[strings.ToLower(method)]; ok {
			return template, true
		}
	}
	return closest, false
}

func matchTemplate(template, path string) bool {
	want, got := strings.Split(template, "/"), strings.Split(path, "/")
	if len(want) != len(got) {
		return false
	}
	for i := range want {
		if want[i] != got[i] && (!strings.HasPrefix(want[i], "{") || got[i] == "") {
			return false
		}
	}
	return true
}

// RequiredFields returns the fields that the Control Plane API requires in the
// body of a POST request on this path, according to its OpenAPI schema.
func RequiredFields(t *testing.T, path string) []string {
	t.Helper()
	paths := controlPlanePaths(t)
	template, ok := matchOperation(paths, http.MethodPost, path)
	if !ok {
		t.Fatalf("POST %s is not served by the Control Plane API", path)
	}
	var operation struct {
		RequestBody struct {
			Content map[string]struct {
				Schema struct {
					Ref string `json:"$ref"`
				} `json:"schema"`
			} `json:"content"`
		} `json:"requestBody"`
	}
	if err := json.Unmarshal(paths[template]["post"], &operation); err != nil {
		t.Fatalf("parse the operation of %s: %v", template, err)
	}
	name := strings.TrimPrefix(operation.RequestBody.Content["application/json"].Schema.Ref, "#/components/schemas/")
	required := readSchema(t).Components.Schemas[name].Required
	if len(required) == 0 {
		t.Fatalf("no required field found for POST %s (schema %q)", template, name)
	}
	return required
}
