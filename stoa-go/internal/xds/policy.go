package xds

import (
	"encoding/json"
	"fmt"
	"math"
	"net/netip"
	"slices"
	"strconv"
	"strings"
	"time"

	core "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	rbacconfig "github.com/envoyproxy/go-control-plane/envoy/config/rbac/v3"
	cors "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/cors/v3"
	authn "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/jwt_authn/v3"
	limit "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/local_ratelimit/v3"
	rbac "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/rbac/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	matcher "github.com/envoyproxy/go-control-plane/envoy/type/matcher/v3"
	typepb "github.com/envoyproxy/go-control-plane/envoy/type/v3"
	"github.com/go-jose/go-jose/v4"
	"google.golang.org/protobuf/types/known/anypb"
	"google.golang.org/protobuf/types/known/durationpb"
	"google.golang.org/protobuf/types/known/wrapperspb"
)

// Policy carries a normalized v1 policy. The adapter owns contract validation;
// this translator additionally rejects values Envoy cannot represent.
type Policy struct {
	ID, Type string
	Config   map[string]interface{}
}

const corsFilter = "envoy.filters.http.cors"
const limitFilter = "envoy.filters.http.local_ratelimit"
const rbacFilter = "envoy.filters.http.rbac"
const jwtFilter = "envoy.filters.http.jwt_authn"

// The local xDS input carries a typed public key set, never a JWKS URL.
func localJWTProvider(p Policy) (*authn.JwtProvider, error) {
	issuer, _ := p.Config["issuer"].(string)
	audience, _ := p.Config["audience"].(string)
	keys, _ := p.Config["local_jwks"].(jose.JSONWebKeySet)
	if len(p.Config) != 3 || strings.TrimSpace(issuer) == "" || strings.TrimSpace(audience) == "" || len(keys.Keys) == 0 {
		return nil, fmt.Errorf("expected issuer, audience and local JWKS")
	}
	seen := map[string]bool{}
	for _, k := range keys.Keys {
		if !k.IsPublic() || !k.Valid() || k.KeyID == "" || seen[k.KeyID] || (k.Use != "" && k.Use != "sig") {
			return nil, fmt.Errorf("expected public signing keys with unique key IDs")
		}
		seen[k.KeyID] = true
	}
	data, err := json.Marshal(keys)
	if err != nil {
		return nil, fmt.Errorf("invalid local JWKS")
	}
	return &authn.JwtProvider{
		Issuer: issuer, Audiences: []string{audience},
		JwksSourceSpecifier: &authn.JwtProvider_LocalJwks{LocalJwks: &core.DataSource{
			Specifier: &core.DataSource_InlineString{InlineString: string(data)},
		}},
	}, nil
}

func policyHTTPFilters() []*hcm.HttpFilter {
	return []*hcm.HttpFilter{
		{Name: corsFilter, ConfigType: &hcm.HttpFilter_TypedConfig{TypedConfig: typed(&cors.Cors{})}},
		{Name: limitFilter, ConfigType: &hcm.HttpFilter_TypedConfig{TypedConfig: typed(&limit.LocalRateLimit{StatPrefix: "stoa_local"})}},
		{Name: rbacFilter, ConfigType: &hcm.HttpFilter_TypedConfig{TypedConfig: typed(&rbac.RBAC{})}},
	}
}

func hundred() *core.RuntimeFractionalPercent {
	return &core.RuntimeFractionalPercent{DefaultValue: &typepb.FractionalPercent{Numerator: 100, Denominator: typepb.FractionalPercent_HUNDRED}}
}

func canonicalPolicies(policies []Policy) []Policy {
	out := append([]Policy(nil), policies...)
	slices.SortFunc(out, func(a, b Policy) int {
		if a.ID != b.ID {
			return strings.Compare(a.ID, b.ID)
		}
		return strings.Compare(a.Type, b.Type)
	})
	return out
}

// PolicyConfigs emits one configuration per filter, never an implicit merge.
func PolicyConfigs(policies []Policy) (map[string]*anypb.Any, error) {
	return policyConfigs(canonicalPolicies(policies), "", nil)
}

// Local JWT verification spans LDS (public keys) and RDS (route requirement).
// The adapter's URL-based jwt_validation policy remains unsupported.
func policyConfigs(policies []Policy, routeID string, cfg *authn.JwtAuthentication) (map[string]*anypb.Any, error) {
	result := map[string]*anypb.Any{}
	for _, p := range policies {
		if p.Type == "jwt_authn" && cfg != nil {
			if cfg.Providers[routeID] != nil {
				return nil, fmt.Errorf("conflicting JWT policies for one route")
			}
			provider, err := localJWTProvider(p)
			if err != nil {
				return nil, err
			}
			cfg.Providers[routeID] = provider
			cfg.RequirementMap[routeID] = &authn.JwtRequirement{RequiresType: &authn.JwtRequirement_ProviderName{ProviderName: routeID}}
			result[jwtFilter], err = pack(&authn.PerRouteConfig{RequirementSpecifier: &authn.PerRouteConfig_RequirementName{RequirementName: routeID}})
			if err != nil {
				return nil, err
			}
			continue
		}
		name, config, err := translatePolicy(p)
		if err != nil {
			return nil, err
		}
		if _, duplicate := result[name]; duplicate {
			return nil, fmt.Errorf("conflicting policies for one route")
		}
		result[name] = config
	}
	return result, nil
}

