package adapters

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
)

// SyncRoutes writes the active routes and removes the ones that are not active.
// It leaves alone the routes that are not in the list: the route table does not
// have the deployments in error, whose previous version is still in use.
//
// Without a database, Kong only takes a whole configuration: the current one is
// read, updated and loaded again. A route that cannot be written is reported in
// FailedRoutes. Kong refuses a load as a whole, without telling which route is
// wrong: the routes are then loaded one by one.
func (k *KongAdapter) SyncRoutes(ctx context.Context, adminURL string, routes []Route) (SyncResult, error) {
	k.configMu.Lock()
	defer k.configMu.Unlock()
	var current struct {
		Config string `json:"config"`
	}
	status, err := k.call(ctx, http.MethodGet, adminURL+"/config", nil, &current)
	if status == http.StatusBadRequest || status == http.StatusNotFound {
		// Kong has a database: /config is not available
		return k.syncRoutesPerService(ctx, adminURL, routes), nil
	}
	if err != nil {
		return SyncResult{FailedRoutes: map[string]string{}}, fmt.Errorf("read kong config: %w", err)
	}
	result, _, status, err := k.loadRoutes(ctx, adminURL, current.Config, routes)
	if status != http.StatusBadRequest {
		return result, err
	}
	config := current.Config
	result = SyncResult{FailedRoutes: map[string]string{}}
	for _, activated := range []bool{false, true} { // a removal can free a name
		for _, route := range routes {
			if route.Activated != activated {
				continue
			}
			one, next, status, err := k.loadRoutes(ctx, adminURL, config, []Route{route})
			switch {
			case status == http.StatusBadRequest:
				result.FailedRoutes[route.DeploymentID] = err.Error()
			case err != nil:
				return result, err
			default:
				config = next
				maps.Copy(result.FailedRoutes, one.FailedRoutes)
			}
		}
	}
	return result, nil
}

// loadRoutes updates a configuration and loads it if it changed. It returns the
// new configuration and, when Kong refuses it, the status of the answer.
func (k *KongAdapter) loadRoutes(ctx context.Context, adminURL, current string, routes []Route) (SyncResult, string, int, error) {
	result := SyncResult{FailedRoutes: map[string]string{}}
	config, err := parseKongConfig(current)
	if err != nil {
		return result, "", 0, fmt.Errorf("parse kong config: %w", err)
	}
	before, err := json.Marshal(config)
	if err != nil {
		return result, "", 0, fmt.Errorf("encode kong config: %w", err)
	}

	for _, route := range routes { // first, because it can free a name
		if route.ID == "" {
			result.FailedRoutes[route.DeploymentID] = "the deployment does not name its API"
		} else if !route.Activated {
			config.retire(route.ID)
		}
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
		return result, "", 0, fmt.Errorf("encode kong config: %w", err)
	}
	if bytes.Equal(before, after) {
		return result, current, 0, nil
	}
	if status, err := k.call(ctx, http.MethodPost, adminURL+"/config", json.RawMessage(after), nil); err != nil {
		return SyncResult{FailedRoutes: map[string]string{}}, "", status, fmt.Errorf("load kong config: %w", err)
	}
	return result, string(after), 0, nil
}
