// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package apply

import (
	"fmt"
	"os"
	"path/filepath"

	"github.com/spf13/cobra"
	"gopkg.in/yaml.v3"

	"github.com/stoa-platform/stoa-go/internal/cli/cmdflags"
	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/output"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

var (
	filePath string
	dryRun   bool
)

// NewApplyCmd creates the apply command
func NewApplyCmd() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "apply",
		Short: "Apply a configuration to a resource by file",
		Long: `Apply a configuration to a resource by file.

The resource will be created if it doesn't exist, or updated if it does.
This command is idempotent and safe to run multiple times.

Supported kinds: API, Tenant, Gateway, Subscription, Consumer, Contract,
MCPServer, ServiceAccount, Plan, Webhook, Tool.

Examples:
  # Apply an API definition
  stoactl apply -f api.yaml

  # Apply a consumer
  stoactl apply -f consumer.yaml

  # Apply every document of a file, separated by "---"
  stoactl apply -f onboarding.yaml

  # Apply multiple resources from a directory
  stoactl apply -f ./manifests/

  # Dry-run to validate without applying
  stoactl apply -f api.yaml --dry-run`,
		RunE: runApply,
	}

	cmd.Flags().StringVarP(&filePath, "file", "f", "", "Path to YAML file or directory (required)")
	cmd.Flags().BoolVar(&dryRun, "dry-run", false, "Validate without applying changes")

	_ = cmd.MarkFlagRequired("file")

	return cmd
}

func runApply(cmd *cobra.Command, args []string) error {
	c, err := cmdflags.NewClientForMode()
	if err != nil {
		return err
	}

	// Check if path is directory
	info, err := os.Stat(filePath)
	if err != nil {
		return fmt.Errorf("failed to access %s: %w", filePath, err)
	}

	var files []string
	if info.IsDir() {
		// Find all YAML files in directory
		entries, err := os.ReadDir(filePath)
		if err != nil {
			return fmt.Errorf("failed to read directory: %w", err)
		}
		for _, entry := range entries {
			if !entry.IsDir() && (filepath.Ext(entry.Name()) == ".yaml" || filepath.Ext(entry.Name()) == ".yml") {
				files = append(files, filepath.Join(filePath, entry.Name()))
			}
		}
		if len(files) == 0 {
			return fmt.Errorf("no YAML files found in %s", filePath)
		}
	} else {
		files = []string{filePath}
	}

	// Process each file
	for _, file := range files {
		if err := applyFile(c, file); err != nil {
			return err
		}
	}

	return nil
}

func applyFile(c *client.Client, path string) error {
	resources, err := readResources(path)
	if err != nil {
		return err
	}
	for _, resource := range resources {
		if err := applyResource(c, path, resource); err != nil {
			return err
		}
	}
	return nil
}

func applyResource(c *client.Client, path string, resource types.Resource) error {
	// Dry run
	if dryRun {
		if err := validate(c, resource); err != nil {
			return fmt.Errorf("validation failed for %s/%s in %s: %w", resource.Kind, resource.Metadata.Name, path, err)
		}
		output.Info("%s/%s validated (dry run)", resource.Kind, resource.Metadata.Name)
		return nil
	}

	var err error
	switch resource.Kind {
	case "API":
		resource.Metadata.Namespace = tenantFromResource(c, resource) // --tenant wins
		err = c.CreateOrUpdateAPI(&resource)
	case "MCPServer":
		spec, _ := resource.Spec.(map[string]any)
		displayName, _ := spec["displayName"].(string)
		description, _ := spec["description"].(string)
		_, _, err = findOrCreateMCPServer(c, resource.Metadata.Name, displayName, description)
	case "Tool":
		err = applyTool(c, resource)
	default:
		err = createOrUpdate(c, collectionFor(resource, tenantFromResource(c, resource)), buildApplyBody(resource))
	}
	if err != nil {
		return fmt.Errorf("failed to apply %s/%s: %w", resource.Kind, resource.Metadata.Name, err)
	}

	output.Success("%s/%s configured", resource.Kind, resource.Metadata.Name)
	return nil
}

// buildApplyBody merges resource metadata.name into the spec map for the API payload.
func buildApplyBody(resource types.Resource) map[string]any {
	body := make(map[string]any)
	body["name"] = resource.Metadata.Name

	if specMap, ok := resource.Spec.(map[string]any); ok {
		for k, v := range specMap {
			body[k] = v
		}
	}

	if len(resource.Metadata.Labels) > 0 {
		body["labels"] = resource.Metadata.Labels
	}

	return body
}

