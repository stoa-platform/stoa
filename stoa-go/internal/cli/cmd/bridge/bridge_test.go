// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package bridge

import (
	"errors"
	"fmt"
	"io"
	"os"
	"slices"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/types"
)

func TestRegressionBridgeApplyPartialRegistrationFailure(t *testing.T) {
	names := []string{"tool-a", "tool-b", "tool-c"}
	var tools []types.Resource
	for _, name := range names {
		tools = append(tools, types.Resource{Metadata: types.Metadata{Name: name}, Spec: types.ToolSpec{}})
	}

	for _, tc := range []struct {
		name     string
		failures map[string]error
	}{
		{"all_success", nil},
		{"partial_failure", map[string]error{"tool-b": errors.New("denied")}},
		{"all_failure", map[string]error{
			"tool-a": errors.New("invalid"),
			"tool-b": errors.New("denied"),
			"tool-c": errors.New("timeout"),
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var wantOut, wantErr string
			for _, name := range names {
				if err := tc.failures[name]; err != nil {
					wantErr += fmt.Sprintf("Error: Failed to register tool %q: %v\n", name, err)
				} else {
					wantOut += "  + " + name + "\n"
				}
			}
			failed := len(tc.failures)
			summary := fmt.Sprintf(`MCP server "demo": %d tools registered, %d failed`, len(names)-failed, failed)
			if failed == 0 {
				wantOut += summary + "\n"
			}
			checkStream(t, &os.Stdout, wantOut)
			checkStream(t, &os.Stderr, wantErr)

			var calls []string
			err := registerBridgeTools("server-id", "demo", tools, func(_ string, name string, _ types.ToolSpec) error {
				calls = append(calls, name)
				return tc.failures[name]
			})
			if !slices.Equal(calls, names) {
				t.Errorf("registration attempts = %v, want %v", calls, names)
			}
			if failed == 0 && err != nil {
				t.Errorf("unexpected error: %v", err)
			} else if failed > 0 && (err == nil || err.Error() != summary) {
				t.Errorf("error = %v, want %q", err, summary)
			}
		})
	}
}

func checkStream(t *testing.T, stream **os.File, want string) {
	t.Helper()
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	original := *stream
	*stream = w
	t.Cleanup(func() {
		*stream = original
		_ = w.Close()
		defer func() { _ = r.Close() }()
		got, err := io.ReadAll(r)
		if err != nil {
			t.Fatal(err)
		}
		if string(got) != want {
			t.Errorf("%s = %q, want %q", original.Name(), got, want)
		}
	})
}
