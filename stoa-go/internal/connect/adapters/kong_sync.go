package adapters

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
)

// SyncRoutes writes the active routes and removes the ones that are not active.
// It leaves alone the routes that are not in the list: the route table does not
// have the deployments in error, whose previous version is still in use.
//
// Without a database, Kong only takes a whole configuration: the current one is
// read, updated and loaded again. A route that cannot be written is reported in
// FailedRoutes; a load that Kong refuses fails as a whole and changes nothing.
func (k *KongAdapter) SyncRoutes(ctx context.Context, adminURL string, routes []Route) (SyncResult, error) {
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
		return result, fmt.Errorf("read kong config: %w", err)
	}
	config, err := parseKongConfig(current.Config)
	if err != nil {
		return result, fmt.Errorf("parse kong config: %w", err)
	}
	before, err := json.Marshal(config)
	if err != nil {
		return result, fmt.Errorf("encode kong config: %w", err)
	}

	for _, route := range routes { // first, because it can free a name
		if route.Activated {
			continue
		}
		id := route.ID
		if id == "" { // a removal only has the catalog id, which is the route id
			id = route.APICatalogID
		}
		if id == "" {
			result.FailedRoutes[route.DeploymentID] = "the route to remove has no id"
			continue
		}
		config.retire(id)
	}
	for _, route := range routes {
		if !route.Activated {
			continue
		}
		if err := config.apply(route); err != nil {
			result.FailedRoutes[route.DeploymentID] = err.Error()
		}
	}

	after, err := json.Marshal(config)
	if err != nil {
		return SyncResult{FailedRoutes: map[string]string{}}, fmt.Errorf("encode kong config: %w", err)
	}
	if bytes.Equal(before, after) {
		return result, nil
	}
	if _, err := k.call(ctx, http.MethodPost, adminURL+"/config", json.RawMessage(after), nil); err != nil {
		return SyncResult{FailedRoutes: map[string]string{}}, fmt.Errorf("load kong config: %w", err)
	}
	return result, nil
}
