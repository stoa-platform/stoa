package connect

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"slices"
	"time"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

// SSEConfig holds configuration for the SSE deployment stream (ADR-059).
type SSEConfig struct {
	// Enabled toggles SSE mode (replaces route polling when true).
	Enabled bool
	// ReconnectInterval is the delay before reconnecting after a stream drop.
	ReconnectInterval time.Duration
	// MaxReconnectInterval caps exponential backoff.
	MaxReconnectInterval time.Duration
}

// SSEConfigFromEnv creates an SSEConfig from environment variables.
func SSEConfigFromEnv() SSEConfig {
	cfg := SSEConfig{
		Enabled:              os.Getenv("STOA_SSE_ENABLED") == "true",
		ReconnectInterval:    2 * time.Second,
		MaxReconnectInterval: 60 * time.Second,
	}
	if d := os.Getenv("STOA_SSE_RECONNECT_INTERVAL"); d != "" {
		if parsed, err := time.ParseDuration(d); err == nil && parsed > 0 {
			cfg.ReconnectInterval = parsed
		}
	}
	return cfg
}

// StartDeploymentStream starts an SSE listener for real-time deployment
// events (ADR-059). On each event, it syncs the route to the local gateway
// and reports back via route-sync-ack. On disconnect, it catches up via
// RunRouteSync() then resumes SSE with exponential backoff. See
// runSSEStream in loop_sse.go for the loop body.
func (a *Agent) StartDeploymentStream(ctx context.Context, adapter adapters.GatewayAdapter, adminURL string, cfg SSEConfig) {
	if a.state.GatewayID() == "" {
		log.Println("sse-stream skipped: not registered with CP")
		return
	}
	if adminURL == "" {
		log.Println("sse-stream skipped: no gateway admin URL configured")
		return
	}
	policy := backoffPolicy{
		Initial:    cfg.ReconnectInterval,
		Max:        cfg.MaxReconnectInterval,
		Multiplier: 2.0,
	}
	log.Printf("starting SSE deployment stream (initial=%s max=%s)", policy.Initial, policy.Max)
	a.loops.Go(func() { runSSEStream(ctx, a, adapter, adminURL, policy) })
}

// streamEvents connects to the SSE endpoint via a.sse and dispatches each
// parsed rawEvent through a per-call dispatcher wired with the adapter +
// adminURL closures. Returns the terminal cause surfaced by sseStream.Run.
//
// A fresh dispatcher is built per call (cheap — handlers are closure refs)
// so reconnects pick up the latest adapter/adminURL if the caller ever
// re-invokes with different values. In practice the args are stable across
// the lifetime of StartDeploymentStream.
func (a *Agent) streamEvents(ctx context.Context, adapter adapters.GatewayAdapter, adminURL string) error {
	dispatcher := a.newSSEDispatcher(adapter, adminURL)
	gatewayID := a.state.GatewayID()
	var ready func(context.Context)
	switch adapter.(type) {
	case *adapters.EnvoyAdapter, *adapters.KongAdapter: // what changed before the subscription
		ready = func(ctx context.Context) { a.RunRouteSync(ctx, adapter, adminURL) }
	}
	return a.sse.run(ctx, gatewayID, ready, func(evCtx context.Context, ev rawEvent) error {
		dispatcher.Dispatch(evCtx, ev)
		return nil
	})
}

// newSSEDispatcher wires the SSE event table. sync-deployment applies the
// route to the local gateway via handleSyncDeployment; heartbeat is an
// explicit no-op so the unknown-event log line stays silent on every
// keepalive. Unknown types are logged by the dispatcher itself.
func (a *Agent) newSSEDispatcher(adapter adapters.GatewayAdapter, adminURL string) *eventDispatcher {
	d := newEventDispatcher()
	d.Register("sync-deployment", func(ctx context.Context, data []byte) {
		a.handleSyncDeployment(ctx, adapter, adminURL, data)
	})
	if _, ok := adapter.(*adapters.EnvoyAdapter); ok {
		d.Register("sync-policy", func(ctx context.Context, _ []byte) { a.RunSync(ctx, adapter, adminURL) })
	}
	switch adapter.(type) {
	case *adapters.EnvoyAdapter, *adapters.KongAdapter:
		d.Register("undeploy", func(ctx context.Context, data []byte) { a.handleSyncDeployment(ctx, adapter, adminURL, data) })
	case *adapters.WebMethodsAdapter: // only the whole table tells whether another deployment has the same API name
		d.Register("undeploy", func(ctx context.Context, _ []byte) { a.RunRouteSync(ctx, adapter, adminURL) })
	}
	d.Register("heartbeat", func(ctx context.Context, data []byte) {
		// keepalive — deliberately empty
	})
	return d
}

