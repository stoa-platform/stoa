// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

package xds

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"encoding/json"
	"errors"
	"slices"
	"testing"
	"time"

	listener "github.com/envoyproxy/go-control-plane/envoy/config/listener/v3"
	route "github.com/envoyproxy/go-control-plane/envoy/config/route/v3"
	authn "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/http/jwt_authn/v3"
	hcm "github.com/envoyproxy/go-control-plane/envoy/extensions/filters/network/http_connection_manager/v3"
	discovery "github.com/envoyproxy/go-control-plane/envoy/service/discovery/v3"
	resource "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

func rotationToken(t *testing.T, kid string) (jose.JSONWebKey, *jwt.JSONWebToken) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	signer, err := jose.NewSigner(jose.SigningKey{Algorithm: jose.ES256, Key: key},
		new(jose.SignerOptions).WithHeader("kid", kid))
	if err != nil {
		t.Fatal(err)
	}
	raw, err := jwt.Signed(signer).Claims(jwt.Claims{
		Issuer: "rotation", Audience: jwt.Audience{"catalog"}, Expiry: jwt.NewNumericDate(time.Now().Add(time.Hour)),
	}).Serialize()
	if err != nil {
		t.Fatal(err)
	}
	token, err := jwt.ParseSigned(raw, []jose.SignatureAlgorithm{jose.ES256})
	if err != nil {
		t.Fatal(err)
	}
	return jose.JSONWebKey{Key: &key.PublicKey, KeyID: kid, Use: "sig", Algorithm: "ES256"}, token
}

func rotationRoutes(keys ...jose.JSONWebKey) []Route {
	rs := routes()
	rs[0].Policies = []Policy{{ID: "rotation", Type: "jwt_authn", Config: map[string]interface{}{
		"issuer": "rotation", "audience": "catalog", "local_jwks": jose.JSONWebKeySet{Keys: keys},
	}}}
	return rs
}

func TestRegressionCAB2314JWKSRotation(t *testing.T) {
	a, tokenA := rotationToken(t, "A")
	b, tokenB := rotationToken(t, "B")
	s, client := harness(t, own)
	stream := open(t, client)
	for _, kind := range []string{resource.ClusterType, resource.ListenerType, resource.RouteType} {
		if err := stream.Send(&discovery.DiscoveryRequest{TypeUrl: kind}); err != nil {
			t.Fatal(err)
		}
	}
	seen := map[string]bool{}
	for _, step := range []struct {
		name         string
		keys         []jose.JSONWebKey
		wantA, wantB error
	}{
		{"A", []jose.JSONWebKey{a}, nil, jose.ErrJWKSKidNotFound},
		{"A+B", []jose.JSONWebKey{a, b}, nil, nil},
		{"B", []jose.JSONWebKey{b}, jose.ErrJWKSKidNotFound, nil},
	} {
		t.Logf("publishing %s", step.name)
		version, err := s.Update(t.Context(), rotationRoutes(step.keys...))
		if err != nil {
			t.Fatal(err)
		}
		if version == "" || seen[version] {
			t.Fatalf("missing or reused version at %s", step.name)
		}
		seen[version] = true
		provider := receiveRotation(t, stream, version)
		var keys jose.JSONWebKeySet
		if err := json.Unmarshal([]byte(provider.GetLocalJwks().GetInlineString()), &keys); err != nil {
			t.Fatal(err)
		}
		if len(keys.Keys) != len(step.keys) {
			t.Fatalf("unexpected key count at %s", step.name)
		}
		for _, k := range keys.Keys {
			if !k.IsPublic() {
				t.Fatal("non-public key in listener")
			}
		}
		for token, want := range map[*jwt.JSONWebToken]error{tokenA: step.wantA, tokenB: step.wantB} {
			var claims jwt.Claims
			err := token.Claims(keys, &claims)
			if !errors.Is(err, want) {
				t.Fatalf("%s, kid %s: got %v, want %v", step.name, token.Headers[0].KeyID, err, want)
			}
			if err != nil {
				continue
			}
			if err := claims.Validate(jwt.Expected{Issuer: provider.Issuer, AnyAudience: provider.Audiences}); err != nil {
				t.Fatal(err)
			}
		}
		if err := s.WaitAck(t.Context(), version, 0); err != nil {
			t.Fatal(err)
		}
	}
}

