package connect

import (
	"context"
	"sync"
	"time"
)

// agentState holds the agent's mutable runtime state, guarded by a single RWMutex.
//
// Only fields that are concurrently mutated from multiple goroutines live here.
// Immutable-after-New fields (Agent.cfg, Agent.client, Agent.startTime, Agent.healthPort
// — set once in the first Register before any loop goroutine starts) stay on Agent
// without locking.
type agentState struct {
	mu             sync.RWMutex
	gatewayID      string
	synced         syncPhase
	routeFailures  int           // attempts with a refused route since the last complete sync
	refusedRetry   time.Duration // life of a stream while a route is refused
	cancelStream   context.CancelFunc
	discoveredAPIs []DiscoveredAPIPayload // owned copy; SetDiscoveredAPIs and DiscoveredAPIs
	// clone the outer slice. Inner slices (Paths, Methods, Policies) are treated
	// as read-only by all consumers — freshly built in runDiscovery, never mutated
	// afterwards — so shallow clone is sufficient.
}

func newAgentState() *agentState {
	return &agentState{refusedRetry: time.Minute}
}

// GatewayID returns the current assigned gateway ID, or empty string if unregistered.
func (s *agentState) GatewayID() string {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.gatewayID
}

// SetGatewayID stores the given gateway ID.
func (s *agentState) SetGatewayID(id string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.gatewayID != id {
		s.synced = 0
		s.routeFailures = 0
		if s.cancelStream != nil {
			s.cancelStream()
			s.cancelStream = nil
		}
	}
	s.gatewayID = id
}

// ClearGatewayID resets the gateway ID to empty (used before re-registration).
func (s *agentState) ClearGatewayID() {
	s.SetGatewayID("")
}

// SetDiscoveredAPIs stores a defensive copy of in. Mutating in after this call
// does not affect internal state.
func (s *agentState) SetDiscoveredAPIs(in []DiscoveredAPIPayload) {
	var copied []DiscoveredAPIPayload
	if in != nil {
		copied = make([]DiscoveredAPIPayload, len(in))
		copy(copied, in)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.discoveredAPIs = copied
}

// DiscoveredAPIs returns a defensive copy of the currently cached discovered APIs.
// The returned slice is safe for the caller to mutate.
func (s *agentState) DiscoveredAPIs() []DiscoveredAPIPayload {
	s.mu.RLock()
	defer s.mu.RUnlock()
	if s.discoveredAPIs == nil {
		return nil
	}
	out := make([]DiscoveredAPIPayload, len(s.discoveredAPIs))
	copy(out, s.discoveredAPIs)
	return out
}

// DiscoveredAPIsCount returns the number of cached discovered APIs.
func (s *agentState) DiscoveredAPIsCount() int {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return len(s.discoveredAPIs)
}

// ComputeRoutesCount returns the total number of routes across active discovered APIs.
// Each path on an active API counts as one route (CAB-1916); an active API with no
// declared paths counts as 1.
func (s *agentState) ComputeRoutesCount() int {
	s.mu.RLock()
	defer s.mu.RUnlock()
	count := 0
	for _, api := range s.discoveredAPIs {
		if !api.IsActive {
			continue
		}
		paths := len(api.Paths)
		if paths == 0 {
			paths = 1
		}
		count += paths
	}
	return count
}

type syncPhase uint8

const (
	policiesSynced syncPhase = 1 << iota
	routesSynced
)

// Ignore a late completion from an earlier registration.
func (s *agentState) markSynced(id string, phase syncPhase) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if id != "" && s.gatewayID == id {
		s.synced |= phase
		if phase&routesSynced != 0 {
			s.routeFailures = 0
		}
	}
}

// maxRouteFailures leaves time for a failure that does not last.
const maxRouteFailures = 3

// A route that the gateway keeps refusing is reported to the control plane. It
// must not hold back the events of the other routes for good. It is still retried:
// streamContext then limits the life of the stream.
func (s *agentState) routesRefused(id string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if id == "" || s.gatewayID != id {
		return
	}
	s.routeFailures++
	if s.routeFailures >= maxRouteFailures {
		s.synced |= routesSynced
	}
}

// A route that could not be removed can still be called, and nothing announces the
// removal again: the stream is stopped, because the loop that opens it first syncs
// every route, until that works. This also publishes the changes of the others.
func (s *agentState) removalRefused(id string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if id == "" || s.gatewayID != id {
		return
	}
	s.synced &^= routesSynced
	if s.cancelStream != nil {
		s.cancelStream()
		s.cancelStream = nil
	}
}

// A long-lived stream must not strand an unsynchronized registration or
// keep receiving deployments for a gateway that the CP has purged.
func (s *agentState) streamContext(parent context.Context) (context.Context, context.CancelFunc, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.gatewayID == "" || s.synced&routesSynced == 0 {
		return nil, nil, false
	}
	ctx, cancel := context.WithCancel(parent)
	if s.routeFailures > 0 { // nothing announces a refused route again
		cancel()
		ctx, cancel = context.WithTimeout(parent, s.refusedRetry)
	}
	s.cancelStream = cancel
	return ctx, cancel, true
}
