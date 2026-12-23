package connect

import (
	"context"
	"encoding/json"
	"log"
	"os"
	"time"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

// RouteSyncConfig holds configuration for the route sync loop.
type RouteSyncConfig struct {
	// Interval between route sync cycles (default 30s).
	Interval time.Duration
}

// RouteSyncConfigFromEnv creates a RouteSyncConfig from environment variables.
func RouteSyncConfigFromEnv() RouteSyncConfig {
	cfg := RouteSyncConfig{
		Interval: 30 * time.Second,
	}
	if interval := os.Getenv("STOA_ROUTE_SYNC_INTERVAL"); interval != "" {
		if d, err := time.ParseDuration(interval); err == nil && d > 0 {
			cfg.Interval = d
		}
	}
	return cfg
}

// FetchRoutes pulls the route table from the CP, filtered by InstanceName
// (empty = all). Thin delegator — HTTP logic lives in cpClient.FetchRoutes.
func (a *Agent) FetchRoutes(ctx context.Context) ([]adapters.Route, error) {
	return a.cp.FetchRoutes(ctx, a.cfg.InstanceName)
}

// RunRouteSync performs a single route sync cycle: fetch CP routes → push
// to local gateway via the unified routeSyncer → ack per-route results.
// Shares the route-sync code path with the SSE deployment stream
// (handleSyncDeployment) — see sync_route.go.
func (a *Agent) RunRouteSync(ctx context.Context, adapter adapters.GatewayAdapter, adminURL string) {
	gatewayID := a.GatewayID()
	ctx, span := a.startSpan(ctx, "stoa-connect.routes.sync",
		attribute.String("stoa.gateway_id", gatewayID),
	)
	defer span.End()
	if _, ok := adapter.(*adapters.EnvoyAdapter); ok {
		a.reconcileEnvoyRoutes(ctx, adapter, adminURL, gatewayID)
		return
	}
	if _, ok := adapter.(*adapters.KongAdapter); ok && gatewayID != "" {
		a.removeDeletedRoutes(ctx, adapter, adminURL, gatewayID)
	}

	routes, err := a.FetchRoutes(ctx)
	if err != nil {
		span.RecordError(err)
		span.SetStatus(codes.Error, "fetch routes failed")
		log.Printf("route-sync: fetch error: %v", err)
		return
	}

	if len(routes) == 0 {
		span.SetAttributes(attribute.Int("stoa.routes_count", 0))
		a.state.markSynced(gatewayID, routesSynced)
		log.Println("route-sync: no routes to sync")
		return
	}

	span.SetAttributes(attribute.Int("stoa.routes_count", len(routes)))
	log.Printf("route-sync: %d routes to push", len(routes))

	syncer := newRouteSyncer(adapter)
	results, syncErr := syncer.Sync(ctx, adminURL, routes)

	if len(results) > 0 {
		if ackErr := a.ReportRouteSyncAck(ctx, results); ackErr != nil {
			log.Printf("route-sync: report ack error: %v", ackErr)
			return
		}
		log.Printf("route-sync: reported %d ack results to CP", len(results))
	}

	if syncErr != nil {
		span.RecordError(syncErr)
		span.SetStatus(codes.Error, "sync routes failed")
		log.Printf("route-sync: push error: %v", syncErr)
		return
	}

	for _, result := range results {
		if result.Status == "failed" {
			a.state.routesRefused(gatewayID)
			return
		}
	}
	a.state.markSynced(gatewayID, routesSynced)
	span.SetStatus(codes.Ok, "routes synced")
	log.Printf("route-sync: pushed %d routes to gateway", len(routes))
}

// removeDeletedRoutes removes the routes of the deployments that are being
// deleted. The route table leaves them out like the deployments in error, whose
// route must stay, and their undeploy event is lost while the stream is down.
func (a *Agent) removeDeletedRoutes(ctx context.Context, adapter adapters.GatewayAdapter, adminURL, gatewayID string) {
	cfg, err := a.cp.FetchConfig(ctx, gatewayID)
	if err != nil {
		log.Printf("route-sync: cannot tell which routes to remove: %v", err)
		return
	}
	var routes []adapters.Route
	for _, dep := range cfg.PendingDeployments {
		if dep.SyncStatus == "deleting" {
			routes = append(routes, adapters.Route{ID: dep.APICatalogID, DeploymentID: dep.ID, Generation: dep.Generation, Removing: true})
		}
	}
	results, err := newRouteSyncer(adapter).Sync(ctx, adminURL, routes)
	if err != nil {
		log.Printf("route-sync: remove error: %v", err)
	}
	if len(results) > 0 {
		if err := a.ReportRouteSyncAck(ctx, results); err != nil {
			log.Printf("route-sync: report ack error: %v", err)
		}
	}
}

// The config response contains deletion tombstones as well as live routes.
// A reconnect can therefore remove a last route without interpreting a
// transient empty legacy route response as an instruction to erase Envoy.
func (a *Agent) reconcileEnvoyRoutes(ctx context.Context, adapter adapters.GatewayAdapter, adminURL, gatewayID string) {
	cfg, err := a.cp.FetchConfig(ctx, gatewayID)
	if err != nil {
		log.Println("route-sync: config fetch failed")
		return
	}
	routes := make([]adapters.Route, 0, len(cfg.PendingDeployments))
	for _, dep := range cfg.PendingDeployments {
		var r adapters.Route
		if json.Unmarshal(dep.DesiredState, &r) != nil {
			log.Println("route-sync: invalid desired state")
			return
		}
		r.DeploymentID = dep.ID
		r.Generation = dep.Generation
		if r.APICatalogID == "" {
			r.APICatalogID = dep.APICatalogID
		}
		if dep.SyncStatus == "deleting" {
			r.Activated = false
			r.Removing = true
		}
		routes = append(routes, r)
	}
	// Call the adapter even for an initial empty table. It protects a known
	// nonempty table from unexplained loss; explicit tombstones may clear it.
	outcome, err := adapter.SyncRoutes(ctx, adminURL, routes)
	results := routeSyncResults(routes, outcome, err)
	if len(results) > 0 {
		if ackErr := a.ReportRouteSyncAck(ctx, results); ackErr != nil {
			log.Println("route-sync: acknowledgement failed")
			return
		}
	}
	if err != nil {
		log.Println("route-sync: Envoy reconciliation failed")
		return
	}
	a.state.markSynced(gatewayID, routesSynced)
}

// StartRouteSync starts a background goroutine that polls CP routes and
// pushes them to the local gateway at the configured interval. Used as the
// fallback when SSE is disabled — see runRouteSyncPolling in loop_sync.go.
func (a *Agent) StartRouteSync(ctx context.Context, adapter adapters.GatewayAdapter, adminURL string, cfg RouteSyncConfig) {
	if adminURL == "" {
		log.Println("route-sync skipped: no gateway admin URL configured")
		return
	}
	interval := cfg.Interval
	if interval == 0 {
		interval = 30 * time.Second
	}
	log.Printf("starting route sync loop (interval=%s)", interval)
	a.loops.Go(func() { runRouteSyncPolling(ctx, a, adapter, adminURL, interval) })
}
