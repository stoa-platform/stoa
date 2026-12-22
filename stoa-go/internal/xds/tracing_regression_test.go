// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

package xds

import (
	"strings"
	"testing"

	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	"google.golang.org/protobuf/proto"
)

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
