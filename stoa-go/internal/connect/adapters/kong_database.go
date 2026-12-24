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
func (k *KongAdapter) syncRoutesPerService(ctx context.Context, adminURL string, routes []Route) (SyncResult, error) {
	plan := planRemovals(routes)
	for _, activated := range []bool{false, true} { // a removal can free a name
		for _, route := range routes {
			if route.Activated != activated || plan.skips(route) {
				continue
			}
			var err error
			if activated {
				err = k.writeRoute(ctx, adminURL, route)
			} else {
				id, _ := retiredID(route) // checked by the plan
				err = k.deleteRoute(ctx, adminURL, id)
			}
			if errors.Is(err, errKongUnreachable) {
				return SyncResult{FailedRoutes: map[string]string{}}, err
			}
			if err != nil {
				log.Printf("kong: route %s: %v", route.Name, err)
				plan.failed[route.DeploymentID] = err.Error()
			}
		}
	}
	plan.failSuperseded(routes)
	return SyncResult{FailedRoutes: plan.failed}, nil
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
	// The service alone is not reachable: the route waits for its protection.
	if route.RequireAuth == nil || *route.RequireAuth {
		if err := k.checkProtected(ctx, adminURL, name); err != nil {
			return err
		}
	}
	return k.write(ctx, adminURL+"/routes", name+"-route", route.ID, kongRouteFields(route, map[string]string{"name": name}))
}

// kongAuthPlugins refuse the requests without a valid credential.
var kongAuthPlugins = []string{
	"basic-auth", "hmac-auth", "jwt", "key-auth", "key-auth-enc", "ldap-auth", "ldap-auth-advanced",
	"mtls-auth", "oauth2", "oauth2-introspection", "openid-connect", "vault-auth",
}

// checkProtected refuses a service that anonymous requests could reach. STOA does
// not install the plugin: it must be enabled for the service or for the whole
// gateway, for every consumer and without an anonymous fallback.
func (k *KongAdapter) checkProtected(ctx context.Context, adminURL, name string) error {
	replaced := map[string]bool{} // a plugin of the service replaces the global one
	for _, pluginsURL := range []string{adminURL + "/services/" + url.PathEscape(name) + "/plugins", adminURL + "/plugins"} {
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
		if status, err := k.call(ctx, http.MethodGet, pluginsURL+"?size=1000", nil, &page); err != nil {
			return kongEntityError("read the plugins of", name, status)
		}
		global := pluginsURL == adminURL+"/plugins"
		for _, plugin := range page.Data {
			if !plugin.Enabled || !slices.Contains(kongAuthPlugins, plugin.Name) || replaced[plugin.Name] ||
				plugin.Route != nil || plugin.Consumer != nil || plugin.ConsumerGroup != nil || (global && plugin.Service != nil) {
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
	// Checked again: what is listed here can be deleted.
	return slices.DeleteFunc(page.Data, func(entity map[string]interface{}) bool { return !own(entity, routeID) }), status, err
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

// deleteRoute removes the entities of an API, and with them the plugins that Kong
// attaches to them. A service that a route made by someone else uses is kept.
func (k *KongAdapter) deleteRoute(ctx context.Context, adminURL, routeID string) error {
	for _, kind := range []string{"/routes", "/services"} {
		existing, status, err := k.owned(ctx, adminURL+kind, routeID)
		if err != nil {
			return kongEntityError("find", "the "+kind[1:]+" to delete", status)
		}
		for _, entity := range existing {
			status, err := k.call(ctx, http.MethodDelete, fmt.Sprintf("%s%s/%v", adminURL, kind, entity["id"]), nil, nil)
			if status == http.StatusBadRequest && kind == "/services" {
				log.Printf("kong: service %v is kept: request refused (HTTP %d)", entity["name"], status) // used by a route made by someone else
			} else if err != nil && status != http.StatusNotFound {
				return kongEntityError("delete", fmt.Sprint(entity["name"]), status)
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
