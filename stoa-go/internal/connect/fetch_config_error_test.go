package connect

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

func TestRegressionFetchConfigErrorOmitsResponseBody(t *testing.T) {
	cp := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusBadGateway)
		_, _ = io.WriteString(w, `{"detail":"body-marker-one","context":"body-marker-two"}`)
	}))
	defer cp.Close()

	recorder := tracetest.NewSpanRecorder()
	tp := sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(recorder))
	defer func() { _ = tp.Shutdown(context.Background()) }()
	var logs bytes.Buffer
	log.SetOutput(&logs)
	defer log.SetOutput(os.Stderr)

	agent := New(Config{ControlPlaneURL: cp.URL})
	agent.SetTracer(tp.Tracer("test"))
	agent.state.SetGatewayID("own")

	_, err := agent.FetchConfig(context.Background())
	if err == nil {
		t.Fatal("want an error")
	}
	agent.RunRouteSync(context.Background(), adapters.NewKongAdapter(adapters.AdapterConfig{}), "http://kong.invalid")

	var spans strings.Builder
	for _, span := range recorder.Ended() {
		fmt.Fprintln(&spans, span.Name(), span.Status(), span.Attributes(), span.Events())
	}
	for where, text := range map[string]string{"error": err.Error(), "log": logs.String(), "spans": spans.String()} {
		if strings.Contains(text, "body-marker") || strings.Contains(text, "detail") {
			t.Errorf("%s contains the response body: %s", where, text)
		}
		if !strings.Contains(text, "HTTP 502") {
			t.Errorf("%s does not give the HTTP status: %s", where, text)
		}
	}
}

func TestRegressionFetchRoutesErrorOmitsResponseBody(t *testing.T) {
	cp := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/config") { // read before the routes
			_, _ = io.WriteString(w, `{"gateway_id":"own"}`)
			return
		}
		w.WriteHeader(http.StatusBadGateway)
		_, _ = io.WriteString(w, `{"detail":"body-marker"}`)
	}))
	defer cp.Close()

	recorder := tracetest.NewSpanRecorder()
	tp := sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(recorder))
	defer func() { _ = tp.Shutdown(context.Background()) }()
	var logs bytes.Buffer
	log.SetOutput(&logs)
	defer log.SetOutput(os.Stderr)

	agent := New(Config{ControlPlaneURL: cp.URL})
	agent.SetTracer(tp.Tracer("test"))
	agent.state.SetGatewayID("own")
	_, err := agent.FetchRoutes(context.Background())
	if err == nil {
		t.Fatal("want an error")
	}
	agent.RunRouteSync(context.Background(), adapters.NewKongAdapter(adapters.AdapterConfig{}), "http://kong.invalid")

	var spans strings.Builder
	for _, span := range recorder.Ended() {
		fmt.Fprintln(&spans, span.Name(), span.Status(), span.Attributes(), span.Events())
	}
	for where, text := range map[string]string{"error": err.Error(), "log": logs.String(), "spans": spans.String()} {
		if strings.Contains(text, "body-marker") || strings.Contains(text, "detail") {
			t.Errorf("%s contains the response body: %s", where, text)
		}
		if !strings.Contains(text, "HTTP 502") {
			t.Errorf("%s does not give the HTTP status: %s", where, text)
		}
	}
}
