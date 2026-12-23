// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingenierie / Christophe ABOULICAM

package gateway

import (
	"encoding/json"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/types"
)

// TestRegressionHealthLine reads the answers that the API really gives.
func TestRegressionHealthLine(t *testing.T) {
	for answer, want := range map[string]string{
		`{"status":"online","details":{"version":"3.9"}}`:     "Gateway gw-1: HEALTHY",
		`{"status":"degraded","details":{"error":"refused"}}`: "Gateway gw-1: degraded (refused)",
		`{"status":"maintenance","details":null}`:             "Gateway gw-1: maintenance",
	} {
		var health types.GatewayHealthResponse
		if err := json.Unmarshal([]byte(answer), &health); err != nil {
			t.Fatal(err)
		}
		if got := healthLine("gw-1", &health); got != want {
			t.Errorf("healthLine(%s) = %q, want %q", answer, got, want)
		}
	}
}
