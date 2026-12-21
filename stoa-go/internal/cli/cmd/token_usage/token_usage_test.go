// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package token_usage

import (
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/client"
)

func TestRegressionCAB3184TokenUsageTimeRangeEncoding(t *testing.T) {
	endpoints := []struct {
		name, path string
		call       func(*client.Client, string) error
	}{
		{"getTokenUsage", "/v1/usage/tokens", func(c *client.Client, value string) error {
			_, err := getTokenUsage(c, value)
			return err
		}},
		{"getTokenCompare", "/v1/usage/tokens/compare", func(c *client.Client, value string) error {
			_, err := getTokenCompare(c, value)
			return err
		}},
	}
	ranges := []struct{ value, rawQuery string }{
		{"24h", "time_range=24h"},
		{"7d", "time_range=7d"},
		{"24h&extra=a+b#fin", "time_range=24h%26extra%3Da%2Bb%23fin"},
	}

	for _, endpoint := range endpoints {
		for _, tc := range ranges {
			t.Run(endpoint.name+"/"+tc.value, func(t *testing.T) {
				requests := make(chan *http.Request, 1)
				srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
					select {
					case requests <- r.Clone(r.Context()):
					default:
						t.Error("received more than one request")
					}
					w.Header().Set("Content-Type", "application/json")
					_, _ = w.Write([]byte("{}"))
				}))
				defer srv.Close()

				c := client.NewWithConfig(srv.URL, "", "")
				if err := endpoint.call(c, tc.value); err != nil {
					t.Fatal(err)
				}
				if len(requests) != 1 {
					t.Fatal("expected one request")
				}
				r := <-requests
				if r.Method != http.MethodGet || r.URL.Path != endpoint.path {
					t.Errorf("got %s %s, want GET %s", r.Method, r.URL.Path, endpoint.path)
				}
				if r.URL.RawQuery != tc.rawQuery {
					t.Errorf("RawQuery = %q, want %q", r.URL.RawQuery, tc.rawQuery)
				}
				query := r.URL.Query()
				values := query["time_range"]
				if len(query) != 1 || len(values) != 1 || values[0] != tc.value {
					t.Errorf("query = %v, want only time_range=%q", query, tc.value)
				}
				if _, ok := query["extra"]; ok {
					t.Error("unexpected extra parameter")
				}
			})
		}
	}

	t.Run("default_range", func(t *testing.T) {
		if got := NewTokenUsageCmd().Flags().Lookup("range").DefValue; got != "24h" {
			t.Errorf("--range default = %q, want 24h", got)
		}
	})
}

func TestFormatTokens(t *testing.T) {
	tests := []struct {
		name string
		in   int64
		want string
	}{
		{name: "zero", in: 0, want: "0"},
		{name: "below_1k", in: 999, want: "999"},
		{name: "exact_1k", in: 1_000, want: "1.0K"},
		{name: "max_k_before_rounding_up", in: 999_949, want: "999.9K"},
		{name: "first_m_rounding_boundary", in: 999_950, want: "1.0M"},
		{name: "just_below_1m", in: 999_999, want: "1.0M"},
		{name: "exact_1m", in: 1_000_000, want: "1.0M"},
		{name: "multiple_m", in: 2_500_000, want: "2.5M"},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			if got := formatTokens(tc.in); got != tc.want {
				t.Errorf("formatTokens(%d) = %q, want %q", tc.in, got, tc.want)
			}
		})
	}
}

func TestRegressionCAB3120TokenUsageStableOrderAndRounding(t *testing.T) {
	t.Run("k_to_m_rounding_boundary", func(t *testing.T) {
		if got := formatTokens(999_949); got != "999.9K" {
			t.Fatalf("formatTokens(999949) = %q, want %q", got, "999.9K")
		}
		if got := formatTokens(999_950); got != "1.0M" {
			t.Fatalf("formatTokens(999950) = %q, want %q", got, "1.0M")
		}
		if got := formatTokens(999_999); got != "1.0M" {
			t.Fatalf("formatTokens(999999) = %q, want %q", got, "1.0M")
		}
	})

	t.Run("usage_rows_stable_tie_order", func(t *testing.T) {
		usage := &TokenUsageResponse{
			TotalTokens: 25,
			ByTool: map[string]int64{
				"b": 10,
				"a": 10,
				"c": 5,
			},
		}
		wantNames := []string{"a", "b", "c"}
		wantPcts := []string{"40.0%", "40.0%", "20.0%"}

		for i := 0; i < 50; i++ {
			rows := usageRows(usage)
			if len(rows) != 3 {
				t.Fatalf("iteration %d: got %d rows, want 3", i, len(rows))
			}
			gotNames := []string{rows[0][0], rows[1][0], rows[2][0]}
			gotPcts := []string{rows[0][2], rows[1][2], rows[2][2]}
			if !reflect.DeepEqual(gotNames, wantNames) {
				t.Fatalf("iteration %d: tool order = %v, want %v", i, gotNames, wantNames)
			}
			if !reflect.DeepEqual(gotPcts, wantPcts) {
				t.Fatalf("iteration %d: percentages = %v, want %v", i, gotPcts, wantPcts)
			}
		}
	})

	t.Run("usage_rows_zero_total", func(t *testing.T) {
		usage := &TokenUsageResponse{
			TotalTokens: 0,
			ByTool: map[string]int64{
				"tool-b": 0,
				"tool-a": 0,
			},
		}
		rows := usageRows(usage)
		if len(rows) != 2 {
			t.Fatalf("got %d rows, want 2", len(rows))
		}
		for _, row := range rows {
			if row[2] != "0.0%" {
				t.Errorf("row %v: percentage = %q, want %q", row, row[2], "0.0%")
			}
		}
	})

	t.Run("compare_rows_stable_tie_order_and_reduction_passthrough", func(t *testing.T) {
		comp := &TokenCompareResponse{
			ByTool: map[string]ToolComparison{
				"zeta": {
					Before:       2_000,
					After:        1_000,
					Saved:        1_000,
					ReductionPct: "50.0% (custom)",
				},
				"alpha": {
					Before:       1_500,
					After:        500,
					Saved:        1_000,
					ReductionPct: "66.7%",
				},
			},
		}

		want := [][]string{
			{"alpha", "1.5K", "500", "1.0K", "66.7%"},
			{"zeta", "2.0K", "1.0K", "1.0K", "50.0% (custom)"},
		}

		for i := 0; i < 50; i++ {
			got := compareRows(comp)
			if !reflect.DeepEqual(got, want) {
				t.Fatalf("iteration %d: compareRows = %v, want %v", i, got, want)
			}
		}
	})
}
