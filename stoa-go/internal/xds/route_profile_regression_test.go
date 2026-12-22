// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

package xds

import (
	"bytes"
	"context"
	"errors"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"

	listener "github.com/envoyproxy/go-control-plane/envoy/config/listener/v3"
	route "github.com/envoyproxy/go-control-plane/envoy/config/route/v3"
	auth "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/ext_authz/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	discovery "github.com/envoyproxy/go-control-plane/envoy/service/discovery/v3"
	cache "github.com/envoyproxy/go-control-plane/pkg/cache/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

// regression for CAB-3303
func TestRegressionCAB3303EnvoyRouteProfile(t *testing.T) {
	key, _ := rotationToken(t, "profile")
	fixture := func() []Route {
		rs := rotationRoutes(key)
		rs[1].Policies = slices.Clone(rs[0].Policies)
		rs[0].Methods = []string{"POST", "GET", "GET"}
		rs[0].Policies = append(rs[0].Policies,
			Policy{ID: "same", Type: "rate_limit", Config: map[string]any{"maxRequests": 10, "intervalSeconds": 1}},
			Policy{ID: "same", Type: "cors", Config: map[string]any{"allowedOrigins": []string{"https://z.test", "https://a.test"}}},
			Policy{ID: "ip", Type: "ip_filter", Config: map[string]any{"mode": "allow", "ip_list": []string{"192.0.2.3", "192.0.2.1"}}},
		)
		return rs
	}
	build := func(t *testing.T, rs []Route) *cache.Snapshot {
		t.Helper()
		s, err := BuildSnapshot(config(), rs)
		if err != nil {
			t.Fatal(err)
		}
		if err := s.Consistent(); err != nil {
			t.Fatal(err)
		}
		return s
	}
	t.Run("DeterministicResources", func(t *testing.T) {
		want := build(t, fixture())
		opts := proto.MarshalOptions{Deterministic: true}
		for i := range 12 {
			rs := fixture()
			if i%2 == 0 {
				rs[0].Policies[1].Config = map[string]any{"intervalSeconds": 1, "maxRequests": 10}
				slices.Reverse(rs[0].Policies)
				slices.Reverse(rs[0].Methods)
				slices.Reverse(rs)
			}
			got := build(t, rs)
			for _, kind := range snapshotTypes {
				a, b := want.GetResources(kind), got.GetResources(kind)
				if got.GetVersion(kind) != want.GetVersion(resource.ClusterType) || len(a) == 0 || len(a) != len(b) {
					t.Fatalf("changed version or resource count for %s", kind)
				}
				for name, msg := range a {
					x, err := opts.Marshal(msg)
					if err != nil {
						t.Fatal(err)
					}
					y, err := opts.Marshal(b[name])
					if err != nil || b[name] == nil || !bytes.Equal(x, y) {
						t.Fatalf("changed %s %s (marshal error %v)", kind, name, err)
					}
				}
			}
		}
	})
	t.Run("InputAndVersion", func(t *testing.T) {
		rs, original := fixture(), fixture()
		slices.Reverse(rs)
		slices.Reverse(original)
		v := build(t, rs).GetVersion(resource.RouteType)
		if !reflect.DeepEqual(rs, original) {
			t.Fatal("snapshot mutated the input")
		}
		slices.Reverse(rs)
		rs[0].Methods = []string{"GET", "POST"}
		if build(t, rs).GetVersion(resource.RouteType) != v {
			t.Fatal("duplicate methods affected version")
		}
		rs[0].Path = "/different"
		if build(t, rs).GetVersion(resource.RouteType) == v {
			t.Fatal("path change ignored")
		}
		rs = fixture()
		rs[0].Policies[1].Config["maxRequests"] = 11
		if build(t, rs).GetVersion(resource.RouteType) == v {
			t.Fatal("policy change ignored")
		}
		historical := build(t, routes())
		for _, kind := range snapshotTypes {
			if historical.GetVersion(kind) != "46f6d77e41d63f602d57504f9d0a9db6" {
				t.Fatalf("historical version changed for %s", kind)
			}
		}
	})
	t.Run("RouteFilters", func(t *testing.T) {
		const ext = "envoy.filters.http.ext_authz"
		const router = "envoy.filters.http.router"
		for _, explicit := range []bool{false, true} {
			rs := fixture()
			rs[1].Policies = nil
			if explicit {
				rs[0].Methods = append(rs[0].Methods, "OPTIONS")
			}
			s := build(t, rs)
			checkChain(t, s, ext, jwtFilter, corsFilter, limitFilter, rbacFilter, router)
			rr := s.GetResources(resource.RouteType)["routes"].(*route.RouteConfiguration).VirtualHosts[0].Routes
			if len(rr) != 4 || rr[3].Name != "b" || len(rr[3].TypedPerFilterConfig) != 1 {
				t.Fatal("wrong routes or policy leaked")
			}
			for i, r := range rr {
				if r.GetRoute().GetCluster() != "backend/"+r.Name || s.GetResources(resource.ClusterType)["backend/"+r.Name] == nil {
					t.Fatalf("wrong destination for %s", r.Name)
				}
				var a auth.ExtAuthzPerRoute
				if err := r.TypedPerFilterConfig[ext].UnmarshalTo(&a); err != nil {
					t.Fatal(err)
				}
				ids := a.GetCheckSettings().ContextExtensions
				if ids["tenant_id"] != "tenant" || ids["api_id"] != "catalog-"+r.Name {
					t.Fatal("wrong authorization context")
				}
				if i == 3 {
					continue
				}
				for _, name := range []string{jwtFilter, corsFilter, limitFilter, rbacFilter} {
					if r.TypedPerFilterConfig[name] == nil {
						t.Fatalf("missing %s", name)
					}
				}
				h := r.Match.Headers
				if r.Name != "a" || h[0].GetStringMatch().GetExact() != []string{"GET", "OPTIONS", "POST"}[i] {
					t.Fatal("wrong route order")
				}
				if !explicit && i == 1 {
					if len(h) != 3 || h[1].Name != "origin" || !h[1].GetPresentMatch() || h[2].Name != "access-control-request-method" || !h[2].GetPresentMatch() {
						t.Fatal("missing preflight constraints")
					}
				} else if len(h) != 1 {
					t.Fatal("unexpected preflight constraints")
				}
			}
		}
		checkChain(t, build(t, routes()), ext, router)
		checkChain(t, build(t, rotationRoutes(key)), ext, jwtFilter, router)
		if _, err := PolicyConfigs(rotationRoutes(key)[0].Policies); err == nil {
			t.Fatal("accepted JWT without listener context")
		}
	})
	t.Run("InvalidUpdates", func(t *testing.T) {
		p := newADSProbe(t)
		v := p.publish("/a")
		p.confirm(v)
		healthy := p.healthy(v)
		jwt := rotationRoutes(key)[0].Policies[0]
		for _, invalid := range [][]Policy{nil, {{Type: "unknown"}}, {{Type: "cors"}, {Type: "cors"}}, {jwt, jwt}} {
			rs := routes()
			rs[0].Policies = invalid
			if invalid == nil {
				rs[0].Path = ""
			}
			if _, err := p.s.Update(t.Context(), rs); err == nil {
				t.Fatal("accepted invalid update")
			}
			if p.healthy(v) != healthy {
				t.Fatal("replaced healthy snapshot")
			}
			p.responses(v)
		}
	})
	t.Run("RejectedVersion", func(t *testing.T) {
		p := newADSProbe(t)
		a := p.publish("/a")
		p.confirm(a)
		before := p.healthy(a)
		b := p.publish("/b2")
		stream := open(t, p.client)
		r := receive(t, stream, resource.ClusterType, "own")
		k := [2]string{resource.ClusterType, "nack"}
		n := readServerMetrics(t).responses[k]
		p.reply(stream, r, a, "bad cluster")
		p.reply(stream, r, a, "duplicate")
		other := receive(t, stream, resource.ListenerType, "own")
		p.reply(stream, other, a, "later error")
		// The next response on this stream follows both rejections.
		receive(t, stream, resource.RouteType, "own")
		for range 2 {
			err := p.s.WaitAck(t.Context(), b, 0)
			if err == nil || !strings.HasPrefix(err.Error(), "xDS NACK for ") || !strings.Contains(err.Error(), b) || !strings.Contains(err.Error(), r.TypeUrl) || !strings.Contains(err.Error(), "bad cluster") {
				t.Fatalf("wrong NACK for %s: %v", b, err)
			}
		}
		if readServerMetrics(t).responses[k] != n+1 || p.healthy(a) != before {
			t.Fatal("NACK counted twice or changed healthy state")
		}
	})
	t.Run("RecoveryAfterNACK", func(t *testing.T) {
		p := newADSProbe(t)
		a := p.publish("/a")
		p.confirm(a)
		before := p.healthy(a)
		b := p.publish("/bad")
		stream, rejected := p.responses(b)
		p.reply(stream, rejected[0], a, "refused")
		p.rejected(b)
		for _, r := range rejected[1:] {
			p.reply(stream, r, b, "")
		}
		// A second stream accepting CDS must not undo the NACK, even
		// when all three types have subsequently been acknowledged.
		second := open(t, p.client)
		p.reply(second, receive(t, second, resource.ClusterType, "own"), b, "")
		p.await("ACKs after rejection", func() bool { return len(p.s.results[b].types) == 3 })
		p.healthy(a)
		c := p.publish("/c")
		// All subscriptions must advance on the same stream, including CDS.
		replies := make(map[string]*discovery.DiscoveryResponse)
		for range snapshotTypes {
			r, err := stream.Recv()
			if err != nil || r.GetVersionInfo() != c {
				t.Fatalf("expected recovery %s, got %s: %v", c, r.GetVersionInfo(), err)
			}
			replies[r.TypeUrl] = r
		}
		for _, kind := range snapshotTypes {
			p.pending(c)
			if p.healthy(a) != before {
				t.Fatal("premature promotion")
			}
			p.reply(stream, replies[kind], c, "")
			p.await(kind, func() bool { return p.s.results[c].types[kind] })
		}
		p.accepted(c)
		p.healthy(c)
		p.rejected(b)
	})
	t.Run("RetryAndLateReplies", func(t *testing.T) {
		p := newADSProbe(t)
		v := p.publish("/retry")
		late := open(t, p.client)
		ack := receive(t, late, resource.ClusterType, "own")
		nack := receive(t, late, resource.ListenerType, "own")
		stream, initial := p.responses(v)
		for _, r := range initial[:2] {
			p.reply(stream, r, v, "")
		}
		waiters := make(chan error, 2)
		for range 2 {
			ctx := &waitingContext{Context: t.Context(), ready: make(chan struct{}, 1)}
			go func() { waiters <- p.s.WaitAck(ctx, v, time.Second) }()
			select {
			case <-ctx.ready:
			case <-time.After(time.Second):
				t.Fatal("waiter did not start")
			}
		}
		p.reply(stream, initial[2], "", "refused")
		p.rejected(v)
		if p.publish("/retry") != v {
			t.Fatal("retry changed content version")
		}
		for range 2 {
			if err := <-waiters; err == nil || !strings.Contains(err.Error(), "refused") {
				t.Fatalf("waiter lost first rejection: %v", err)
			}
		}
		p.reply(late, ack, v, "")
		p.reply(late, nack, "", "obsolete")
		// Receiving both fresh responses fences the old replies on this stream.
		for range 2 {
			if r, err := late.Recv(); err != nil || r.GetVersionInfo() != v {
				t.Fatalf("missing retry: %v", err)
			}
		}
		p.s.mu.Lock()
		result := p.s.results[v]
		clean := len(result.types) == 0 && result.err == nil
		p.s.mu.Unlock()
		if !clean {
			t.Fatal("stale replies affected retry")
		}
		for range snapshotTypes {
			r, err := stream.Recv()
			if err != nil || r.GetVersionInfo() != v {
				t.Fatalf("missing retry on original stream: %v", err)
			}
			p.pending(v)
			p.reply(stream, r, v, "")
		}
		p.accepted(v)
		p.healthy(v)
	})
	t.Run("FirstNACKAndUnknownNonce", func(t *testing.T) {
		p := newADSProbe(t)
		b := p.publish("/bad")
		stream := open(t, p.client)
		p.reply(stream, receive(t, stream, resource.ClusterType, "own"), "", "refused")
		p.rejected(b)
		p.healthy("")
		c := p.publish("/c")
		stream = open(t, p.client)
		r := receive(t, stream, resource.ClusterType, "own")
		p.reply(stream, &discovery.DiscoveryResponse{TypeUrl: r.TypeUrl, Nonce: "unknown"}, c, "")
		for _, kind := range snapshotTypes[1:] {
			p.reply(stream, receive(t, stream, kind, "own"), c, "")
		}
		p.await("RDS after unknown nonce", func() bool { return p.s.results[c].types[resource.RouteType] })
		p.pending(c)
		p.healthy("")
		p.reply(stream, r, c, "")
		p.accepted(c)
		p.healthy(c)
	})
	t.Run("PublicationOrdering", func(t *testing.T) {
		p := newADSProbe(t)
		a := p.publish("/old")
		stream, replies := p.responses(a)
		b := p.publish("/new")
		p.confirm(b)
		healthy := p.healthy(b)
		for _, r := range replies {
			p.reply(stream, r, a, "")
		}
		p.accepted(a)
		p.accepted(p.publish("/new"))
		if p.healthy(b) != healthy {
			t.Fatal("older or unchanged snapshot replaced healthy state")
		}
		if p.publish("/old") != a {
			t.Fatal("restore changed version")
		}
		p.pending(a)
		p.confirm(a)
		p.healthy(a)
	})
	t.Run("PublicationFailure", func(t *testing.T) {
		p := newADSProbe(t)
		a := p.publish("/a")
		p.confirm(a)
		before := p.healthy(a)
		previous := p.publish("/b2")
		p.s.mu.Lock()
		p.s.cache = &failOnceCache{SnapshotCache: p.s.cache}
		p.s.mu.Unlock()
		if _, err := p.s.Update(t.Context(), routes()); err == nil {
			t.Fatal("cache failure ignored")
		}
		p.accepted(a)
		if p.healthy(a) != before {
			t.Fatal("lost healthy snapshot")
		}
		p.confirm(previous)
		p.healthy(previous)

		pending := p.publish("/pending")
		ctx, cancel := context.WithCancel(t.Context())
		cancel()
		if err := p.s.WaitAck(ctx, pending, 0); !errors.Is(err, context.Canceled) {
			t.Fatalf("canceled wait: %v", err)
		}
		wait := &waitingContext{Context: t.Context(), ready: make(chan struct{}, 1)}
		done := make(chan error, 1)
		go func() { done <- p.s.WaitAck(wait, pending, 0) }()
		select {
		case <-wait.ready:
		case <-time.After(time.Second):
			t.Fatal("waiter did not start")
		}
		p.s.Close()
		if err := <-done; err == nil || err.Error() != "server closed" {
			t.Fatalf("close did not wake waiter: %v", err)
		}
	})
}

func checkChain(t *testing.T, s *cache.Snapshot, names ...string) {
	t.Helper()
	l := s.GetResources(resource.ListenerType)["listener"].(*listener.Listener)
	var manager hcm.HttpConnectionManager
	if err := l.FilterChains[0].Filters[0].GetTypedConfig().UnmarshalTo(&manager); err != nil {
		t.Fatal(err)
	}
	var got []string
	for _, f := range manager.HttpFilters {
		got = append(got, f.Name)
	}
	if !slices.Equal(got, names) {
		t.Fatalf("filter chain %v, want %v", got, names)
	}
	var a auth.ExtAuthz
	if err := manager.HttpFilters[0].GetTypedConfig().UnmarshalTo(&a); err != nil || a.FailureModeAllow {
		t.Fatalf("authorization must fail closed: %v", err)
	}
}

type failOnceCache struct {
	cache.SnapshotCache
	failed bool
}

func (c *failOnceCache) SetSnapshot(ctx context.Context, node string, s cache.ResourceSnapshot) error {
	if err := c.SnapshotCache.SetSnapshot(ctx, node, s); err != nil {
		return err
	}
	if !c.failed {
		c.failed = true
		return errors.New("failed after cache installation")
	}
	return nil
}

type waitingContext struct {
	context.Context
	ready chan struct{}
}

func (c *waitingContext) Done() <-chan struct{} {
	select {
	case c.ready <- struct{}{}:
	default:
	}
	return c.Context.Done()
}

type adsProbe struct {
	t      *testing.T
	s      *Server
	client discovery.AggregatedDiscoveryServiceClient
}

func newADSProbe(t *testing.T) *adsProbe {
	s, c := harness(t, own)
	return &adsProbe{t, s, c}
}

func (p *adsProbe) publish(path string) string {
	p.t.Helper()
	rs := routes()
	rs[0].Path = path
	v, err := p.s.Update(p.t.Context(), rs)
	if err != nil {
		p.t.Fatal(err)
	}
	return v
}

type profileStream = discovery.AggregatedDiscoveryService_StreamAggregatedResourcesClient

func (p *adsProbe) responses(version string) (profileStream, []*discovery.DiscoveryResponse) {
	p.t.Helper()
	stream := open(p.t, p.client)
	var rs []*discovery.DiscoveryResponse
	for _, kind := range snapshotTypes {
		r := receive(p.t, stream, kind, "own")
		if r.TypeUrl != kind || r.VersionInfo != version || len(r.Resources) == 0 || r.Nonce == "" {
			p.t.Fatalf("unexpected %s response for %s", kind, version)
		}
		rs = append(rs, r)
	}
	return stream, rs
}

func (p *adsProbe) reply(stream profileStream, r *discovery.DiscoveryResponse, version, detail string) {
	p.t.Helper()
	req := &discovery.DiscoveryRequest{TypeUrl: r.TypeUrl, VersionInfo: version, ResponseNonce: r.Nonce}
	if detail != "" {
		req.ErrorDetail = status.New(codes.InvalidArgument, detail).Proto()
	}
	if err := stream.Send(req); err != nil {
		p.t.Fatal(err)
	}
}

func (p *adsProbe) confirm(v string) {
	p.t.Helper()
	stream, rs := p.responses(v)
	for _, r := range rs {
		p.reply(stream, r, v, "")
	}
	// Observe promotion before the first WaitAck call.
	p.await("promotion without WaitAck", func() bool { return p.s.healthy.version == v })
	p.accepted(v)
}

// The condition runs under the same lock as the ADS callbacks.
func (p *adsProbe) await(event string, condition func() bool) {
	p.t.Helper()
	timer := time.NewTimer(time.Second)
	defer timer.Stop()
	for {
		p.s.mu.Lock()
		ready := condition()
		changed := p.s.changed
		p.s.mu.Unlock()
		if ready {
			break
		}
		select {
		case <-changed:
		case <-timer.C:
			p.t.Fatalf("timed out waiting for %s", event)
		}
	}
}

func (p *adsProbe) accepted(v string) {
	p.t.Helper()
	if err := p.s.WaitAck(p.t.Context(), v, 0); err != nil {
		p.t.Fatal(err)
	}
}

func (p *adsProbe) rejected(v string) {
	p.t.Helper()
	if err := p.s.WaitAck(p.t.Context(), v, 0); err == nil || !strings.Contains(err.Error(), "refused") {
		p.t.Fatalf("missing rejection: %v", err)
	}
}

func (p *adsProbe) pending(v string) {
	p.t.Helper()
	if err := p.s.WaitAck(p.t.Context(), v, time.Millisecond); !errors.Is(err, context.DeadlineExceeded) {
		p.t.Fatalf("expected pending: %v", err)
	}
}

func (p *adsProbe) healthy(v string) *cache.Snapshot {
	p.t.Helper()
	p.s.mu.Lock()
	defer p.s.mu.Unlock()
	h := p.s.healthy
	if h.version != v || (v == "") != (h.snapshot == nil) || (h.snapshot != nil && h.snapshot.GetVersion(resource.ClusterType) != v) {
		p.t.Fatalf("healthy version %q, want %q", h.version, v)
	}
	return h.snapshot
}
