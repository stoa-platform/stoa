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
// FailedRoutes; a load that Kong refuses fails as a whole and changes nothing.
// So does a current configuration that cannot be used: loading a new one over it
// would erase what others have made.
func (k *KongAdapter) SyncRoutes(ctx context.Context, adminURL string, routes []Route) (SyncResult, error) {
	k.configMu.Lock()
	defer k.configMu.Unlock()
	result := SyncResult{FailedRoutes: map[string]string{}}

	var current struct {
		Config string `json:"config"`
	}
	status, err := k.call(ctx, http.MethodGet, adminURL+"/config", nil, &current)
	if status == http.StatusBadRequest || status == http.StatusNotFound {
		// Kong has a database: /config is not available
		return k.syncRoutesPerService(ctx, adminURL, routes)
	}
	if err != nil {
		return result, kongConfigError("read", status)
	}
	config, err := parseKongConfig(current.Config)
	if err != nil {
		return result, err
	}
	before, err := json.Marshal(config)
	if err != nil {
		return result, fmt.Errorf("encode kong config: %w", err)
	}

	retired := map[string]bool{}
	var superseded []Route
	for _, route := range routes { // first, because it can free a name
		if route.Activated {
			continue
		}
		id, err := retiredID(route)
		if err != nil {
			result.FailedRoutes[route.DeploymentID] = err.Error()
			continue
		}
		// Retiring also drops the plugins, which apply does not write back.
		if slices.ContainsFunc(routes, func(other Route) bool { return other.ID == id && Replaces(other, route) }) {
			superseded = append(superseded, route)
			continue
		}
		config.retire(id)
		retired[id] = true
	}
	for _, route := range routes {
		if !route.Activated || retired[route.ID] {
			continue
		}
		if err := config.apply(route); err != nil {
			result.FailedRoutes[route.DeploymentID] = err.Error()
		}
	}
	// Nothing was removed for these: they are only done if what replaces them is.
	for _, route := range superseded {
		if id, _ := retiredID(route); !retired[id] && !slices.ContainsFunc(routes, func(other Route) bool {
			_, failed := result.FailedRoutes[other.DeploymentID]
			return !failed && other.ID == id && Replaces(other, route)
		}) {
			if _, failed := result.FailedRoutes[route.DeploymentID]; !failed {
				result.FailedRoutes[route.DeploymentID] = "the publication that replaces the route could not be applied"
			}
		}
	}

	after, err := json.Marshal(config)
	if err != nil {
		return SyncResult{FailedRoutes: map[string]string{}}, fmt.Errorf("encode kong config: %w", err)
	}
	if bytes.Equal(before, after) {
		return result, nil
	}
	if status, err := k.call(ctx, http.MethodPost, adminURL+"/config", json.RawMessage(after), nil); err != nil {
		return SyncResult{FailedRoutes: map[string]string{}}, kongConfigError("load", status)
	}
	return result, nil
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
