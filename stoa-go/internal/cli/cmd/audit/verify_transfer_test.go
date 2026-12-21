// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package audit

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func runTransfer(t *testing.T, data string, args ...string) (string, error) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "transfer.jsonl")
	if err := os.WriteFile(path, []byte(data), 0600); err != nil {
		t.Fatal(err)
	}
	var out bytes.Buffer
	cmd := NewAuditCmd()
	cmd.SetOut(&out)
	cmd.SilenceUsage, cmd.SilenceErrors = true, true
	cmd.SetArgs(append([]string{"verify-transfer", path}, args...))
	err := cmd.Execute()
	return out.String(), err
}

// Digests from control-plane-api/src/services/transfer_audit.py compute_event_hash.
// Keep the input non-canonical to exercise sorting, escaping and number formatting.
func transferVectors() []string {
	vectors := []struct {
		seq                        int
		kind, clock, payload, hash string
	}{
		{1, "deposit", "system", `{"size_bytes": 42, "meta": {"\u00e9": "<&>\ud83d\ude00\n\u2028\u2029\\u2028\u0001", "a": [true, null, 1.0, 1e-05, 0.0001, -0.0, 1000000000000000.0, 1e+16, 9007199254740993]}}`,
			"486adc2191fabc9be8eefdf6be0bd88a767195614f450f6cc1b5034436166775"},
		{2, "scan", "ntp", `{"scanner": "antivirus"}`,
			"c3331ca2d880b532fdfc3ae8a4136d285ab8f33654eaaaeb0737ca6525ded9f9"},
		{3, "verdict", "system", `{"scope": "complete", "size_bytes": 42}`,
			"d4675715df6c32847117d0cd3d4a79701a6bea889087ef007cb7543dcd14e1ea"},
		{4, "quarantine", "system", `{"reason": "review"}`,
			"5bf697c7851fcb3d7c802969c16d01c57d4ef186cfaad997f4ebe90f9811e677"},
		{5, "approval", "system", `{"approver": "alice"}`,
			"73166a4067df42c454d50db8be3b47f3ed47eedd48294c1ae6e31ef04989a3ad"},
		{6, "release", "system", `{"mode": "pull"}`,
			"a25c8d02c297b0c5de76e589686759fc5e589e40121f069452792c1b49fb61c5"},
		{1, "verdict", "system", `{"scope": "partial", "size_bytes": 2147483649}`,
			"48aea42e5fcfb2f9aff906313cfb0bef1f08311d6526bb850bf632606144fd1f"},
		{1, "deposit", "system", `{"size_bytes": 0}`,
			"25e1984109273955121bede08ad23b27f1c792de0644b7147960358edd20c2ac"},
		{1, "scan", "system", `{"scanner": "test"}`,
			"615d339069667dddbef36a9db723be6080bf4f0ba20467d479dd23f136210d71"},
	}
	genesis := fmt.Sprintf("%q", strings.Repeat("0", 64))
	prev := genesis
	var rows []string
	for i, v := range vectors {
		if i >= 6 {
			prev = []string{genesis, "null", `""`}[i-6]
		}
		rows = append(rows, fmt.Sprintf(`{"seq":%d,"transfer_id":"tx","event_type":%q,"file_sha256":%q,"timestamp_utc":"2026-12-19T09:30:00.123456+00:00","clock_source":%q,"payload":%s,"prev_hash":%s,"event_hash":%q}`, v.seq, v.kind, strings.Repeat("a", 64), v.clock, v.payload, prev, v.hash))
		prev = fmt.Sprintf("%q", v.hash)
	}
	return rows
}

