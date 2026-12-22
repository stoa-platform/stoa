package xds

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"

	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	discovery "github.com/envoyproxy/go-control-plane/envoy/service/discovery/v3"
	cache "github.com/envoyproxy/go-control-plane/pkg/cache/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	server "github.com/envoyproxy/go-control-plane/pkg/server/v3"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

// Identity resolves a verified principal from server-owned stream context.
// Implementations must never derive identity from client discovery messages.
type Identity func(context.Context) (string, error)

var snapshotTypes = []string{resource.ClusterType, resource.ListenerType, resource.RouteType}

type receipt struct {
	version, nonce string
	result         *acknowledgement
	handled        bool
}

type acknowledgement struct {
	order        uint64
	cacheVersion string
	types        map[string]bool
	err          error
}

func (a *acknowledgement) complete() bool {
	for _, kind := range snapshotTypes {
		if !a.types[kind] {
			return false
		}
	}
	return a.err == nil
}

// Keep resources only for the current and last healthy publications.
// Older results and outstanding receipts retain just the acknowledgement.
type publication struct {
	version  string
	snapshot *cache.Snapshot
	result   *acknowledgement
}

// The SotW cache wakes a watch only on a version change. Give it a distinct
// version per attempt, even on a retry. ADS clients only see the content hash.
type attemptSnapshot struct {
	*cache.Snapshot
	cacheVersion string
}

func (a *attemptSnapshot) GetVersion(kind resource.Type) string {
	if a.Snapshot.GetVersion(kind) == "" {
		return ""
	}
	return a.cacheVersion
}

// Server serves SotW ADS for one verified node. Delta ADS is unsupported.
// Close stops the supplied gRPC server as well as the snapshot server.
type Server struct {
	discovery.UnimplementedAggregatedDiscoveryServiceServer
	config           Config
	identity         Identity
	grpc             *grpc.Server
	ads              server.Server
	cache            cache.SnapshotCache
	cancel           context.CancelFunc
	mu               sync.Mutex
	sent             map[int64]map[string]receipt
	sequence         uint64
	current, healthy publication
	results          map[string]*acknowledgement
	changed          chan struct{}
	closed           bool
	done             chan struct{}
}

// NewServer registers ADS on g, or creates a gRPC server if g is nil.
// A missing identity resolver fails closed for every stream.
func NewServer(config Config, g *grpc.Server, identity Identity) (*Server, error) {
	c, err := normalize(config)
	if err != nil {
		return nil, err
	}
	if _, err = BuildSnapshot(c, nil); err != nil {
		return nil, err
	}
	if g == nil {
		g = grpc.NewServer()
	}
	ctx, cancel := context.WithCancel(context.Background())
	s := &Server{config: c, identity: identity, grpc: g, cancel: cancel, cache: cache.NewSnapshotCache(true, cache.IDHash{}, nil), sent: map[int64]map[string]receipt{}, results: map[string]*acknowledgement{}, changed: make(chan struct{}), done: make(chan struct{})}
	s.ads = server.NewServer(ctx, s.cache, server.CallbackFuncs{
		StreamClosedFunc:   func(id int64, _ *core.Node) { s.mu.Lock(); delete(s.sent, id); s.mu.Unlock() },
		StreamResponseFunc: s.recordResponse,
		StreamRequestFunc:  s.recordReply,
	})
	discovery.RegisterAggregatedDiscoveryServiceServer(g, s)
	return s, nil
}

func (s *Server) recordResponse(_ context.Context, id int64, _ *discovery.DiscoveryRequest, r *discovery.DiscoveryResponse) {
	s.mu.Lock()
	defer s.mu.Unlock()
	cacheVersion := r.VersionInfo
	version, _, ok := strings.Cut(cacheVersion, "/")
	if !ok {
		return
	}
	r.VersionInfo = version
	if s.sent[id] == nil {
		s.sent[id] = map[string]receipt{}
	}
	// An older response can still be queued when the same content is retried.
	result := s.results[version]
	if result == nil || result.cacheVersion != cacheVersion {
		delete(s.sent[id], r.TypeUrl)
		return
	}
	s.sent[id][r.TypeUrl] = receipt{version: version, nonce: r.Nonce, result: result}
}

func (s *Server) recordReply(id int64, r *discovery.DiscoveryRequest) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	sent, ok := s.sent[id][r.TypeUrl]
	if s.closed || !ok || r.ResponseNonce == "" || r.ResponseNonce != sent.nonce {
		return nil
	}
	result := sent.result
	if result != s.results[sent.version] || (r.ErrorDetail == nil && r.VersionInfo != sent.version) {
		return nil
	}
	// This request doubles as the next cache watch. After a NACK Envoy
	// reports its last accepted version, which would replay the rejected
	// snapshot immediately. Wait for the next publication instead.
	r.VersionInfo = result.cacheVersion
	if sent.handled {
		return nil
	}
	sent.handled = true
	s.sent[id][r.TypeUrl] = sent
	if r.ErrorDetail != nil {
		responsesTotal.WithLabelValues(metricTypeURL(r.TypeUrl), "nack").Inc()
		if result.err == nil {
			result.err = fmt.Errorf("xDS NACK for %s version %s: %s", r.TypeUrl, sent.version, r.ErrorDetail.Message)
		}
	} else {
		responsesTotal.WithLabelValues(metricTypeURL(r.TypeUrl), "ack").Inc()
		result.types[r.TypeUrl] = true
		if result == s.current.result && result.complete() && (s.healthy.result == nil || result.order > s.healthy.result.order) {
			s.healthy = s.current
		}
	}
	close(s.changed)
	s.changed = make(chan struct{})
	return nil
}

