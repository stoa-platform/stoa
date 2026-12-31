package connect

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"log"
	"os"
	"slices"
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

	_, isKong := adapter.(*adapters.KongAdapter)
	_, isWebMethods := adapter.(*adapters.WebMethodsAdapter)
	if isKong && gatewayID == "" {
		// No route can be matched with this gateway.
		span.SetStatus(codes.Error, "gateway not registered")
		log.Println("route-sync: skipped, the gateway is not registered")
		return
	}

	// Read before the live routes: an API published again in between is then
	// removed and written back, instead of being removed after its publication.
	var removals []adapters.Route
	if isKong || (isWebMethods && gatewayID != "") {
		var err error
		if removals, err = a.fetchRemovals(ctx, gatewayID); err != nil {
			span.RecordError(err)
			span.SetStatus(codes.Error, "fetch removals failed")
			log.Printf("route-sync: fetch removals error: %v", err)
			return
		}
	}

	routes, err := a.FetchRoutes(ctx)
	if err != nil {
		span.RecordError(err)
		span.SetStatus(codes.Error, "fetch routes failed")
		log.Printf("route-sync: fetch error: %v", err)
		return
	}
	if isKong {
		// The control plane filters by name, which can match another gateway. Only
		// a route that names this one is synced. The others are not acknowledged:
		// their deployment may belong to another gateway.
		received := len(routes)
		routes = slices.DeleteFunc(routes, func(r adapters.Route) bool {
			return r.GatewayInstanceID != gatewayID
		})
		if refused := received - len(routes); refused > 0 {
			log.Printf("route-sync: refused %d routes that do not name this gateway", refused)
		}
	}
	routes = append(routes, removals...)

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
		if isWebMethods && slices.ContainsFunc(results, func(r SyncedRouteResult) bool {
			return r.Status == "failed" && isRemoval(routes, r.DeploymentID)
		}) {
			a.state.removalRefused(gatewayID)
		}
		return
	}

	refused := slices.DeleteFunc(results, func(r SyncedRouteResult) bool { return r.Status != "failed" })
	for _, result := range refused {
		span.RecordError(errors.New(result.Error))
		span.SetStatus(codes.Error, "the gateway refused a route")
		log.Printf("route-sync: deployment %s failed: %s", result.DeploymentID, result.Error)
	}
	switch {
	case slices.ContainsFunc(refused, func(r SyncedRouteResult) bool { return isRemoval(routes, r.DeploymentID) }):
		a.state.removalRefused(gatewayID)
		return
	case len(refused) > 0:
		a.state.routesRefused(gatewayID)
		return
	}
	a.state.markSynced(gatewayID, routesSynced)
	span.SetStatus(codes.Ok, "routes synced")
	log.Printf("route-sync: pushed %d routes to gateway", len(routes))
}

// isRemoval tells whether a deployment of a batch is being deleted or deactivated.
func isRemoval(routes []adapters.Route, deploymentID string) bool {
	return slices.ContainsFunc(routes, func(r adapters.Route) bool { return r.DeploymentID == deploymentID && !r.Activated })
}

// fetchRemovals returns the deployments being deleted, which the route table
// does not list.
func (a *Agent) fetchRemovals(ctx context.Context, gatewayID string) ([]adapters.Route, error) {
	cfg, err := a.cp.FetchConfig(ctx, gatewayID)
	if err != nil {
		return nil, err
	}
	if cfg.GatewayID == "" || cfg.GatewayID != gatewayID {
		return nil, errors.New("the configuration does not name this gateway")
	}
	var removals []adapters.Route
	for _, dep := range cfg.PendingDeployments {
		if dep.SyncStatus == "deleting" {
			name := dep.apiName()
			removals = append(removals, adapters.Route{
				DeploymentID: dep.ID,
				APICatalogID: dep.APICatalogID,
				Name:         name,
				NameInUse: slices.ContainsFunc(cfg.PendingDeployments, func(other PendingDeployment) bool {
					return other.SyncStatus != "deleting" && adapters.WebMethodsAPIName(other.apiName()) == adapters.WebMethodsAPIName(name)
				}),
				Generation:        dep.Generation,
				Activated:         false,
				Removing:          true,
				GatewayInstanceID: gatewayID,
			})
		}
	}
	return removals, nil
}

// apiName returns the name that the route table gives to the API of a deployment.
func (d PendingDeployment) apiName() string {
	var state struct {
		Name       string `json:"api_name"`
		LegacyName string `json:"apiName"`
	}
	_ = json.Unmarshal(d.DesiredState, &state) // without a name, the removal is refused
	return cmp.Or(state.Name, state.LegacyName)
}