// handleSyncDeployment processes a sync-deployment SSE event: decode the
// event wrapper + desired_state, route the single-route batch through the
// unified routeSyncer, and ack the result. Shares the route-sync code
// path with the polling loop (RunRouteSync) — see sync_route.go.
func (a *Agent) handleSyncDeployment(ctx context.Context, adapter adapters.GatewayAdapter, adminURL string, data []byte) {
	ctx, span := a.startSpan(ctx, "stoa-connect.sse.sync-deployment",
		attribute.String("stoa.gateway_id", a.state.GatewayID()),
	)
	defer span.End()

	var event DeploymentEvent
	if err := json.Unmarshal(data, &event); err != nil {
		// No deployment_id known — cannot ack. Surface + drop.
		log.Printf("sse-stream: decode deployment event error: %v", err)
		span.RecordError(err)
		return
	}

	span.SetAttributes(attribute.String("stoa.deployment_id", event.DeploymentID))
	if event.GatewayInstanceID != "" && event.GatewayInstanceID != a.state.GatewayID() {
		return
	}
	if _, ok := adapter.(*adapters.KongAdapter); ok && event.GatewayInstanceID == "" {
		log.Printf("sse-stream: refused deployment %s: it does not name its gateway", event.DeploymentID)
		span.SetStatus(codes.Error, "deployment without a gateway")
		return
	}
	log.Printf("sse-stream: received deployment %s (status=%s)", event.DeploymentID, event.SyncStatus)

	var route adapters.Route
	if event.SyncStatus == "deleting" && len(event.DesiredState) == 0 {
		event.DesiredState = json.RawMessage(`{}`)
	}
	if err := json.Unmarshal(event.DesiredState, &route); err != nil {
		// Synthesize a failed ack with the same 3-step shape the polling
		// path produces, so CP UI renders a consistent step trace. Note:
		// Generation is unknown at this point (desired_state undecodable).
		decodeDetail := fmt.Sprintf("decode desired_state: %v", err)
		log.Printf("sse-stream: %s", decodeDetail)
		span.RecordError(err)
		span.SetStatus(codes.Error, "decode desired_state failed")
		a.ackRouteResult(ctx, SyncedRouteResult{
			DeploymentID: event.DeploymentID,
			Status:       "failed",
			Error:        decodeDetail,
			Steps: []SyncStep{
				newSyncStep("agent_received", "success", ""),
				newSyncStep("adapter_connected", "success", ""),
				newSyncStep("api_synced", "failed", decodeDetail),
			},
		})
		return
	}
	route.DeploymentID = event.DeploymentID
	route.Generation = event.Generation
	route.GatewayInstanceID = event.GatewayInstanceID
	if route.APICatalogID == "" {
		route.APICatalogID = event.APICatalogID
	}
	if event.SyncStatus == "deleting" {
		route.Activated = false
		route.Removing = true
	}

	syncer := newRouteSyncer(adapter)
	var results []SyncedRouteResult
	var syncErr error
	if envoy, ok := adapter.(*adapters.EnvoyAdapter); ok {
		outcome, err := envoy.SyncRouteEvent(ctx, route)
		syncErr = err
		results = routeSyncResults([]adapters.Route{route}, outcome, err)
	} else {
		batch := []adapters.Route{route}
		if _, ok := adapter.(*adapters.KongAdapter); ok {
			// Kong finds its entities by the id of the API. An adapter that finds
			// them by name could change the API of another tenant.
			nameLikeRouteTable(&route, event.DesiredState)
			batch[0] = route
			switch {
			case route.Removing:
				batch, syncErr = a.reconcileRemoval(ctx, event.APICatalogID, route)
			case !statesActivation(event.DesiredState):
				syncErr = errors.New("the deployment does not tell whether the route is active")
			case !route.Activated:
				syncErr = a.confirmDeactivation(ctx, event.APICatalogID, route)
			default:
				if route, syncErr = a.currentPublication(ctx, event.APICatalogID, route); syncErr == nil {
					batch[0] = route
				}
			}
		}
		if syncErr != nil {
			results = routeSyncResults([]adapters.Route{route}, adapters.SyncResult{}, syncErr)
		} else {
			results, syncErr = syncer.Sync(ctx, adminURL, batch)
		}
	}
	if syncErr == nil && len(results) > 0 && results[0].Status == "failed" {
		syncErr = errors.New(results[0].Error) // reported for this route only
	}

	if syncErr == nil && slices.ContainsFunc(results, func(r SyncedRouteResult) bool { return r.Status == "failed" }) {
		syncErr = errors.New("the gateway refused a route") // the details are acknowledged
	}
	if syncErr != nil {
		span.RecordError(syncErr)
		span.SetStatus(codes.Error, "sync failed")
		log.Printf("sse-stream: sync deployment %s failed: %v", event.DeploymentID, syncErr)
	} else {
		span.SetStatus(codes.Ok, "synced")
		log.Printf("sse-stream: sync deployment %s applied", event.DeploymentID)
	}

	for _, result := range results {
		a.ackRouteResult(ctx, result)
	}
	// After the acknowledgement, because this stops the stream.
	if _, ok := adapter.(*adapters.KongAdapter); ok && route.Removing && len(results) > 0 && results[0].Status == "failed" {
		a.state.removalRefused(a.state.GatewayID())
	}
}

// nameLikeRouteTable gives a route received as an event the id, name and path
// that the polled route table gives it: the desired state has none of them.
func nameLikeRouteTable(route *adapters.Route, desiredState json.RawMessage) {
	var state struct {
		APIName string `json:"api_name"`
	}
	_ = json.Unmarshal(desiredState, &state) // already decoded once
	if route.ID == "" {
		route.ID = route.APICatalogID
	}
	if route.Name == "" {
		route.Name = state.APIName
	}
	if route.PathPrefix == "" && route.APIID != "" {
		route.PathPrefix = "/apis/" + route.APIID
	}
}

// ackRouteResult sends a single SyncedRouteResult via route-sync-ack,
// logging on failure (fire-and-forget: the next sync cycle re-reconciles).
func (a *Agent) ackRouteResult(ctx context.Context, result SyncedRouteResult) {
	if err := a.ReportRouteSyncAck(ctx, []SyncedRouteResult{result}); err != nil {
		log.Printf("sse-stream: ack error for %s: %v", result.DeploymentID, err)
	}
}