// GRPCServer returns the server to serve on a caller-owned listener.
func (s *Server) GRPCServer() *grpc.Server { return s.grpc }

func (s *Server) verifiedNode(ctx context.Context, claimed *core.Node) (string, error) {
	if s.identity == nil {
		return "", status.Error(codes.Unauthenticated, "verified identity required")
	}
	id, err := s.identity(ctx)
	if err != nil || id == "" {
		return "", status.Error(codes.Unauthenticated, "verified identity required")
	}
	return id, nil
}

type verifiedStream struct {
	discovery.AggregatedDiscoveryService_StreamAggregatedResourcesServer
	owner *Server
}

func (v *verifiedStream) Recv() (*discovery.DiscoveryRequest, error) {
	req, err := v.AggregatedDiscoveryService_StreamAggregatedResourcesServer.Recv()
	if err != nil {
		return nil, err
	}
	id, err := v.owner.verifiedNode(v.Context(), req.Node)
	if err != nil {
		return nil, err
	}
	if id != v.owner.config.NodeID {
		return nil, status.Error(codes.PermissionDenied, "identity is not configured")
	}
	// Replace every message's node before the cache hash sees it, including ACKs.
	req.Node = &core.Node{Id: id}
	return req, nil
}

// StreamAggregatedResources serves only requests associated with verified identity.
func (s *Server) StreamAggregatedResources(stream discovery.AggregatedDiscoveryService_StreamAggregatedResourcesServer) error {
	streamsActive.Inc()
	defer streamsActive.Dec()
	return s.ads.StreamAggregatedResources(&verifiedStream{stream, s})
}

// Update publishes a complete snapshot. Concurrent calls are serialized.
func (s *Server) Update(ctx context.Context, routes []Route) (string, error) {
	snapshotUpdatesTotal.Inc()
	snapshot, err := BuildSnapshot(s.config, routes)
	if err != nil {
		return "", err
	}
	version := snapshot.GetVersion(resource.ClusterType)
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return "", fmt.Errorf("server closed")
	}
	if err = ctx.Err(); err != nil {
		return "", err
	}
	if s.current.version == version && s.current.result.err == nil {
		return version, nil
	}
	s.sequence++
	result := &acknowledgement{
		types:        map[string]bool{},
		order:        s.sequence,
		cacheVersion: fmt.Sprintf("%s/%d", version, s.sequence),
	}
	candidate := &attemptSnapshot{snapshot, result.cacheVersion}
	node := s.config.NodeID
	if err = s.cache.SetSnapshot(ctx, node, candidate); err != nil {
		// go-control-plane installs the entry before notifying watches.
		// A canceled notification can therefore leave the failed entry live.
		if installed, _ := s.cache.GetSnapshot(node); installed == candidate {
			if s.current.snapshot == nil {
				s.cache.ClearSnapshot(node)
			} else {
				previous := &attemptSnapshot{s.current.snapshot, s.current.result.cacheVersion}
				if restoreErr := s.cache.SetSnapshot(context.WithoutCancel(ctx), node, previous); restoreErr != nil {
					return "", fmt.Errorf("publish: %w, restore previous snapshot: %w", err, restoreErr)
				}
			}
		}
		return "", err
	}
	s.results[version] = result
	s.current = publication{version, snapshot, result}
	return version, nil
}

// WaitAck waits for CDS, LDS and RDS acknowledgements, or the first NACK.
// Nonpositive timeout uses Config.AckTimeout. Unknown versions are rejected.
func (s *Server) WaitAck(ctx context.Context, version string, timeout time.Duration) error {
	if timeout <= 0 {
		timeout = s.config.AckTimeout
	}
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	s.mu.Lock()
	// Pin this attempt across wake-ups, even if a retry reuses its hash.
	result := s.results[version]
	for {
		if s.closed {
			s.mu.Unlock()
			return fmt.Errorf("server closed")
		}
		if result == nil {
			s.mu.Unlock()
			return fmt.Errorf("unknown version")
		}
		if result.err != nil || result.complete() {
			err := result.err
			s.mu.Unlock()
			return err
		}
		changed := s.changed
		s.mu.Unlock()
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-timer.C:
			return context.DeadlineExceeded
		case <-changed:
			s.mu.Lock()
		}
	}
}

// Done closes once ADS has stopped.
func (s *Server) Done() <-chan struct{} { return s.done }

// HasSnapshot reports a successful publication on a live server.
func (s *Server) HasSnapshot() bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	return !s.closed && s.current.snapshot != nil
}

// Close terminates active streams and wakes acknowledgement waiters.
func (s *Server) Close() {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return
	}
	s.closed = true
	close(s.changed)
	s.mu.Unlock()
	s.cancel()
	s.grpc.Stop()
	close(s.done)
}
