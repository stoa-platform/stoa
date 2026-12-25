// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"maps"
	"net/http"
	"slices"
	"strings"

	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// collection describes how the API stores one kind of resource.
type collection struct {
	path      string   // route that creates a resource
	list      string   // route that lists them, when it is another one
	keys      []string // fields that make a resource unique
	update    string   // method of the item route, empty when there is none
	lookFirst bool     // the API accepts duplicates, so look before creating
	id        string   // identifier in the URL, when it is known without a lookup
	fixed     []string // fields that the update route ignores without an error
	saved     []string // fields to check in the answer of the update route
	address   []string // fields that tell where the API connects
	auth      []string // credentials that it sends there
}

func collectionFor(resource types.Resource, tenant string) collection {
	switch resource.Kind {
	case "Tenant":
		// The API makes the identifier of a tenant from its name.
		id := strings.ReplaceAll(strings.ToLower(resource.Metadata.Name), " ", "-")
		return collection{path: "/v1/tenants", update: http.MethodPut, id: id, saved: []string{"owner_email"}}
	case "Gateway":
		return collection{path: "/v1/admin/gateways", keys: []string{"name"}, update: http.MethodPut, fixed: []string{"gateway_type", "tenant_id"},
			address: []string{"base_url", "target_gateway_url", "endpoints"}, auth: []string{"auth_config"}}
	case "Consumer":
		return collection{path: "/v1/consumers/" + tenant, keys: []string{"external_id"}, update: http.MethodPut}
	case "Plan":
		return collection{path: "/v1/plans/" + tenant, keys: []string{"slug"}, update: http.MethodPut}
	case "Contract":
		return collection{path: "/v1/tenants/" + tenant + "/contracts", keys: []string{"name"}, update: http.MethodPatch}
	case "Webhook":
		return collection{path: "/tenants/" + tenant + "/webhooks", keys: []string{"name"}, update: http.MethodPatch, lookFirst: true,
			address: []string{"url"}, auth: []string{"secret", "headers"}}
	case "ServiceAccount":
		return collection{path: "/v1/service-accounts", keys: []string{"name"}, lookFirst: true}
	default: // Subscription
		if spec, ok := resource.Spec.(map[string]any); ok && spec["tenant_id"] != nil {
			tenant = fmt.Sprint(spec["tenant_id"])
		}
		return collection{path: "/v1/subscriptions", list: "/v1/subscriptions/tenant/" + tenant, keys: []string{"application_id", "api_id"}}
	}
}

// createOrUpdate creates the resource, or updates the one that exists.
func createOrUpdate(c *client.Client, target collection, body map[string]any) error {
	if target.lookFirst {
		if existing, err := find(c, target, body); err != nil || existing != nil {
			if err != nil {
				return err
			}
			return updateExisting(c, target, existing, body)
		}
	}

	status, answer, err := call(c, http.MethodPost, target.path, body)
	if err != nil || status < http.StatusMultipleChoices {
		return err
	}
	refusal := fmt.Errorf("API error (%d): %s", status, answer)
	// The gateway route reports a duplicate as a bad request.
	if status != http.StatusConflict && (status != http.StatusBadRequest || !strings.Contains(string(answer), "already exists")) {
		return refusal
	}
	existing, err := find(c, target, body)
	if err != nil {
		return fmt.Errorf("%w; then %w", refusal, err)
	}
	// The API keeps the name of an archived tenant so that nobody uses it again. An
	// archived plan can be updated, which is how it is put back into service.
	if existing == nil || (target.path == "/v1/tenants" && existing["status"] == "archived") {
		return refusal
	}
	if err := updateExisting(c, target, existing, body); err != nil {
		return fmt.Errorf("%w; then %w", refusal, err)
	}
	return nil
}

func updateExisting(c *client.Client, target collection, existing, body map[string]any) error {
	if target.update == "" {
		returned := slices.DeleteFunc(slices.Collect(maps.Keys(body)), func(field string) bool {
			_, ok := existing[field]
			return !ok
		})
		return compare(existing, body, returned, "it exists with other values and the API cannot change them")
	}
	if err := compare(existing, body, target.fixed, "it exists with other values and the API cannot change them"); err != nil {
		return err
	}
	if err := checkCredentials(target, existing, body); err != nil {
		return err
	}
	status, answer, err := call(c, target.update, fmt.Sprintf("%s/%v", target.path, existing["id"]), body)
	if err != nil {
		return err
	}
	if status >= http.StatusMultipleChoices {
		return fmt.Errorf("update refused (%d): %s", status, answer)
	}
	var updated map[string]any
	if json.Unmarshal(answer, &updated) != nil {
		return nil // an answer without content
	}
	sent := slices.DeleteFunc(slices.Clone(target.saved), func(field string) bool { return body[field] == nil })
	return compare(updated, body, sent, "the API accepted the update but did not save")
}

