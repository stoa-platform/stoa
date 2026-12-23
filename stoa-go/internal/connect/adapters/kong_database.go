package adapters

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"slices"
)

// syncRoutesPerService writes the routes one by one in a Kong with a database. A
// failure is reported for its route only.
func (k *KongAdapter) syncRoutesPerService(ctx context.Context, adminURL string, routes []Route) SyncResult {
	result := SyncResult{FailedRoutes: map[string]string{}}
	for _, activated := range []bool{false, true} { // a removal can free a name
		for _, route := range routes {
			var err error
			switch {
			case route.Activated != activated:
				continue
			case route.ID == "":
				err = fmt.Errorf("the deployment does not name its API")
			case activated:
				err = k.writeRoute(ctx, adminURL, route)
			default:
				err = k.deleteRoute(ctx, adminURL, route.ID)
			}
			if err != nil {
				log.Printf("kong: route %s: %v", route.Name, err)
				result.FailedRoutes[route.DeploymentID] = err.Error()
			}
		}
	}
	return result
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
// their tags, because the name of an API can change.
func (k *KongAdapter) owned(ctx context.Context, kindURL, routeID string) ([]map[string]interface{}, error) {
	var page struct {
		Data []map[string]interface{} `json:"data"`
	}
	_, err := k.call(ctx, http.MethodGet, kindURL+"?tags="+url.QueryEscape(kongManagedTag+","+kongRouteTagPrefix+routeID), nil, &page)
	return page.Data, err
}

// write creates an entity, or updates it when its fields changed: each write
// makes Kong rebuild its router.
func (k *KongAdapter) write(ctx context.Context, kindURL, name, routeID string, fields map[string]interface{}) error {
	fields["name"] = name
	fields["tags"] = []string{kongManagedTag, kongRouteTagPrefix + routeID}
	existing, err := k.owned(ctx, kindURL, routeID)
	if err != nil {
		return fmt.Errorf("find %s: %w", name, err)
	}
	if len(existing) == 0 {
		var entity map[string]interface{}
		status, err := k.call(ctx, http.MethodGet, kindURL+"/"+url.PathEscape(name), nil, &entity)
		if status == http.StatusNotFound {
			if _, err := k.call(ctx, http.MethodPost, kindURL, fields, nil); err != nil {
				return fmt.Errorf("create %s: %w", name, err)
			}
			return nil
		}
		if err != nil {
			return fmt.Errorf("read %s: %w", name, err)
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
	if _, err := k.call(ctx, http.MethodPatch, fmt.Sprintf("%s/%v", kindURL, existing[0]["id"]), fields, nil); err != nil {
		return fmt.Errorf("update %s: %w", name, err)
	}
	return nil
}

func (k *KongAdapter) deleteRoute(ctx context.Context, adminURL, routeID string) error {
	for _, kind := range []string{"/routes", "/services"} {
		existing, err := k.owned(ctx, adminURL+kind, routeID)
		if err != nil {
			return fmt.Errorf("find the %s to delete: %w", kind[1:], err)
		}
		for _, entity := range existing {
			status, err := k.call(ctx, http.MethodDelete, fmt.Sprintf("%s%s/%v", adminURL, kind, entity["id"]), nil, nil)
			if status == http.StatusBadRequest && kind == "/services" {
				log.Printf("kong: service %v is kept: %v", entity["name"], err) // used by a route made by someone else
			} else if err != nil {
				return fmt.Errorf("delete %v: %w", entity["name"], err)
			}
		}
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