func TestRegressionCAB2314RepeatedKeyRemovalNeedsFreshACKs(t *testing.T) {
	a, _ := rotationToken(t, "A")
	b, _ := rotationToken(t, "B")
	s, client := harness(t, own)
	stream := open(t, client)
	for _, kind := range []string{resource.ClusterType, resource.ListenerType, resource.RouteType} {
		if err := stream.Send(&discovery.DiscoveryRequest{TypeUrl: kind}); err != nil {
			t.Fatal(err)
		}
	}
	publish := func(keys ...jose.JSONWebKey) string {
		t.Helper()
		version, err := s.Update(t.Context(), rotationRoutes(keys...))
		if err != nil {
			t.Fatal(err)
		}
		return version
	}
	confirm := func(version string) {
		t.Helper()
		receiveRotation(t, stream, version)
		if err := s.WaitAck(t.Context(), version, 0); err != nil {
			t.Fatal(err)
		}
	}

	confirm(publish(a, b))
	onlyB := publish(b)
	confirm(onlyB)
	// A second stream still has an outstanding response from the first removal.
	lagging := open(t, client)
	old := receive(t, lagging, resource.ListenerType, "own")
	if old.VersionInfo != onlyB || old.Nonce == "" {
		t.Fatal("missing listener receipt for the first removal")
	}
	confirm(publish(a, b))
	if publish(b) != onlyB {
		t.Fatal("identical JWKS did not reproduce the original version")
	}
	if err := s.WaitAck(t.Context(), onlyB, time.Millisecond); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("second removal inherited previous ACKs: %v", err)
	}
	if err := lagging.Send(&discovery.DiscoveryRequest{
		TypeUrl: old.TypeUrl, ResponseNonce: old.Nonce,
		ErrorDetail: status.New(codes.InvalidArgument, "late rejection").Proto(),
	}); err != nil {
		t.Fatal(err)
	}
	// Receiving the retry proves the server has processed the delayed NACK.
	if retry, err := lagging.Recv(); err != nil || retry.GetVersionInfo() != onlyB {
		t.Fatalf("expected the current listener after the NACK: %v", err)
	}
	confirm(onlyB)
	// An unchanged active snapshot does not trigger another ADS response.
	if err := s.WaitAck(t.Context(), publish(b), time.Millisecond); err != nil {
		t.Fatalf("unchanged JWKS lost its ACKs: %v", err)
	}
}

func TestRegressionCAB2314InvalidJWKSRetainsSnapshot(t *testing.T) {
	a, _ := rotationToken(t, "A")
	private, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	s, client := harness(t, own)
	version, err := s.Update(t.Context(), rotationRoutes(a))
	if err != nil {
		t.Fatal(err)
	}
	for _, keys := range [][]jose.JSONWebKey{nil, {a, a}, {{Key: private, KeyID: "B"}}} {
		if _, err := s.Update(t.Context(), rotationRoutes(keys...)); err == nil {
			t.Fatal("accepted empty, duplicate or private key set")
		}
	}
	if receive(t, open(t, client), resource.ListenerType, "own").VersionInfo != version {
		t.Fatal("rejected update replaced the last valid listener")
	}
}

func receiveRotation(t *testing.T, stream discovery.AggregatedDiscoveryService_StreamAggregatedResourcesClient, version string) *authn.JwtProvider {
	t.Helper()
	var l listener.Listener
	var rc route.RouteConfiguration
	for range 3 {
		r, err := stream.Recv()
		if err != nil {
			t.Fatal(err)
		}
		if r.VersionInfo != version || len(r.Resources) == 0 {
			t.Fatalf("unexpected snapshot for %s", r.TypeUrl)
		}
		switch r.TypeUrl {
		case resource.ListenerType:
			err = r.Resources[0].UnmarshalTo(&l)
		case resource.RouteType:
			err = r.Resources[0].UnmarshalTo(&rc)
		case resource.ClusterType:
		default:
			t.Fatalf("unexpected type %s", r.TypeUrl)
		}
		if err != nil {
			t.Fatal(err)
		}
		if err := stream.Send(&discovery.DiscoveryRequest{TypeUrl: r.TypeUrl, VersionInfo: version, ResponseNonce: r.Nonce}); err != nil {
			t.Fatal(err)
		}
	}
	var manager hcm.HttpConnectionManager
	if err := l.FilterChains[0].Filters[0].GetTypedConfig().UnmarshalTo(&manager); err != nil {
		t.Fatal(err)
	}
	const filter = "envoy.filters.http.jwt_authn"
	var cfg authn.JwtAuthentication
	filters := manager.HttpFilters
	if len(filters) != 3 || filters[0].Name != "envoy.filters.http.ext_authz" || filters[1].Name != filter || filters[2].Name != "envoy.filters.http.router" {
		t.Fatal("unexpected JWT filter chain")
	}
	if err := filters[1].GetTypedConfig().UnmarshalTo(&cfg); err != nil {
		t.Fatal(err)
	}
	var perRoute authn.PerRouteConfig
	for _, r := range rc.VirtualHosts[0].Routes {
		typedConfig := r.TypedPerFilterConfig[filter]
		if r.Name == "b" {
			if typedConfig != nil {
				t.Fatal("JWT requirement leaked to the other route")
			}
			continue
		}
		if err := typedConfig.UnmarshalTo(&perRoute); err != nil {
			t.Fatal(err)
		}
	}
	p := cfg.Providers[cfg.RequirementMap[perRoute.GetRequirementName()].GetProviderName()]
	if p.GetIssuer() != "rotation" || !slices.Equal(p.GetAudiences(), []string{"catalog"}) || p.GetRemoteJwks() != nil {
		t.Fatal("missing or incorrect local JWT provider")
	}
	return p
}
