package xds

import (
	"context"
	"fmt"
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
}

type acknowledgement struct {
	types map[string]bool
	err   error
}

// Server serves SotW ADS for one verified node. Delta ADS is unsupported.
// Close stops the supplied gRPC server as well as the snapshot server.
type Server struct {
	discovery.UnimplementedAggregatedDiscoveryServiceServer
	config   Config
	identity Identity
	grpc     *grpc.Server
	ads      server.Server
	cache    cache.SnapshotCache
	cancel   context.CancelFunc
	mu       sync.Mutex
	sent     map[int64]map[string]receipt
	current  string
	results  map[string]*acknowledgement
	changed  chan struct{}
	closed   bool
	done     chan struct{}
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
		StreamClosedFunc: func(id int64, _ *core.Node) { s.mu.Lock(); delete(s.sent, id); s.mu.Unlock() },
		StreamResponseFunc: func(_ context.Context, id int64, _ *discovery.DiscoveryRequest, r *discovery.DiscoveryResponse) {
			s.mu.Lock()
			defer s.mu.Unlock()
			if s.sent[id] == nil {
				s.sent[id] = map[string]receipt{}
			}
			s.sent[id][r.TypeUrl] = receipt{version: r.VersionInfo, nonce: r.Nonce, result: s.results[r.VersionInfo]}
		},
		StreamRequestFunc: func(id int64, r *discovery.DiscoveryRequest) error {
			s.mu.Lock()
			defer s.mu.Unlock()
			if s.closed {
				return nil
			}
			sent, ok := s.sent[id][r.TypeUrl]
			if !ok || r.ResponseNonce == "" || sent.nonce != r.ResponseNonce {
				return nil
			}
			result := s.results[sent.version]
			// A delayed reply belongs to the publication that sent this nonce.
			if result == nil || result != sent.result {
				return nil
			}
			// Count validated node replies here, once regardless of how many callers use WaitAck.
			if r.ErrorDetail != nil {
				responsesTotal.WithLabelValues(metricTypeURL(r.TypeUrl), "nack").Inc()
				result.err = fmt.Errorf("xDS NACK for %s: %s", r.TypeUrl, r.ErrorDetail.Message)
			} else if r.VersionInfo == sent.version {
				responsesTotal.WithLabelValues(metricTypeURL(r.TypeUrl), "ack").Inc()
				result.types[r.TypeUrl] = true
			}
			close(s.changed)
			s.changed = make(chan struct{})
			return nil
		},
	})
	discovery.RegisterAggregatedDiscoveryServiceServer(g, s)
	return s, nil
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
	// Versions identify content. Restoring a previous snapshot or retrying a
	// NACK needs fresh receipts. An unchanged snapshot triggers no new response.
	if result := s.results[version]; result == nil || version != s.current || result.err != nil {
		s.results[version] = &acknowledgement{types: map[string]bool{}}
	}
	if err = s.cache.SetSnapshot(ctx, s.config.NodeID, snapshot); err != nil {
		return "", err
	}
	s.current = version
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
	for {
		s.mu.Lock()
		result := s.results[version]
		if s.closed {
			s.mu.Unlock()
			return fmt.Errorf("server closed")
		}
		if result == nil {
			s.mu.Unlock()
			return fmt.Errorf("unknown version")
		}
		err := result.err
		done := true
		for _, kind := range snapshotTypes {
			done = done && result.types[kind]
		}
		changed := s.changed
		s.mu.Unlock()
		if err != nil {
			return err
		}
		if done {
			return nil
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-timer.C:
			return context.DeadlineExceeded
		case <-changed:
		}
	}
}

// Done closes once ADS has stopped.
func (s *Server) Done() <-chan struct{} { return s.done }

// HasSnapshot reports a successful publication on a live server.
func (s *Server) HasSnapshot() bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	return !s.closed && s.current != ""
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