// reconcileRemoval checks a removal received as an event, which can be late or
// replayed, against the current state of the control plane. It returns the routes
// to sync: the removal, and the newer publications of the same API, if any.
//
// The route table does not list every deployment, such as those in error. Without
// a newer publication, the removal must therefore still be pending.
//
// The removal must name its gateway, and only a publication on the same one counts:
// a route that names another gateway, or none, does not replace anything.
//
// The errors are acknowledged and logged: they do not quote any response.
func (a *Agent) reconcileRemoval(ctx context.Context, catalogID string, removal adapters.Route) ([]adapters.Route, error) {
	if catalogID == "" || removal.APICatalogID != catalogID {
		return nil, errors.New("the removal does not identify a single API")
	}
	gatewayID := removal.GatewayInstanceID
	if gatewayID == "" {
		return nil, errors.New("the removal does not identify its gateway")
	}
	// In this order for the same reason as in RunRouteSync.
	pending, err := a.fetchRemovals(ctx, gatewayID)
	if err != nil {
		return nil, errors.New("the pending removals could not be read")
	}
	current, err := a.FetchRoutes(ctx)
	if err != nil {
		return nil, errors.New("the current routes could not be read")
	}
	batch := []adapters.Route{removal}
	for _, route := range current {
		if route.GatewayInstanceID != gatewayID {
			continue
		}
		if route.ID == catalogID && adapters.Replaces(route, removal) {
			batch = append(batch, route)
		}
	}
	if len(batch) == 1 && !slices.ContainsFunc(pending, func(p adapters.Route) bool {
		return p.DeploymentID == removal.DeploymentID && p.APICatalogID == catalogID && p.Generation >= removal.Generation
	}) {
		return nil, errors.New("the removal is not pending anymore")
	}
	return batch, nil
}

// confirmDeactivation checks a deactivation received as an event against the
// current state of the control plane: applying it drops the route and its access
// policies. The same deployment must be listed as inactive on the same gateway,
// at least as recent as the event.
//
// The errors are acknowledged and logged: they do not quote any response.
func (a *Agent) confirmDeactivation(ctx context.Context, catalogID string, inactive adapters.Route) error {
	if catalogID == "" || inactive.APICatalogID != catalogID || (inactive.ID != "" && inactive.ID != catalogID) {
		return errors.New("the deactivation does not identify a single API")
	}
	if inactive.DeploymentID == "" || inactive.GatewayInstanceID == "" {
		return errors.New("the deactivation does not identify its deployment")
	}
	current, err := a.FetchRoutes(ctx)
	if err != nil {
		return errors.New("the current routes could not be read")
	}
	if !slices.ContainsFunc(current, func(r adapters.Route) bool {
		return r.DeploymentID == inactive.DeploymentID && r.GatewayInstanceID == inactive.GatewayInstanceID &&
			(r.ID == catalogID || r.APICatalogID == catalogID) && !r.Activated && r.Generation >= inactive.Generation
	}) {
		return errors.New("the deactivation is not confirmed by the control plane")
	}
	return nil
}

// currentPublication returns the route to publish for a publication received as an
// event. The event can have waited while its deployment was removed or changed, and
// publishing it would then bring a removed route back: the control plane must still
// list the deployment as active on the same gateway, and what it lists is written.
//
// On error the received route is returned, to acknowledge it. The errors are
// acknowledged and logged: they do not quote any response.
func (a *Agent) currentPublication(ctx context.Context, catalogID string, published adapters.Route) (adapters.Route, error) {
	if catalogID == "" || published.ID != catalogID || published.APICatalogID != catalogID {
		return published, errors.New("the publication does not identify a single API")
	}
	current, err := a.FetchRoutes(ctx)
	if err != nil {
		return published, errors.New("the current routes could not be read")
	}
	i := slices.IndexFunc(current, func(r adapters.Route) bool {
		return r.DeploymentID == published.DeploymentID && r.GatewayInstanceID == published.GatewayInstanceID &&
			r.ID == catalogID && r.Activated && r.Generation >= published.Generation
	})
	if i < 0 {
		return published, errors.New("the publication is not confirmed by the control plane")
	}
	return current[i], nil
}

// statesActivation tells whether a desired state says if the route is active. A
// missing or null field would otherwise read as inactive, and remove the route.
func statesActivation(desiredState json.RawMessage) bool {
	var state struct {
		Activated *bool `json:"activated"`
	}
	return json.Unmarshal(desiredState, &state) == nil && state.Activated != nil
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
