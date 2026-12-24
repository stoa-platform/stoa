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
	fields, err := kongServiceFields(route)
	if err != nil {
		return err
	}
	name := "stoa-" + route.Name
	service, err := k.find(ctx, adminURL+"/services", name, route.ID)
	if err != nil {
		return err
	}
	serviceID, err := k.write(ctx, adminURL+"/services", name, route.ID, service, fields)
	if err != nil {
		return err
	}
	existing, err := k.find(ctx, adminURL+"/routes", name+"-route", route.ID)
	if err != nil {
		return err
	}
	// The service alone is not reachable: the route waits for its protection.
	if route.RequireAuth == nil || *route.RequireAuth {
		if err := k.checkProtected(ctx, adminURL, name, serviceID, existing); err != nil {
			return err
		}
	}
	_, err = k.write(ctx, adminURL+"/routes", name+"-route", route.ID, existing, kongRouteFields(route, map[string]string{"id": serviceID}))
	return err
}

// kongAuthPlugins refuse the requests without a valid credential.
var kongAuthPlugins = []string{
	"basic-auth", "hmac-auth", "jwt", "key-auth", "key-auth-enc", "ldap-auth", "ldap-auth-advanced",
	"mtls-auth", "oauth2", "oauth2-introspection", "openid-connect", "vault-auth",
}

// checkProtected refuses a route that anonymous requests could reach. STOA does
// not install the plugin: it must be enabled for the route, its service or the
// whole gateway, for every consumer and without an anonymous fallback.
func (k *KongAdapter) checkProtected(ctx context.Context, adminURL, name, serviceID string, route map[string]interface{}) error {
	type scope struct {
		url              string
		ofRoute, ofOwner bool // what its plugins may be attached to
	}
	// By priority: a plugin replaces the one of the same type in the next scopes.
	scopes := []scope{
		{adminURL + "/services/" + url.PathEscape(serviceID) + "/plugins", false, true},
		{adminURL + "/plugins", false, false},
	}
	if route != nil {
		scopes = slices.Insert(scopes, 0, scope{fmt.Sprintf("%s/routes/%v/plugins", adminURL, route["id"]), true, true})
	}
	replaced := map[string]bool{}
	for _, scope := range scopes {
		var page struct {
			Data []struct {
				Name          string      `json:"name"`
				Enabled       bool        `json:"enabled"`
				Service       interface{} `json:"service"`
				Route         interface{} `json:"route"`
				Consumer      interface{} `json:"consumer"`
				ConsumerGroup interface{} `json:"consumer_group"`
				Config        struct {
					Anonymous interface{} `json:"anonymous"`
				} `json:"config"`
			} `json:"data"`
		}
		if status, err := k.call(ctx, http.MethodGet, scope.url+"?size=1000", nil, &page); err != nil {
			return kongEntityError("read the plugins of", name, status)
		}
		for _, plugin := range page.Data {
			if !plugin.Enabled || !slices.Contains(kongAuthPlugins, plugin.Name) || replaced[plugin.Name] ||
				plugin.Consumer != nil || plugin.ConsumerGroup != nil ||
				(plugin.Route != nil && !scope.ofRoute) || (plugin.Service != nil && !scope.ofOwner) {
				continue
			}
			if plugin.Config.Anonymous == nil || plugin.Config.Anonymous == "" {
				return nil
			}
			replaced[plugin.Name] = true
		}
	}
	return fmt.Errorf("%s requires authentication, and no authentication plugin of kong protects it", name)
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

// find returns the entity of an API, or nil.
func (k *KongAdapter) find(ctx context.Context, kindURL, name, routeID string) (map[string]interface{}, error) {
	existing, status, err := k.owned(ctx, kindURL, routeID)
	if err != nil {
		return nil, kongEntityError("find", name, status)
	}
	if len(existing) > 0 {
		return existing[0], nil
	}
	var entity map[string]interface{}
	status, err = k.call(ctx, http.MethodGet, kindURL+"/"+url.PathEscape(name), nil, &entity)
	if status == http.StatusNotFound {
		return nil, nil
	}
	if err != nil {
		return nil, kongEntityError("read", name, status)
	}
	// An earlier version did not name the API in the tags.
	if tags, _ := entity["tags"].([]interface{}); len(tags) != 1 || tags[0] != kongManagedTag {
		return nil, fmt.Errorf("the name %s is already taken in kong", name)
	}
	return entity, nil
}

// write creates an entity, or updates it when its fields changed: each write
// makes Kong rebuild its router. It returns the id that Kong gave to the entity.
func (k *KongAdapter) write(ctx context.Context, kindURL, name, routeID string, entity, fields map[string]interface{}) (string, error) {
	fields["name"] = name
	fields["tags"] = []string{kongManagedTag, kongRouteTagPrefix + routeID}
	action, method, entityURL := "create", http.MethodPost, kindURL
	if entity != nil {
		if sameKongFields(entity, fields) {
			return fmt.Sprint(entity["id"]), nil
		}
		action, method, entityURL = "update", http.MethodPatch, fmt.Sprintf("%s/%v", kindURL, entity["id"])
	}
	var written struct {
		ID string `json:"id"`
	}
	status, err := k.call(ctx, method, entityURL, fields, &written)
	if err != nil || written.ID == "" {
		return "", kongEntityError(action, name, status)
	}
	return written.ID, nil
}

// sameKongFields tells whether the entity already has the fields. Kong may give
// a list back in another order.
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
		if text(entity[name]) != text(value) {
			return false
		}
	}
	return true
}
