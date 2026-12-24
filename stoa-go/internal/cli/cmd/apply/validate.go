// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"errors"
	"fmt"
	"slices"
	"strings"

	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// requiredFields lists, as they are written in a manifest, the fields without
// which the API refuses to create a resource. A test compares it to the OpenAPI
// schema. The kind API is not here, because its manifest has nested fields.
var requiredFields = map[string][]string{
	"Tenant":         {"name", "display_name", "owner_email"},
	"Gateway":        {"name", "display_name", "gateway_type", "environment", "base_url"},
	"Subscription":   {"application_id", "application_name", "api_id", "api_name", "api_version", "tenant_id"},
	"Consumer":       {"name", "external_id", "email"},
	"Contract":       {"name"},
	"MCPServer":      {"name", "displayName", "description"},
	"ServiceAccount": {"name"},
	"Plan":           {"name", "slug"},
	"Webhook":        {"name", "url", "events"},
	"Tool":           {"name", "displayName", "description"},
}

// tenantKinds have the tenant in the route that creates them.
var tenantKinds = []string{"API", "Consumer", "Contract", "Plan", "Webhook"}

// validate checks a resource without calling the API.
func validate(c *client.Client, resource types.Resource) error {
	if slices.Contains(tenantKinds, resource.Kind) && tenantFromResource(c, resource) == "" {
		return errors.New("no tenant set: use --tenant or metadata.namespace")
	}
	switch resource.Kind {
	case "API":
		return c.ValidateResource(&resource)
	case "Tool":
		if _, _, err := resolveTool(resource); err != nil {
			return err
		}
	}
	fields := buildApplyBody(resource)
	missing := slices.DeleteFunc(slices.Clone(requiredFields[resource.Kind]), func(field string) bool { return !isEmpty(fields[field]) })
	if len(missing) > 0 {
		return fmt.Errorf("missing or empty fields: %s", strings.Join(missing, ", "))
	}
	return nil
}

func isEmpty(value any) bool {
	list, isList := value.([]any)
	return value == nil || value == "" || (isList && len(list) == 0)
}
