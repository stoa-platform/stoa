// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package audit

import (
	"testing"
	"time"
)

func TestParseSince(t *testing.T) {
	tests := []struct {
		input   string
		wantErr bool
	}{
		{"7d", false},
		{"30d", false},
		{"24h", false},
		{"60m", false},
		{"2026-01-01", false},
		{"2026-01-01T10:00:00", false},
		{"", false},
		{"invalid", true},
		{"7x", true},
	}

	for _, tt := range tests {
		t.Run(tt.input, func(t *testing.T) {
			got, err := parseSince(tt.input)
			if (err != nil) != tt.wantErr {
				t.Errorf("parseSince(%q) error = %v, wantErr %v", tt.input, err, tt.wantErr)
				return
			}
			if !tt.wantErr && tt.input != "" {
				// Verify the result is a valid RFC3339 timestamp
				if _, err := time.Parse(time.RFC3339, got); err != nil {
					t.Errorf("parseSince(%q) = %q, not valid RFC3339: %v", tt.input, got, err)
				}
			}
		})
	}
}

func TestParseSinceRelativeDuration(t *testing.T) {
	got, err := parseSince("7d")
	if err != nil {
		t.Fatalf("parseSince(7d) error: %v", err)
	}

	parsed, err := time.Parse(time.RFC3339, got)
	if err != nil {
		t.Fatalf("invalid RFC3339: %v", err)
	}

	diff := time.Since(parsed)
	// Should be approximately 7 days ago (with some tolerance)
	if diff < 6*24*time.Hour || diff > 8*24*time.Hour {
		t.Errorf("parseSince(7d) = %v, expected ~7 days ago", parsed)
	}
}

func TestRegressionCAB3162AuditSinceDurationOverflow(t *testing.T) {
	for _, input := range []string{
		"106752d", "2562048h", "153722868m", "99999999999999999999d",
		"-7d", "-1h", "7x", "invalid",
	} {
		if got, err := parseSince(input); err == nil {
			t.Errorf("parseSince(%q) = %q, want error", input, got)
		}
	}

	for _, tt := range []struct {
		input string
		ago   time.Duration
	}{
		{"106751d", 106751 * 24 * time.Hour},
		{"2562047h", 2562047 * time.Hour},
		{"153722867m", 153722867 * time.Minute},
		{"7d", 7 * 24 * time.Hour},
		{"24h", 24 * time.Hour},
		{"30m", 30 * time.Minute},
		{"60m", time.Hour},
		{"0d", 0},
	} {
		t.Run(tt.input, func(t *testing.T) {
			// RFC3339 output drops fractional seconds.
			earliest := time.Now().UTC().Add(-tt.ago).Truncate(time.Second)
			got, err := parseSince(tt.input)
			latest := time.Now().UTC().Add(-tt.ago)
			if err != nil {
				t.Fatal(err)
			}
			start, err := time.Parse(time.RFC3339, got)
			if err != nil {
				t.Fatal(err)
			}
			if start.Before(earliest) || start.After(latest) {
				t.Errorf("parseSince(%q) = %v, want between %v and %v", tt.input, start, earliest, latest)
			}
		})
	}

	for input, want := range map[string]string{
		"":                     "",
		"2026-01-01":           "2026-01-01T00:00:00Z",
		"2026-01-01T10:00:00Z": "2026-01-01T10:00:00Z",
		"2026-01-01T10:00:00":  "2026-01-01T10:00:00Z",
	} {
		if got, err := parseSince(input); err != nil || got != want {
			t.Errorf("parseSince(%q) = %q, %v, want %q, nil", input, got, err, want)
		}
	}
}
