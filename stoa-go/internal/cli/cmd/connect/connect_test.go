package connect

import (
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

type agentTransport func(*http.Request) (*http.Response, error)

func (f agentTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestRegressionCAB3096CLIMessages(t *testing.T) {
	for _, tc := range []struct {
		name, path    string
		code          int
		body, wantErr string
		wantOut       []string
	}{
		{"sync failure", "/sync", 503, "synthetic-detail", "sync failed (503)", nil},
		{"status failure", "/health", 502, `{"status":"synthetic-detail"}`, "status failed (502)", nil},
		{"invalid health", "/health", 200, "synthetic-detail", "status returned an invalid response (200)", nil},
		{"invalid sync", "/sync", 200, "synthetic-detail", "", []string{"Sync triggered", "200"}},
		{"unexpected fields", "/sync", 200,
			`{"status":"synthetic-detail","policies_failed":{"message":"synthetic-detail"}}`,
			"", []string{"Sync triggered", "200"}},
		{"sync result", "/sync", 200,
			`{"status":"ok","policies_applied":12,"policies_removed":0,"policies_failed":3,"message":"synthetic-detail"}`,
			"", []string{"ok", "policies_applied", "12", "policies_removed", "0", "policies_failed", "3"}},
		{"agent status", "/health", 200,
			`{"status":"ok","version":"1.2.3","discovered_apis":17,"commit":["synthetic-detail"],"gateway_id":"unregistered"}`,
			"", []string{"ok", "1.2.3", "17", "unregistered"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			original := http.DefaultTransport
			defer func() { http.DefaultTransport = original }()
			http.DefaultTransport = agentTransport(func(r *http.Request) (*http.Response, error) {
				if r.URL.Path != tc.path {
					t.Errorf("unexpected path %s", r.URL.Path)
				}
				rec := httptest.NewRecorder()
				rec.WriteHeader(tc.code)
				_, _ = rec.WriteString(tc.body)
				return rec.Result(), nil
			})
			reader, writer, err := os.Pipe()
			if err != nil {
				t.Fatal(err)
			}
			defer func() { _ = reader.Close() }()
			stdout := os.Stdout
			defer func() { os.Stdout = stdout }()
			os.Stdout = writer
			run := runSync
			if tc.path == "/health" {
				run = runStatus
			}
			err = run("https://agent.test")
			_ = writer.Close()
			out, readErr := io.ReadAll(reader)
			if readErr != nil {
				t.Fatal(readErr)
			}
			var message string
			if err != nil {
				message = err.Error()
			}
			if message != tc.wantErr {
				t.Errorf("error = %q, want %q", message, tc.wantErr)
			}
			if strings.Contains(string(out), "synthetic-detail") || tc.wantErr != "" && len(out) != 0 {
				t.Errorf("unexpected stdout %q", out)
			}
			for _, want := range tc.wantOut {
				if !strings.Contains(string(out), want) {
					t.Errorf("missing %q in stdout %q", want, out)
				}
			}
		})
	}
}
