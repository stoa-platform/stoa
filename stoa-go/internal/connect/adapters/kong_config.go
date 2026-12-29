package adapters

import (
	"errors"
	"fmt"
	"maps"
	"net/url"
	"slices"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"
)

// kongConfig is the declarative configuration of a Kong without a database: a
// list of entities per kind, which refer to each other by id. What is not
// changed here is sent back as it was read.
type kongConfig map[string]interface{}

// errKongConfig does not quote the text, which can hold credentials.
var errKongConfig = errors.New("the kong config is empty or not a declarative configuration")

// parseKongConfig reads the YAML text that GET /config returns. Kong always gives
// at least the format version, so an empty configuration is an error.
func parseKongConfig(text string) (kongConfig, error) {
	var document yaml.Node
	if err := yaml.Unmarshal([]byte(text), &document); err != nil {
		return nil, errKongConfig
	}
	if len(document.Content) == 0 || document.Content[0].Kind != yaml.MappingNode || len(document.Content[0].Content) == 0 {
		return nil, errKongConfig
	}
	keepDatesAsText(&document)
	config := map[string]interface{}{} // a plain map: nested ones get the same type
	if err := document.Decode(&config); err != nil {
		return nil, errKongConfig
	}
	if !usableKongConfig(config) {
		return nil, errKongConfig
	}
	return config, nil
}

// usableKongConfig tells whether the document has the structure that is read
// here. An entity that cannot be read would look like one that does not exist:
// its removal would be reported as done.
func usableKongConfig(config kongConfig) bool {
	if version, _ := config["_format_version"].(string); version == "" {
		return false
	}
	for kind, value := range config {
		if strings.HasPrefix(kind, "_") || value == nil { // a setting, or no entity
			continue
		}
		list, ok := value.([]interface{})
		if !ok || len(config.entities(kind)) != len(list) {
			return false
		}
		if kind != "services" && kind != "routes" {
			continue
		}
		for _, entity := range config.entities(kind) {
			if id, _ := entity["id"].(string); id == "" {
				return false
			}
			if _, ok := entity["tags"].([]interface{}); !ok && entity["tags"] != nil {
				return false
			}
		}
	}
	return true
}

// keepDatesAsText stops YAML from turning a value such as 2026-01-01, a string
// for Kong, into a timestamp that would be written back in another form.
func keepDatesAsText(node *yaml.Node) {
	if node.ShortTag() == "!!timestamp" {
		node.Tag = "!!str"
	}
	for _, child := range node.Content {
		keepDatesAsText(child)
	}
}

func (c kongConfig) entities(kind string) (entities []map[string]interface{}) {
	list, _ := c[kind].([]interface{})
	for _, item := range list {
		if entity, ok := item.(map[string]interface{}); ok {
			entities = append(entities, entity)
		}
	}
	return entities
}

func hasKongTag(entity map[string]interface{}, tag string) bool {
	tags, _ := entity["tags"].([]interface{})
	return containsTag(tags, tag)
}

// own tells whether an entity was made here for the API with this id.
func own(entity map[string]interface{}, routeID string) bool {
	return hasKongTag(entity, kongManagedTag) && hasKongTag(entity, kongRouteTagPrefix+routeID)
}

// retire drops the route and the service of an API. The service is kept when a
// route made by someone else uses it.
func (c kongConfig) retire(routeID string) {
	for _, route := range c.entities("routes") {
		if own(route, routeID) {
			c.remove("routes", "route", route["id"])
		}
	}
	for _, service := range c.entities("services") {
		if own(service, routeID) && !slices.ContainsFunc(c.entities("routes"), func(route map[string]interface{}) bool {
			return route["service"] == service["id"]
		}) {
			c.remove("services", "service", service["id"])
		}
	}
}

// remove drops an entity and what is attached to it, such as its plugins: Kong
// refuses a configuration that refers to a missing entity.
func (c kongConfig) remove(kind, reference string, id interface{}) {
	for other, value := range c {
		if list, ok := value.([]interface{}); ok {
			c[other] = slices.DeleteFunc(list, func(item interface{}) bool {
				entity, _ := item.(map[string]interface{})
				return id != nil && (entity[reference] == id || (other == kind && entity["id"] == id))
			})
		}
	}
}

// apply creates or updates the service and the route of an API. It refuses a route
// that requires authentication and that no plugin protects.
func (c kongConfig) apply(route Route) error {
	fields, err := kongServiceFields(route)
	if err != nil {
		return err
	}
	name := "stoa-" + route.Name
	service, err := c.find("services", name, route.ID)
	if err != nil {
		return err
	}
	kongRoute, err := c.find("routes", name+"-route", route.ID)
	if err != nil {
		return err
	}
	if requiresAuth(route) { // checked first: a refusal changes nothing
		if err := checkKongProtection(name, c.entities("plugins"), service, kongRoute); err != nil {
			return err
		}
	}
	serviceRef := c.write("services", name, route.ID, service, fields)
	c.write("routes", name+"-route", route.ID, kongRoute, kongRouteFields(route, serviceRef))
	return nil
}

func kongRouteFields(route Route, serviceRef interface{}) map[string]interface{} {
	fields := map[string]interface{}{"service": serviceRef, "paths": []string{route.PathPrefix}, "methods": nil}
	if len(route.Methods) > 0 { // none means all of them
		fields["methods"] = route.Methods
	}
	return fields
}

func kongServiceFields(route Route) (map[string]interface{}, error) {
	if route.ID == "" {
		return nil, fmt.Errorf("the route %s has no id", route.Name)
	}
	backend, err := url.Parse(route.BackendURL)
	if err != nil || backend.Hostname() == "" || (backend.Scheme != "http" && backend.Scheme != "https") {
		return nil, fmt.Errorf("the backend of %s is not an http(s) URL", route.Name)
	}
	port := uint64(80)
	if backend.Scheme == "https" {
		port = 443
	}
	if backend.Port() != "" {
		if port, err = strconv.ParseUint(backend.Port(), 10, 16); err != nil {
			return nil, fmt.Errorf("the backend port of %s is not valid", route.Name)
		}
	}
	service := map[string]interface{}{
		"host": backend.Hostname(), "port": port, "protocol": backend.Scheme, "path": nil, "enabled": true,
	}
	if backend.Path != "" {
		service["path"] = backend.Path
	}
	return service, nil
}

// find returns the entity of an API, or nil. It goes by the tag, because the name
// of an API can change, and checks that nobody else has the name.
func (c kongConfig) find(kind, name, routeID string) (found map[string]interface{}, err error) {
	for _, entity := range c.entities(kind) {
		if own(entity, routeID) {
			found = entity
		} else if entity["name"] == name {
			return nil, fmt.Errorf("the name %s is already taken in kong %s", name, kind)
		}
	}
	return found, nil
}

// write updates an entity, or adds one, and returns how others refer to it.
func (c kongConfig) write(kind, name, routeID string, entity, fields map[string]interface{}) interface{} {
	fields["name"] = name
	if entity == nil {
		fields["tags"] = []interface{}{kongManagedTag, kongRouteTagPrefix + routeID}
		list, _ := c[kind].([]interface{})
		c[kind] = append(list, fields)
		return name
	}
	maps.Copy(entity, fields)
	if entity["id"] == nil { // written by a previous call, not loaded yet
		return name
	}
	return entity["id"]
}
