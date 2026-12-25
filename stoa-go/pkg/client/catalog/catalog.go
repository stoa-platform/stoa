// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package catalog

import (
	"cmp"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"

	"github.com/stoa-platform/stoa-go/pkg/types"
)

// Doer performs HTTP requests. Satisfied by *client.Client.
type Doer interface {
	Do(method, path string, body any) (*http.Response, error)
	TenantID() string
}

// Service provides catalog API operations (list, get, create, delete, validate).
type Service struct {
	doer Doer
}

// New creates a catalog service backed by the given HTTP doer.
func New(doer Doer) *Service {
	return &Service{doer: doer}
}

// apisPath returns the tenant-scoped admin API path. If tenantOverride is
// non-empty (from resource.metadata.namespace, kubectl-style), it wins over
// the client context tenant.
//
// CAB-2095 note: prior versions used the un-scoped `/v1/apis` paths, which
// returned 404 because control-plane-api only mounts the admin CRUD under
// `/v1/tenants/{tenant_id}/apis`. The CLI is the only consumer of these
// methods, so the path change is a bug fix (no external contract to break).
func (s *Service) apisPath(tenantOverride, suffix string) (string, error) {
	tenant := tenantOverride
	if tenant == "" {
		tenant = s.doer.TenantID()
	}
	if tenant == "" {
		return "", fmt.Errorf("no tenant set — use `stoactl config set-context` or metadata.namespace")
	}
	return fmt.Sprintf("/v1/tenants/%s/apis%s", tenant, suffix), nil
}

// apiCreatePayload mirrors control-plane-api/src/routers/apis.py:APICreate.
// The CLI Resource uses nested upstream/catalog specs; the backend expects a
// flat payload, so we translate here.
type apiCreatePayload struct {
	Name        string   `json:"name"`
	DisplayName string   `json:"display_name,omitempty"`
	Version     string   `json:"version,omitempty"`
	Description string   `json:"description,omitempty"`
	BackendURL  string   `json:"backend_url"`
	OpenAPISpec string   `json:"openapi_spec,omitempty"`
	Tags        []string `json:"tags,omitempty"`
}

func buildAPIPayload(resource *types.Resource) (*apiCreatePayload, error) {
	spec, err := coerceAPISpec(resource.Spec)
	if err != nil {
		return nil, err
	}

	displayName := resource.Metadata.Name
	if spec.Catalog.DisplayName != "" {
		displayName = spec.Catalog.DisplayName
	}

	backendURL := spec.Upstream.URL
	if backendURL == "" {
		return nil, fmt.Errorf("spec.upstream.url is required")
	}

	version := spec.Version
	if version == "" {
		version = "1.0.0"
	}

	tags := append([]string(nil), spec.Catalog.Tags...)

	return &apiCreatePayload{
		Name:        resource.Metadata.Name,
		DisplayName: displayName,
		Version:     version,
		Description: spec.Description,
		BackendURL:  backendURL,
		OpenAPISpec: spec.Catalog.OpenAPISpec,
		Tags:        tags,
	}, nil
}

// coerceAPISpec marshals the Resource.Spec (typed as any after YAML parse)
// through JSON into a strongly-typed APISpec.
func coerceAPISpec(raw any) (*types.APISpec, error) {
	if raw == nil {
		return nil, fmt.Errorf("spec is empty")
	}
	buf, err := json.Marshal(raw)
	if err != nil {
		return nil, fmt.Errorf("marshal spec: %w", err)
	}
	var spec types.APISpec
	if err := json.Unmarshal(buf, &spec); err != nil {
		return nil, fmt.Errorf("unmarshal spec: %w", err)
	}
	return &spec, nil
}

// List fetches all APIs in the current tenant (admin scope).
func (s *Service) List() (*types.APIListResponse, error) {
	path, err := s.apisPath("", "")
	if err != nil {
		return nil, err
	}
	resp, err := s.doer.Do("GET", path, nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	}

	var result types.APIListResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}
	return &result, nil
}

// Get fetches a single API by name in the current tenant.
func (s *Service) Get(name string) (*types.API, error) {
	path, err := s.apisPath("", "/"+name)
	if err != nil {
		return nil, err
	}
	resp, err := s.doer.Do("GET", path, nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode == http.StatusNotFound {
		return nil, fmt.Errorf("api %q not found", name)
	}

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	}

	var result types.API
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return &result, nil
}

// checkOpenAPISpec applies the rules of the control plane for a new API.
func checkOpenAPISpec(text string) error {
	if text == "" {
		return nil
	}
	var spec map[string]any
	var err error
	if strings.HasPrefix(strings.TrimSpace(text), "{") {
		err = json.Unmarshal([]byte(text), &spec)
	} else {
		documents := yaml.NewDecoder(strings.NewReader(text))
		if err = documents.Decode(&spec); err == nil && documents.Decode(new(yaml.Node)) != io.EOF {
			return fmt.Errorf("the OpenAPI specification must be a single YAML document")
		}
	}
	if err != nil || spec == nil {
		return fmt.Errorf("the OpenAPI specification is not a JSON or YAML object")
	}
	version, ok := spec["openapi"]
	if !ok {
		version = spec["swagger"]
	}
	if text := fmt.Sprint(version); !strings.HasPrefix(text, "3.") && !strings.HasPrefix(text, "2.") {
		return fmt.Errorf("the OpenAPI specification has no supported version (2.x or 3.x)")
	}
	return nil
}

