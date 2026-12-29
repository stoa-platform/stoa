package adapters

import (
	"fmt"
	"slices"
)

// kongAuthPlugins refuse the requests without a valid credential.
var kongAuthPlugins = []string{
	"basic-auth", "hmac-auth", "jwt", "key-auth", "key-auth-enc", "ldap-auth", "ldap-auth-advanced",
	"mtls-auth", "oauth2", "oauth2-introspection", "openid-connect", "vault-auth",
}

// requiresAuth tells whether a route needs authentication. Only an explicit
// false allows anonymous requests: the field is absent from some messages.
func requiresAuth(route Route) bool {
	return route.RequireAuth == nil || *route.RequireAuth
}

// checkKongProtection refuses a route that anonymous requests could reach. STOA
// does not install the plugin: it must already be enabled for the route, its
// service or the whole gateway. The entities are the ones that Kong has now, or
// nil when the publication creates them: then only a global plugin can apply.
func checkKongProtection(name string, plugins []map[string]interface{}, service, route map[string]interface{}) error {
	if !refusesAnonymous(plugins, service, route) {
		return fmt.Errorf("%s requires authentication, and no authentication plugin of kong protects it", name)
	}
	return nil
}

// checkKongTenantProtection also refuses a route that the consumers of another
// tenant could call. A credential of Kong is valid for every API that asks for one,
// wherever the plugin is enabled: only an acl plugin tells the tenants apart. Its
// single allowed group must be the one of the tenant, named like the tag that the
// consumers of the tenant have.
func checkKongTenantProtection(name, tenantID string, plugins []map[string]interface{}, service, route map[string]interface{}) error {
	if err := checkKongProtection(name, plugins, service, route); err != nil {
		return err
	}
	if tenantID == "" {
		return fmt.Errorf("%s requires authentication, and its tenant is not known", name)
	}
	group := kongTenantTagPrefix + tenantID
	acl := effectiveKongPlugin("acl", plugins, service, route)
	if acl == nil || !kongPluginCovers(acl, kongProtocols(route)) || !slices.Equal(kongTexts(kongPluginConfig(acl)["allow"]), []string{group}) {
		return fmt.Errorf("%s requires authentication, and kong would accept the consumers of every tenant: add an acl plugin that only allows the group %s to its service", name, group)
	}
	return nil
}

// refusesAnonymous tells whether a plugin refuses the requests without a credential.
func refusesAnonymous(plugins []map[string]interface{}, service, route map[string]interface{}) bool {
	return slices.ContainsFunc(kongAuthPlugins, func(kind string) bool {
		plugin := effectiveKongPlugin(kind, plugins, service, route)
		return plugin != nil && kongPluginCovers(plugin, kongProtocols(route)) && !kongAllowsAnonymous(plugin)
	})
}

func kongProtocols(route map[string]interface{}) []string {
	if protocols := kongTexts(route["protocols"]); len(protocols) > 0 {
		return protocols
	}
	return []string{"http", "https"} // the default of Kong
}

// effectiveKongPlugin returns the plugin of a type that Kong runs for a route,
// whoever calls it. Kong runs one plugin per type, the most specific: route and
// service (3), route (2), service (1), whole gateway (0).
func effectiveKongPlugin(kind string, plugins []map[string]interface{}, service, route map[string]interface{}) map[string]interface{} {
	var effective map[string]interface{}
	effectiveRank := -1
	for _, plugin := range plugins {
		if plugin["name"] != kind || plugin["enabled"] == false || plugin["consumer"] != nil || plugin["consumer_group"] != nil ||
			(plugin["route"] != nil && !refersToKong(plugin["route"], route)) ||
			(plugin["service"] != nil && !refersToKong(plugin["service"], service)) {
			continue
		}
		rank := 0
		if plugin["route"] != nil {
			rank += 2
		}
		if plugin["service"] != nil {
			rank++
		}
		if rank > effectiveRank {
			effective, effectiveRank = plugin, rank
		}
	}
	return effective
}

// refersToKong tells whether a reference is the one of an entity. The Admin API
// gives an object with the id, a declarative configuration the id or the name.
func refersToKong(reference interface{}, entity map[string]interface{}) bool {
	if object, ok := reference.(map[string]interface{}); ok {
		reference = object["id"]
	}
	text, _ := reference.(string)
	return text != "" && (entity["id"] == text || entity["name"] == text)
}

// kongPluginCovers tells whether a plugin runs for every request of a route with
// these protocols.
func kongPluginCovers(plugin map[string]interface{}, protocols []string) bool {
	if condition := plugin["condition"]; condition != nil && condition != "" {
		return false
	}
	covered := kongTexts(plugin["protocols"])
	return plugin["protocols"] == nil || !slices.ContainsFunc(protocols, func(protocol string) bool {
		return !slices.Contains(covered, protocol)
	})
}

// kongAllowsAnonymous tells whether an authentication plugin lets some requests
// through without a credential.
func kongAllowsAnonymous(plugin map[string]interface{}) bool {
	config := kongPluginConfig(plugin)
	return (config["anonymous"] != nil && config["anonymous"] != "") || config["run_on_preflight"] == false
}

func kongPluginConfig(plugin map[string]interface{}) map[string]interface{} {
	config, _ := plugin["config"].(map[string]interface{})
	return config
}

func kongTexts(value interface{}) (texts []string) {
	list, _ := value.([]interface{})
	for _, item := range list {
		if text, ok := item.(string); ok {
			texts = append(texts, text)
		}
	}
	return texts
}
