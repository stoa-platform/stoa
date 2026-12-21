// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package audit

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"math"
	"math/big"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/spf13/cobra"
)

type transferReport struct {
	Valid        bool     `json:"valid"`
	EventCount   int      `json:"event_count"`
	TransferID   string   `json:"transfer_id"`
	HeadHash     string   `json:"head_hash"`
	ClockSources []string `json:"clock_sources"`
	Errors       []string `json:"errors"`
}

func newVerifyTransferCmd() *cobra.Command {
	var format string
	cmd := &cobra.Command{
		Use:   "verify-transfer <file.jsonl>",
		Short: "Verify a transfer audit chain offline",
		Long:  "Verify a JSONL transfer journal offline. Compare the reported head hash with an independently saved value to detect truncation or a rewritten chain.",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			if format != "text" && format != "json" {
				return errors.New("output must be text or json")
			}
			report := transferReport{ClockSources: []string{}, Errors: []string{}}
			err := report.verify(args[0])
			report.Valid = err == nil
			if err != nil {
				report.Errors = append(report.Errors, err.Error())
				report.HeadHash = ""
				report.ClockSources = []string{}
			}
			if format == "json" {
				if writeErr := json.NewEncoder(cmd.OutOrStdout()).Encode(report); writeErr != nil {
					return writeErr
				}
			} else if err == nil {
				_, err = fmt.Fprintf(cmd.OutOrStdout(), "valid: transfer_id=%q event_count=%d head_hash=%s clock_sources=%q\n",
					report.TransferID, report.EventCount, report.HeadHash, report.ClockSources)
			}
			return err
		},
	}
	cmd.Flags().StringVarP(&format, "output", "o", "text", "Output format: text, json")
	return cmd
}

func (r *transferReport) verify(path string) error {
	file, err := os.Open(path)
	if err != nil {
		return err
	}
	defer func() { _ = file.Close() }()
	scanner := bufio.NewScanner(file)
	scanner.Buffer(nil, 10<<20)
	seen := map[string]bool{}
	var fileHash string
	line := 0
	for scanner.Scan() {
		line++
		data := scanner.Bytes()
		if len(bytes.TrimSpace(data)) == 0 {
			continue
		}
		r.EventCount++
		var event map[string]any
		dec := json.NewDecoder(bytes.NewReader(data))
		dec.UseNumber()
		if !utf8.Valid(data) || !json.Valid(data) || !pairedSurrogates(data) || dec.Decode(&event) != nil || event == nil {
			return fmt.Errorf("line %d: expected one UTF-8 JSON object", line)
		}
		if _, err := normalizeNumbers(event); err != nil {
			return fmt.Errorf("line %d: %w", line, err)
		}
		if err := r.checkEvent(event, fileHash); err != nil {
			return fmt.Errorf("line %d: %w", line, err)
		}
		r.TransferID = event["transfer_id"].(string)
		fileHash = event["file_sha256"].(string)
		r.HeadHash = event["event_hash"].(string)
		source := event["clock_source"].(string)
		if !seen[source] {
			seen[source] = true
			r.ClockSources = append(r.ClockSources, source)
		}
	}
	if err := scanner.Err(); err != nil {
		return fmt.Errorf("line %d (10 MiB limit): %w", line+1, err)
	}
	if r.EventCount == 0 {
		return errors.New("line 1: chain contains no events")
	}
	return nil
}

// encoding/json silently replaces isolated UTF-16 surrogates with U+FFFD.
// Reject them before decoding so they cannot alias a different hashed string.
// Consume escaped backslashes and pairs before looking for a single surrogate.
var surrogateEscape = regexp.MustCompile(`\\\\|\\u[dD][89aAbB]..\\u[dD][c-fC-F]..|\\u[dD][89a-fA-F]..`)

func pairedSurrogates(data []byte) bool {
	for {
		match := surrogateEscape.FindIndex(data)
		if match == nil {
			return true
		}
		if match[1]-match[0] == 6 {
			return false
		}
		data = data[match[1]:]
	}
}

var transferDigest = regexp.MustCompile(`^[a-f0-9]{64}$`)

func nonBlank(value any) bool {
	s, _ := value.(string)
	return strings.TrimFunc(s, func(r rune) bool {
		return unicode.IsSpace(r) || (r >= 0x1c && r <= 0x1f) // Python str.strip
	}) != ""
}

