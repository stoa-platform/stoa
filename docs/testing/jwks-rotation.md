# CAB-2314 offline JWKS rotation

The initial publication failed with `unsupported Envoy policy`. The local `jwt_authn` policy now carries a public `jose.JSONWebKeySet` in `local_jwks`. Each `Server.Update` publishes a distinct snapshot on one in-memory gRPC ADS stream. The client acknowledges CDS, LDS and RDS, follows the protected route's requirement to the listener provider and reads its inline JWKS.

| Published keys | Token A | Token B |
| --- | --- | --- |
| A | Accepted | Unknown key ID |
| A and B | Accepted | Accepted |
| B | Unknown key ID | Accepted |

The test generates two P-256 keys per run and reuses both ES256 tokens across all three versions. Go JOSE verifies signatures, issuer, audience and expiry using the received configuration. The second route stays independent. Empty sets, duplicate IDs and private keys leave the last valid snapshot in place.

## Local evidence

With Go 1.26 and cached dependencies, run from `stoa-go` to reproduce the 100 successful runs of each regression.

```sh
GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off go test -mod=readonly -race -count=100 -shuffle=on -run '^TestRegressionCAB2314' ./internal/xds
```

The existing `stoa-go-ci.yml` test step includes these tests through `go test -v -race -coverprofile=coverage.out ./...`. This local check covers xDS delivery and Go verification. It runs without a live Envoy process, an external issuer or a remote CI run.
