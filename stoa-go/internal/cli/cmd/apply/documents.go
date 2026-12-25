// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package apply

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"slices"
	"strings"

	"gopkg.in/yaml.v3"

	"github.com/stoa-platform/stoa-go/pkg/output"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

var supportedKinds = []string{
	"API", "Tenant", "Gateway", "Subscription", "Consumer", "Contract",
	"MCPServer", "ServiceAccount", "Plan", "Webhook", "Tool",
}

// readResources reads and validates every YAML document of a file, so that a
// mistake in the last one is found before the first one is applied.
func readResources(path string) ([]types.Resource, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("failed to read %s: %w", path, err)
	}

	var resources []types.Resource
	decoder := yaml.NewDecoder(bytes.NewReader(data))
	for position := 1; ; position++ {
		var document yaml.Node
		err := decoder.Decode(&document)
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("failed to parse document %d of %s: %w", position, path, err)
		}
		if isEmptyDocument(&document) {
			continue
		}
		var resource types.Resource
		if err := document.Decode(&resource); err != nil {
			return nil, fmt.Errorf("failed to parse document %d of %s: %w", position, path, err)
		}
		if err := validateResource(resource); err != nil {
			return nil, fmt.Errorf("invalid resource in document %d of %s: %w", position, path, err)
		}
		resources = append(resources, resource)
	}
	if len(resources) == 0 {
		return nil, fmt.Errorf("no resource found in %s", path)
	}
	return resources, nil
}

// isEmptyDocument recognizes what lies between two "---" separators when there
// is nothing, or only comments.
func isEmptyDocument(document *yaml.Node) bool {
	return len(document.Content) == 0 || (document.Content[0].Kind == yaml.ScalarNode && document.Content[0].Tag == "!!null")
}

func validateResource(resource types.Resource) error {
	if resource.APIVersion == "" || resource.Kind == "" {
		return errors.New("missing apiVersion or kind")
	}
	if resource.Metadata.Name == "" {
		return errors.New("missing metadata.name")
	}

	if resource.Kind == "Tenant" {
		var name any
		var present bool
		switch spec := resource.Spec.(type) {
		case map[string]any:
			name, present = spec["name"]
		case map[any]any: // YAML mappings with non-string keys
			name, present = spec["name"]
		}
		if present && name != resource.Metadata.Name {
			return fmt.Errorf("spec.name must be a string matching metadata.name %q", resource.Metadata.Name)
		}
	}

	// Validate apiVersion — accept legacy versions with a deprecation warning
	if !types.IsAcceptedAPIVersion(resource.APIVersion) {
		return fmt.Errorf("unsupported apiVersion %q (expected %s)", resource.APIVersion, types.CanonicalAPIVersion)
	}
	if resource.APIVersion != types.CanonicalAPIVersion {
		output.Warn("apiVersion %q is deprecated, use %q instead", resource.APIVersion, types.CanonicalAPIVersion)
	}

	if !slices.Contains(supportedKinds, resource.Kind) {
		return fmt.Errorf("unsupported resource kind: %s (supported: %s)", resource.Kind, strings.Join(supportedKinds, ", "))
	}
	return nil
}
