# CAB-2314 offline JWKS rotation

The initial publication failed with `unsupported Envoy policy`. The local `jwt_authn` policy now carries a public `jose.JSONWebKeySet` in `local_jwks`. In `TestRegressionCAB2314JWKSRotation`, three calls to `Server.Update` publish three distinct snapshots on one in-memory gRPC ADS stream. The client acknowledges CDS, LDS and RDS, follows the protected route's requirement to the listener provider and reads its inline JWKS.

| Published keys | Token A | Token B |
| --- | --- | --- |
| A | Accepted | Unknown key ID |
| A and B | Accepted | Accepted |
| B | Unknown key ID | Accepted |

The test generates two P-256 keys per run and reuses both ES256 tokens across all three versions. Go JOSE verifies signatures, issuer, audience and expiry using the received configuration. The second route stays independent. Empty sets, duplicate IDs and private keys leave the last valid snapshot in place.

## Repeating a removal

`TestRegressionCAB2314RepeatedKeyRemovalNeedsFreshACKs` publishes A+B → B → A+B → B. Both B snapshots have the same content and version. Before the fix, `WaitAck` reported success for the second removal before the client acknowledged it. A delayed listener NACK from the first removal could also reject the second.

The test now observes a timeout before fresh ACKs arrive. A second stream sends the delayed NACK and receives the current listener. The main stream then confirms all three resource types. Publishing B again without an intervening change preserves those ACKs because ADS sends no new snapshot.

## Local evidence

All three regressions passed 100 times each with the race detector on Go 1.26.0. To reproduce the check with cached dependencies, run from `stoa-go`.

```sh
GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off go test -mod=readonly -race -count=100 -shuffle=on -run '^TestRegressionCAB2314' ./internal/xds
```

`go vet ./internal/xds` passed. The offline xDS suite passed ten times each with `GOMAXPROCS` set to 1, 2 and 4, covering 96.0% of statements. This run excluded the two opt-in tests that launch Envoy.

The existing `stoa-go-ci.yml` test step includes these tests through `go test -v -race -coverprofile=coverage.out ./...`. This local check covers xDS delivery and Go verification. It runs without a live Envoy process, an external issuer or a remote CI run.
