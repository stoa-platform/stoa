package adapters

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"slices"
)

// SyncRoutes writes the active routes and removes the ones that are not active.
// It leaves alone the routes that are not in the list: the route table does not
// have the deployments in error, whose previous version is still in use.
//
// Without a database, Kong only takes a whole configuration: the current one is
// read, updated and loaded again. A route that cannot be written is reported in
// FailedRoutes. Kong refuses a load as a whole, without telling which route is
// wrong: the routes are then loaded one by one. A current configuration that
// cannot be used is an error: loading a new one over it would erase what others
// have made.
func (k *KongAdapter) SyncRoutes(ctx context.Context, adminURL string, routes []Route) (SyncResult, error) {
	k.configMu.Lock()
	defer k.configMu.Unlock()
	none := SyncResult{FailedRoutes: map[string]string{}}

	config, status, err := k.readConfig(ctx, adminURL)
	if status == http.StatusBadRequest || status == http.StatusNotFound {
		// Kong has a database: /config is not available
		return k.syncRoutesPerService(ctx, adminURL, routes)
	}
	if err != nil {
		return none, err
	}

	plan := planRemovals(routes)
	_, status, err = k.loadRoutes(ctx, adminURL, config, plan, routes)
	if status == http.StatusBadRequest {
		plan = planRemovals(routes) // without the failures of the refused load
		err = k.loadOneByOne(ctx, adminURL, config, plan, routes)
	}
	if err != nil {
		// Without a partial result, which would report the other routes as applied.
		return none, err
	}
	plan.failSuperseded(routes)
	return SyncResult{FailedRoutes: plan.failed}, nil
}

// loadOneByOne loads each route on top of the ones that Kong accepted. Once a route
// is loaded, an error no longer fails the whole batch: only the routes that were not
// loaded are reported as failed.
func (k *KongAdapter) loadOneByOne(ctx context.Context, adminURL, config string, plan removalPlan, routes []Route) error {
	loaded := false
	var broken error
	for _, activated := range []bool{false, true} { // a removal can free a name
		for _, route := range routes {
			if route.Activated != activated {
				continue
			}
			if broken != nil {
				if _, failed := plan.failed[route.DeploymentID]; !failed && !plan.skips(route) {
					plan.failed[route.DeploymentID] = "not loaded after an error: " + broken.Error()
				}
				continue
			}
			changed, status, err := k.loadRoutes(ctx, adminURL, config, plan, []Route{route})
			switch {
			case status == http.StatusBadRequest:
				plan.failed[route.DeploymentID] = err.Error()
			case err != nil && !loaded:
				return err
			case err != nil:
				plan.failed[route.DeploymentID] = err.Error()
				broken = err
			case changed: // read again, with the ids that Kong gave to the new entities
				loaded = true
				config, _, broken = k.readConfig(ctx, adminURL)
			}
		}
	}
	return nil
}

func (k *KongAdapter) readConfig(ctx context.Context, adminURL string) (string, int, error) {
	var current struct {
		Config string `json:"config"`
	}
	status, err := k.call(ctx, http.MethodGet, adminURL+"/config", nil, &current)
	if err != nil {
		return "", status, kongConfigError("read", status)
	}
	return current.Config, status, nil
}

// loadRoutes updates a configuration and loads it if it changed. When Kong refuses
// it, the status of the answer is returned. A route that cannot be written is added
// to the failures of the plan.
func (k *KongAdapter) loadRoutes(ctx context.Context, adminURL, current string, plan removalPlan, routes []Route) (bool, int, error) {
	config, err := parseKongConfig(current)
	if err != nil {
		return false, 0, err
	}
	before, err := json.Marshal(config)
	if err != nil {
		return false, 0, fmt.Errorf("encode kong config: %w", err)
	}

	for _, route := range routes { // first, because it can free a name
		if !route.Activated && !plan.skips(route) {
			id, _ := retiredID(route) // checked by the plan
			config.retire(id)
		}
	}
	for _, route := range routes {
		if !route.Activated || plan.skips(route) {
			continue
		}
		if err := config.apply(route); err != nil {
			plan.failed[route.DeploymentID] = err.Error()
		}
	}

	after, err := json.Marshal(config)
	if err != nil {
		return false, 0, fmt.Errorf("encode kong config: %w", err)
	}
	if bytes.Equal(before, after) {
		return false, 0, nil
	}
	if status, err := k.call(ctx, http.MethodPost, adminURL+"/config", json.RawMessage(after), nil); err != nil {
		return false, status, kongConfigError("load", status)
	}
	return true, 0, nil
}