// CreateOrUpdate creates or updates an API from a resource definition.
// Tenant is taken from resource.metadata.namespace first, then the client
// context.
func (s *Service) CreateOrUpdate(resource *types.Resource) error {
	payload, err := buildAPIPayload(resource)
	if err != nil {
		return fmt.Errorf("invalid API spec: %w", err)
	}

	// The API only checks the specification when it creates an API: an update
	// with one that cannot be read would erase the current one.
	if err := checkOpenAPISpec(payload.OpenAPISpec); err != nil {
		return fmt.Errorf("invalid API spec: %w", err)
	}

	path, err := s.apisPath(resource.Metadata.Namespace, "")
	if err != nil {
		return err
	}

	resp, err := s.doer.Do("POST", path, payload)
	if err != nil {
		return err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode == http.StatusOK || resp.StatusCode == http.StatusCreated {
		return nil
	}
	body, _ := io.ReadAll(resp.Body)
	refusal := fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	// The API checks the quota of the tenant before the name, so an API that
	// exists in a full tenant is refused with 429.
	if resp.StatusCode != http.StatusConflict && resp.StatusCode != http.StatusTooManyRequests {
		return refusal
	}

	path += "/" + apiID(payload.Name)
	existing, err := s.doer.Do("GET", path, nil)
	if err != nil {
		return err
	}
	defer func() { _ = existing.Body.Close() }()
	if existing.StatusCode == http.StatusNotFound {
		return refusal
	}
	var current types.API
	if err := json.NewDecoder(existing.Body).Decode(&current); err != nil || existing.StatusCode != http.StatusOK {
		return fmt.Errorf("%w; then cannot read the existing API (%d)", refusal, existing.StatusCode)
	}
	// Several names give the same identifier. The API only returns the identifier
	// and the display name, so one of them must be the one of the manifest.
	if payload.Name != apiID(payload.Name) && current.DisplayName != payload.Name && current.DisplayName != payload.DisplayName {
		return fmt.Errorf("%w; the existing API %q can be another one: use %q as metadata.name to update it", refusal, current.DisplayName, apiID(payload.Name))
	}
	// The API also writes a display name over the name that gateway bindings
	// refer to, so it is only sent when it changed.
	if payload.DisplayName == current.DisplayName {
		payload.DisplayName = ""
	}

	update, err := s.doer.Do("PUT", path, payload)
	if err != nil {
		return err
	}
	defer func() { _ = update.Body.Close() }()
	if update.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(update.Body)
		return fmt.Errorf("API error (%d): %s", update.StatusCode, string(body))
	}
	return nil
}

var (
	notInAPIID = regexp.MustCompile(`[^a-z0-9\s-]`)
	dashes     = regexp.MustCompile(`[\s-]+`)
)

// apiID makes the identifier of an API from its name, like the control plane.
func apiID(name string) string {
	id := notInAPIID.ReplaceAllString(strings.TrimSpace(strings.ToLower(name)), "")
	return cmp.Or(strings.Trim(dashes.ReplaceAllString(id, "-"), "-"), "api")
}

// Delete deletes an API by name from the current tenant.
func (s *Service) Delete(name string) error {
	path, err := s.apisPath("", "/"+name)
	if err != nil {
		return err
	}
	resp, err := s.doer.Do("DELETE", path, nil)
	if err != nil {
		return err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode == http.StatusNotFound {
		return fmt.Errorf("api %q not found", name)
	}

	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusNoContent {
		body, _ := io.ReadAll(resp.Body)
		return fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	}

	return nil
}

// TriggerSync triggers a catalog sync. If tenantID is non-empty, scopes to that tenant.
func (s *Service) TriggerSync(tenantID string) (*types.SyncTriggerResponse, error) {
	path := "/v1/admin/catalog/sync"
	if tenantID != "" {
		path = fmt.Sprintf("/v1/admin/catalog/sync/tenant/%s", url.PathEscape(tenantID))
	}

	resp, err := s.doer.Do("POST", path, nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	}

	var result types.SyncTriggerResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}
	return &result, nil
}

// SyncStatus returns the status of the last sync operation.
func (s *Service) SyncStatus() (*types.SyncStatusResponse, error) {
	resp, err := s.doer.Do("GET", "/v1/admin/catalog/sync/status", nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode == http.StatusNotFound {
		return nil, nil // no sync ever run
	}

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	}

	var result types.SyncStatusResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}
	return &result, nil
}

// Stats returns catalog statistics.
func (s *Service) Stats() (*types.CatalogStatsResponse, error) {
	resp, err := s.doer.Do("GET", "/v1/admin/catalog/stats", nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	}

	var result types.CatalogStatsResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}
	return &result, nil
}

// ListAllAPIs returns all APIs across tenants (admin view).
func (s *Service) ListAllAPIs(tenantID string, page, pageSize int) (*types.AdminAPIPaginatedResponse, error) {
	params := url.Values{}
	params.Set("page", strconv.Itoa(page))
	params.Set("page_size", strconv.Itoa(pageSize))
	if tenantID != "" {
		params.Set("tenant_id", tenantID)
	}

	resp, err := s.doer.Do("GET", "/v1/admin/catalog/apis?"+params.Encode(), nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (%d): %s", resp.StatusCode, string(body))
	}

	var result types.AdminAPIPaginatedResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}
	return &result, nil
}

// Validate performs a dry-run validation of an API resource. The backend
// has no dedicated dry-run endpoint, so we validate client-side by building
// the payload — this catches missing required fields before any network call.
func (s *Service) Validate(resource *types.Resource) error {
	if _, err := buildAPIPayload(resource); err != nil {
		return fmt.Errorf("validation error: %w", err)
	}
	return nil
}
