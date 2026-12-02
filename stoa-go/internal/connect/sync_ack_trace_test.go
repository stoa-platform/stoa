package connect

import (
	"context"
	"io"
	"net/http"
	"strings"
	"sync"
	"testing"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/propagation"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	"go.opentelemetry.io/otel/trace"
)

// regression test for CAB-2804: ReportSyncAck must emit a
// "stoa-connect.sync.ack" span whose trace is propagated to the Control Plane
// via a W3C traceparent header, and the span status must reflect the CP
// response (Ok on accept, Error on reject).

// captureRoundTripper is an in-memory http.RoundTripper that records the
// outgoing request headers and returns a canned status without any network I/O.
type captureRoundTripper struct {
	mu      sync.Mutex
	status  int
	headers http.Header
	path    string
}

func (c *captureRoundTripper) RoundTrip(req *http.Request) (*http.Response, error) {
	c.mu.Lock()
	c.headers = req.Header.Clone()
	c.path = req.URL.Path
	c.mu.Unlock()
	if req.Body != nil {
		_, _ = io.Copy(io.Discard, req.Body)
		_ = req.Body.Close()
	}
	return &http.Response{
		StatusCode: c.status,
		Status:     http.StatusText(c.status),
		Header:     make(http.Header),
		Body:       io.NopCloser(strings.NewReader("")),
		Request:    req,
	}, nil
}

func TestRegressionReportSyncAckTracePropagation(t *testing.T) {
	cases := []struct {
		name       string
		status     int
		wantErr    bool
		wantCode   codes.Code
		wantReason string
	}{
		{name: "accepted", status: http.StatusOK, wantErr: false, wantCode: codes.Ok, wantReason: ""},
		{name: "rejected", status: http.StatusInternalServerError, wantErr: true, wantCode: codes.Error, wantReason: "sync-ack rejected"},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			recorder := tracetest.NewSpanRecorder()
			tp := sdktrace.NewTracerProvider(
				sdktrace.WithSampler(sdktrace.AlwaysSample()),
				sdktrace.WithSpanProcessor(recorder),
			)
			t.Cleanup(func() { _ = tp.Shutdown(context.Background()) })

			fake := &captureRoundTripper{status: tc.status}
			transport := otelhttp.NewTransport(fake,
				otelhttp.WithTracerProvider(tp),
				otelhttp.WithPropagators(propagation.TraceContext{}),
			)

			client := newCPClient("http://cp.invalid", "key", transport)
			client.SetTracer(tp.Tracer("stoa-connect-test"))

			payload := SyncAckPayload{
				SyncedPolicies: []SyncedPolicyResult{
					{PolicyID: "pol-1", Status: "applied"},
					{PolicyID: "pol-2", Status: "failed", Error: "boom"},
				},
				SyncTimestamp: "2026-01-01T00:00:00Z",
			}

			err := client.ReportSyncAck(context.Background(), "gw-test", payload)
			if tc.wantErr && err == nil {
				t.Fatalf("expected error for status %d, got nil", tc.status)
			}
			if !tc.wantErr && err != nil {
				t.Fatalf("unexpected error: %v", err)
			}

			if fake.path != "/v1/internal/gateways/gw-test/sync-ack" {
				t.Errorf("unexpected request path %q", fake.path)
			}

			// Extract the propagated W3C context from the captured headers.
			traceparent := fake.headers.Get("traceparent")
			if traceparent == "" {
				t.Fatal("expected outgoing traceparent header")
			}
			remoteCtx := propagation.TraceContext{}.Extract(
				context.Background(), propagation.HeaderCarrier(fake.headers))
			remote := trace.SpanContextFromContext(remoteCtx)
			if !remote.IsValid() || !remote.IsRemote() {
				t.Fatalf("traceparent %q is not a valid W3C context", traceparent)
			}

			var ack sdktrace.ReadOnlySpan
			for _, s := range recorder.Ended() {
				if s.Name() == "stoa-connect.sync.ack" {
					ack = s
					break
				}
			}
			if ack == nil {
				t.Fatal("expected a recorded stoa-connect.sync.ack span")
			}

			if got, want := remote.TraceID(), ack.SpanContext().TraceID(); got != want {
				t.Errorf("traceparent trace ID %s does not match ack span trace ID %s", got, want)
			}

			// The propagated span must be the ack span itself or a descendant
			// of it (otelhttp's client span), never an unrelated span.
			if !isSameOrDescendant(recorder.Ended(), remote.SpanID(), ack.SpanContext().SpanID()) {
				t.Errorf("propagated span %s is not linked to ack span %s",
					remote.SpanID(), ack.SpanContext().SpanID())
			}

			st := ack.Status()
			if st.Code != tc.wantCode {
				t.Errorf("ack span status = %v, want %v", st.Code, tc.wantCode)
			}
			if tc.wantReason != "" && st.Description != tc.wantReason {
				t.Errorf("ack span status description = %q, want %q", st.Description, tc.wantReason)
			}
		})
	}
}

// isSameOrDescendant reports whether span id equals ancestor or is a
// descendant of it, walking parent links among the recorded spans.
func isSameOrDescendant(spans []sdktrace.ReadOnlySpan, id, ancestor trace.SpanID) bool {
	parents := make(map[trace.SpanID]trace.SpanID, len(spans))
	for _, s := range spans {
		parents[s.SpanContext().SpanID()] = s.Parent().SpanID()
	}
	for cur := id; cur.IsValid(); {
		if cur == ancestor {
			return true
		}
		next, ok := parents[cur]
		if !ok {
			return false
		}
		cur = next
	}
	return false
}