// removalPlan tells which APIs a batch removes from Kong, with or without a database.
type removalPlan struct {
	retired    map[string]bool // by API
	superseded []Route         // removals that a newer publication of the batch replaces
	failed     map[string]string
}

func planRemovals(routes []Route) removalPlan {
	plan := removalPlan{retired: map[string]bool{}, failed: map[string]string{}}
	for _, route := range routes {
		if route.Activated {
			continue
		}
		id, err := retiredID(route)
		if err != nil {
			plan.failed[route.DeploymentID] = err.Error()
			continue
		}
		// Retiring also drops the plugins, which a publication does not write back.
		if slices.ContainsFunc(routes, func(other Route) bool { return other.ID == id && Replaces(other, route) }) {
			plan.superseded = append(plan.superseded, route)
			continue
		}
		plan.retired[id] = true
	}
	return plan
}

// skips tells whether there is nothing to do for a route: its API is retired by a
// more recent removal, or its removal is refused or replaced.
func (p removalPlan) skips(route Route) bool {
	if route.Activated {
		return p.retired[route.ID]
	}
	id, err := retiredID(route)
	return err != nil || !p.retired[id]
}

// failSuperseded completes the failures once the publications are written. Nothing
// was removed for a replaced removal: it is only done if what replaces it is.
func (p removalPlan) failSuperseded(routes []Route) {
	for _, route := range p.superseded {
		if id, _ := retiredID(route); !p.retired[id] && !slices.ContainsFunc(routes, func(other Route) bool {
			_, failed := p.failed[other.DeploymentID]
			return !failed && other.ID == id && Replaces(other, route)
		}) {
			if _, failed := p.failed[route.DeploymentID]; !failed {
				p.failed[route.DeploymentID] = "the publication that replaces the route could not be applied"
			}
		}
	}
}

// kongConfigError describes a failed /config request without the text of Kong or
// of the transport, which can quote the configuration.
func kongConfigError(action string, status int) error {
	switch {
	case status == 0:
		return fmt.Errorf("%s kong config: gateway unreachable", action)
	case status >= 200 && status <= 299:
		return fmt.Errorf("%s kong config: the answer is not valid (HTTP %d)", action, status)
	}
	return fmt.Errorf("%s kong config: request refused (HTTP %d)", action, status)
}

// retiredID returns the id of the API whose entities go away with a route that is
// not active. An explicit removal goes by the catalog id only. Any route that names
// two APIs is refused. The deployment id is not compared: it identifies the
// deployment, not the API, and always differs from the id of the route.
func retiredID(route Route) (string, error) {
	if route.ID != "" && route.APICatalogID != "" && route.ID != route.APICatalogID {
		return "", errors.New("the route to remove has contradictory ids")
	}
	id := route.ID
	if route.Removing || id == "" {
		id = route.APICatalogID
	}
	if id == "" {
		return "", errors.New("the route to remove has no id")
	}
	return id, nil
}

// Replaces tells whether an active route is more recent than the removal of the
// same API. Generations only compare within a deployment: a new one starts again
// at 1, and only exists once the previous one is gone.
func Replaces(active, removal Route) bool {
	return active.Activated && (active.DeploymentID != removal.DeploymentID || active.Generation > removal.Generation)
}