// tenantFromResource resolves the tenant for a resource with precedence:
//  1. --tenant / STOACTL_TENANT flag (TenantOverride)
//  2. --namespace / STOACTL_NAMESPACE flag (NamespaceOverride — deprecated
//     alias, warning already emitted by runApply via resolveTenantOverride)
//  3. resource.Metadata.Namespace
//  4. client's configured context tenant
//
// When (1) or (2) are set, runApply has already applied them via
// c.SetTenantID so c.TenantID() already reflects the override. Consulting
// cmdflags here only disambiguates "explicit override" from "context
// default", which is what lets metadata.namespace take precedence over the
// context default.
func tenantFromResource(c *client.Client, resource types.Resource) string {
	if cmdflags.TenantOverride != "" || cmdflags.NamespaceOverride != "" {
		return c.TenantID()
	}
	if resource.Metadata.Namespace != "" {
		return resource.Metadata.Namespace
	}
	return c.TenantID()
}

// resolveTool reads the spec of a Tool CRD and the name of its parent MCP
// server, from (in order): metadata.labels["mcp-server"], spec.apiRef.name +
// "-mcp", or an explicit error.
func resolveTool(resource types.Resource) (types.ToolSpec, string, error) {
	spec, err := decodeToolSpec(resource.Spec)
	if err != nil {
		return spec, "", err
	}
	serverName := mcpServerForTool(resource, spec)
	if serverName == "" {
		return spec, "", fmt.Errorf("cannot resolve parent MCP server: add metadata.labels[\"mcp-server\"] or spec.apiRef.name")
	}
	return spec, serverName, nil
}

// applyTool registers a Tool CRD under its parent MCP server. If the server
// does not exist, it is auto-created to match `stoactl bridge --apply` semantics.
func applyTool(c *client.Client, resource types.Resource) error {
	spec, serverName, err := resolveTool(resource)
	if err != nil {
		return err
	}

	desc := "Auto-created by stoactl apply"
	if resource.Metadata.Namespace != "" {
		desc = fmt.Sprintf("Auto-created by stoactl apply (namespace=%s)", resource.Metadata.Namespace)
	}
	serverID, created, err := findOrCreateMCPServer(c, serverName, serverName, desc)
	if err != nil {
		return err
	}
	if created {
		output.Info("  created MCP server %q (id=%s)", serverName, serverID)
	}

	target := collection{path: "/v1/admin/mcp/servers/" + serverID + "/tools", list: "/v1/mcp/servers/" + serverID, keys: []string{"name"}}
	return createOrUpdate(c, target, client.ToolPayload(resource.Metadata.Name, spec))
}

// decodeToolSpec converts a raw resource.Spec (typically map[string]any from YAML)
// into the strongly-typed ToolSpec expected by the CP API client.
func decodeToolSpec(raw any) (types.ToolSpec, error) {
	var spec types.ToolSpec
	if raw == nil {
		return spec, fmt.Errorf("tool spec is empty")
	}
	b, err := yaml.Marshal(raw)
	if err != nil {
		return spec, fmt.Errorf("failed to re-marshal Tool spec: %w", err)
	}
	if err := yaml.Unmarshal(b, &spec); err != nil {
		return spec, fmt.Errorf("invalid Tool spec: %w", err)
	}
	return spec, nil
}

// mcpServerForTool resolves the parent MCP server name for a Tool CRD.
// Precedence: metadata.labels["mcp-server"] > spec.apiRef.name + "-mcp".
func mcpServerForTool(r types.Resource, spec types.ToolSpec) string {
	if v := r.Metadata.Labels["mcp-server"]; v != "" {
		return v
	}
	if spec.APIRef != nil && spec.APIRef.Name != "" {
		return spec.APIRef.Name + "-mcp"
	}
	return ""
}

// findOrCreateMCPServer looks up an MCP server by name. If missing, it creates
// one and returns the new ID. The second return value is true when the server
// was created by this call.
func findOrCreateMCPServer(c *client.Client, name, displayName, description string) (string, bool, error) {
	list, err := c.ListMCPServers()
	if err != nil {
		return "", false, fmt.Errorf("failed to list MCP servers: %w", err)
	}
	for _, srv := range list.Servers {
		if srv.Name == name {
			return srv.ID, false, nil
		}
	}
	id, err := c.CreateMCPServer(name, displayName, description)
	if err != nil {
		return "", false, fmt.Errorf("failed to create MCP server %q: %w", name, err)
	}
	return id, true, nil
}