func TestRegressionCAB3278VerifyTransferChain(t *testing.T) {
	rows := transferVectors()
	chain := strings.Join(rows[:6], "\r\n")
	out, err := runTransfer(t, chain, "-o", "json")
	const want = `{"valid":true,"event_count":6,"transfer_id":"tx","head_hash":"a25c8d02c297b0c5de76e589686759fc5e589e40121f069452792c1b49fb61c5","clock_sources":["system","ntp"],"errors":[]}`
	if err != nil || strings.TrimSpace(out) != want {
		t.Fatalf("got %s, %v", out, err)
	}
	for _, data := range []string{chain, rows[6], rows[7], rows[8]} {
		if out, err := runTransfer(t, data); err != nil || !strings.Contains(out, "head_hash") {
			t.Fatalf("got %s, %v", out, err)
		}
	}
}

func TestVerifyTransferInvalid(t *testing.T) {
	r := transferVectors()
	second := r[0] + "\n\n"
	for _, tc := range []struct{ name, data, cause string }{
		{"empty", "", "no events"},
		{"blank", " \n", "no events"},
		{"too long", strings.Repeat("x", 10<<20) + "x", "line 1"},
		{"invalid JSON", r[0] + " {}", "line 1"},
		{"bad UTF-8", "\xff", "UTF-8"},
		{"lone surrogate", strings.Replace(r[0], `\ud83d\ude00`, `\ud83d`, 1), "UTF-8"},
		{"nonfinite", strings.Replace(r[0], "1e-05", "1e9999", 1), "non-finite"},
		{"oversize integer", strings.Replace(r[0], "42", strings.Repeat("1", 4301), 1), "4300"},
		{"missing field", strings.Replace(r[0], `"seq":1,`, "", 1), "seq"},
		{"extra field", strings.Replace(r[0], "{", `{"extra":1,`, 1), "unexpected"},
		{"hash", strings.Replace(r[0], "486adc", "086adc", 1), "event_hash"},
		{"changed metadata", strings.Replace(r[0], "9007199254740993", "9007199254740992", 1), "event_hash"},
		{"genesis", strings.Replace(r[0], strings.Repeat("0", 64), strings.Repeat("1", 64), 1), "prev_hash"},
		{"gap", second + r[2], "line 3: expected seq 2"},
		{"start", r[1], "expected seq 1"},
		{"link", second + strings.Replace(r[1], "486adc", "086adc", 1), "prev_hash"},
		{"transfer", second + strings.Replace(r[1], "tx", "ty", 1), "transfer_id"},
		{"file", second + strings.Replace(r[1], "aaaa", "bbbb", 1), "file_sha256"},
		{"digest", strings.Replace(r[0], "aaaa", "AAAA", 1), "file_sha256"},
		{"clock", strings.Replace(r[0], "system", " ", 1), "clock_source"},
		{"date", strings.Replace(r[0], "12-19", "02-30", 1), "timestamp_utc"},
		{"offset", strings.Replace(r[0], "+00:00", "+01:00", 1), "timestamp_utc"},
		{"size", strings.Replace(r[0], "42", "42.0", 1), "size_bytes"},
		{"partial boundary", strings.Replace(r[6], "2147483649", "2147483648", 1), "2 GiB"},
		{"partial small", strings.Replace(r[6], "2147483649", "1", 1), "2 GiB"},
		{"scope", strings.Replace(r[6], "partial", "other", 1), "scope"},
		{"scanner", strings.Replace(r[8], "test", " ", 1), "scanner"},
		{"reason", strings.Join(r[:3], "\n") + "\n" + strings.Replace(r[3], "review", "", 1), "reason"},
		{"approver", strings.Join(r[:4], "\n") + "\n" + strings.Replace(r[4], "alice", " ", 1), "approver"},
		{"mode", strings.Join(r[:5], "\n") + "\n" + strings.Replace(r[5], "pull", "push", 1), "mode"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out, err := runTransfer(t, tc.data, "--output", "json")
			var result struct {
				Valid  bool
				Errors []string
			}
			if err == nil || !strings.Contains(err.Error(), tc.cause) || json.Unmarshal([]byte(out), &result) != nil || result.Valid || len(result.Errors) != 1 || result.Errors[0] != err.Error() {
				t.Fatalf("got %s, %v", out, err)
			}
		})
	}
}
