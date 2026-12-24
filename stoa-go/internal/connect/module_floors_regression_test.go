package connect

import (
	"fmt"
	"os"
	"regexp"
	"slices"
	"testing"
)

// TestRegressionModuleSecurityFloors keeps go.mod on releases where the
// vulnerabilities that govulncheck found reachable from this module are fixed.
func TestRegressionModuleSecurityFloors(t *testing.T) {
	goMod, err := os.ReadFile("../../go.mod")
	if err != nil {
		t.Fatalf("read go.mod: %v", err)
	}

	for _, tc := range []struct {
		name    string
		pattern string
		floor   []int
	}{
		// GO-2026-7051 and GO-2026-7052 are fixed in net/http by Go 1.26.12.
		{"go", `(?m)^go (\S+)`, []int{1, 26, 12}},
		// The same two are fixed in golang.org/x/net by v0.64.0.
		{"golang.org/x/net", `(?m)^(?:require |\t)golang\.org/x/net v(\S+)`, []int{0, 64, 0}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			match := regexp.MustCompile(tc.pattern).FindSubmatch(goMod)
			if match == nil {
				t.Fatalf("%s not found in go.mod", tc.name)
			}
			got := make([]int, 3)
			if _, err := fmt.Sscanf(string(match[1]), "%d.%d.%d", &got[0], &got[1], &got[2]); err != nil {
				t.Fatalf("parse %s version %q: %v", tc.name, match[1], err)
			}
			if slices.Compare(got, tc.floor) < 0 {
				t.Errorf("%s %s is below the patched release %v", tc.name, match[1], tc.floor)
			}
		})
	}
}
