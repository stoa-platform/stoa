// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"

	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// collection describes how the API stores one kind of resource.
type collection struct {
	path   string // route that creates and lists the resources
	key    string // field that makes a resource unique
	update string // method of the item route, empty when there is none
}

func collectionFor(resource types.Resource, tenant string) collection {
	switch resource.Kind {
	case "Tenant":
		return collection{path: "/v1/tenants"}
	case "Gateway":
		return collection{path: "/v1/admin/gateways", key: "name", update: http.MethodPut}
	case "Consumer":
		return collection{path: "/v1/consumers/" + tenant, key: "external_id", update: http.MethodPut}
	case "Plan":
		return collection{path: "/v1/plans/" + tenant, key: "slug", update: http.MethodPut}
	case "Contract":
		return collection{path: "/v1/tenants/" + tenant + "/contracts", key: "name", update: http.MethodPatch}
	case "Webhook":
		return collection{path: "/tenants/" + tenant + "/webhooks"}
	case "ServiceAccount":
		return collection{path: "/v1/service-accounts"}
	default: // Subscription
		return collection{path: "/v1/subscriptions"}
	}
}

// createOrUpdate creates the resource, or updates the one that exists.
func createOrUpdate(c *client.Client, target collection, body map[string]any) error {
	status, answer, err := call(c, http.MethodPost, target.path, body)
	if err != nil || status < http.StatusMultipleChoices {
		return err
	}
	refusal := fmt.Errorf("API error (%d): %s", status, answer)
	// The gateway route reports a duplicate as a bad request.
	if status != http.StatusConflict && (status != http.StatusBadRequest || !strings.Contains(string(answer), "already exists")) {
		return refusal
	}
	if target.update == "" {
		return refusal
	}
	existing, err := find(c, target, body)
	if err != nil {
		return fmt.Errorf("%w; then %w", refusal, err)
	}
	if existing == nil {
		return refusal
	}

	status, answer, err = call(c, target.update, fmt.Sprintf("%s/%v", target.path, existing["id"]), body)
	if err == nil && status >= http.StatusMultipleChoices {
		err = fmt.Errorf("update refused (%d): %s", status, answer)
	}
	return err
}

// find reads the collection until it meets the resource; nil when absent.
func find(c *client.Client, target collection, body map[string]any) (map[string]any, error) {
	for page, seen := 1, 0; ; page++ {
		status, answer, err := call(c, http.MethodGet, fmt.Sprintf("%s?page=%d&page_size=100", target.path, page), nil)
		if err != nil {
			return nil, err
		}
		if status != http.StatusOK {
			return nil, fmt.Errorf("cannot list the existing resources (%d): %s", status, answer)
		}
		var list struct {
			Items []map[string]any `json:"items"`
			Total int              `json:"total"`
		}
		if err := json.Unmarshal(answer, &list); err != nil {
			return nil, fmt.Errorf("cannot read the existing resources: %w", err)
		}
		for _, item := range list.Items {
			if item[target.key] == body[target.key] {
				return item, nil
			}
		}
		if seen += len(list.Items); len(list.Items) == 0 || seen >= list.Total {
			return nil, nil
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