// checkCredentials refuses a new address when the resource has credentials that
// the manifest does not give: the API would keep them and send them there.
func checkCredentials(target collection, existing, body map[string]any) error {
	if !slices.ContainsFunc(target.address, func(field string) bool {
		return body[field] != nil && !sameValue(existing[field], body[field])
	}) {
		return nil
	}
	kept := slices.DeleteFunc(slices.Clone(target.auth), func(field string) bool {
		value, _ := existing[field].(map[string]any)
		return body[field] != nil || (existing["has_"+field] != true && len(value) == 0)
	})
	if len(kept) == 0 {
		return nil
	}
	return fmt.Errorf("the address changes: the manifest must also give the credentials to send there: %s", strings.Join(kept, ", "))
}

// compare returns an error that starts with the message and names the fields
// that differ.
func compare(existing, body map[string]any, fields []string, message string) error {
	changed := slices.DeleteFunc(slices.Clone(fields), func(field string) bool { return sameValue(existing[field], body[field]) })
	if len(changed) == 0 {
		return nil
	}
	slices.Sort(changed)
	return fmt.Errorf("%s: %s", message, strings.Join(changed, ", "))
}

// sameValue compares two values as JSON, because a number read from YAML and
// one read from the API do not have the same Go type.
func sameValue(a, b any) bool {
	left, errLeft := json.Marshal(a)
	right, errRight := json.Marshal(b)
	return errLeft == nil && errRight == nil && bytes.Equal(left, right)
}

// find returns the existing resource, or nil. Without a known identifier, it
// reads the collection. A resource to update must be the only one with its keys:
// some kinds accept duplicates.
func find(c *client.Client, target collection, body map[string]any) (map[string]any, error) {
	if target.id != "" {
		status, answer, err := call(c, http.MethodGet, target.path+"/"+target.id, nil)
		if err != nil || status == http.StatusNotFound {
			return nil, err
		}
		if status != http.StatusOK {
			return nil, fmt.Errorf("cannot read the existing resource (%d): %s", status, answer)
		}
		var item map[string]any
		return item, json.Unmarshal(answer, &item)
	}
	path := target.path
	if target.list != "" {
		path = target.list
	}
	var found map[string]any
	for page, seen := 1, 0; ; page++ {
		status, answer, err := call(c, http.MethodGet, fmt.Sprintf("%s?page=%d&page_size=100", path, page), nil)
		if err != nil {
			return nil, err
		}
		if status != http.StatusOK {
			return nil, fmt.Errorf("cannot list the existing resources (%d): %s", status, answer)
		}
		var list struct {
			Items []map[string]any `json:"items"`
			Tools []map[string]any `json:"tools"` // detail of an MCP server
			Total int              `json:"total"`
		}
		if strings.HasPrefix(strings.TrimSpace(string(answer)), "[") { // no pagination
			err = json.Unmarshal(answer, &list.Items)
		} else {
			err = json.Unmarshal(answer, &list)
		}
		if err != nil {
			return nil, fmt.Errorf("cannot read the existing resources: %w", err)
		}
		for _, item := range append(list.Items, list.Tools...) {
			ended := item["status"] == "revoked" || item["status"] == "rejected" || item["status"] == "expired"
			if !ended && !slices.ContainsFunc(target.keys, func(key string) bool { return !sameValue(item[key], body[key]) }) {
				if found != nil && target.update != "" {
					return nil, fmt.Errorf("several existing resources have the same %s: nothing was changed", strings.Join(target.keys, " and "))
				}
				found = item
			}
		}
		if seen += len(list.Items); len(list.Items) == 0 || seen >= list.Total {
			return found, nil
		}
	}
}

func call(c *client.Client, method, path string, body any) (int, []byte, error) {
	resp, err := c.Do(method, path, body)
	if err != nil {
		return 0, nil, err
	}
	defer func() { _ = resp.Body.Close() }()
	answer, err := io.ReadAll(resp.Body)
	return resp.StatusCode, answer, err
}