func translatePolicy(p Policy) (string, *anypb.Any, error) {
	// Decode normalized JSON into projection fields, without another schema table.
	var c struct {
		Origins     []string `json:"allowedOrigins"`
		Methods     []string `json:"allowedMethods"`
		Headers     []string `json:"allowedHeaders"`
		Expose      []string `json:"exposeHeaders"`
		Age         uint64   `json:"maxAge"`
		Credentials bool     `json:"allowCredentials"`
		Requests    uint64   `json:"maxRequests"`
		Interval    uint64   `json:"intervalSeconds"`
		Mode        string   `json:"mode"`
		Addresses   []string `json:"ip_list"`
	}
	data, err := json.Marshal(p.Config)
	if err == nil {
		err = json.Unmarshal(data, &c)
	}
	if err != nil {
		return "", nil, fmt.Errorf("invalid policy projection")
	}
	switch p.Type {
	case "cors":
		cfg := &cors.CorsPolicy{AllowMethods: strings.Join(c.Methods, ","), AllowHeaders: strings.Join(c.Headers, ","), ExposeHeaders: strings.Join(c.Expose, ","), MaxAge: strconv.FormatUint(c.Age, 10), AllowCredentials: wrapperspb.Bool(c.Credentials)}
		for _, origin := range c.Origins {
			m := &matcher.StringMatcher{MatchPattern: &matcher.StringMatcher_Exact{Exact: origin}}
			if origin == "*" {
				m.MatchPattern = &matcher.StringMatcher_SafeRegex{SafeRegex: &matcher.RegexMatcher{Regex: ".*"}}
			}
			cfg.AllowOriginStringMatch = append(cfg.AllowOriginStringMatch, m)
		}
		if err = cfg.ValidateAll(); err != nil {
			return "", nil, fmt.Errorf("invalid CORS projection")
		}
		config, err := pack(cfg)
		return corsFilter, config, err
	case "rate_limit":
		if c.Requests == 0 || c.Requests > math.MaxUint32 || c.Interval == 0 || c.Interval > uint64(math.MaxInt64/int64(time.Second)) {
			return "", nil, fmt.Errorf("rate limit exceeds Envoy bounds")
		}
		cfg := &limit.LocalRateLimit{StatPrefix: "stoa_local", TokenBucket: &typepb.TokenBucket{MaxTokens: uint32(c.Requests), TokensPerFill: wrapperspb.UInt32(uint32(c.Requests)), FillInterval: durationpb.New(time.Duration(c.Interval) * time.Second)}, FilterEnabled: hundred(), FilterEnforced: hundred()}
		if err = cfg.ValidateAll(); err != nil {
			return "", nil, fmt.Errorf("invalid rate limit projection")
		}
		config, err := pack(cfg)
		return limitFilter, config, err
	case "ip_filter":
		action := rbacconfig.RBAC_ALLOW
		if strings.EqualFold(c.Mode, "deny") {
			action = rbacconfig.RBAC_DENY
		} else if !strings.EqualFold(c.Mode, "allow") {
			return "", nil, fmt.Errorf("invalid address filter mode")
		}
		principals := []*rbacconfig.Principal{}
		for _, value := range c.Addresses {
			prefix, e := netip.ParsePrefix(value)
			if e != nil {
				ip, addrErr := netip.ParseAddr(value)
				if addrErr != nil {
					return "", nil, fmt.Errorf("invalid address filter entry")
				}
				prefix = netip.PrefixFrom(ip, ip.BitLen())
			}
			if prefix.Addr().Zone() != "" {
				return "", nil, fmt.Errorf("invalid address filter entry")
			}
			prefix = prefix.Masked()
			principals = append(principals, &rbacconfig.Principal{Identifier: &rbacconfig.Principal_DirectRemoteIp{DirectRemoteIp: &core.CidrRange{AddressPrefix: prefix.Addr().String(), PrefixLen: wrapperspb.UInt32(uint32(prefix.Bits()))}}})
		}
		rules := map[string]*rbacconfig.Policy{}
		if len(principals) > 0 {
			rules["stoa"] = &rbacconfig.Policy{Permissions: []*rbacconfig.Permission{{Rule: &rbacconfig.Permission_Any{Any: true}}}, Principals: principals}
		}
		cfg := &rbac.RBACPerRoute{Rbac: &rbac.RBAC{Rules: &rbacconfig.RBAC{Action: action, Policies: rules}}}
		if err = cfg.ValidateAll(); err != nil {
			return "", nil, fmt.Errorf("invalid address filter projection")
		}
		config, err := pack(cfg)
		return rbacFilter, config, err
	}
	return "", nil, fmt.Errorf("unsupported Envoy policy")
}