func (r *transferReport) checkEvent(e map[string]any, fileHash string) error {
	fields := [...]string{"seq", "transfer_id", "event_type", "file_sha256", "timestamp_utc", "clock_source", "payload", "prev_hash", "event_hash"}
	for _, key := range fields {
		if _, ok := e[key]; !ok {
			return fmt.Errorf("missing field %s", key)
		}
	}
	if len(e) != len(fields) {
		return errors.New("unexpected event field")
	}
	if e["seq"] != json.Number(strconv.Itoa(r.EventCount)) {
		return fmt.Errorf("expected seq %d", r.EventCount)
	}
	if !nonBlank(e["transfer_id"]) {
		return errors.New("transfer_id must be a non-empty string")
	}
	if r.EventCount > 1 && e["transfer_id"] != r.TransferID {
		return errors.New("transfer_id differs from first event")
	}
	digest, _ := e["file_sha256"].(string)
	if !transferDigest.MatchString(digest) {
		return errors.New("file_sha256 must be 64 lowercase hexadecimal characters")
	}
	if r.EventCount > 1 && digest != fileHash {
		return errors.New("file_sha256 differs from first event")
	}
	if !nonBlank(e["clock_source"]) {
		return errors.New("clock_source must be a non-empty string")
	}
	stamp, _ := e["timestamp_utc"].(string)
	if !utcTimestamp(stamp) {
		return errors.New("timestamp_utc must be an ISO-8601 timestamp in UTC")
	}
	prev := e["prev_hash"]
	if r.EventCount == 1 {
		// Python journals use 64 zeros. Also accept null and "" without rewriting the hashed field.
		if prev != nil && prev != "" && prev != strings.Repeat("0", 64) {
			return errors.New("first prev_hash must be 64 zeros, null or empty")
		}
	} else if prev != r.HeadHash {
		return errors.New("prev_hash differs from previous event_hash")
	}
	payload, ok := e["payload"].(map[string]any)
	if !ok {
		return errors.New("payload must be a JSON object")
	}
	kind, _ := e["event_type"].(string)
	if err := checkPayload(kind, payload); err != nil {
		return err
	}
	stored, _ := e["event_hash"].(string)
	if !transferDigest.MatchString(stored) {
		return errors.New("event_hash must be 64 lowercase hexadecimal characters")
	}
	computed, err := computeEventHash(e)
	if err != nil {
		return err
	}
	if stored != computed {
		return errors.New("event_hash does not match canonical event")
	}
	return nil
}

// Accept ISO basic and extended calendar dates and times, with an explicit
// zero offset. Only normalize for validation, preserving the original hash input.
var isoUTC = regexp.MustCompile(`^(\d{4}-\d{2}-\d{2}|\d{8})[Tt ]` +
	`(\d{2}(?::\d{2}(?::\d{2})?|\d{2}(?:\d{2})?)?)(?:[.,]\d+)?` +
	`(?:Z|[+-]00(?::00(?::00)?|00(?:00)?)?)$`)

func utcTimestamp(s string) bool {
	parts := isoUTC.FindStringSubmatch(s)
	if parts == nil {
		return false
	}
	date := strings.ReplaceAll(parts[1], "-", "")
	clock := strings.ReplaceAll(parts[2], ":", "")
	instant, err := time.Parse("20060102150405", date+clock+"000000"[len(clock):])
	return err == nil && instant.Year() > 0
}

func checkPayload(kind string, p map[string]any) error {
	switch kind {
	case "deposit", "verdict":
		n, _ := p["size_bytes"].(json.Number)
		size, ok := new(big.Int).SetString(n.String(), 10)
		if !ok || size.Sign() < 0 {
			return errors.New("size_bytes must be a non-negative integer")
		}
		if kind == "deposit" || p["scope"] == "complete" {
			return nil
		}
		if p["scope"] != "partial" {
			return errors.New("verdict scope must be complete or partial")
		}
		if size.Cmp(big.NewInt(2<<30)) <= 0 {
			return errors.New("partial verdict requires size_bytes larger than 2 GiB")
		}
	case "scan", "quarantine", "approval":
		key := map[string]string{"scan": "scanner", "quarantine": "reason", "approval": "approver"}[kind]
		if !nonBlank(p[key]) {
			return fmt.Errorf("%s must be a non-empty string", key)
		}
	case "release":
		if p["mode"] != "pull" {
			return errors.New("release mode must be pull")
		}
	default:
		return errors.New("unsupported event_type")
	}
	return nil
}

// Python json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)
// leaves line separators literal. Match escaped backslashes first so a literal
// backslash followed by u2028 or u2029 stays intact.
var pythonSeparators = strings.NewReplacer(`\\`, `\\`, `\u2028`, "\u2028", `\u2029`, "\u2029")

// computeEventHash takes a decoded event with normalized JSON numbers.
func computeEventHash(event map[string]any) (string, error) {
	body := maps.Clone(event)
	delete(body, "event_hash")

	var buf bytes.Buffer
	enc := json.NewEncoder(&buf) // sorts string keys recursively
	enc.SetEscapeHTML(false)
	if err := enc.Encode(body); err != nil {
		return "", err
	}
	canonical := pythonSeparators.Replace(strings.TrimSuffix(buf.String(), "\n"))
	return fmt.Sprintf("%x", sha256.Sum256([]byte(canonical))), nil
}

// UseNumber preserves large integers. Python distinguishes floats (including
// signed zero) and uses scientific notation outside [1e-4, 1e16).
func normalizeNumbers(value any) (any, error) {
	switch v := value.(type) {
	case map[string]any:
		for k, item := range v {
			n, err := normalizeNumbers(item)
			if err != nil {
				return nil, err
			}
			v[k] = n
		}
	case []any:
		for i, item := range v {
			n, err := normalizeNumbers(item)
			if err != nil {
				return nil, err
			}
			v[i] = n
		}
	case json.Number:
		if v == "-0" {
			return json.Number("0"), nil
		}
		if !strings.ContainsAny(v.String(), ".eE") {
			// Match Python’s default digit limit before any big.Int conversion.
			if len(strings.TrimPrefix(v.String(), "-")) > 4300 {
				return nil, errors.New("JSON integer exceeds 4300 digits")
			}
			return v, nil
		}
		f, err := v.Float64()
		if err != nil {
			return nil, errors.New("invalid or non-finite JSON number")
		}
		if a := math.Abs(f); a >= 1e16 || a != 0 && a < 1e-4 {
			return json.Number(strconv.FormatFloat(f, 'e', -1, 64)), nil
		}
		s := strconv.FormatFloat(f, 'f', -1, 64)
		if !strings.Contains(s, ".") {
			s += ".0"
		}
		return json.Number(s), nil
	}
	return value, nil
}
