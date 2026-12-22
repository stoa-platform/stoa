// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

package xds

import (
	"strings"
	"testing"

	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	"github.com/prometheus/client_golang/prometheus"
	"google.golang.org/protobuf/proto"
)

func TestRegressionCAB1977TracingMetrics(t *testing.T) {
	check := func(enabled, percent float64) {
		t.Helper()
		families, err := prometheus.DefaultGatherer.Gather()
		if err != nil {
			t.Fatal(err)
		}
		want := map[string]float64{
			"stoa_xds_tracing_enabled":        enabled,
			"stoa_xds_tracing_sample_percent": percent,
		}
		for _, f := range families {
			name := f.GetName()
			value, ok := want[name]
			if !ok {
				continue
			}
			if len(f.Metric) != 1 || len(f.Metric[0].Label) != 0 || f.Metric[0].Gauge == nil {
				t.Fatalf("expected one unlabelled gauge for %s, got %v", name, f.Metric)
			}
			if got := f.Metric[0].Gauge.GetValue(); got != value {
				t.Errorf("%s = %v, want %v", name, got, value)
			}
			delete(want, name)
		}
		if len(want) != 0 {
			t.Fatalf("missing tracing metrics: %v", want)
		}
	}

	c := config()
	c.TracingAddress = "otel:4317"
	for _, percent := range []float64{100, 0} {
		c.TracingSamplePercent = &percent
		tracingSnapshot(t, c)
		check(1, percent)
	}
	c.TracingSamplePercent = nil
	tracingSnapshot(t, c)
	check(1, 100)
	c.TracingSamplePercent = new(12.5)
	tracingSnapshot(t, c)
	check(1, 12.5)

	for _, invalid := range []struct {
		address string
		percent float64
	}{
		{"otel:0", 25},
		{"", 101},
	} {
		bad := c
		bad.TracingAddress, bad.TracingSamplePercent = invalid.address, &invalid.percent
		if _, err := BuildSnapshot(bad, routes()); err == nil {
			t.Fatalf("expected invalid tracing config to be rejected: %+v", invalid)
		}
		check(1, 12.5)
	}

	c.TracingAddress = ""
	tracingSnapshot(t, c)
	check(0, 0)
}

func TestRegressionCAB1977XDSTracingEnvironmentTag(t *testing.T) {
	c := config()
	c.TracingAddress = "otel:4317"
	baseline, untagged := tracingSnapshot(t, c)
	// Captured before adding TracingEnvironment (99245befd).
	const historical = "8f4b8e342ebe232eab04aa33abac1b0d"
	if v := baseline.GetVersion(resource.ListenerType); v != historical {
		t.Fatalf("empty environment changed snapshot version to %s", v)
	}
	if untagged.Tracing == nil || len(untagged.Tracing.CustomTags) != 0 {
		t.Fatalf("unexpected tracing without environment: %v", untagged.Tracing)
	}

	for _, env := range []string{"production", strings.Repeat("é", 64)} {
		c.TracingEnvironment = env
		s, manager := tracingSnapshot(t, c)
		tags := manager.GetTracing().GetCustomTags()
		if len(tags) != 1 || tags[0].GetTag() != "deployment.environment" || tags[0].GetLiteral().GetValue() != env {
			t.Errorf("expected literal deployment.environment %q, got %v", env, tags)
			continue
		}
		if s.GetVersion(resource.ListenerType) == historical {
			t.Error("environment did not change snapshot version")
		}
		manager.Tracing.CustomTags = nil
		if !proto.Equal(manager, untagged) {
			t.Error("environment changed more than the tracing tag")
		}
	}

	c.TracingAddress = ""
	c.TracingEnvironment = "ignored"
	normalized, err := normalizeTracing(c)
	if err != nil || normalized.TracingEnvironment != "" {
		t.Errorf("disabled tracing kept environment %q (error %v)", normalized.TracingEnvironment, err)
	}
	_, disabled := tracingSnapshot(t, c)
	if disabled.Tracing != nil {
		t.Errorf("unexpected tracing without address: %v", disabled.Tracing)
	}

	for _, addr := range []string{"otel:4317", ""} {
		c.TracingAddress = addr
		for _, env := range []string{strings.Repeat("a", 65), "a\x00b", "a\nb", "a\x7fb", "a\u0085b", "a\xffb"} {
			c.TracingEnvironment = env
			if _, err := normalizeTracing(c); err == nil || !strings.Contains(err.Error(), "TracingEnvironment") {
				t.Errorf("address %q, environment %q: expected TracingEnvironment error, got %v", addr, env, err)
			}
		}
	}
}
