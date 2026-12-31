// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package delete

import (
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/config"
)

// runDeleteContractCmd runs `stoactl delete contract <ids>` with the real client
// against a simulated control plane API.
func runDeleteContractCmd(t *testing.T, api http.HandlerFunc, ids ...string) (stdout, stderr string, err error) {
	t.Helper()
	server := httptest.NewServer(api)
	t.Cleanup(server.Close)

	t.Setenv("HOME", t.TempDir())
	t.Setenv("STOA_API_KEY", "test-token")
	cfg := &config.Config{CurrentContext: "test"}
	cfg.SetContext("test", server.URL, "acme")
	if err := cfg.Save(); err != nil {
		t.Fatalf("save config: %v", err)
	}

	read := func(stream **os.File) func() string {
		file, err := os.Create(filepath.Join(t.TempDir(), "output"))
		if err != nil {
			t.Fatalf("create output file: %v", err)
		}
		original := *stream
		*stream = file
		return func() string {
			*stream = original
			_ = file.Close()
			content, err := os.ReadFile(file.Name())
			if err != nil {
				t.Fatalf("read output file: %v", err)
			}
			return string(content)
		}
	}
	readStdout, readStderr := read(&os.Stdout), read(&os.Stderr)

	cmd := NewDeleteCmd()
	cmd.SilenceErrors, cmd.SilenceUsage = true, true
	cmd.SetArgs(append([]string{"contract"}, ids...))
	err = cmd.Execute()
	return readStdout(), readStderr(), err
}

func TestRegressionDeleteContractReportsGateways(t *testing.T) {
	const (
		deleted    = "contract \"ct1\" deleted\n"
		notChecked = "Warning: these gateways could not be checked and may still serve a contract with the same tenant and name as \"ct1\": \"edge-1\"\n"
	)
	tests := []struct {
		name       string
		status     int
		body       string
		wantStderr string
	}{
		{
			name:   "names the gateways that serve it, in a stable order",
			status: http.StatusOK,
			body:   `{"id":"ct1","gateways":{"edge-2":"served","edge-1":"served","edge-3":"not_found"}}`,
			wantStderr: "Warning: a contract with the same tenant and name as \"ct1\" is still served by: \"edge-1\", \"edge-2\". " +
				"Nothing was deleted on the gateways.\n",
		},
		{
			name:       "names the gateways that could not be read",
			status:     http.StatusOK,
			body:       `{"id":"ct1","gateways":{"edge-1":"not_checked"}}`,
			wantStderr: notChecked,
		},
		{
			name:       "treats a state it does not know as not checked",
			status:     http.StatusOK,
			body:       `{"id":"ct1","gateways":{"edge-1":"draining"}}`,
			wantStderr: notChecked,
		},
		{
			name:   "separates both kinds of gateways",
			status: http.StatusOK,
			body:   `{"id":"ct1","gateways":{"edge-1":"not_checked","edge-2":"served"}}`,
			wantStderr: "Warning: a contract with the same tenant and name as \"ct1\" is still served by: \"edge-2\". " +
				"Nothing was deleted on the gateways.\n" + notChecked,
		},
		{name: "adds nothing when no replica that answered serves it", status: http.StatusOK, body: `{"id":"ct1","gateways":{"edge-1":"not_found"}}`},
		{name: "adds nothing when no gateway is listed", status: http.StatusOK, body: `{"id":"ct1","gateways":{}}`},
		{name: "accepts an older API that answers 204 without a body", status: http.StatusNoContent},
		{
			name:       "still reports the deletion when the answer cannot be read",
			status:     http.StatusOK,
			body:       `<html>`,
			wantStderr: "Warning: contract \"ct1\" may still be served by a gateway: the answer of the API could not be read\n",
		},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			stdout, stderr, err := runDeleteContractCmd(t, func(w http.ResponseWriter, r *http.Request) {
				if r.Method != http.MethodDelete || r.URL.Path != "/v1/tenants/acme/contracts/ct1" {
					t.Errorf("request = %s %s", r.Method, r.URL.Path)
				}
				w.WriteHeader(tt.status)
				_, _ = io.WriteString(w, tt.body)
			}, "ct1")
			if err != nil {
				t.Errorf("error = %v, want nil: the contract is deleted", err)
			}
			if stdout != deleted {
				t.Errorf("stdout = %q, want %q", stdout, deleted)
			}
			if stderr != tt.wantStderr {
				t.Errorf("stderr = %q, want %q", stderr, tt.wantStderr)
			}
		})
	}
}

// Gateways know a contract as tenant:name, and the name of a deleted contract
// can no longer be looked up from its ID.
func TestRegressionDeleteContractNamesTheContract(t *testing.T) {
	bodies := map[string]string{
		"/v1/tenants/acme/contracts/ct1": `{"id":"ct1","name":"payments","gateways":{"edge-1":"not_checked","edge-2":"served"}}`,
		"/v1/tenants/acme/contracts/ct2": `{"id":"ct2","name":"","gateways":{"edge-2":"served"}}`,
	}
	_, stderr, err := runDeleteContractCmd(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.WriteString(w, bodies[r.URL.Path])
	}, "ct1", "ct2")
	if err != nil {
		t.Errorf("error = %v, want nil: both contracts are deleted", err)
	}
	want := "Warning: a contract with the same tenant and name as \"acme:payments\" (ID \"ct1\") is still served by: \"edge-2\". " +
		"Nothing was deleted on the gateways.\n" +
		"Warning: these gateways could not be checked and may still serve a contract with the same tenant and name as \"acme:payments\" (ID \"ct1\"): \"edge-1\"\n" +
		"Warning: a contract with the same tenant and name as \"ct2\" is still served by: \"edge-2\". Nothing was deleted on the gateways.\n"
	if stderr != want {
		t.Errorf("stderr = %q, want %q", stderr, want)
	}
}

func TestDeleteContractKeepsGoingAfterAFailure(t *testing.T) {
	stdout, stderr, err := runDeleteContractCmd(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/v1/tenants/acme/contracts/missing" {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		_, _ = io.WriteString(w, `{"id":"ct1","gateways":{"edge-1":"not_found"}}`)
	}, "missing", "ct1")
	if err == nil || err.Error() != "1 resource(s) failed to delete" {
		t.Errorf("error = %v, want one failure", err)
	}
	if want := "contract \"ct1\" deleted\n"; stdout != want {
		t.Errorf("stdout = %q, want %q", stdout, want)
	}
	if want := "Error: Failed to delete contract \"missing\": contract \"missing\" not found\n"; stderr != want {
		t.Errorf("stderr = %q, want %q", stderr, want)
	}
}
