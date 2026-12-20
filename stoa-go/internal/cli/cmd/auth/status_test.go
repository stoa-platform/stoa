// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package auth

import (
	"encoding/base64"
	"strings"
	"testing"
)

func runParseJWTClaimsCases(t *testing.T) {
	t.Helper()

	payloadMod4Eq3 := base64.RawURLEncoding.EncodeToString(
		[]byte(`{"sub":"u1","exp":1700000000}`),
	)
	if len(payloadMod4Eq3)%4 != 3 {
		t.Fatalf("test setup error: expected payload length mod 4 == 3, got %d", len(payloadMod4Eq3)%4)
	}

	payloadMod4Eq2 := base64.RawURLEncoding.EncodeToString(
		[]byte(`{"sub":"u2","email":"u2@example.com","name":"Test","exp":1700000100,"iat":1700000000}`),
	)
	if len(payloadMod4Eq2)%4 != 2 {
		t.Fatalf("test setup error: expected payload length mod 4 == 2, got %d", len(payloadMod4Eq2)%4)
	}

	payloadMod4Eq0 := base64.RawURLEncoding.EncodeToString(
		[]byte(`{"sub":"u3","email":"u3@example.com","name":"Ada","exp":1700000200,"iat":1700000100}`),
	)
	if len(payloadMod4Eq0)%4 != 0 {
		t.Fatalf("test setup error: expected payload length mod 4 == 0, got %d", len(payloadMod4Eq0)%4)
	}

	nonJSONPayload := base64.RawURLEncoding.EncodeToString([]byte("not-json-payload"))

	tests := []struct {
		name          string
		token         string
		wantClaims    *JWTClaims
		wantErr       bool
		wantErrSubstr string
	}{
		{
			name:          "two parts returns invalid token format",
			token:         "a.b",
			wantErr:       true,
			wantErrSubstr: "invalid token format",
		},
		{
			name:          "four parts returns invalid token format",
			token:         "a.b.c.d",
			wantErr:       true,
			wantErrSubstr: "invalid token format",
		},
		{
			name:          "empty token returns invalid token format",
			token:         "",
			wantErr:       true,
			wantErrSubstr: "invalid token format",
		},
		{
			name:  "unpadded base64url len mod 4 eq 3",
			token: "h." + payloadMod4Eq3 + ".s",
			wantClaims: &JWTClaims{
				Subject:   "u1",
				ExpiresAt: 1700000000,
			},
		},
		{
			name:  "unpadded base64url len mod 4 eq 2 with all claims",
			token: "h." + payloadMod4Eq2 + ".s",
			wantClaims: &JWTClaims{
				Subject:   "u2",
				Email:     "u2@example.com",
				Name:      "Test",
				ExpiresAt: 1700000100,
				IssuedAt:  1700000000,
			},
		},
		{
			name:  "base64url len mod 4 eq 0 without padding",
			token: "h." + payloadMod4Eq0 + ".s",
			wantClaims: &JWTClaims{
				Subject:   "u3",
				Email:     "u3@example.com",
				Name:      "Ada",
				ExpiresAt: 1700000200,
				IssuedAt:  1700000100,
			},
		},
		{
			name:    "invalid base64url len mod 4 eq 1 returns error",
			token:   "h.a.s",
			wantErr: true,
		},
		{
			name:    "valid base64url of non-JSON text returns error",
			token:   "h." + nonJSONPayload + ".s",
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := parseJWTClaims(tc.token)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("parseJWTClaims(%q) error = nil, want error", tc.token)
				}
				if tc.wantErrSubstr != "" && !strings.Contains(err.Error(), tc.wantErrSubstr) {
					t.Fatalf("parseJWTClaims(%q) error = %q, want substring %q", tc.token, err.Error(), tc.wantErrSubstr)
				}
				if got != nil {
					t.Fatalf("parseJWTClaims(%q) claims = %+v, want nil on error", tc.token, got)
				}
				return
			}

			if err != nil {
				t.Fatalf("parseJWTClaims(%q) unexpected error: %v", tc.token, err)
			}
			if got == nil {
				t.Fatalf("parseJWTClaims(%q) returned nil claims", tc.token)
			}
			if *got != *tc.wantClaims {
				t.Fatalf("parseJWTClaims(%q) = %+v, want %+v", tc.token, *got, *tc.wantClaims)
			}
		})
	}
}

func TestParseJWTClaims(t *testing.T) {
	runParseJWTClaimsCases(t)
}

func TestRegressionCAB3123ParseJWTClaims(t *testing.T) {
	runParseJWTClaimsCases(t)
}
