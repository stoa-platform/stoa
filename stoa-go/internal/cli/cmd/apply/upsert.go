// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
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
}

func collectionFor(resource types.Resource, tenant string) collection {
	switch resource.Kind {
	case "Tenant":
		// The API makes the identifier of a tenant from its name.
		id := strings.ReplaceAll(strings.ToLower(resource.Metadata.Name), " ", "-")
		return collection{path: "/v1/tenants", update: http.MethodPut, id: id}
	case "Gateway":
		return collection{path: "/v1/admin/gateways", keys: []string{"name"}, update: http.MethodPut}
	case "Consumer":
		return collection{path: "/v1/consumers/" + tenant, keys: []string{"external_id"}, update: http.MethodPut}
	case "Plan":
		return collection{path: "/v1/plans/" + tenant, keys: []string{"slug"}, update: http.MethodPut}
	case "Contract":
		return collection{path: "/v1/tenants/" + tenant + "/contracts", keys: []string{"name"}, update: http.MethodPatch}
	case "Webhook":
		return collection{path: "/tenants/" + tenant + "/webhooks", keys: []string{"name"}, update: http.MethodPatch, lookFirst: true}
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
	existing := map[string]any{"id": target.id}
	if target.id == "" {
		if existing, err = find(c, target, body); err != nil {
			return fmt.Errorf("%w; then %w", refusal, err)
		}
	}
	if existing == nil {
		return refusal
	}
	if err := updateExisting(c, target, existing, body); err != nil {
		return fmt.Errorf("%w; then %w", refusal, err)
	}
	return nil
}

func updateExisting(c *client.Client, target collection, existing, body map[string]any) error {
	if target.update == "" {
		return compare(existing, body)
	}
	status, answer, err := call(c, target.update, fmt.Sprintf("%s/%v", target.path, existing["id"]), body)
	if err == nil && status >= http.StatusMultipleChoices {
		err = fmt.Errorf("update refused (%d): %s", status, answer)
	}
	return err
}

// compare reports the fields that differ from the existing resource. It only
// looks at those the API returns.
func compare(existing, body map[string]any) error {
	var changed []string
	for field, want := range body {
		if got, ok := existing[field]; ok && !sameValue(got, want) {
			changed = append(changed, field)
		}
	}
	if len(changed) > 0 {
		slices.Sort(changed)
		return fmt.Errorf("it exists with other values and the API cannot change them: %s", strings.Join(changed, ", "))
	}
	return nil
}

// sameValue compares two values as JSON, because a number read from YAML and
// one read from the API do not have the same Go type.
func sameValue(a, b any) bool {
	left, errLeft := json.Marshal(a)
	right, errRight := json.Marshal(b)
	return errLeft == nil && errRight == nil && bytes.Equal(left, right)
}

// find returns the resource of the collection, or nil when absent. A resource to
// update must be the only one with its keys: some kinds accept duplicates.
func find(c *client.Client, target collection, body map[string]any) (map[string]any, error) {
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
