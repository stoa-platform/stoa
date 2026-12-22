// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

package xds

import (
	"fmt"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	cluster "github.com/envoyproxy/go-control-plane/envoy/config/cluster/v3"
	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	auth "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/ext_authz/v3"
	authn "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/jwt_authn/v3"
	tls "github.com/envoyproxy/go-control-plane/envoy/extensions/transport_sockets/tls/v3"
	"google.golang.org/protobuf/types/known/anypb"
)

// Only the embedded canonical Route participates in the historical JSON hash.
// Projection-only fields include the implicit preflight method.
type routeProfile struct {
	Route
	cluster           *cluster.Cluster
	filters           map[string]*anypb.Any
	matchMethods      []string
	implicitPreflight bool
}

func routeProfiles(routes []Route, jwt *authn.JwtAuthentication) ([]routeProfile, error) {
	profiles := make([]routeProfile, len(routes))
	for i, r := range routes {
		profiles[i].Route = r
	}
	slices.SortFunc(profiles, func(a, b routeProfile) int { return strings.Compare(a.ID, b.ID) })
	for i := range profiles {
		r := &profiles[i]
		if r.ID == "" || (i > 0 && profiles[i-1].ID == r.ID) {
			return nil, fmt.Errorf("empty or duplicate route ID: %q", r.ID)
		}
		// Keep [] for absent methods and null for absent policies.
		r.Methods = append([]string{}, r.Methods...)
		slices.Sort(r.Methods)
		r.Methods = slices.Compact(r.Methods)
		r.Policies = canonicalPolicies(r.Policies)
		cl, err := backendCluster(r.Route)
		if err != nil {
			return nil, err
		}
		r.cluster = cl
		filters, err := policyConfigs(r.Policies, r.ID, jwt)
		if err != nil {
			return nil, err
		}
		filters["envoy.filters.http.ext_authz"], err = pack(&auth.ExtAuthzPerRoute{
			Override: &auth.ExtAuthzPerRoute_CheckSettings{CheckSettings: &auth.CheckSettings{
				ContextExtensions: map[string]string{"tenant_id": r.TenantID, "api_id": r.APIID},
			}},
		})
		if err != nil {
			return nil, err
		}
		r.filters = filters
		r.matchMethods = r.Methods
		if len(r.Methods) == 0 {
			r.matchMethods = []string{""}
		} else if filters[corsFilter] != nil {
			if pos, found := slices.BinarySearch(r.Methods, "OPTIONS"); !found {
				r.implicitPreflight = true
				r.matchMethods = slices.Insert(slices.Clone(r.Methods), pos, "OPTIONS")
			}
		}
	}
	return profiles, nil
}

func backendCluster(r Route) (*cluster.Cluster, error) {
	if strings.TrimSpace(r.TenantID) == "" {
		return nil, fmt.Errorf("missing tenant for route %q", r.ID)
	}
	if strings.TrimSpace(r.APIID) == "" {
		return nil, fmt.Errorf("missing api_id for route %q", r.ID)
	}
	if !utf8.ValidString(r.ID) || !utf8.ValidString(r.Path) || !strings.HasPrefix(r.Path, "/") {
		return nil, fmt.Errorf("invalid route path: %q", r.Path)
	}
	u, e := url.Parse(r.Backend)
	if e != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || !utf8.ValidString(u.Hostname()) || u.User != nil || (u.Path != "" && u.Path != "/") || u.RawQuery != "" || u.Fragment != "" {
		return nil, fmt.Errorf("invalid backend URL for %q", r.ID)
	}
	bp := uint64(80)
	if u.Scheme == "https" {
		bp = 443
	}
	if u.Port() != "" {
		bp, e = strconv.ParseUint(u.Port(), 10, 16)
		if e != nil || bp == 0 {
			return nil, fmt.Errorf("invalid backend port")
		}
	}
	name := "backend/" + r.ID
	cl := upstream(name, u.Hostname(), uint32(bp))
	if u.Scheme == "https" {
		tlsConfig, err := pack(&tls.UpstreamTlsContext{
			Sni: u.Hostname(),
			CommonTlsContext: &tls.CommonTlsContext{
				ValidationContextType: &tls.CommonTlsContext_ValidationContext{
					ValidationContext: &tls.CertificateValidationContext{
						TrustedCa: &core.DataSource{Specifier: &core.DataSource_Filename{Filename: defaultCAFile}},
					},
				},
			},
		})
		if err != nil {
			return nil, err
		}
		cl.TransportSocket = &core.TransportSocket{
			Name:       "envoy.transport_sockets.tls",
			ConfigType: &core.TransportSocket_TypedConfig{TypedConfig: tlsConfig},
		}
	}

	return cl, nil
}
