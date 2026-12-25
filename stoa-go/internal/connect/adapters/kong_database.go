package adapters

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"maps"
	"net"
	"net/http"
	"net/url"
	"regexp"
	"slices"
	"strings"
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

// kongState is what Kong already has, read once before the first publication.
type kongState struct {
	plugins, routes []map[string]interface{}
}

// syncRoutesPerService writes the routes one by one in a Kong with a database. A
// refusal is reported for its route only. When Kong cannot be reached, there is no
// partial result, which would report the other routes as applied. Without its
// plugins and routes, nothing can be published either.
func (k *KongAdapter) syncRoutesPerService(ctx context.Context, adminURL string, routes []Route) (SyncResult, error) {
	plan := planRemovals(routes)
	var state *kongState
	for _, activated := range []bool{false, true} { // a removal can free a name
		for _, route := range routes {
			if route.Activated != activated || plan.skips(route) {
				continue
			}
			var err error
			if activated {
				if state == nil {
					if state, err = k.readState(ctx, adminURL); err != nil {
						return SyncResult{FailedRoutes: map[string]string{}}, err
					}
				}
				err = k.writeRoute(ctx, adminURL, route, state)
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

func (k *KongAdapter) readState(ctx context.Context, adminURL string) (*kongState, error) {
	state := &kongState{}
	for path, entities := range map[string]*[]map[string]interface{}{"/plugins": &state.plugins, "/routes": &state.routes} {
		list, status, err := k.listAll(ctx, adminURL, path+"?size=1000")
		if err != nil {
			return nil, kongEntityError("list", "kong "+path[1:], status)
		}
		*entities = list
	}
	return state, nil
}

// listAll reads every page of a list. An answer without a list is an error: taken for
// an empty one, it would hide what Kong has.
func (k *KongAdapter) listAll(ctx context.Context, adminURL, path string) ([]map[string]interface{}, int, error) {
	var entities []map[string]interface{}
	for next := path; next != ""; {
		var page struct {
			Data []map[string]interface{} `json:"data"`
			Next string                   `json:"next"`
		}
		status, err := k.call(ctx, http.MethodGet, adminURL+next, nil, &page)
		if err == nil && page.Data == nil {
			err = errors.New("kong gave no list")
		}
		if err != nil {
			return nil, status, err
		}
		entities = append(entities, page.Data...)
		next = page.Next
	}
	return entities, http.StatusOK, nil
}

func (k *KongAdapter) writeRoute(ctx context.Context, adminURL string, route Route, state *kongState) error {
	fields, err := kongServiceFields(route)
	if err != nil {
		return err
	}
	if err := checkKongBackend(route, adminURL); err != nil {
		return err
	}
	name := "stoa-" + route.Name
	service, err := k.find(ctx, adminURL, "/services", name, route.ID)
	if err != nil {
		return err
	}
	existing, err := k.find(ctx, adminURL, "/routes", name+"-route", route.ID)
	if err != nil {
		return err
	}
	if err := checkKongPath(route, existing, state.routes); err != nil {
		return err
	}
	// A new service is not reachable without its route: it is created first, so
	// that a plugin can be added to it. An existing one may already be in use.
	if service == nil {
		id, err := k.write(ctx, adminURL+"/services", name, route.ID, nil, fields)
		if err != nil {
			return err
		}
		service = map[string]interface{}{"id": id}
		maps.Copy(service, fields)
	}
	if err := checkKongService(name, service, existing, state.routes); err != nil {
		return err
	}
	if requiresAuth(route) {
		if err := checkKongTenantProtection(name, route.TenantID, state.plugins, service, existing); err != nil {
			return err
		}
	}
	serviceID, err := k.write(ctx, adminURL+"/services", name, route.ID, service, fields)
	if err != nil {
		return err
	}
	routeFields := kongRouteFields(route, map[string]string{"id": serviceID})
	path := kongSegmentPath(strings.TrimRight(route.PathPrefix, "/"))
	routeFields["paths"] = []string{path}
	id, err := k.write(ctx, adminURL+"/routes", name+"-route", route.ID, existing, routeFields)
	if err != nil {
		return errors.Join(err, k.restoreService(ctx, adminURL, name, service, fields))
	}
	// The next routes of this sync must not take its path.
	state.routes = slices.DeleteFunc(state.routes, func(other map[string]interface{}) bool { return other["id"] == id })
	state.routes = append(state.routes, map[string]interface{}{
		"id": id, "paths": []interface{}{path}, "methods": kongList(route.Methods),
		"service": map[string]interface{}{"id": serviceID},
	})
	return nil
}

// restoreService gives a service its previous fields when its route was refused:
// the current route would else send its requests to the new backend.
func (k *KongAdapter) restoreService(ctx context.Context, adminURL, name string, service, fields map[string]interface{}) error {
	if sameKongFields(service, fields) {
		return nil
	}
	previous := map[string]interface{}{}
	for field := range fields {
		previous[field] = service[field]
	}
	if status, err := k.call(ctx, http.MethodPatch, fmt.Sprintf("%s/services/%v", adminURL, service["id"]), previous, nil); err != nil {
		return kongEntityError("restore", name, status)
	}
	return nil
}

// checkKongService refuses a service that another route uses: its requests would go
// to the backend of this API, with a protection that is not checked here.
func checkKongService(name string, service, existing map[string]interface{}, routes []map[string]interface{}) error {
	for _, other := range routes {
		if (existing == nil || other["id"] != existing["id"]) && refersToKong(other["service"], service) {
			return fmt.Errorf("the service %s is used by another route of kong", name)
		}
	}
	return nil
}

// checkKongBackend refuses a backend that is Kong itself, with its Admin API, or the
// metadata service of the host: a tenant chooses the backend, and Kong would open it.
// Private addresses are allowed, most backends have one. The names are not resolved.
func checkKongBackend(route Route, adminURL string) error {
	backend, err := url.Parse(route.BackendURL)
	if err != nil {
		return fmt.Errorf("the backend of %s is not an http(s) URL", route.Name)
	}
	host := strings.ToLower(strings.TrimRight(backend.Hostname(), "."))
	refused := host == "localhost" || strings.HasSuffix(host, ".localhost") || host == "metadata.google.internal"
	if admin, err := url.Parse(adminURL); err == nil && strings.EqualFold(host, admin.Hostname()) {
		refused = true
	}
	if ip := net.ParseIP(host); ip != nil {
		refused = refused || ip.IsLoopback() || ip.IsUnspecified() || ip.IsLinkLocalUnicast() || ip.IsMulticast() || ip.Equal(net.ParseIP("fd00:ec2::254"))
	} else if last := host[strings.LastIndex(host, ".")+1:]; strings.Contains(host, ":") || (last != "" && last[0] >= '0' && last[0] <= '9') {
		refused = true // another way to write an address, such as 127.1, 0x7f000001 or fe80::1%eth0
	}
	if refused {
		return fmt.Errorf("the backend of %s is not allowed", route.Name)
	}
	return nil
}

// kongSegmentEnd ends a path at a segment: Kong compares the plain paths character
// by character, so that /apis/orders would also get the requests of /apis/orders-v2.
const kongSegmentEnd = "(?:/|$)"

// kongPlainPath has no character that Kong decodes, or that needs encoding.
var kongPlainPath = regexp.MustCompile(`^(/[A-Za-z0-9._~-]+)+$`)

// kongSegmentPath returns the regular expression of a path and of what is below it.
func kongSegmentPath(path string) string {
	return "~" + regexp.QuoteMeta(path) + kongSegmentEnd
}

// checkKongPath refuses a route that would share requests with another one of Kong.
// The path only holds the id of the API in its tenant, so two tenants can have the
// same: one would get the requests, and the credentials, of the other. So it would
// with a path below the other. Only a default route can be there, for the requests
// that no other route takes.
func checkKongPath(route Route, existing map[string]interface{}, routes []map[string]interface{}) error {
	path := strings.TrimRight(route.PathPrefix, "/")
	if path == "" {
		return fmt.Errorf("the route %s has no path", route.Name)
	}
	if !kongPlainPath.MatchString(path) || strings.Contains(path+"/", "/./") || strings.Contains(path+"/", "/../") {
		return fmt.Errorf("the path of the route %s is not supported", route.Name)
	}
	for _, other := range routes {
		if existing != nil && other["id"] == existing["id"] {
			continue
		}
		methods := kongTexts(other["methods"]) // none means all of them, on both sides
		if len(methods) > 0 && len(route.Methods) > 0 && !slices.ContainsFunc(methods, func(method string) bool { return slices.Contains(route.Methods, method) }) {
			continue
		}
		if expression, _ := other["expression"].(string); expression != "" {
			return fmt.Errorf("the path %s cannot be compared with a route of kong that has an expression", route.PathPrefix)
		}
		paths := kongTexts(other["paths"])
		if len(paths) == 0 && !kongStreams(other) {
			paths = []string{"/"} // every path
		}
		fallback := kongFallback(route, other)
		if slices.ContainsFunc(paths, func(taken string) bool { return !(taken == "/" && fallback) && kongPathsOverlap(path, taken) }) {
			return fmt.Errorf("the path %s is already taken by another route of kong, or cannot be told apart from its paths", route.PathPrefix)
		}
	}
	return nil
}

// kongFallback tells whether Kong prefers our route to another one that takes every
// path. It counts the criteria of a route before it looks at the paths, so a host or
// a header can win over our path, or lose the requests that it was made for.
func kongFallback(route Route, other map[string]interface{}) bool {
	for _, criterion := range []string{"hosts", "headers", "snis", "sources", "destinations"} {
		switch value := other[criterion].(type) {
		case nil:
		case []interface{}:
			if len(value) > 0 {
				return false
			}
		case map[string]interface{}:
			if len(value) > 0 {
				return false
			}
		default:
			return false
		}
	}
	return len(kongTexts(other["methods"])) == 0 || len(route.Methods) > 0
}

// kongStreams tells whether a route only takes connections that are not HTTP.
func kongStreams(route map[string]interface{}) bool {
	protocols := kongTexts(route["protocols"])
	return len(protocols) > 0 && !slices.ContainsFunc(protocols, func(protocol string) bool {
		return !slices.Contains([]string{"tcp", "tls", "tls_passthrough", "udp"}, protocol)
	})
}

// kongPathsOverlap tells whether a request can match both a path, up to the end of
// a segment, and a path of Kong. In doubt, they overlap.
func kongPathsOverlap(path, taken string) bool {
	if expression, ok := strings.CutPrefix(taken, "~"); ok {
		segment := strings.ReplaceAll(strings.TrimSuffix(expression, kongSegmentEnd), `\`, "")
		if kongSegmentPath(segment) == taken { // a path that is written here
			return strings.HasPrefix(path+"/", segment+"/") || strings.HasPrefix(segment+"/", path+"/")
		}
		taken = "" // not known: every request can match
		// Kong only ties the first alternative to the start of the path.
		if parsed, err := regexp.Compile(expression); err == nil && !strings.Contains(expression, "|") {
			taken, _ = parsed.LiteralPrefix()
		}
	}
	taken, _, _ = strings.Cut(taken, "%") // Kong decodes what follows
	return strings.HasPrefix(path, taken) || strings.HasPrefix(taken, path+"/")
}

func kongList(texts []string) []interface{} {
	list := make([]interface{}, len(texts))
	for i, text := range texts {
		list[i] = text
	}
	return list
}

// owned lists the entities that were made here for an API. They are found by
// their tags, because the name of an API can change. It also returns the status.
func (k *KongAdapter) owned(ctx context.Context, adminURL, kind, routeID string) ([]map[string]interface{}, int, error) {
	entities, status, err := k.listAll(ctx, adminURL, kind+"?tags="+url.QueryEscape(kongManagedTag+","+kongRouteTagPrefix+routeID))
	// Checked again: what is listed here can be deleted.
	entities = slices.DeleteFunc(entities, func(entity map[string]interface{}) bool { return !own(entity, routeID) })
	if slices.ContainsFunc(entities, func(entity map[string]interface{}) bool { id, _ := entity["id"].(string); return id == "" }) {
		return nil, status, errors.New("kong gave an entity without an id")
	}
	return entities, status, err
}

// find returns the entity of an API, or nil.
func (k *KongAdapter) find(ctx context.Context, adminURL, kind, name, routeID string) (map[string]interface{}, error) {
	existing, status, err := k.owned(ctx, adminURL, kind, routeID)
	if err != nil {
		return nil, kongEntityError("find", name, status)
	}
	if len(existing) > 0 {
		return existing[0], nil
	}
	var entity map[string]interface{}
	status, err = k.call(ctx, http.MethodGet, adminURL+kind+"/"+url.PathEscape(name), nil, &entity)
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

// deleteRoute removes the entities of an API, and with them the plugins that Kong
// attaches to them. A service that a route made by someone else uses is kept.
func (k *KongAdapter) deleteRoute(ctx context.Context, adminURL, routeID string) error {
	for _, kind := range []string{"/routes", "/services"} {
		existing, status, err := k.owned(ctx, adminURL, kind, routeID)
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
