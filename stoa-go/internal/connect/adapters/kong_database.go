package adapters

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"slices"
)

// errKongUnreachable is not the failure of one route.
var errKongUnreachable = errors.New("sync kong routes: gateway unreachable")

// kongEntityError describes a failed request without the text of Kong, which can
// quote what was sent.
func kongEntityError(action, name string, status int) error {
	switch {
	case status == 0:
		return errKongUnreachable
	case status >= 200 && status <= 299:
		return fmt.Errorf("%s %s: the answer is not valid (HTTP %d)", action, name, status)
	}
	return fmt.Errorf("%s %s: request refused (HTTP %d)", action, name, status)
}

// syncRoutesPerService writes the routes one by one in a Kong with a database. A
// refusal is reported for its route only. When Kong cannot be reached, there is no
// partial result, which would report the other routes as applied.
// It cannot remove a route: a removal or a deactivation is reported as failed.
func (k *KongAdapter) syncRoutesPerService(ctx context.Context, adminURL string, routes []Route) (SyncResult, error) {
	result := SyncResult{FailedRoutes: map[string]string{}}
	for _, route := range routes {
		err := errors.New("removing a route is not supported on a kong with a database")
		if route.Activated {
			err = k.writeRoute(ctx, adminURL, route)
		}
		if errors.Is(err, errKongUnreachable) {
			return SyncResult{FailedRoutes: map[string]string{}}, err
		}
		if err != nil {
			log.Printf("kong: route %s: %v", route.Name, err)
			result.FailedRoutes[route.DeploymentID] = err.Error()
		}
	}
	return result, nil
}

func (k *KongAdapter) writeRoute(ctx context.Context, adminURL string, route Route) error {
	service, err := kongServiceFields(route)
	if err != nil {
		return err
	}
	name := "stoa-" + route.Name
	if err := k.write(ctx, adminURL+"/services", name, route.ID, service); err != nil {
		return err
	}
	return k.write(ctx, adminURL+"/routes", name+"-route", route.ID, kongRouteFields(route, map[string]string{"name": name}))
}

// owned lists the entities that were made here for an API. They are found by
// their tags, because the name of an API can change. It also returns the status.
func (k *KongAdapter) owned(ctx context.Context, kindURL, routeID string) ([]map[string]interface{}, int, error) {
	var page struct {
		Data []map[string]interface{} `json:"data"`
	}
	status, err := k.call(ctx, http.MethodGet, kindURL+"?tags="+url.QueryEscape(kongManagedTag+","+kongRouteTagPrefix+routeID), nil, &page)
	return page.Data, status, err
}

// write creates an entity, or updates it when its fields changed: each write
// makes Kong rebuild its router.
func (k *KongAdapter) write(ctx context.Context, kindURL, name, routeID string, fields map[string]interface{}) error {
	fields["name"] = name
	fields["tags"] = []string{kongManagedTag, kongRouteTagPrefix + routeID}
	existing, status, err := k.owned(ctx, kindURL, routeID)
	if err != nil {
		return kongEntityError("find", name, status)
	}
	if len(existing) == 0 {
		var entity map[string]interface{}
		status, err := k.call(ctx, http.MethodGet, kindURL+"/"+url.PathEscape(name), nil, &entity)
		if status == http.StatusNotFound {
			if status, err := k.call(ctx, http.MethodPost, kindURL, fields, nil); err != nil {
				return kongEntityError("create", name, status)
			}
			return nil
		}
		if err != nil {
			return kongEntityError("read", name, status)
		}
		// An earlier version did not name the API in the tags.
		if tags, _ := entity["tags"].([]interface{}); len(tags) != 1 || tags[0] != kongManagedTag {
			return fmt.Errorf("the name %s is already taken in kong", name)
		}
		existing = append(existing, entity)
	}
	if sameKongFields(existing[0], fields) {
		return nil
	}
	if status, err := k.call(ctx, http.MethodPatch, fmt.Sprintf("%s/%v", kindURL, existing[0]["id"]), fields, nil); err != nil {
		return kongEntityError("update", name, status)
	}
	return nil
}

// sameKongFields tells whether the entity already has the fields. Kong may give
// a list back in another order, and refers to the service by id.
func sameKongFields(entity, fields map[string]interface{}) bool {
	text := func(value interface{}) string {
		data, _ := json.Marshal(value)
		var list []string
		if json.Unmarshal(data, &list) == nil && len(list) > 1 {
			slices.Sort(list)
			return fmt.Sprintf("%q", list)
		}
		return string(data)
	}
	for name, value := range fields {
		if name != "service" && text(entity[name]) != text(value) {
			return false
		}
	}
	return true
}
