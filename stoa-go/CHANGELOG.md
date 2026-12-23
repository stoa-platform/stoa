# Changelog

## [0.3.14](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.13...stoa-go-v0.3.14) (2026-12-23)


### Features

* **stoa-connect:** add Envoy runtime lifecycle, readyz, ext_authz TLS and webhook isolation (CAB-3308) ([427bb62](https://github.com/stoa-platform/stoa/commit/427bb6230aded0a930ae39cba95d6fb89db58543))


### Bug Fixes

* apply ticket acceptance criteria (CAB-3303) ([c97d487](https://github.com/stoa-platform/stoa/commit/c97d487fac2656eeb9e20f40a48a02cc3818eeeb))
* apply ticket acceptance criteria (CAB-3303) ([2c9dbbe](https://github.com/stoa-platform/stoa/commit/2c9dbbe79c5fa14ad72e34db1c48a5bd463ea025))

## [0.3.13](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.12...stoa-go-v0.3.13) (2026-12-22)


### Features

* **xds:** add deployment.environment custom tag to Envoy OTel tracing (CAB-3295) ([8e68e81](https://github.com/stoa-platform/stoa/commit/8e68e810ab60cac7de76efd177b954b6d148bf3a))
* **xds:** add deployment.environment custom tag to Envoy OTel tracing (CAB-3295) ([1609875](https://github.com/stoa-platform/stoa/commit/1609875043b49b2e50ba07e612390fc198ba0709))


### Bug Fixes

* address review findings (CAB-2314) ([99245be](https://github.com/stoa-platform/stoa/commit/99245befd0672243579fb179ac54dfb3bf26e5be))
* address review findings (CAB-3297) ([0265e68](https://github.com/stoa-platform/stoa/commit/0265e68fa5c758f764eeaf8f1b55cea0b1c3aa61))
* address review findings (CAB-3297) ([fe6c149](https://github.com/stoa-platform/stoa/commit/fe6c1496cf1da7ba1787c0f6fecf8c0ca7d75907))
* address review findings (CAB-3299) ([858d242](https://github.com/stoa-platform/stoa/commit/858d242e7575738b8265a4df8a169d4366b39aa4))
* address review findings (CAB-3299) ([eaaebaf](https://github.com/stoa-platform/stoa/commit/eaaebaf03631b4e1cb9c9515dd43330f03b4803a))

## [0.3.12](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.11...stoa-go-v0.3.12) (2026-12-22)


### Features

* **connect:** expose Prometheus metrics for Envoy xDS sync (CAB-3284) ([e81966f](https://github.com/stoa-platform/stoa/commit/e81966f4bd25e684df56f66543c1e8ef59f615a4))
* **connect:** Prometheus metrics for Envoy xDS sync (CAB-3284) ([008da90](https://github.com/stoa-platform/stoa/commit/008da90e89d76d76dfcb1957af36d2db1dd934db))
* **stoactl:** add audit verify-transfer offline chain verifier (CAB-3287) ([e8238dd](https://github.com/stoa-platform/stoa/commit/e8238ddd1184eb2aa0abad585b5910e9bff263cf))
* **stoactl:** add audit verify-transfer offline JSONL chain verifier (CAB-3287) ([8d5114e](https://github.com/stoa-platform/stoa/commit/8d5114e18a51a691759b7cd55eff0522b81d0cfa))
* **stoactl:** add delete mcpserver (CAB-3130) ([ac52c17](https://github.com/stoa-platform/stoa/commit/ac52c177098c9b4a23d0f9eb0bbbe355acf12f6e))
* **stoactl:** add delete mcpserver (CAB-3130) ([2f1cea6](https://github.com/stoa-platform/stoa/commit/2f1cea69a7c6d27c256b7560c2d2246924467671))
* **stoactl:** add get mcpservers command (CAB-3146) ([ca69b88](https://github.com/stoa-platform/stoa/commit/ca69b88807dec573bce4c2bee5f201ebbd6320ee))
* **stoactl:** add get mcpservers command (CAB-3146) ([77a7db2](https://github.com/stoa-platform/stoa/commit/77a7db2ee132eb8eee5703f79d9caa39d545a370))
* **xds:** add optional OpenTelemetry tracing on Envoy listener (CAB-3281) ([54e7021](https://github.com/stoa-platform/stoa/commit/54e7021190f6d0a19a71f7129b94acacc6c5b362))
* **xds:** expose Prometheus metrics for xDS server (CAB-3290) ([a8fba83](https://github.com/stoa-platform/stoa/commit/a8fba83bec41a2998740c42b87b4dbe155f17f41))
* **xds:** expose Prometheus metrics for xDS server streams, ACK/NACK, and snapshots (CAB-3290) ([7f3ec37](https://github.com/stoa-platform/stoa/commit/7f3ec3767fa9ea269df049c110b868fb800c287d))
* **xds:** optional OpenTelemetry tracing on Envoy listener (CAB-3281) ([928df3f](https://github.com/stoa-platform/stoa/commit/928df3f076ba198f1474659aadbaec04b0cfe66c))


### Bug Fixes

* address review findings (CAB-2314) ([99245be](https://github.com/stoa-platform/stoa/commit/99245befd0672243579fb179ac54dfb3bf26e5be))
* address review findings (CAB-2314) ([97d2873](https://github.com/stoa-platform/stoa/commit/97d2873ba8974b1273e084d1f8a4cb17938fb0da))
* address review findings (CAB-2314) ([f5ea3ba](https://github.com/stoa-platform/stoa/commit/f5ea3ba08d1667f18472a894f9e828bd41e3a1fc))
* **cli:** reject invalid gateway ports before stoactl init (CAB-3179) ([7df665d](https://github.com/stoa-platform/stoa/commit/7df665dc2980bacb1ba4d486e4cd10f45c71ac49))
* **cli:** reject invalid gateway ports before stoactl init (CAB-3179) ([e180186](https://github.com/stoa-platform/stoa/commit/e18018644de6f3a95788d8ed918328d5f1b5ce8f))
* **gateway:** fallback to default SSE reconnect interval on non-positive duration (CAB-3239) ([b6c225a](https://github.com/stoa-platform/stoa/commit/b6c225a28ef4c19bc7100b1ea4ddb3794d311a1a))
* **gateway:** fallback to default SSE reconnect interval on non-positive duration (CAB-3239) ([0ee340e](https://github.com/stoa-platform/stoa/commit/0ee340eaf0e2781d0d079484889a5f103bd31c50))
* **security:** enforce TLS with peer identity validation for remote OTLP collectors (CAB-3281) ([9ba5f24](https://github.com/stoa-platform/stoa/commit/9ba5f2413118c2090e49485292e8d47d04157ed3))
* **stoa-go:** avoid splitting UTF-8 runes when truncating bridge tool metadata (CAB-3246) ([040638e](https://github.com/stoa-platform/stoa/commit/040638ef59fea8791c78ba9b41f3ba12aed93194))
* **stoa-go:** avoid splitting UTF-8 runes when truncating bridge tool metadata (CAB-3246) ([72b1a19](https://github.com/stoa-platform/stoa/commit/72b1a19b37d4f0636d4acbcec68b60e4577a9d1b))
* **stoa-go:** fallback to default route sync interval on non-positive duration (CAB-3227) ([667af44](https://github.com/stoa-platform/stoa/commit/667af44a6d9bf9d7b7ae92edabfe30f94dec5d18))
* **stoa-go:** fallback to default route sync interval on non-positive duration (CAB-3227) ([dde0431](https://github.com/stoa-platform/stoa/commit/dde04316ee0f88d6b3eb92e273419dd36c567d04))
* **stoactl:** count Unicode characters in API names (CAB-3202) ([9177f5a](https://github.com/stoa-platform/stoa/commit/9177f5a4d382c2da32dd4232eca71fe087b22d0c))
* **stoactl:** count Unicode characters in API names (CAB-3202) ([99e1ae7](https://github.com/stoa-platform/stoa/commit/99e1ae7bc0e6662a83e742e351af712b716e671e))
* **stoactl:** decode environments API response correctly (CAB-3158) ([f5965bd](https://github.com/stoa-platform/stoa/commit/f5965bd28b427d287e69b5705833e454a1d6889c))
* **stoactl:** decode environments API response correctly (CAB-3158) ([56c0a81](https://github.com/stoa-platform/stoa/commit/56c0a81aadc604cdb5f336e1884a58bf4f4b25bb))
* **stoactl:** encode deployment list query parameters (CAB-3154) ([f1c68b2](https://github.com/stoa-platform/stoa/commit/f1c68b2043c9e9fa3332488f23fedf86972c749a))
* **stoactl:** encode deployment list query parameters (CAB-3154) ([58a9b8a](https://github.com/stoa-platform/stoa/commit/58a9b8ae6f0243f52e0ed82181ae7d320124e4ea))
* **stoactl:** encode token usage time range in both request URLs (CAB-3184) ([09577e5](https://github.com/stoa-platform/stoa/commit/09577e59d3b2e6410d4c2b8a0e4e739be372ba03))
* **stoactl:** encode token usage time range in both request URLs (CAB-3184) ([65d5251](https://github.com/stoa-platform/stoa/commit/65d5251ebcabdfa274590fbc80dfae369a9beebc))
* **stoactl:** make MCPServer apply idempotent (CAB-3129) ([371cb6c](https://github.com/stoa-platform/stoa/commit/371cb6ca71ebc1038f0b3a1af20d1d4baca73331))
* **stoactl:** make MCPServer apply idempotent (CAB-3129) ([28e79be](https://github.com/stoa-platform/stoa/commit/28e79bed787ca1ef506d222bbf0a11aa68676c96))
* **stoactl:** reject blank context names (CAB-3170) ([fc224c4](https://github.com/stoa-platform/stoa/commit/fc224c4eaa61d8a7311000acf7076d1a6e6f7ef8))
* **stoactl:** reject blank context names (CAB-3170) ([8761d93](https://github.com/stoa-platform/stoa/commit/8761d935680ef1dbd46a70126d3e5b986271cab0))
* **stoactl:** reject conflicting tenant names in apply manifests (CAB-3166) ([c1b7d4d](https://github.com/stoa-platform/stoa/commit/c1b7d4d7468f79197caad8845258417465abb8e6))
* **stoactl:** reject conflicting tenant names in apply manifests (CAB-3166) ([67a7b4c](https://github.com/stoa-platform/stoa/commit/67a7b4c13012f541d01aebc38309c3cf44c5420d))
* **stoactl:** reject overflowing audit export durations (CAB-3162) ([90574de](https://github.com/stoa-platform/stoa/commit/90574deff9f1eeb68a0bb15f412d4ef8799b7fc4))
* **stoactl:** reject overflowing audit export durations (CAB-3162) ([99eb686](https://github.com/stoa-platform/stoa/commit/99eb6867d3363e90fd7927316c227eebcf30c7dc))
* **stoactl:** report partial tool registration failures in bridge --apply (CAB-3174) ([33e8380](https://github.com/stoa-platform/stoa/commit/33e83803d786cc7a742e99df4216162e70e1c9b5))
* **stoactl:** report partial tool registration failures in bridge --apply (CAB-3174) ([4121d9e](https://github.com/stoa-platform/stoa/commit/4121d9e294c46e9963571c27a7a6c2e9f4d13d78))
* **stoactl:** route subscription listing to tenant or /my endpoint (CAB-3150) ([0e8787d](https://github.com/stoa-platform/stoa/commit/0e8787d189e9e4b5e91ad6158ef0d7e277798ecf))
* **stoactl:** route subscription listing to tenant or /my endpoint (CAB-3150) ([f262a63](https://github.com/stoa-platform/stoa/commit/f262a6363bdfb9d0c5f6b135772c3ae292119284))
* **stoactl:** stable token-usage row order and K-to-M rounding (CAB-3120) ([13e74c4](https://github.com/stoa-platform/stoa/commit/13e74c48087211888ddb14a02a57caa1b7749405))
* **stoactl:** stable token-usage row order and K-to-M rounding (CAB-3120) ([887150e](https://github.com/stoa-platform/stoa/commit/887150e16aefe16c72e776760ddcd69f9c0a5952))
* **stoactl:** standardize operational messages (CAB-3096) ([3b4a321](https://github.com/stoa-platform/stoa/commit/3b4a321d4e9375bacccb90f56d74455c1f7bcd75))
* **stoactl:** standardize operational messages (CAB-3096) ([a4905dd](https://github.com/stoa-platform/stoa/commit/a4905ddb15ddcbef9307053480c0bab40b5f11f1))

## [0.3.11](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.10...stoa-go-v0.3.11) (2026-11-22)


### Features

* **api:** lifecycle SSE propagation and Envoy policy translation ([592a731](https://github.com/stoa-platform/stoa/commit/592a731a6599611e6b08894e3d3bca83d242b6bb))
* **migration:** generate Camel XML from synthetic constant-map flows ([#3096](https://github.com/stoa-platform/stoa/issues/3096)) ([1c99a76](https://github.com/stoa-platform/stoa/commit/1c99a76d0345356ce16d0b20aade2c61e1fc8c21))
* **stoa-go:** add Envoy adapter to stoa-connect ([e63bbb9](https://github.com/stoa-platform/stoa/commit/e63bbb942d06896e034d112f9a8cc1b9a9e88877))
* **stoa-go:** add xDS snapshot cache and ADS server ([412edcc](https://github.com/stoa-platform/stoa/commit/412edcc54959f45ab463d5c786e34d24501b74b9))
* **stoa-go:** bind xDS routes to the tenant and the API ([3c40059](https://github.com/stoa-platform/stoa/commit/3c40059225344f19a52c087adfa7370bbbcf7f40))
* **stoactl:** ownership-safe gateway contract reconciliation ([#3101](https://github.com/stoa-platform/stoa/issues/3101)) ([375adcc](https://github.com/stoa-platform/stoa/commit/375adccc8f9cda3f476f3aecfc47ff341a0d47ee))

### Bug Fixes

* **ci:** pin base images and recognize immutable SBOM digests ([#2974](https://github.com/stoa-platform/stoa/issues/2974)) ([4e0d2b1](https://github.com/stoa-platform/stoa/commit/4e0d2b142330a83ac26bca08295af19ca457b6d8))
* **security:** upgrade kin-openapi to 0.149.0, go-jose/v4 to 4.1.6, and jsonschema/v6 to 6.0.3 ([#2995](https://github.com/stoa-platform/stoa/issues/2995)) ([de01fb2](https://github.com/stoa-platform/stoa/commit/de01fb28dffbf96b9bfba2fd1a3801534dc6204b))
* **security:** upgrade go-logr/logr to 1.4.4 and OpenTelemetry to 1.45.0 ([#2998](https://github.com/stoa-platform/stoa/issues/2998)) ([9e6fe9b](https://github.com/stoa-platform/stoa/commit/9e6fe9b817f6ebc60457487f81f6c8e569a0b0d7))
* **stoa-go:** check test cleanup, update Envoy options and update grpc ([ec2dad7](https://github.com/stoa-platform/stoa/commit/ec2dad7f2a9d80193c8c0fb0936dafb742dc54d1))
* **stoa-go:** verify ipList in DENY mode ([0c9d952](https://github.com/stoa-platform/stoa/commit/0c9d952bc4bb0cde55dbedfa1cfeaffb915ca507))
* **stoa-go:** enforce policy contract in connect adapters ([1f34a3f](https://github.com/stoa-platform/stoa/commit/1f34a3fad015809c9af30dd85b285e31b162c595))

## [0.3.10](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.9...stoa-go-v0.3.10) (2026-05-06)


### Bug Fixes

* **observability:** wire sidecar and stoa-connect telemetry ([#2709](https://github.com/stoa-platform/stoa/issues/2709)) ([bfa4510](https://github.com/stoa-platform/stoa/commit/bfa45107790dd5215efd9fa1d62fd504b1e20e66))

## [0.3.9](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.8...stoa-go-v0.3.9) (2026-05-01)


### Bug Fixes

* **stoa-connect:** normalize webMethods externalDocs payload ([7cec6c8](https://github.com/stoa-platform/stoa/commit/7cec6c892915c03042bfccf8cd1c444b9d5bbc5b))
* **sync:** enforce route ack step consistency ([#2654](https://github.com/stoa-platform/stoa/issues/2654)) ([4c7e1e6](https://github.com/stoa-platform/stoa/commit/4c7e1e641b5bf4497a349dc9e40c90a02b98290f))

## [0.3.8](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.7...stoa-go-v0.3.8) (2026-04-23)


### Bug Fixes

* **stoa-go:** close GO-1 P0 — 6 critical webMethods adapter bugs ([#2492](https://github.com/stoa-platform/stoa/issues/2492)) ([afaef4b](https://github.com/stoa-platform/stoa/commit/afaef4bf9ef2148efe129de31fd2bab72fa640ed))
* **stoa-go:** GO-1 P1 — externalDocs walk + jwt/ipFilter mapping ([#2494](https://github.com/stoa-platform/stoa/issues/2494)) ([d9f9089](https://github.com/stoa-platform/stoa/commit/d9f90895b3866610e40241d2e08e4878b72718b0))
* **stoa-go:** GO-1 P2 — defensive hardening + cleanup (7 bugs) ([#2495](https://github.com/stoa-platform/stoa/issues/2495)) ([f9542cf](https://github.com/stoa-platform/stoa/commit/f9542cf6738ae2cfadd8cd6bdd9045f38047d318))

## [0.3.7](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.6...stoa-go-v0.3.7) (2026-04-19)


### Features

* **cli:** support Tool kind in stoactl apply + global --namespace flag ([#2407](https://github.com/stoa-platform/stoa/issues/2407)) ([a2b28cc](https://github.com/stoa-platform/stoa/commit/a2b28cc4321ca5a519955003c090d243fd1802d6))


### Bug Fixes

* **cli:** plumb --admin flag through all stoactl commands (CAB-2107) ([#2413](https://github.com/stoa-platform/stoa/issues/2413)) ([c124691](https://github.com/stoa-platform/stoa/commit/c124691691d7f8541f0a8b7efa9fcf53e7b10a4f))
* **mcp:** restore temperature=0 + add tool-name bijection in phase05 bench (CAB-2116) ([#2428](https://github.com/stoa-platform/stoa/issues/2428)) ([0d6eccc](https://github.com/stoa-platform/stoa/commit/0d6eccc75830b29edccc79a963842982ec643b24))

## [0.3.6](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.5...stoa-go-v0.3.6) (2026-04-17)


### Bug Fixes

* **cli:** scope stoactl API CRUD to tenant paths + audit docs (CAB-2095) ([#2398](https://github.com/stoa-platform/stoa/issues/2398)) ([aca8fc5](https://github.com/stoa-platform/stoa/commit/aca8fc5319e728c0ce813c879ca573f83066bd67))

## [0.3.5](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.4...stoa-go-v0.3.5) (2026-04-15)


### Features

* **cli:** add full resource CRUD to stoactl (CAB-2053 phase 3) ([#2345](https://github.com/stoa-platform/stoa/issues/2345)) ([be1ac62](https://github.com/stoa-platform/stoa/commit/be1ac625c10f9a7ce1a0985c7344211084da212d))
* **cli:** unified schema registry gostoa.dev/v1beta1 (CAB-2053 phase 4) ([#2348](https://github.com/stoa-platform/stoa/issues/2348)) ([f70c12d](https://github.com/stoa-platform/stoa/commit/f70c12d8a9cf5560f49a0031756f8e6ce0f12f6c))

## [0.3.4](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.3...stoa-go-v0.3.4) (2026-04-09)


### Features

* **gateway:** stoactl catalog sync + audit export (CAB-2021, CAB-2022) ([#2268](https://github.com/stoa-platform/stoa/issues/2268)) ([e48a365](https://github.com/stoa-platform/stoa/commit/e48a3650fdfc27c5778a6bb49679b4ba14c0597d))


### Bug Fixes

* **cli:** align stoactl mcp with gateway response formats (CAB-2006) ([#2248](https://github.com/stoa-platform/stoa/issues/2248)) ([fc56a32](https://github.com/stoa-platform/stoa/commit/fc56a324b3caa4c401f03f1598b71047d31bb05a))

## [0.3.3](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.2...stoa-go-v0.3.3) (2026-04-08)


### Features

* add target_gateway_url to gateway detail panel ([#2069](https://github.com/stoa-platform/stoa/issues/2069)) ([c07557f](https://github.com/stoa-platform/stoa/commit/c07557feb537c2f029909763e62cf719eacb18db))
* **api,gateway:** generation-based sync reconciliation (CAB-1950) ([#2132](https://github.com/stoa-platform/stoa/issues/2132)) ([d78db2b](https://github.com/stoa-platform/stoa/commit/d78db2b087becfd7a8ae4bf6862f23f5fbb5545e))
* **api:** gateway enabled flag + visibility + soft disable (CAB-1979) ([#2201](https://github.com/stoa-platform/stoa/issues/2201)) ([0136dd7](https://github.com/stoa-platform/stoa/commit/0136dd749acfb8b4d0e64be3a5a3388c4f6b17b8))
* **api:** outbound-only connect — webmethods lifecycle + OpenAPI spec delivery (CAB-1929) ([#2025](https://github.com/stoa-platform/stoa/issues/2025)) ([0fb3266](https://github.com/stoa-platform/stoa/commit/0fb326683f159da2da42aa16f9f145d8f48bc6e3))
* **api:** promotion deploy chain — state machine, route-sync-ack, verify+activate ([#2034](https://github.com/stoa-platform/stoa/issues/2034)) ([fe242c8](https://github.com/stoa-platform/stoa/commit/fe242c821b2a412b94b84614f607f0d8f3ade21a))
* **cli:** stoactl mcp subcommand + shell completions (CAB-2006) ([#2247](https://github.com/stoa-platform/stoa/issues/2247)) ([c1f339a](https://github.com/stoa-platform/stoa/commit/c1f339ad1c8607c970208dd6549cce608692b4d6))
* **e2e:** subscription auth audit + observability fixes ([#2194](https://github.com/stoa-platform/stoa/issues/2194)) ([a77c0a2](https://github.com/stoa-platform/stoa/commit/a77c0a2bc4c0133df61ed8503ac18022f46eb349))
* **gateway:** add ui_url + public_url to stoa-connect registration (CAB-1953) ([#2167](https://github.com/stoa-platform/stoa/issues/2167)) ([0bdbe08](https://github.com/stoa-platform/stoa/commit/0bdbe08bf0f17827e4fd6be645aed0adeffc9341))
* **gateway:** agent-side sync step tracking (CAB-1947) ([#2130](https://github.com/stoa-platform/stoa/issues/2130)) ([5eaa4e4](https://github.com/stoa-platform/stoa/commit/5eaa4e4e710787b6745f3cbcc482f145254dd7ce))
* **gateway:** SSE deployment stream client for stoa-connect (CAB-1932) ([#2073](https://github.com/stoa-platform/stoa/issues/2073)) ([cd4a7e3](https://github.com/stoa-platform/stoa/commit/cd4a7e3bd963eea37aa73542ebac420f51ab318d))
* **gateway:** STOA Connect webMethods bridge — POC March 31 ([#1992](https://github.com/stoa-platform/stoa/issues/1992)) ([ccd1c3c](https://github.com/stoa-platform/stoa/commit/ccd1c3cafa7911c08912f0e113fbf9c3090d51a0))
* **gateway:** webMethods robustness — route sync ack + tests (CAB-1927) ([#2031](https://github.com/stoa-platform/stoa/issues/2031)) ([12b51af](https://github.com/stoa-platform/stoa/commit/12b51af19bb8aeb76663d7d8c80907680b7057d7))
* **go:** add webMethods OIDC + alias support (CAB-1926) ([#2021](https://github.com/stoa-platform/stoa/issues/2021)) ([28d6cb6](https://github.com/stoa-platform/stoa/commit/28d6cb68749f94bf75969758b8da00960711b0ea))
* **go:** add webMethods telemetry collection + config sync (CAB-1928) ([#2020](https://github.com/stoa-platform/stoa/issues/2020)) ([d645456](https://github.com/stoa-platform/stoa/commit/d64545607c894fccaba90e55f0750736f817466a))


### Bug Fixes

* **api,gateway,go:** normalize health check payloads (CAB-1916) ([#2008](https://github.com/stoa-platform/stoa/issues/2008)) ([0366d18](https://github.com/stoa-platform/stoa/commit/0366d18066aad1610cab0cacc15e554d26ebe0de))
* **api:** send openapi_spec as JSON object to stoa-connect ([#2036](https://github.com/stoa-platform/stoa/issues/2036)) ([a1fdec1](https://github.com/stoa-platform/stoa/commit/a1fdec199eff563bb9abf6d4e7be3c014548500e))
* **deps:** patch 11 security alerts — node-forge, picomatch, go-jose ([#2187](https://github.com/stoa-platform/stoa/issues/2187)) ([0be880e](https://github.com/stoa-platform/stoa/commit/0be880e232e9c6caa968c6a5295e54ed3967d654))
* **gateway,api:** resolve sync drift errors 400/401/500 (CAB-1944) ([#2126](https://github.com/stoa-platform/stoa/issues/2126)) ([65e2384](https://github.com/stoa-platform/stoa/commit/65e2384931d4c2ee5c28508de720a6e0c17920a8))
* **gateway:** re-register on heartbeat 404 after CP auto-purge ([#2103](https://github.com/stoa-platform/stoa/issues/2103)) ([12fac24](https://github.com/stoa-platform/stoa/commit/12fac2494c620cdfbbc9f0ff62dfe071dbabcd65))
* **gateway:** strip Swagger 2.0 $ref in responses + per-route sync-ack (CAB-1944) ([#2131](https://github.com/stoa-platform/stoa/issues/2131)) ([8c9f6a5](https://github.com/stoa-platform/stoa/commit/8c9f6a5dbc3e8ce6aa7f3c668ceaa47915eb31d1))
* **gateway:** uppercase securityScheme types + continue on sync error (CAB-1944) ([#2127](https://github.com/stoa-platform/stoa/issues/2127)) ([5598f62](https://github.com/stoa-platform/stoa/commit/5598f62aff005cfe8cd1debf2a4495b58eb42fd4))
* **gateway:** wM sync — swagger detection + spec-only payload ([#2037](https://github.com/stoa-platform/stoa/issues/2037)) ([e3a85c3](https://github.com/stoa-platform/stoa/commit/e3a85c36421562481aac85119c76c40c5754b714))
* **go:** fix webMethods adapter critical bugs (CAB-1925) ([#2019](https://github.com/stoa-platform/stoa/issues/2019)) ([a9d4a37](https://github.com/stoa-platform/stoa/commit/a9d4a37061198906aecfbb39103a7aa9c1307e32))
* **ui:** show gateway URLs for all modes + fix stoa-link hostname (CAB-1953) ([#2160](https://github.com/stoa-platform/stoa/issues/2160)) ([3ee4c66](https://github.com/stoa-platform/stoa/commit/3ee4c66397b89d506bbfcd6829637f0bc46ee563))

## [0.3.2](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.1...stoa-go-v0.3.2) (2026-03-25)


### Bug Fixes

* **ci:** fix Arena L0/L2 failures and add serverless GHA benchmark ([#1950](https://github.com/stoa-platform/stoa/issues/1950)) ([0cc0548](https://github.com/stoa-platform/stoa/commit/0cc0548c24521979236471acb6cd189c8ca4c479))
* **security:** persist opensearch security config + dashboard in git (CAB-1866) ([#1863](https://github.com/stoa-platform/stoa/issues/1863)) ([78ad9de](https://github.com/stoa-platform/stoa/commit/78ad9de2b19b144a28dacbdd087e7211298bb8aa))

## [0.3.1](https://github.com/stoa-platform/stoa/compare/stoa-go-v0.3.0...stoa-go-v0.3.1) (2026-03-23)


### Features

* **api,ui:** surface cost/token metrics in AI Factory dashboard (CAB-1666) ([#1487](https://github.com/stoa-platform/stoa/issues/1487)) ([9d385a1](https://github.com/stoa-platform/stoa/commit/9d385a16f0b11f5fc6c62abb563dde4664cde02d))
* **api:** adopt ArgoCD entries on gateway registration (CAB-1771) ([#1658](https://github.com/stoa-platform/stoa/issues/1658)) ([af45581](https://github.com/stoa-platform/stoa/commit/af455812305ff3cf2a89e965d54582ac9864c908))
* **connect:** credential relay — Vault consumer secret injection (CAB-1900) ([#1954](https://github.com/stoa-platform/stoa/issues/1954)) ([1fa00d1](https://github.com/stoa-platform/stoa/commit/1fa00d19ec5010d355382e336a7456183233048f))
* **connect:** route sync loop — fetch CP routes, push to local gateway (CAB-1898) ([#1953](https://github.com/stoa-platform/stoa/issues/1953)) ([81015c6](https://github.com/stoa-platform/stoa/commit/81015c6c96b2d3aaee002520eb36e470cc5601c1))
* **gateway:** add gRPC protocol support with proto parser and MCP bridge (CAB-1755) ([#1757](https://github.com/stoa-platform/stoa/issues/1757)) ([c221fef](https://github.com/stoa-platform/stoa/commit/c221fefeb9a412b456ce63277d29166d63094e9c))
* **gateway:** add OpenTelemetry instrumentation to stoa-connect (CAB-1870) ([#1853](https://github.com/stoa-platform/stoa/issues/1853)) ([7551a93](https://github.com/stoa-platform/stoa/commit/7551a93329551cec4843ef938d80067958de97af))
* **gateway:** API proxy config + credential injection (CAB-1723, CAB-1724) ([#1516](https://github.com/stoa-platform/stoa/issues/1516)) ([f8abfd1](https://github.com/stoa-platform/stoa/commit/f8abfd11970b61db3fec6c342b203d204ebdbdaa))
* **gateway:** expose OTLP ingress + HTTP exporter for VPS tracing (CAB-1870) ([#1855](https://github.com/stoa-platform/stoa/issues/1855)) ([283ee67](https://github.com/stoa-platform/stoa/commit/283ee673bb4f8bc664340b4c536d2493d9cf23eb))
* **gateway:** wire PingoraPool into proxy path (CAB-1849) ([#1905](https://github.com/stoa-platform/stoa/issues/1905)) ([ba39741](https://github.com/stoa-platform/stoa/commit/ba397419b0eae445ccf29b7c0b8d0f0f2d4733e8))
* **ui:** add contextual sub-navigation for hidden pages (CAB-1785) ([#1678](https://github.com/stoa-platform/stoa/issues/1678)) ([6f2f8d1](https://github.com/stoa-platform/stoa/commit/6f2f8d1ee3caef9ae9c2c22b809bc7ce52c65acc))


### Bug Fixes

* **api:** support KEYCLOAK_ADMIN_PASSWORD env var fallback ([#1444](https://github.com/stoa-platform/stoa/issues/1444)) ([add2c97](https://github.com/stoa-platform/stoa/commit/add2c974313f43130daef0c3424388af69989ee5))
* **auth:** add production redirect URIs to opensearch-dashboards OIDC client ([#1684](https://github.com/stoa-platform/stoa/issues/1684)) ([5f59fee](https://github.com/stoa-platform/stoa/commit/5f59fee8b6512dc7808d34d336ca7b3f1f5056dd))
* **ci:** break L3 dispatch loop — dedup + merged PR check ([#1512](https://github.com/stoa-platform/stoa/issues/1512)) ([a206d5d](https://github.com/stoa-platform/stoa/commit/a206d5da96a1b08e93deedccfbe154124fd7c114))
* **ci:** decouple Docker build/deploy from CI on main push ([#1511](https://github.com/stoa-platform/stoa/issues/1511)) ([57cedad](https://github.com/stoa-platform/stoa/commit/57cedadb51bcb21feba21fe04fd1906acbcbbe6d))
* **ci:** gate docker/deploy jobs on CI success ([#1629](https://github.com/stoa-platform/stoa/issues/1629)) ([3f579ff](https://github.com/stoa-platform/stoa/commit/3f579ff633f7ae872e586b493c57da6d227a46a8))
* **ci:** report actual CI result in reusable workflows ([#1623](https://github.com/stoa-platform/stoa/issues/1623)) ([d65897e](https://github.com/stoa-platform/stoa/commit/d65897e036e8533ccebdb5716d9a09054208b385))
* **ui:** correct gateway instances API endpoint path ([#1533](https://github.com/stoa-platform/stoa/issues/1533)) ([1169783](https://github.com/stoa-platform/stoa/commit/11697832a8df442811e63571e479e7fbf5c674e8))
* **ui:** resolve stoa-gateway text ambiguity in OperationsDashboard test ([#1634](https://github.com/stoa-platform/stoa/issues/1634)) ([4884664](https://github.com/stoa-platform/stoa/commit/4884664104d1a1751dc3bcd33f5798d83c186b04))
