# Changelog

## [0.10.0](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.72...stoa-gateway-v0.10.0) (2027-01-01)


### ⚠ BREAKING CHANGES

* **gateway:** on step-up protected tools, a non-string acr now returns 401 insufficient_user_authentication instead of invalid_token, and the attempt counts toward quotas, rate limits and budgets. Identity providers must emit acr as a string, otherwise clients may loop on reauthentication.
* **gateway:** calls with an Idempotency-Key header return 503 until STOA_IDEMPOTENCY_STORE is set to postgres or memory. The JSON-RPC code of an idempotency conflict changes from -32603 to -32009. Keyed calls on the PostgreSQL store have a 300-second execution deadline.

### Features

* **gateway:** enforce atomic idempotency for MCP tool calls ([521567c](https://github.com/stoa-platform/stoa/commit/521567cc06c0ae71bd84fe5098c562010d7dc2b9))
* **gateway:** enforce atomic idempotency for MCP tool calls ([4a584d5](https://github.com/stoa-platform/stoa/commit/4a584d542a5d737d2eb18760e51b500eb9fd2619))
* **gateway:** enforce RFC 9396 authorization_details on MCP tools ([2aa1cb1](https://github.com/stoa-platform/stoa/commit/2aa1cb1cddfbfacb991966170a18f950822ed933))
* **gateway:** enforce RFC 9396 authorization_details on MCP tools ([fab673c](https://github.com/stoa-platform/stoa/commit/fab673cf71cd5214320c1c41cd1bf6bdd29f2f3b))
* **gateway:** enforce RFC 9470 step-up auth on MCP tools ([515fdee](https://github.com/stoa-platform/stoa/commit/515fdee8c070f6c2d376b4016b5e973bacddfe01))
* **gateway:** enforce RFC 9470 step-up auth on MCP tools ([5a8560b](https://github.com/stoa-platform/stoa/commit/5a8560bb73644c107aed9b495b60a4efaef28f32))
* **gateway:** share MCP idempotency keys across replicas ([48190cf](https://github.com/stoa-platform/stoa/commit/48190cf5a0725ef7684a762cced39547ed65bc07))
* **gateway:** share MCP idempotency keys across replicas ([ce3e627](https://github.com/stoa-platform/stoa/commit/ce3e6276ba403f3553a579bd058c5b8d1c66bbeb))


### Bug Fixes

* **gateway:** challenge numeric acr on step-up protected MCP tools ([9d17d99](https://github.com/stoa-platform/stoa/commit/9d17d99ffa576c3f77b1caa871d9c1d970b622ec))
* **gateway:** challenge numeric acr on step-up protected MCP tools ([1ef5c2d](https://github.com/stoa-platform/stoa/commit/1ef5c2dec735dea20f2bfb3307efcd528d52b509))

## [0.9.72](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.71...stoa-gateway-v0.9.72) (2026-12-31)


### Features

* **gateway:** apply a snapshot even when it cannot be saved (CAB-3356) ([c089229](https://github.com/stoa-platform/stoa/commit/c089229b742fd03470462214f68b31abb5194ace))
* **gateway:** decide jwt subscriptions from snapshots (CAB-3357) ([9ada2be](https://github.com/stoa-platform/stoa/commit/9ada2be9abc06d7cc83641cecfa9cb5a3a0572a8))
* **gateway:** decide jwt subscriptions from snapshots (CAB-3357) ([d7312fd](https://github.com/stoa-platform/stoa/commit/d7312fddff52472dc7196f0e0f34e7f1cefc4f36))
* **gateway:** download the subscription snapshot periodically (CAB-3356) ([033d4a3](https://github.com/stoa-platform/stoa/commit/033d4a3084806aa940dfe5964deff69808301f43))
* **gateway:** download the subscription snapshot periodically (CAB-3356) ([b92189f](https://github.com/stoa-platform/stoa/commit/b92189f98b1190db735a292cb3cf629a2263c2d4))
* **gateway:** enforce llm provider concurrency limits (CAB-3351) ([2c47026](https://github.com/stoa-platform/stoa/commit/2c47026ba51be27f6cbe5d8383732791d4a6ae95))
* **gateway:** enforce llm provider concurrency limits (CAB-3351) ([381cf5e](https://github.com/stoa-platform/stoa/commit/381cf5ead7d32b41dea6320d8211ea6bba17f147))
* **gateway:** expose circuit breaker state transitions as Prometheus counters ([485b7ca](https://github.com/stoa-platform/stoa/commit/485b7ca8e6929c999d695668a94bf3ed7e32ca80))
* **gateway:** keep a verified registry of subscriptions (CAB-3356) ([9347bc7](https://github.com/stoa-platform/stoa/commit/9347bc7b9215dee2d1c043792b46524ca3ab7bc6))
* **gateway:** keep a verified registry of subscriptions (CAB-3356) ([96bb86c](https://github.com/stoa-platform/stoa/commit/96bb86c2aa837c7aa29d5f0a036c2bc8e218d047))
* **gateway:** limit in-flight published api requests (CAB-3350) ([b6813c8](https://github.com/stoa-platform/stoa/commit/b6813c8830a99a0569be8c37db7e8b599322ac1b))
* **gateway:** limit in-flight published api requests (CAB-3350) ([bd7b329](https://github.com/stoa-platform/stoa/commit/bd7b329104ffff83e6b334a3267799d83fa7234f))
* **gateway:** optimistic concurrency with ETag and If-Match on admin contracts ([68610cf](https://github.com/stoa-platform/stoa/commit/68610cf4ea19354f818b3189e4c5ee23491b1e84))
* **gateway:** require contract write preconditions (CAB-3355) ([deec56d](https://github.com/stoa-platform/stoa/commit/deec56d21ba0830af6472ce5c5225357a93fa92f))
* **gateway:** require contract write preconditions (CAB-3355) ([63a4588](https://github.com/stoa-platform/stoa/commit/63a45886683eccfe4950d1928d7de89f2a2d840a))
* **gateway:** save the subscription snapshot to a private file (CAB-3356) ([7ad8f86](https://github.com/stoa-platform/stoa/commit/7ad8f868dd2b75340eed498af01653881d8cc43e))
* **gateway:** save the subscription snapshot to a private file (CAB-3356) ([b0ffc70](https://github.com/stoa-platform/stoa/commit/b0ffc70ebe1ddec0a4c8b8de39616b5e95548281))
* **gateway:** wire subscription snapshot sync and metrics (CAB-3356) ([3fd901a](https://github.com/stoa-platform/stoa/commit/3fd901ac676b525e421465d1a71be554397d0465))
* **gateway:** wire subscription snapshot sync and metrics (CAB-3356) ([37ada8b](https://github.com/stoa-platform/stoa/commit/37ada8b6745fe785d1734d569e894e6a337d67b9))


### Bug Fixes

* **ci:** merge origin/main into pre-push gate branch ([#4641](https://github.com/stoa-platform/stoa/issues/4641)) ([e37b28d](https://github.com/stoa-platform/stoa/commit/e37b28d5229a83bc67a07bea958a5ac4483b9d8f))
* **gateway:** align federated MCP tools with the specification ([6e98121](https://github.com/stoa-platform/stoa/commit/6e98121e4661cf638b26fdbfd53e706fdfefe531))
* **gateway:** align federated MCP tools with the specification ([49c0861](https://github.com/stoa-platform/stoa/commit/49c0861faceb528951796aa2b33adda1038b6866))
* **gateway:** apply tool caller checks to listings and cached results ([ac7f424](https://github.com/stoa-platform/stoa/commit/ac7f424a1e79c74a191ec18da5e8e443feb4e184))
* **gateway:** bound stalled streams and subscription slots (CAB-3351) ([05e8ae3](https://github.com/stoa-platform/stoa/commit/05e8ae38e715301fd7c7bf47df9add5933ab0656))
* **gateway:** bound the connect time in proxy mode (CAB-3349) ([7e84bb5](https://github.com/stoa-platform/stoa/commit/7e84bb5af0cb3a2923ca11d16797a48f00ac1a8e))
* **gateway:** bound the connect time in proxy mode (CAB-3349) ([9841625](https://github.com/stoa-platform/stoa/commit/98416251eb4648b738373df5f0e239146368a79a))
* **gateway:** cache subscription checks for five seconds (CAB-3316) ([0d97490](https://github.com/stoa-platform/stoa/commit/0d97490981d47ca201bfef4ea7bcf488f1c069ed))
* **gateway:** cap refusal records and correct their attribution ([2f2eced](https://github.com/stoa-platform/stoa/commit/2f2eced4d5d04a68370db21677c49e0b463f43b2))
* **gateway:** enforce and audit rate and quota limits on /mcp ([2208dea](https://github.com/stoa-platform/stoa/commit/2208dead5881215d7d1feef1f6f08c0459e2fc5d))
* **gateway:** enforce and audit rate and quota limits on /mcp ([cfc73f2](https://github.com/stoa-platform/stoa/commit/cfc73f2f701b4bd371276345d017852aeaebb5c6))
* **gateway:** enforce the security profile on published routes ([4e05e00](https://github.com/stoa-platform/stoa/commit/4e05e005f830d40401023a48d38740abdf5287f7))
* **gateway:** enforce the security profile on published routes ([24e63c0](https://github.com/stoa-platform/stoa/commit/24e63c046b8c78c9833f53251ce856d9c966b6ac))
* **gateway:** guard snapshot control plane urls (CAB-3357) ([dd64d38](https://github.com/stoa-platform/stoa/commit/dd64d380f17af99b4ac15206ed3399f4319684fe))
* **gateway:** harden circuit breaker labels and state aggregation ([a9db91a](https://github.com/stoa-platform/stoa/commit/a9db91a32af3c17521eec67e6783dc3d81eeb39a))
* **gateway:** keep tenant out of fallback circuit breaker labels ([7b71b16](https://github.com/stoa-platform/stoa/commit/7b71b16f1e9597115c94f6870615c8a6a70b402f))
* **gateway:** refresh snapshots on revocation (CAB-3357) ([734545a](https://github.com/stoa-platform/stoa/commit/734545a91e06876e21f4787e7c157a0b835b6b68))
* **gateway:** refuse revoked API keys within ten seconds without Kafka (CAB-3316) ([172bd12](https://github.com/stoa-platform/stoa/commit/172bd12c934e8ea548e1e23332697e54ff10b4c0))
* **gateway:** refuse transfer events the api cannot verify (CAB-3344) ([314e3e6](https://github.com/stoa-platform/stoa/commit/314e3e6ac328c9bc0435dee6fd1a2c69b95237f1))
* **gateway:** reject invalid ToolSet settings and bound kept errors ([6abbc92](https://github.com/stoa-platform/stoa/commit/6abbc927f5222746e71b117c1b3deb5c988b9312))
* **gateway:** require if-match for served contracts (CAB-3355) ([7b38e52](https://github.com/stoa-platform/stoa/commit/7b38e52182b9f7c6a16a509cd071b389ac818356))
* **gateway:** require the ToolSet secret and bound connections ([cd4ea27](https://github.com/stoa-platform/stoa/commit/cd4ea27a163744088d7adf15ff7e3b810867641b))
* **gateway:** require verified FAPI bindings and reject invalid profiles ([8501e10](https://github.com/stoa-platform/stoa/commit/8501e10282e261dba0ef5ae3dd8c1ddc6d62b9e6)), refs [#4587](https://github.com/stoa-platform/stoa/issues/4587)
* **gateway:** retry ToolSet upstreams and ship GuardrailPolicy CRD ([ad72eaf](https://github.com/stoa-platform/stoa/commit/ad72eaf195055e781a66de4eed1bce11e2f39513))
* **gateway:** retry ToolSet upstreams and ship GuardrailPolicy CRD ([f8a327d](https://github.com/stoa-platform/stoa/commit/f8a327d7dfc6532b6988328c987067f159f4b5da))
* **gateway:** strip tenants from route labels and disambiguate counters ([2c5bd86](https://github.com/stoa-platform/stoa/commit/2c5bd8631219d17b15ee72626ce8509e87294584))
* **gateway:** tighten federated tool caching, listings and streams ([209a6ac](https://github.com/stoa-platform/stoa/commit/209a6ace6abbba3e1bc88e000f9d33f16af1592c))
* **gateway:** treat zero llm concurrency as unlimited (CAB-3351) ([aa0b3b8](https://github.com/stoa-platform/stoa/commit/aa0b3b8823193c5773a3375ccc826021faf83acd))
* **gateway:** use typed keys for rate limit buckets ([73d0a12](https://github.com/stoa-platform/stoa/commit/73d0a12b19638eb430d45eddfbd839b91c8acd9b))
* **gateway:** use typed keys for rate limit buckets ([033f184](https://github.com/stoa-platform/stoa/commit/033f184b9bb9574eda0bedd6fd2ae331bfc2d41e))
* **gateway:** write the shared transfer audit format (CAB-3344) ([75931ca](https://github.com/stoa-platform/stoa/commit/75931caecb0be18e50a428fb09e301d5fd2666d2))
* **gateway:** write the shared transfer audit format (CAB-3344) ([8b13167](https://github.com/stoa-platform/stoa/commit/8b13167de8f6c1a566c6f8933c7cd1529e9a8de8))

## [0.9.71](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.70...stoa-gateway-v0.9.71) (2026-12-28)


### Bug Fixes

* **gateway:** apply announced subscription suspensions at once ([d8d6677](https://github.com/stoa-platform/stoa/commit/d8d66777dea3685081635d415c6b08f58978f875))
* **gateway:** apply announced subscription suspensions at once ([4b88abe](https://github.com/stoa-platform/stoa/commit/4b88abed5bb1163941a8baef9ef6504ee5972a34))
* **gateway:** apply the tenant tool allowlist to the MCP catalogs ([f476750](https://github.com/stoa-platform/stoa/commit/f476750be611f9a128a76b6c8c0a03746cc0abf3))
* **gateway:** apply the tool allowlists to the MCP catalogs ([6c5f230](https://github.com/stoa-platform/stoa/commit/6c5f2305ab4a67718152ba9ad82559cba8dca0d8))
* **gateway:** limit the MCP catalog filter to the tenant allowlist ([c3c78c8](https://github.com/stoa-platform/stoa/commit/c3c78c897ab1860114dfedc79ee75f8102cb6cad))
* **gateway:** respect Accept quality values between JSON and SSE ([aac5c33](https://github.com/stoa-platform/stoa/commit/aac5c338a1d2238b5a32e0acf2b828f292915e94))
* **gateway:** respect Accept quality values between JSON and SSE ([fef2fc3](https://github.com/stoa-platform/stoa/commit/fef2fc3755b47bc0ccfbf54764adf05adf2e69f1))

## [0.9.70](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.69...stoa-gateway-v0.9.70) (2026-12-25)


### Bug Fixes

* **gateway:** apply announced subscription revocations at once ([6e0b472](https://github.com/stoa-platform/stoa/commit/6e0b4720d004c646deadaf0c9c98e448c72470d6))
* **gateway:** apply announced subscription revocations at once ([82f003b](https://github.com/stoa-platform/stoa/commit/82f003b803876ef2cf7d1cce4a99bb1f1fc5fa52))

## [0.9.69](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.68...stoa-gateway-v0.9.69) (2026-12-25)


### Bug Fixes

* **gateway:** answer 502 when a pingora upstream does not resolve ([6d76215](https://github.com/stoa-platform/stoa/commit/6d762151ffcccaec9e815f8e4877d133ee982898))
* **gateway:** apply subscription revocations within ten seconds ([cedcec4](https://github.com/stoa-platform/stoa/commit/cedcec426221284a077f56773d1c4ed974725345))
* **gateway:** apply subscription revocations within ten seconds ([71a1b07](https://github.com/stoa-platform/stoa/commit/71a1b0724487c290e431ea2431dbe96de977d436))
* **gateway:** keep the tenant and contract part of a route literal ([20d8038](https://github.com/stoa-platform/stoa/commit/20d8038f510e8f99e4253692c3bd0c3b9772d983))
* **gateway:** match composite path segments and rank literals first ([4aa5e07](https://github.com/stoa-platform/stoa/commit/4aa5e07d14498f5a7a959ac46106313a4491ee88))
* **gateway:** refuse interrupted responses in the pingora pool ([1266447](https://github.com/stoa-platform/stoa/commit/1266447748454060fab6d07255c27618e94620cb))
* **gateway:** refuse interrupted responses in the pingora pool ([2d1c7bf](https://github.com/stoa-platform/stoa/commit/2d1c7bfa1329da035cad2eecf784b4f78a36e4cf))
* **gateway:** require a token on the MCP handshake ([08e4378](https://github.com/stoa-platform/stoa/commit/08e4378bb2fb1b87058ba80d3bca6882e9de389d))
* **gateway:** require a token on the MCP handshake ([12a26fb](https://github.com/stoa-platform/stoa/commit/12a26fbb7f9ee96ba6f67723c2a0b1e68a4fafe2))
* **gateway:** reserve the Kafka bridge tool names ([05e8749](https://github.com/stoa-platform/stoa/commit/05e8749ae8c514a733e6acb16464499283cef044))
* **gateway:** reserve the Kafka bridge tool names ([e3ab19a](https://github.com/stoa-platform/stoa/commit/e3ab19a7c035088cc15ce6b8e3fa1fc3bfdc3da5))
* **gateway:** serve only the paths that a contract declares ([13f79f1](https://github.com/stoa-platform/stoa/commit/13f79f11d7defb1a10f6b65f822a52c536f5d4ba))
* **gateway:** serve only the paths that a contract declares ([13f87d5](https://github.com/stoa-platform/stoa/commit/13f87d5ea0b5762d4909432d348ff9e13aa06c5f))

## [0.9.68](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.67...stoa-gateway-v0.9.68) (2026-12-24)


### Features

* **gateway:** add a durable queue for control plane audit events ([afadce0](https://github.com/stoa-platform/stoa/commit/afadce08ad35434e14f00345ec300c7f154a2971))
* **gateway:** add a durable queue for control plane audit events ([5bbbcb0](https://github.com/stoa-platform/stoa/commit/5bbbcb00280ace7bb50bbedd1aafdab59d1c6174))
* **gateway:** add a signed client for control plane audit events ([4be573c](https://github.com/stoa-platform/stoa/commit/4be573c00633320b96abf0a2570ff566d9da5f09))
* **gateway:** add a signed client for control plane audit events ([ab9f79e](https://github.com/stoa-platform/stoa/commit/ab9f79e98bc6c4870475a45d5f2f0f7b34cfb890))
* **gateway:** forward audited tool decisions to the control plane ([182ae9d](https://github.com/stoa-platform/stoa/commit/182ae9d1eb91ef360dc3e4c4aaec555db26a7d81))
* **gateway:** forward audited tool decisions to the control plane ([5e9950a](https://github.com/stoa-platform/stoa/commit/5e9950a732f6cbc3b9e4d50cd4b8e1eb27170221))


### Bug Fixes

* **gateway:** build dynamic route targets from URL segments ([c15ccca](https://github.com/stoa-platform/stoa/commit/c15ccca57327beab44509aa140556dcf0caeb64f))
* **gateway:** build dynamic route targets from URL segments ([3f06f67](https://github.com/stoa-platform/stoa/commit/3f06f67d5fa727790e2cbb39397650ac429ed5e8))
* **gateway:** enforce one owner per MCP tool name ([45bcc3f](https://github.com/stoa-platform/stoa/commit/45bcc3f3bbe1247e41faa43785da90a1d265e1d9))
* **gateway:** enforce one owner per MCP tool name (CAB-3314) ([078844d](https://github.com/stoa-platform/stoa/commit/078844dfdd997e310e8c5e281d214f9a59989661))
* **gateway:** keep one tenant from filling the audit queue ([20aa945](https://github.com/stoa-platform/stoa/commit/20aa9459cc660db0ae56429b692ce672cd23b105))
* **gateway:** keep one tenant from filling the audit queue ([19fbd03](https://github.com/stoa-platform/stoa/commit/19fbd03950852c54f84a85c36af608cac6fc6b74))
* **gateway:** let discovery register vacant tool names only ([6cc7e17](https://github.com/stoa-platform/stoa/commit/6cc7e1776d179b6f45ad3cf01664a8482d75c77c))
* **gateway:** let discovery register vacant tool names only ([afa6842](https://github.com/stoa-platform/stoa/commit/afa68422710caa07df31f15a46ee2cbf5798cc29))
* **gateway:** make the audit queue safe to turn on ([f5dd468](https://github.com/stoa-platform/stoa/commit/f5dd468cbc10b0401b5669d1037a9730c5d06007))
* **gateway:** quarantine unusable contracts at startup ([1edb0e8](https://github.com/stoa-platform/stoa/commit/1edb0e870011d23521067124c5800807024c8a68))
* **gateway:** quarantine unusable contracts at startup ([d11db09](https://github.com/stoa-platform/stoa/commit/d11db091925dbc37efc2f06fe087e7629c36622a))
* **gateway:** replace contract tools atomically in the MCP binder ([75c289e](https://github.com/stoa-platform/stoa/commit/75c289e1c83055de9b92c1fb47fb37c581d05c9e))
* **gateway:** replace contract tools atomically in the MCP binder ([1fbc3cb](https://github.com/stoa-platform/stoa/commit/1fbc3cb455d7c51e7d008a295aafee218c341b02))
* **gateway:** reserve the uac namespace of each tenant ([88df837](https://github.com/stoa-platform/stoa/commit/88df83791db94267efb154bed5ecbaaeb0dc6b8d))
* **gateway:** reserve the whole stoa_ prefix for platform tools ([7f59aad](https://github.com/stoa-platform/stoa/commit/7f59aadcb7eecf57d1e8e4ffead44466c6dbd9ae))
* **gateway:** resolve composition steps in the tenant scope ([fa5fdfb](https://github.com/stoa-platform/stoa/commit/fa5fdfbcac63b1c18740191655940ae83b8b8f8e))
* **gateway:** resolve composition steps in the tenant scope ([1c44c40](https://github.com/stoa-platform/stoa/commit/1c44c4078de390cd5c363c24a2cf3a5b8329e248))
* **gateway:** restore the audit queue file after a failed write ([ade8bda](https://github.com/stoa-platform/stoa/commit/ade8bda6b1bba90e316237498d67718d6c9b4f81))
* **gateway:** return backend redirects to the caller ([bf00b06](https://github.com/stoa-platform/stoa/commit/bf00b06e18862ec244ea25f962e4e0d1b2d3a0d3))
* **gateway:** return backend redirects to the caller ([8aa2408](https://github.com/stoa-platform/stoa/commit/8aa24084009b39e458dbc8b9380619fb695125d6))
* **gateway:** scope Kubernetes tool changes to their namespace ([29f8295](https://github.com/stoa-platform/stoa/commit/29f8295ea64ffdfa93e0de75cb1dc611d54f17c9))
* **gateway:** scope Kubernetes tool changes to their namespace ([70fde31](https://github.com/stoa-platform/stoa/commit/70fde31d2850188910ff988c6b2650570d74a7b2))

## [0.9.67](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.66...stoa-gateway-v0.9.67) (2026-12-23)


### Bug Fixes

* make single source schema test (CAB-3225) ([0488643](https://github.com/stoa-platform/stoa/commit/04886432211540560c604d9b9531255571dc6ff1))
* make single source schema test (CAB-3225) ([387d0c1](https://github.com/stoa-platform/stoa/commit/387d0c10aa56ca4297edb22d3264fb725c2f3c3f))

## [0.9.66](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.65...stoa-gateway-v0.9.66) (2026-12-23)


### Bug Fixes

* **gateway:** anti-downgrade RFC 9449/8705 by default and STOA_UPSTREAM_CA_CERT ([74c5ecb](https://github.com/stoa-platform/stoa/commit/74c5ecba00ed3af94d70151066ec8697747ab49b))
* **gateway:** enforce RFC 9449/8705 sender-constraint anti-downgrade and add STOA_UPSTREAM_CA_CERT ([5d540e4](https://github.com/stoa-platform/stoa/commit/5d540e4a6128a1c8f14c9f88bc8aed0acbf9c234))
* **gateway:** extract mTLS cert on MCP routes and accept DPoP auth scheme ([895eb76](https://github.com/stoa-platform/stoa/commit/895eb767c403dbb13b467bc30ee24a09c6ac63a6))
* **gateway:** isolate upstream CA client and enforce DPoP scheme binding (RFC 9449) ([7ada720](https://github.com/stoa-platform/stoa/commit/7ada7204836b48bfd34ac2a07842af3616b5e721))

## [0.9.65](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.64...stoa-gateway-v0.9.65) (2026-12-22)


### Features

* **gateway:** add hash-chained transfer audit journal (CAB-2250) ([ad56a84](https://github.com/stoa-platform/stoa/commit/ad56a846f2e4e3e1ccff4eaba6dc2123acd5e04b))
* **gateway:** add hash-chained transfer audit journal (CAB-2250) ([c1a9187](https://github.com/stoa-platform/stoa/commit/c1a9187119685c7c071f584f5428b2a019ae030f))
* **gateway:** add JSONL export and verification helpers to TransferAuditJournal (CAB-3149) ([b705e5c](https://github.com/stoa-platform/stoa/commit/b705e5ce0e15ef5e7718aedc4b1dcbdec8ec2c5e))
* **gateway:** add JSONL export and verification helpers to TransferAuditJournal (CAB-3149) ([7096f87](https://github.com/stoa-platform/stoa/commit/7096f87f65543eca7bba303850437f1f0a99e29d))
* **gateway:** add optional signed source-rights evidence policy context adapter ([3e33825](https://github.com/stoa-platform/stoa/commit/3e338252a9e4575c8d01e2aa4c596dc65a053213))
* **gateway:** add optional signed source-rights evidence policy context adapter ([185f328](https://github.com/stoa-platform/stoa/commit/185f328f0275ca8dbd444bded56fe43c95be7c48))
* **gateway:** persist durable NDJSON decision records for allow and deny ([7faf541](https://github.com/stoa-platform/stoa/commit/7faf541b6b32cd2a89f195978ee441543afac22e))
* **gateway:** persist durable NDJSON decision records for allow and deny ([ec7c0b9](https://github.com/stoa-platform/stoa/commit/ec7c0b91b75b20addd15a342641201794a7cf3f8))
* **stoa-gateway:** sign and verify decision journal records with Ed25519 ([308eafe](https://github.com/stoa-platform/stoa/commit/308eafe8c8df15fdc3302bb9bc2ac5e5ec60d96b))
* **stoa-gateway:** sign and verify decision journal records with Ed25519 ([86dfc7b](https://github.com/stoa-platform/stoa/commit/86dfc7b355f78dda0aedbed8b3305c0e9432797a))


### Bug Fixes

* **ci:** merge main and align the release-please pin for [#3730](https://github.com/stoa-platform/stoa/issues/3730) ([d5f8429](https://github.com/stoa-platform/stoa/commit/d5f84296f6661ba8303d8dfaaaf8860674e0579d))
* **gateway:** accept Azure OpenAI aliases during provider deserialization ([ad4f9a0](https://github.com/stoa-platform/stoa/commit/ad4f9a09bf614476dfb383592f4cd07246dc035d))
* **gateway:** accept Azure OpenAI aliases during provider deserialization ([8238c00](https://github.com/stoa-platform/stoa/commit/8238c00e2f186c6c0cdb3e5ff2a4c8be329b4d3a))
* **gateway:** add selection sets for composite GraphQL return types ([c292433](https://github.com/stoa-platform/stoa/commit/c292433bb59ed651bc136fe85112edada7a737e6))
* **gateway:** add selection sets for composite GraphQL return types ([3e4cd31](https://github.com/stoa-platform/stoa/commit/3e4cd31196d6917885bc2664552b19f43d7b2883))
* **gateway:** avoid leaking active upstream metrics on body read failure ([f842d64](https://github.com/stoa-platform/stoa/commit/f842d64bf283e7c2728706720e24b690da0ac7ec))
* **gateway:** avoid leaking active upstream metrics on body read failure ([a2c5935](https://github.com/stoa-platform/stoa/commit/a2c59358d96579a5f7d4cab73dad27f7b5812bc4))
* **gateway:** clamp connection pool reuse ratio to [0.0, 1.0] ([0b2a1c9](https://github.com/stoa-platform/stoa/commit/0b2a1c91d637a018673e0c3e07452c476b971d07))
* **gateway:** clamp connection pool reuse ratio to [0.0, 1.0] ([877b822](https://github.com/stoa-platform/stoa/commit/877b822b16b6230f3554299397eee3a5912c22d2))
* **gateway:** count all buffered errors in diagnostic summary (CAB-3173) ([adbaa43](https://github.com/stoa-platform/stoa/commit/adbaa438093e37992ad279716d133ab38384b479))
* **gateway:** count all buffered errors in diagnostic summary (CAB-3173) ([d5de31a](https://github.com/stoa-platform/stoa/commit/d5de31a9bd30c8f17927e85d80b902cfee4fe071))
* **gateway:** detect SOAP faults with CDATA fault strings ([9d82e51](https://github.com/stoa-platform/stoa/commit/9d82e51ea222a754135e1ce18892becef1f72770))
* **gateway:** detect SOAP faults with CDATA fault strings ([b7a5142](https://github.com/stoa-platform/stoa/commit/b7a51422a65749554782b28028fda96ebc16e616))
* **gateway:** disable snapshot storage at zero capacity ([063fc2c](https://github.com/stoa-platform/stoa/commit/063fc2ccc42c682b93593bfb4cb0b96ea73ebc81))
* **gateway:** disable snapshot storage at zero capacity ([7f9bfe6](https://github.com/stoa-platform/stoa/commit/7f9bfe6ac83f1570ce44f5cfd4eaa447936d1287))
* **gateway:** distinguish stream keyword from protobuf type prefixes ([2732a76](https://github.com/stoa-platform/stoa/commit/2732a76407e640b93a57fd878a93b3ba61a445fe))
* **gateway:** distinguish stream keyword from protobuf type prefixes ([57301c4](https://github.com/stoa-platform/stoa/commit/57301c4def7fd0e62043499ace8ef832bd3a4694))
* **gateway:** distribute round-robin traffic fairly across healthy backends ([9563014](https://github.com/stoa-platform/stoa/commit/95630145adb588fcf31b2cd87a45a7231efb755c))
* **gateway:** distribute round-robin traffic fairly across healthy backends ([b39821a](https://github.com/stoa-platform/stoa/commit/b39821acf6ed5d08be4494d8edf853808d828ac9))
* **gateway:** emit valid item schemas for empty arrays in shadow mode ([1ae898b](https://github.com/stoa-platform/stoa/commit/1ae898bac610b961f1a0855d714bc57128b10f2b))
* **gateway:** emit valid item schemas for empty arrays in shadow mode ([01c5c38](https://github.com/stoa-platform/stoa/commit/01c5c380fcf31da995bccde3fbb5a6e31f3d49cf))
* **gateway:** enable TLS and SNI for HTTPS peers in pingora_pool (CAB-3238) ([0a8f90b](https://github.com/stoa-platform/stoa/commit/0a8f90b3c160ffc486592f59e288ba6d7ea6aa52))
* **gateway:** enable TLS and SNI for HTTPS peers in pingora_pool (CAB-3238) ([d26552e](https://github.com/stoa-platform/stoa/commit/d26552e4387fbe3dcb5f7ce8e1ce8153055cbe21))
* **gateway:** encode catalog API IDs in native tool requests ([8c1e36f](https://github.com/stoa-platform/stoa/commit/8c1e36f4d4b9c619f29475fa26c6f5778f6b300e))
* **gateway:** encode catalog api_id path segments in native tool ([89a990e](https://github.com/stoa-platform/stoa/commit/89a990e653e2ca3997880dd1b8dee7c222086d20))
* **gateway:** enforce exact 4-field count for traceparent version 00 (CAB-3161) ([83a403d](https://github.com/stoa-platform/stoa/commit/83a403dcb8a3e2b825a2159a2b5b3f563d16093f))
* **gateway:** enforce exact 4-field count for traceparent version 00 (CAB-3161) ([d1f0ba5](https://github.com/stoa-platform/stoa/commit/d1f0ba5ea0407304e66684a99b09387c0c5eb3c8))
* **gateway:** enforce single transfer identity per TransferAuditJournal chain (CAB-3153) ([fe965da](https://github.com/stoa-platform/stoa/commit/fe965da08d9425703f55f4bb38d757850edb928b))
* **gateway:** enforce single transfer identity per TransferAuditJournal chain (CAB-3153) ([d1fa308](https://github.com/stoa-platform/stoa/commit/d1fa3088ab385b4aabd07b2fe3e6a17092b0be89))
* **gateway:** exclude expired messages from mark_read and mark_all_read ([b7ac33e](https://github.com/stoa-platform/stoa/commit/b7ac33e71299dcd455b61198bfc49e8edff6b541))
* **gateway:** exclude expired messages from mark_read and mark_all_read ([08fb5a2](https://github.com/stoa-platform/stoa/commit/08fb5a2c43de794bf1fc02f26bc324dc7859d0f3))
* **gateway:** expose WebSocket connection gauges before first traffic (CAB-3157) ([341b5f0](https://github.com/stoa-platform/stoa/commit/341b5f08db6e7893eeb6a64676b78d7d9eb5054b))
* **gateway:** expose WebSocket connection gauges before first traffic (CAB-3157) ([d105fb5](https://github.com/stoa-platform/stoa/commit/d105fb5fca314abd4d793ad8560df5d8a2bfdd5a))
* **gateway:** handle zero-capacity diagnostic report buffers ([a5fe096](https://github.com/stoa-platform/stoa/commit/a5fe0963676dcf8dd637ae3919705d7ee296e083))
* **gateway:** handle zero-capacity diagnostic report buffers ([73a4752](https://github.com/stoa-platform/stoa/commit/73a4752fc40ca95fb7879296ea3cd793e76c2e3b))
* **gateway:** ignore commas inside parenthesized Via header comments ([3ee6667](https://github.com/stoa-platform/stoa/commit/3ee66676bbbb2da46fdf99116b27b1e57ae941bb))
* **gateway:** ignore commas inside parenthesized Via header comments ([d65da89](https://github.com/stoa-platform/stoa/commit/d65da89b505ecbe092eece676401e76f08c7f9e0))
* **gateway:** ignore empty X-Forwarded-For entries in hop detection ([3cef35e](https://github.com/stoa-platform/stoa/commit/3cef35e19a10765081720c2d4f40dfb5a0a12800))
* **gateway:** ignore empty X-Forwarded-For entries in hop detection ([d91fc31](https://github.com/stoa-platform/stoa/commit/d91fc31fe04bd22b2b4259977deb6759f4ee1d7d))
* **gateway:** ignore invalid server timing durations in hop diagnostics ([93ecd02](https://github.com/stoa-platform/stoa/commit/93ecd02c9c47eaaee080266a180c16d0651a0f4d))
* **gateway:** ignore invalid server timing durations in hop diagnostics ([7ce9893](https://github.com/stoa-platform/stoa/commit/7ce9893db3296c66772e9a23d5bb69e54763b0fa))
* **gateway:** ignore non-finite and negative durations in latency tracker ([3920fbc](https://github.com/stoa-platform/stoa/commit/3920fbcb567b57932a4316c32a9ac963535946a1))
* **gateway:** ignore non-finite and negative durations in latency tracker ([0228be7](https://github.com/stoa-platform/stoa/commit/0228be72158303e157a22407493df27f4560c1b5))
* **gateway:** ignore unnamed server timing metrics in hop detection ([fc92910](https://github.com/stoa-platform/stoa/commit/fc9291001167964779ba8fadd329a848157a2dc3))
* **gateway:** ignore unnamed server timing metrics in hop detection ([f5b3aa8](https://github.com/stoa-platform/stoa/commit/f5b3aa804b935260c9abc2e95a14c3dd08719868))
* **gateway:** ignore Via entries missing a received-by value ([9053df9](https://github.com/stoa-platform/stoa/commit/9053df9ef484f5cfdf7cbea38ecd1583093ca512))
* **gateway:** ignore Via entries missing a received-by value ([b8ba957](https://github.com/stoa-platform/stoa/commit/b8ba957950ec2eb89041c02917c1af31749d94d6))
* **gateway:** infer JSON integer type for large u64 values in shadow mode ([28fdadc](https://github.com/stoa-platform/stoa/commit/28fdadca93da89c53644fad410544ee78168a199))
* **gateway:** infer JSON integer type for large u64 values in shadow mode ([c40bbdf](https://github.com/stoa-platform/stoa/commit/c40bbdf1027f0d6b53eabfd53d7417e26fc0dad0))
* **gateway:** inspect all Accept headers during SSE negotiation ([47d35ef](https://github.com/stoa-platform/stoa/commit/47d35ef3db63935a2c08a904b11c7478f7c7b2c0))
* **gateway:** inspect all Accept headers during SSE negotiation ([e656862](https://github.com/stoa-platform/stoa/commit/e656862756ee31419ec4ccf491ced7ab522f5eaf))
* **gateway:** invalidate rate-limit bucket on set_plan_quota (CAB-3250) ([64efbb7](https://github.com/stoa-platform/stoa/commit/64efbb77335f4798be64e34ebe5b511667f0a286))
* **gateway:** invalidate rate-limit bucket on set_plan_quota (CAB-3250) ([42499bf](https://github.com/stoa-platform/stoa/commit/42499bfe4872dd26c8522eb9a4512c07bfc194af))
* **gateway:** log byte length only for WebSocket text frames in debug logs ([979eb0d](https://github.com/stoa-platform/stoa/commit/979eb0d88754b8da3c647973c1c2230d1ee67fd4))
* **gateway:** log byte length only for WebSocket text frames in debug logs ([3fdd1b1](https://github.com/stoa-platform/stoa/commit/3fdd1b11b1d6363dd12c9bc85f4911669a34d983))
* **gateway:** match OPA as a standalone token in error classification ([eeda8fa](https://github.com/stoa-platform/stoa/commit/eeda8fac75c53bc41d4404a2f62ff1de5b3a8043))
* **gateway:** match OPA as a standalone token in error classification ([29ad061](https://github.com/stoa-platform/stoa/commit/29ad061177320e45273f31c71d254464626f8d3f))
* **gateway:** match proto keywords on original bytes in split_at_keyword ([77bbcb4](https://github.com/stoa-platform/stoa/commit/77bbcb4106c2d04547b96bd264898bda4c3b8cc4))
* **gateway:** match proto keywords on original bytes in split_at_keyword ([24a8b60](https://github.com/stoa-platform/stoa/commit/24a8b60650af4b9f6955cf521806cd30e0e1627b))
* **gateway:** normalize routing diagnostics and omit parameterized URIs (CAB-3102) ([33d144c](https://github.com/stoa-platform/stoa/commit/33d144ca14fa4cd0421f6c5a7a9126fde1aa70e5))
* **gateway:** normalize routing diagnostics and omit parameterized URIs (CAB-3102) ([ea960d5](https://github.com/stoa-platform/stoa/commit/ea960d501c78ec3615db40cbf221b7df015eb1f6))
* **gateway:** normalize unsigned 64-bit path identifiers in shadow mode ([a82278c](https://github.com/stoa-platform/stoa/commit/a82278c8ecbcc23c10df1b0f774580ab1e1dd5f2))
* **gateway:** normalize unsigned 64-bit path identifiers in shadow mode ([caeac51](https://github.com/stoa-platform/stoa/commit/caeac51b6081ef313f7129af652e3cbaf819f5a0))
* **gateway:** parse gRPC method signatures without whitespace before parentheses ([89b21ad](https://github.com/stoa-platform/stoa/commit/89b21addc9b20ba8133799c294be2359cd102b2e))
* **gateway:** parse gRPC method signatures without whitespace before parentheses ([0455b12](https://github.com/stoa-platform/stoa/commit/0455b121a9c137d2f206b682611b71062fa2e927))
* **gateway:** parse JSON request bodies with content type parameters ([11a5e90](https://github.com/stoa-platform/stoa/commit/11a5e90b6c027c03f211bc4257333a41544adf0b))
* **gateway:** parse JSON request bodies with content type parameters ([7c0ddf4](https://github.com/stoa-platform/stoa/commit/7c0ddf480e0f4b3141787b566f7ffbc57363ff98))
* **gateway:** parse nested protocolVersion in MCP discovery responses ([265698e](https://github.com/stoa-platform/stoa/commit/265698edf7254aa3c643261c16616b1fb3271063))
* **gateway:** parse nested protocolVersion in MCP discovery responses ([c3fc3e5](https://github.com/stoa-platform/stoa/commit/c3fc3e5ea3c1dc729c8037ecef4844ac7119d4de))
* **gateway:** parse protobuf fields without spaces around equals ([b7d4497](https://github.com/stoa-platform/stoa/commit/b7d4497574bc4efe6d0f62b1dd59357ba61bdec7))
* **gateway:** parse protobuf fields without spaces around equals ([6a2b6d0](https://github.com/stoa-platform/stoa/commit/6a2b6d0640bd795a05be81e5ead2c49e1028c492))
* **gateway:** parse SSE usage data lines without trailing space ([0a5a48c](https://github.com/stoa-platform/stoa/commit/0a5a48cbb2ffdec29f1d54420052e9aba048628a))
* **gateway:** parse SSE usage data lines without trailing space ([54332ec](https://github.com/stoa-platform/stoa/commit/54332ecf108147667200844aecd3e23df79a4ced))
* **gateway:** prefer exact hop names when matching server timing (CAB-3165) ([1201e92](https://github.com/stoa-platform/stoa/commit/1201e92e9d48f0d94b52b228e3c08edaad793057))
* **gateway:** prefer exact hop names when matching server timing (CAB-3165) ([f00ff6e](https://github.com/stoa-platform/stoa/commit/f00ff6ee41a61559272de78a363239d2268ee2c3))
* **gateway:** preserve 2xx response schemas in generated shadow UAC ([fd2169b](https://github.com/stoa-platform/stoa/commit/fd2169bf853b0356bdf61cb939941af27b1c35ac))
* **gateway:** preserve 2xx response schemas in generated shadow UAC ([925d614](https://github.com/stoa-platform/stoa/commit/925d614c63195b58c35780deb9f812bcfc06cec5))
* **gateway:** preserve CDATA values in successful SOAP responses ([99d540b](https://github.com/stoa-platform/stoa/commit/99d540b29c92e004893af07d761018018e726c48))
* **gateway:** preserve CDATA values in successful SOAP responses ([5229fa5](https://github.com/stoa-platform/stoa/commit/5229fa50b256411547e3483532f65f564d6661b1))
* **gateway:** preserve chronological order on TTL eviction after ring wrap ([d5c160c](https://github.com/stoa-platform/stoa/commit/d5c160c556f8c7b22ce0072a9cf2ece10d2474d6))
* **gateway:** preserve chronological order on TTL eviction after ring wrap ([4085440](https://github.com/stoa-platform/stoa/commit/408544021cf25a7732bc6c1c13bbc53cd718dfd5))
* **gateway:** preserve existing short keys during aggressive token optimization ([947fa98](https://github.com/stoa-platform/stoa/commit/947fa98b4958138b141ecdc95307b3551b917113))
* **gateway:** preserve existing short keys during aggressive token optimization ([05a95bf](https://github.com/stoa-platform/stoa/commit/05a95bfd428e3545c374428b07b7a5cd38b49976))
* **gateway:** preserve explicit SOAPAction values when parsing WSDL bindings ([acb7416](https://github.com/stoa-platform/stoa/commit/acb7416fc69b31a999e63f09afeabf5725089be2))
* **gateway:** preserve explicit SOAPAction values when parsing WSDL bindings ([b0c3838](https://github.com/stoa-platform/stoa/commit/b0c3838e3ef99a5fd137504ff7a126fc69975a35))
* **gateway:** preserve mixed text and CDATA in SOAP faults ([cec92ad](https://github.com/stoa-platform/stoa/commit/cec92ad6392709c149324944c569a811a6c769c9))
* **gateway:** preserve mixed text and CDATA in SOAP faults ([8dd6ea0](https://github.com/stoa-platform/stoa/commit/8dd6ea0a1270cbabc1bf9eb11e31eb63a9e823e5))
* **gateway:** preserve oversized HTTP bodies during snapshot capture (CAB-3169) ([8ade2be](https://github.com/stoa-platform/stoa/commit/8ade2beb78321fb46fcb18421aa43918facf8392))
* **gateway:** preserve oversized HTTP bodies during snapshot capture (CAB-3169) ([20004f8](https://github.com/stoa-platform/stoa/commit/20004f8ed9a66ec0879263e0c5fc0f587ff787d2))
* **gateway:** preserve proto fields with inline comments (CAB-3201) ([a509202](https://github.com/stoa-platform/stoa/commit/a509202d0e96e833ae3d57c8ee93b03ef98b1a0a))
* **gateway:** preserve proto fields with inline comments (CAB-3201) ([a22a107](https://github.com/stoa-platform/stoa/commit/a22a107fdea9b68f64605e15460da63c2927e498))
* **gateway:** preserve protobuf request types containing returns ([b1fc2ea](https://github.com/stoa-platform/stoa/commit/b1fc2ea82a2ee8c29ded2cffd91419945cf2321b))
* **gateway:** preserve protobuf request types containing returns ([2c5356f](https://github.com/stoa-platform/stoa/commit/2c5356f72910a5599d373b111a73e3790a4760d3))
* **gateway:** preserve schema property names during aggressive optimization ([4d69d14](https://github.com/stoa-platform/stoa/commit/4d69d14ecc93050fcb3268203a5edcbb7cb2a4ae))
* **gateway:** preserve schema property names during aggressive optimization ([7a44b0e](https://github.com/stoa-platform/stoa/commit/7a44b0ec622dace61573d059b3bb2fe865ffe038))
* **gateway:** preserve STC arrays with non-identifier keys ([b3241fa](https://github.com/stoa-platform/stoa/commit/b3241fa345ba8fa27e2e5c810b6ac59ff77addde))
* **gateway:** preserve STC arrays with non-identifier keys ([f191b6b](https://github.com/stoa-platform/stoa/commit/f191b6b29c57b62a93384480e0e3525788bb759e))
* **gateway:** preserve token usage in multiline SSE events ([e3527a6](https://github.com/stoa-platform/stoa/commit/e3527a60198f3e77b61d7a98022be67e30696bc7))
* **gateway:** preserve token usage in multiline SSE events ([254fc92](https://github.com/stoa-platform/stoa/commit/254fc929913a2f8f965e56a3da46c57a7e359d72))
* **gateway:** preserve weighted round-robin ratios when upstreams are unhealthy ([870c110](https://github.com/stoa-platform/stoa/commit/870c110882f2216ec42f22c60247250805256ecf))
* **gateway:** preserve weighted round-robin ratios when upstreams are unhealthy ([1dfac3e](https://github.com/stoa-platform/stoa/commit/1dfac3e51e714c1b507ec6a7f34ff5384c680edb))
* **gateway:** preserve zero total latency in hop diagnostics ([db35be2](https://github.com/stoa-platform/stoa/commit/db35be2bece253d956deea256d6b852e3abb3ad9))
* **gateway:** preserve zero total latency in hop diagnostics ([67ff2bc](https://github.com/stoa-platform/stoa/commit/67ff2bce3ea55de9f54c38cfed101fe4ccf6ba36))
* **gateway:** prevent HTTP responses from being parsed as shadow requests ([e3dd342](https://github.com/stoa-platform/stoa/commit/e3dd342be4996e7e335db96b56beb7d24f1c1589))
* **gateway:** prevent i64 overflow in metering compute_cost ([796cec2](https://github.com/stoa-platform/stoa/commit/796cec24d7ee06424719a6e0d33bd517c1c77fc1))
* **gateway:** prevent i64 overflow in metering compute_cost ([e29b85e](https://github.com/stoa-platform/stoa/commit/e29b85e65ec397866b01fb49ea641cc5de777513))
* **gateway:** prevent least-connection counter underflow ([b9daa15](https://github.com/stoa-platform/stoa/commit/b9daa15f7c559b565bfab55c937a54ed00508cfb))
* **gateway:** prevent least-connection counter underflow ([ebe597c](https://github.com/stoa-platform/stoa/commit/ebe597c5bffb0584606563aac6cb022ca5646f31))
* **gateway:** prevent least-connections counter wraparound ([403e654](https://github.com/stoa-platform/stoa/commit/403e654675a1ad52e47d613e52bb6b3b26833a6e))
* **gateway:** prevent least-connections counter wraparound ([237f594](https://github.com/stoa-platform/stoa/commit/237f59459d726b4970dcc636bdedcc7de2d7d1e0))
* **gateway:** prevent retry backoff exponent overflow ([025aa4d](https://github.com/stoa-platform/stoa/commit/025aa4d51c95f9bc5a0429f6c2e1cf9de724b660))
* **gateway:** prevent retry backoff exponent overflow ([d9484f7](https://github.com/stoa-platform/stoa/commit/d9484f77799b7306aac4f523ef0e97bce9cc3764))
* **gateway:** prevent stale audit acknowledgements from deleting new events (CAB-3177) ([46a42d1](https://github.com/stoa-platform/stoa/commit/46a42d1a1338aca6fb58509f08c5e74569f41943))
* **gateway:** prevent stale audit acknowledgements from deleting new events (CAB-3177) ([5d7b64d](https://github.com/stoa-platform/stoa/commit/5d7b64dc2bfaf0f3e8fc63e53e94866ef85324e1))
* **gateway:** recursively paginate retained elements of truncated arrays ([f91cb11](https://github.com/stoa-platform/stoa/commit/f91cb11f6667cf9d2e8a50f8665f57e8e00cde1d))
* **gateway:** recursively paginate retained elements of truncated arrays ([39134a9](https://github.com/stoa-platform/stoa/commit/39134a98375179f3bf923ff58e363666ffdd5aa8))
* **gateway:** redact upstream URL in pingora pool logs (CAB-3102) ([344da19](https://github.com/stoa-platform/stoa/commit/344da199da8c038d8a85ec4ac4723ac4c8ad0435))
* **gateway:** reduce identity fields in runtime events (CAB-3103) ([98b4051](https://github.com/stoa-platform/stoa/commit/98b4051b91bd7bbd2b4b9d09064701ae2d5e2992))
* **gateway:** reduce identity fields in runtime events (CAB-3103) ([7ce2b1c](https://github.com/stoa-platform/stoa/commit/7ce2b1c4c4abfbcfdf4888aa19e825f9c3f41b4e))
* **gateway:** reject blank Azure deployment and API version values ([4639b04](https://github.com/stoa-platform/stoa/commit/4639b0489eb3205bfbd8a16eb59d90c55dab0264))
* **gateway:** reject blank Azure deployment and API version values ([479598c](https://github.com/stoa-platform/stoa/commit/479598c14ad0132ded23a1b3f232522297813815))
* **gateway:** reject non-ASCII fingerprint hex instead of panicking (CAB-3116) ([f5a881b](https://github.com/stoa-platform/stoa/commit/f5a881b21f4837b9e8909a0c8579fe2a435f6058))
* **gateway:** reject non-ASCII fingerprint hex instead of panicking (CAB-3116) ([dc48947](https://github.com/stoa-platform/stoa/commit/dc48947337e804e265ddd2a84cd80d6877d76ba0))
* **gateway:** reject non-object GraphQL introspection schemas ([f7a9218](https://github.com/stoa-platform/stoa/commit/f7a9218897fbf73f379c6319e4b967bc15c16d80))
* **gateway:** reject non-object GraphQL introspection schemas ([f6e4ada](https://github.com/stoa-platform/stoa/commit/f6e4ada8c6580dff86abcf18d50a4a0c4483990f))
* **gateway:** release active upstream counter with a guard ([43e3848](https://github.com/stoa-platform/stoa/commit/43e384882f4f581ace639318efdb2d77ea283243))
* **gateway:** release active upstream counter with a guard ([5342071](https://github.com/stoa-platform/stoa/commit/534207199058e1c630bfa75004e4c91ec2eaf6f2))
* **gateway:** respect zero quality values in MCP SSE content negotiation ([e3defc1](https://github.com/stoa-platform/stoa/commit/e3defc105b647eced2f895b90a6318efc5692a89))
* **gateway:** reuse catalog API path validation in api_spec ([bbea7c7](https://github.com/stoa-platform/stoa/commit/bbea7c78f548f156a6079dfc89cfc35f457a18c5))
* **gateway:** reuse catalog API path validation in api_spec ([215f109](https://github.com/stoa-platform/stoa/commit/215f1098459baca28bcb125d6ad62a4fba09708a))
* **gateway:** round rate-limit retry delay up to whole seconds ([22d985d](https://github.com/stoa-platform/stoa/commit/22d985d96ecad3fe42da13c0b50c9c5f44ab3353))
* **gateway:** round rate-limit retry delay up to whole seconds ([7f4a0d7](https://github.com/stoa-platform/stoa/commit/7f4a0d7dbcc2552c6c085a20af9eeac727f1637a))
* **gateway:** run once when max_attempts is zero ([c4dd0b8](https://github.com/stoa-platform/stoa/commit/c4dd0b887314575ef210424a073cb22d95724b4a))
* **gateway:** run once when max_attempts is zero ([fc7ccd2](https://github.com/stoa-platform/stoa/commit/fc7ccd206a9acfb08294d2763e2d700da2fb31e8))
* **gateway:** scope tool permission rules per server (CAB-2541) ([be16e96](https://github.com/stoa-platform/stoa/commit/be16e96c3b53ca5581f72b09543ccd20b64c54da))
* **gateway:** scope tool permission rules per server (CAB-2541) ([1d57a76](https://github.com/stoa-platform/stoa/commit/1d57a76cb421a5e32a04fa9d326368417fc56596))
* **gateway:** separate decision journal trust JWKS and harden key loading ([25472d2](https://github.com/stoa-platform/stoa/commit/25472d29f4a1faa9d89a6cca9cc362c864f96230))
* **gateway:** skip empty RAG context injection ([ee9833b](https://github.com/stoa-platform/stoa/commit/ee9833be4cfee98a851ef1d097744b74097abf8b))
* **gateway:** skip empty RAG context injection ([a0db8a8](https://github.com/stoa-platform/stoa/commit/a0db8a80495456dcc9756004fdd2736b11179fb8))
* **gateway:** skip empty XFF entries before numbering diagnostic hops ([ca4cc7c](https://github.com/stoa-platform/stoa/commit/ca4cc7cf052fd2221a3832ae2006fa7a73109284))
* **gateway:** skip empty XFF entries before numbering diagnostic hops ([a77f82a](https://github.com/stoa-platform/stoa/commit/a77f82a2bbb31c184739cdcd9db10e0f628cf019))
* **gateway:** standardize operational messages (CAB-3101) ([3ae47a3](https://github.com/stoa-platform/stoa/commit/3ae47a3d1e98588c98e2235ca3b49bcfc1d79e78))
* **gateway:** standardize operational messages (CAB-3101) ([adb9373](https://github.com/stoa-platform/stoa/commit/adb93737e06b28211ed1ff19c0e302fa755135ac))
* **gateway:** truncate RAG context on UTF-8 character boundaries ([1f8a76f](https://github.com/stoa-platform/stoa/commit/1f8a76f946eb76c474aabd487a62f9bc18ad78ee))
* **gateway:** truncate RAG context on UTF-8 character boundaries ([41a84d6](https://github.com/stoa-platform/stoa/commit/41a84d6e384bac2988a1ed07e5a3ff414f75a192))
* **gateway:** unwrap 3 ofType levels in GraphQL introspection for [Type!]! ([380a333](https://github.com/stoa-platform/stoa/commit/380a3332d9277fbcabfe40720e8896bbb1453051))
* **gateway:** URL-encode status and category filters in MCP catalog list ([0023865](https://github.com/stoa-platform/stoa/commit/0023865e809bf72f4a66309100522f313b242410))
* **gateway:** URL-encode status and category filters in MCP catalog list ([4a3ffeb](https://github.com/stoa-platform/stoa/commit/4a3ffeb360bfb03a0eafae40b4d0e251f2dca494))
* **gateway:** use try_update for least-connection counter decrement ([f5ef77f](https://github.com/stoa-platform/stoa/commit/f5ef77fa15dd27ba42cdcbfaf0be85cc907f42e1))
* **gateway:** validate bearer token and tenant before websocket upgrade ([0809045](https://github.com/stoa-platform/stoa/commit/0809045d3fce4cdb06524b8cf2704d55dcb67689))
* **gateway:** validate bearer token and tenant before WebSocket upgrade ([2b24902](https://github.com/stoa-platform/stoa/commit/2b2490246a4f5c0854934c4fe8170c0d5735d663))
* **gateway:** verify agent identity before marking hegemon messages read ([7b6f449](https://github.com/stoa-platform/stoa/commit/7b6f449cc6260ef3c68338371e873b83e5dc52da))
* **gateway:** verify agent identity before marking hegemon messages read ([89df4dd](https://github.com/stoa-platform/stoa/commit/89df4dd4a9e6d62178366c072d2bc85e2d29e05b))
* **stoa-gateway:** avoid subsecond truncation in claim staleness check ([6cff9d2](https://github.com/stoa-platform/stoa/commit/6cff9d2910d6ec62aa21e33cad9112222fcde133))
* **stoa-gateway:** avoid subsecond truncation in claim staleness check ([7551578](https://github.com/stoa-platform/stoa/commit/7551578a5d135abcce95058036131749c76b30d9))
* **stoa-gateway:** exclude expired events in EventBuffer query ([b1caec6](https://github.com/stoa-platform/stoa/commit/b1caec61ac1957b894b616db131e404399bc2509))
* **stoa-gateway:** exclude expired events in EventBuffer query ([7f59496](https://github.com/stoa-platform/stoa/commit/7f59496051e754392a538f990eba5990a3eefeb9))

## [0.9.64](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.63...stoa-gateway-v0.9.64) (2026-12-20)


### Features

* **gateway:** add hash-chained transfer audit journal (CAB-2250) ([ad56a84](https://github.com/stoa-platform/stoa/commit/ad56a846f2e4e3e1ccff4eaba6dc2123acd5e04b))
* **gateway:** add hash-chained transfer audit journal (CAB-2250) ([c1a9187](https://github.com/stoa-platform/stoa/commit/c1a9187119685c7c071f584f5428b2a019ae030f))
* **gateway:** add optional signed source-rights evidence policy context adapter ([3e33825](https://github.com/stoa-platform/stoa/commit/3e338252a9e4575c8d01e2aa4c596dc65a053213))
* **gateway:** add optional signed source-rights evidence policy context adapter ([185f328](https://github.com/stoa-platform/stoa/commit/185f328f0275ca8dbd444bded56fe43c95be7c48))
* **gateway:** enforce human approval before MCP tool execution ([bc8a922](https://github.com/stoa-platform/stoa/commit/bc8a92230e4082fb2d854d768bd837f00c245fad))
* **gateway:** enforce human approval before MCP tool execution (CAB-2876) ([e0f94fb](https://github.com/stoa-platform/stoa/commit/e0f94fb555d63526f89a78e36ff4a2d0180466dc))
* **gateway:** extract stoa-uac crate from stoa-gateway ([5328f58](https://github.com/stoa-platform/stoa/commit/5328f58aed81f16821b344923ec3c58628eb16b5))
* **gateway:** extract stoa-uac crate from stoa-gateway (CAB-3066) ([d179464](https://github.com/stoa-platform/stoa/commit/d17946432d60531fefdaaf47a2fa8b34cee2e6a0))
* **gateway:** persist durable NDJSON decision records for allow and deny ([7faf541](https://github.com/stoa-platform/stoa/commit/7faf541b6b32cd2a89f195978ee441543afac22e))
* **gateway:** persist durable NDJSON decision records for allow and deny ([ec7c0b9](https://github.com/stoa-platform/stoa/commit/ec7c0b91b75b20addd15a342641201794a7cf3f8))
* **observability:** add policy_stale alert, runbook, and jitter desync test ([73c7e2a](https://github.com/stoa-platform/stoa/commit/73c7e2a24d48237954c2651bae36dc06d3f59357))
* **observability:** add policy_stale alert, runbook, and jitter desync test ([7f49222](https://github.com/stoa-platform/stoa/commit/7f4922289e62f5385b234cf6a70a4e9b9c499260))
* **stoa-gateway:** sign and verify decision journal records with Ed25519 ([308eafe](https://github.com/stoa-platform/stoa/commit/308eafe8c8df15fdc3302bb9bc2ac5e5ec60d96b))
* **stoa-gateway:** sign and verify decision journal records with Ed25519 ([86dfc7b](https://github.com/stoa-platform/stoa/commit/86dfc7b355f78dda0aedbed8b3305c0e9432797a))


### Bug Fixes

* **auth:** align tenant claim validation between API and gateway ([c3e323f](https://github.com/stoa-platform/stoa/commit/c3e323f12816dd4255fab6a294295d9cd384cd5c))
* **auth:** align tenant claim validation between API and gateway ([10aac5b](https://github.com/stoa-platform/stoa/commit/10aac5b6c8d6b94989538e72501e407b129b3b61))
* **auth:** require gateway identity for subscription validation ([1e0902a](https://github.com/stoa-platform/stoa/commit/1e0902a56640d6075d89c23e8282bf32b26fd3d7))
* **auth:** require gateway identity for subscription validation ([e4db4c7](https://github.com/stoa-platform/stoa/commit/e4db4c78591c74f59bf89aa2b87a47e57a19dcfe))
* **ci:** merge main and align the release-please pin for [#3730](https://github.com/stoa-platform/stoa/issues/3730) ([d5f8429](https://github.com/stoa-platform/stoa/commit/d5f84296f6661ba8303d8dfaaaf8860674e0579d))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([e4559d8](https://github.com/stoa-platform/stoa/commit/e4559d82437b4df9875f4650849147d20e248a00))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([4380140](https://github.com/stoa-platform/stoa/commit/4380140f5dcaee5d13b02a09a09cf808601930ec))
* **gateway:** accept Azure OpenAI aliases during provider deserialization ([ad4f9a0](https://github.com/stoa-platform/stoa/commit/ad4f9a09bf614476dfb383592f4cd07246dc035d))
* **gateway:** accept Azure OpenAI aliases during provider deserialization ([8238c00](https://github.com/stoa-platform/stoa/commit/8238c00e2f186c6c0cdb3e5ff2a4c8be329b4d3a))
* **gateway:** add selection sets for composite GraphQL return types ([c292433](https://github.com/stoa-platform/stoa/commit/c292433bb59ed651bc136fe85112edada7a737e6))
* **gateway:** add selection sets for composite GraphQL return types ([3e4cd31](https://github.com/stoa-platform/stoa/commit/3e4cd31196d6917885bc2664552b19f43d7b2883))
* **gateway:** align tenant warnings and cover cache misses (CAB-2634) ([a1c1f6d](https://github.com/stoa-platform/stoa/commit/a1c1f6d7030f4adc0e521109e62cd11765ff9d24))
* **gateway:** attribute API key quotas and audit to subscriptions ([15f3840](https://github.com/stoa-platform/stoa/commit/15f3840796690d4fef94ec4a2c79464d745ddab7))
* **gateway:** avoid leaking active upstream metrics on body read failure ([f842d64](https://github.com/stoa-platform/stoa/commit/f842d64bf283e7c2728706720e24b690da0ac7ec))
* **gateway:** avoid leaking active upstream metrics on body read failure ([a2c5935](https://github.com/stoa-platform/stoa/commit/a2c59358d96579a5f7d4cab73dad27f7b5812bc4))
* **gateway:** bind MCP human approval sessions to authenticated owner ([4c87b16](https://github.com/stoa-platform/stoa/commit/4c87b16a52455fb82b450306e9281bec859fd02b))
* **gateway:** bound lookups for unknown API keys (CAB-3040) ([ed85a07](https://github.com/stoa-platform/stoa/commit/ed85a07ec39e8658daa22dec3705adeb365105cd))
* **gateway:** bound lookups for unknown API keys (CAB-3040) ([e276667](https://github.com/stoa-platform/stoa/commit/e27666758d9ed4d785a5c3ce5e52214f4dfb940d))
* **gateway:** cap retry delay after applying jitter ([e8854a0](https://github.com/stoa-platform/stoa/commit/e8854a0113c9d17dc1325d52e5ba2ffa6d974792))
* **gateway:** cap retry delay after applying jitter ([5516ec7](https://github.com/stoa-platform/stoa/commit/5516ec702595d809b9819b5b18af98dd02cedbc1))
* **gateway:** clamp connection pool reuse ratio to [0.0, 1.0] ([0b2a1c9](https://github.com/stoa-platform/stoa/commit/0b2a1c91d637a018673e0c3e07452c476b971d07))
* **gateway:** clamp connection pool reuse ratio to [0.0, 1.0] ([877b822](https://github.com/stoa-platform/stoa/commit/877b822b16b6230f3554299397eee3a5912c22d2))
* **gateway:** compare lifecycle event timestamps chronologically ([a942500](https://github.com/stoa-platform/stoa/commit/a942500c015874dd8ecfc6351d1946654fa127e8))
* **gateway:** compare lifecycle event timestamps chronologically ([00b828c](https://github.com/stoa-platform/stoa/commit/00b828c2e681e7fc13726b89cf591654bb862b13))
* **gateway:** correct shadow p95 latency off-by-one ([430fd60](https://github.com/stoa-platform/stoa/commit/430fd60552e789a541c647ea7823e2ba2234d216))
* **gateway:** correct shadow p95 latency off-by-one ([ec3c2fc](https://github.com/stoa-platform/stoa/commit/ec3c2fc123a3d77aa49d1a49fd02c2ecfe86b3f3))
* **gateway:** detect SOAP faults with CDATA fault strings ([9d82e51](https://github.com/stoa-platform/stoa/commit/9d82e51ea222a754135e1ce18892becef1f72770))
* **gateway:** detect SOAP faults with CDATA fault strings ([b7a5142](https://github.com/stoa-platform/stoa/commit/b7a51422a65749554782b28028fda96ebc16e616))
* **gateway:** disable snapshot storage at zero capacity ([063fc2c](https://github.com/stoa-platform/stoa/commit/063fc2ccc42c682b93593bfb4cb0b96ea73ebc81))
* **gateway:** disable snapshot storage at zero capacity ([7f9bfe6](https://github.com/stoa-platform/stoa/commit/7f9bfe6ac83f1570ce44f5cfd4eaa447936d1287))
* **gateway:** distinguish stream keyword from protobuf type prefixes ([2732a76](https://github.com/stoa-platform/stoa/commit/2732a76407e640b93a57fd878a93b3ba61a445fe))
* **gateway:** distinguish stream keyword from protobuf type prefixes ([57301c4](https://github.com/stoa-platform/stoa/commit/57301c4def7fd0e62043499ace8ef832bd3a4694))
* **gateway:** distribute round-robin traffic fairly across healthy backends ([9563014](https://github.com/stoa-platform/stoa/commit/95630145adb588fcf31b2cd87a45a7231efb755c))
* **gateway:** distribute round-robin traffic fairly across healthy backends ([b39821a](https://github.com/stoa-platform/stoa/commit/b39821acf6ed5d08be4494d8edf853808d828ac9))
* **gateway:** emit valid item schemas for empty arrays in shadow mode ([1ae898b](https://github.com/stoa-platform/stoa/commit/1ae898bac610b961f1a0855d714bc57128b10f2b))
* **gateway:** emit valid item schemas for empty arrays in shadow mode ([01c5c38](https://github.com/stoa-platform/stoa/commit/01c5c380fcf31da995bccde3fbb5a6e31f3d49cf))
* **gateway:** encode catalog API IDs in native tool requests ([8c1e36f](https://github.com/stoa-platform/stoa/commit/8c1e36f4d4b9c619f29475fa26c6f5778f6b300e))
* **gateway:** encode catalog api_id path segments in native tool ([89a990e](https://github.com/stoa-platform/stoa/commit/89a990e653e2ca3997880dd1b8dee7c222086d20))
* **gateway:** exclude expired messages from mark_read and mark_all_read ([b7ac33e](https://github.com/stoa-platform/stoa/commit/b7ac33e71299dcd455b61198bfc49e8edff6b541))
* **gateway:** exclude expired messages from mark_read and mark_all_read ([08fb5a2](https://github.com/stoa-platform/stoa/commit/08fb5a2c43de794bf1fc02f26bc324dc7859d0f3))
* **gateway:** fall back when requested LLM provider is unconfigured ([052cbdc](https://github.com/stoa-platform/stoa/commit/052cbdc328e5b48ff741c9ab85d3e6b22fc12a81))
* **gateway:** fall back when requested LLM provider is unconfigured ([8b22b42](https://github.com/stoa-platform/stoa/commit/8b22b422cb86c9ab812dea4723f49f25ebc33905))
* **gateway:** gateway mcp (CAB-2634) ([5127915](https://github.com/stoa-platform/stoa/commit/5127915cde998557933f27b4cdea1f8e294d7307))
* **gateway:** handle zero-capacity diagnostic report buffers ([a5fe096](https://github.com/stoa-platform/stoa/commit/a5fe0963676dcf8dd637ae3919705d7ee296e083))
* **gateway:** handle zero-capacity diagnostic report buffers ([73a4752](https://github.com/stoa-platform/stoa/commit/73a4752fc40ca95fb7879296ea3cd793e76c2e3b))
* **gateway:** harden LLM token budget accounting ([b08e490](https://github.com/stoa-platform/stoa/commit/b08e4901909b87237e1a0497ef80c2399df41aa6))
* **gateway:** harden LLM token budget accounting (CAB-2771) ([3cfe152](https://github.com/stoa-platform/stoa/commit/3cfe152780797f326c6102142c72322a5a1b95c2))
* **gateway:** ignore commas inside parenthesized Via header comments ([3ee6667](https://github.com/stoa-platform/stoa/commit/3ee66676bbbb2da46fdf99116b27b1e57ae941bb))
* **gateway:** ignore commas inside parenthesized Via header comments ([d65da89](https://github.com/stoa-platform/stoa/commit/d65da89b505ecbe092eece676401e76f08c7f9e0))
* **gateway:** ignore empty prefixes in event type filters ([cf3501d](https://github.com/stoa-platform/stoa/commit/cf3501d439a7d1c34dd0889197f5cb64788fa5e0))
* **gateway:** ignore empty prefixes in event type filters ([54b0db0](https://github.com/stoa-platform/stoa/commit/54b0db0aead9cd75ca1024dc042c9c9191cc1828))
* **gateway:** ignore empty X-Forwarded-For entries in hop detection ([3cef35e](https://github.com/stoa-platform/stoa/commit/3cef35e19a10765081720c2d4f40dfb5a0a12800))
* **gateway:** ignore empty X-Forwarded-For entries in hop detection ([d91fc31](https://github.com/stoa-platform/stoa/commit/d91fc31fe04bd22b2b4259977deb6759f4ee1d7d))
* **gateway:** ignore invalid server timing durations in hop diagnostics ([93ecd02](https://github.com/stoa-platform/stoa/commit/93ecd02c9c47eaaee080266a180c16d0651a0f4d))
* **gateway:** ignore invalid server timing durations in hop diagnostics ([7ce9893](https://github.com/stoa-platform/stoa/commit/7ce9893db3296c66772e9a23d5bb69e54763b0fa))
* **gateway:** ignore non-finite and negative durations in latency tracker ([3920fbc](https://github.com/stoa-platform/stoa/commit/3920fbcb567b57932a4316c32a9ac963535946a1))
* **gateway:** ignore non-finite and negative durations in latency tracker ([0228be7](https://github.com/stoa-platform/stoa/commit/0228be72158303e157a22407493df27f4560c1b5))
* **gateway:** ignore unnamed server timing metrics in hop detection ([fc92910](https://github.com/stoa-platform/stoa/commit/fc9291001167964779ba8fadd329a848157a2dc3))
* **gateway:** ignore unnamed server timing metrics in hop detection ([f5b3aa8](https://github.com/stoa-platform/stoa/commit/f5b3aa804b935260c9abc2e95a14c3dd08719868))
* **gateway:** ignore Via entries missing a received-by value ([9053df9](https://github.com/stoa-platform/stoa/commit/9053df9ef484f5cfdf7cbea38ecd1583093ca512))
* **gateway:** ignore Via entries missing a received-by value ([b8ba957](https://github.com/stoa-platform/stoa/commit/b8ba957950ec2eb89041c02917c1af31749d94d6))
* **gateway:** infer JSON integer type for large u64 values in shadow mode ([28fdadc](https://github.com/stoa-platform/stoa/commit/28fdadca93da89c53644fad410544ee78168a199))
* **gateway:** infer JSON integer type for large u64 values in shadow mode ([c40bbdf](https://github.com/stoa-platform/stoa/commit/c40bbdf1027f0d6b53eabfd53d7417e26fc0dad0))
* **gateway:** inspect all Accept headers during SSE negotiation ([47d35ef](https://github.com/stoa-platform/stoa/commit/47d35ef3db63935a2c08a904b11c7478f7c7b2c0))
* **gateway:** inspect all Accept headers during SSE negotiation ([e656862](https://github.com/stoa-platform/stoa/commit/e656862756ee31419ec4ccf491ced7ab522f5eaf))
* **gateway:** isolate dynamic MCP tool circuit breaker by calling tenant ([5d18a09](https://github.com/stoa-platform/stoa/commit/5d18a0915919bf13cbf1624c1c74de9ee8ac4b1d))
* **gateway:** isolate dynamic MCP tool circuit breaker by calling tenant (CAB-2674) ([09dad57](https://github.com/stoa-platform/stoa/commit/09dad57e84d53426efe392d026ccce1eab2f11e0))
* **gateway:** log byte length only for WebSocket text frames in debug logs ([979eb0d](https://github.com/stoa-platform/stoa/commit/979eb0d88754b8da3c647973c1c2230d1ee67fd4))
* **gateway:** log byte length only for WebSocket text frames in debug logs ([3fdd1b1](https://github.com/stoa-platform/stoa/commit/3fdd1b11b1d6363dd12c9bc85f4911669a34d983))
* **gateway:** logs tenant (CAB-3057) ([0b81d46](https://github.com/stoa-platform/stoa/commit/0b81d46c147015b6992392c3cd6455b838049ba4))
* **gateway:** logs tenant (CAB-3057) ([c33cccc](https://github.com/stoa-platform/stoa/commit/c33cccc3654a93f1985bb1146395dd7346710834))
* **gateway:** make OPA policy reload atomic and reflect loaded state in readiness ([17a8662](https://github.com/stoa-platform/stoa/commit/17a86622e1080524c3a6d7cc0f769f2659302676))
* **gateway:** make OPA policy reload atomic and reflect loaded state in readiness ([8d6fffa](https://github.com/stoa-platform/stoa/commit/8d6fffa42cbc69c723d128428ab89f814ee4f15f))
* **gateway:** mask upstream error bodies from dynamic MCP tools ([230b60b](https://github.com/stoa-platform/stoa/commit/230b60bd73251d8725215e13b831d89681cc4af5))
* **gateway:** mask upstream error bodies from dynamic MCP tools (CAB-2678) ([6ad4001](https://github.com/stoa-platform/stoa/commit/6ad40010bb7983200525a37bb028440a156d9dc7))
* **gateway:** match exempt health paths exactly ([7063922](https://github.com/stoa-platform/stoa/commit/706392256e21e2966965bf5d4811dd7914d9b6b9))
* **gateway:** match exempt health paths exactly ([e0f508f](https://github.com/stoa-platform/stoa/commit/e0f508f0c9a1de95900e7f0397a2578ab7951191))
* **gateway:** match OPA as a standalone token in error classification ([eeda8fa](https://github.com/stoa-platform/stoa/commit/eeda8fac75c53bc41d4404a2f62ff1de5b3a8043))
* **gateway:** match OPA as a standalone token in error classification ([29ad061](https://github.com/stoa-platform/stoa/commit/29ad061177320e45273f31c71d254464626f8d3f))
* **gateway:** match proto keywords on original bytes in split_at_keyword ([77bbcb4](https://github.com/stoa-platform/stoa/commit/77bbcb4106c2d04547b96bd264898bda4c3b8cc4))
* **gateway:** match proto keywords on original bytes in split_at_keyword ([24a8b60](https://github.com/stoa-platform/stoa/commit/24a8b60650af4b9f6955cf521806cd30e0e1627b))
* **gateway:** normalize dynamic MCP tool paths within declared prefix ([a2056ce](https://github.com/stoa-platform/stoa/commit/a2056ced51354334b7037b4ff8f09bcfbbf1cf9c))
* **gateway:** normalize dynamic MCP tool paths within declared prefix (CAB-2677) ([fdf5a96](https://github.com/stoa-platform/stoa/commit/fdf5a960b897a0c555a686a20c32cc0edbded378))
* **gateway:** normalize unsigned 64-bit path identifiers in shadow mode ([a82278c](https://github.com/stoa-platform/stoa/commit/a82278c8ecbcc23c10df1b0f774580ab1e1dd5f2))
* **gateway:** normalize unsigned 64-bit path identifiers in shadow mode ([caeac51](https://github.com/stoa-platform/stoa/commit/caeac51b6081ef313f7129af652e3cbaf819f5a0))
* **gateway:** parse gRPC method signatures without whitespace before parentheses ([89b21ad](https://github.com/stoa-platform/stoa/commit/89b21addc9b20ba8133799c294be2359cd102b2e))
* **gateway:** parse gRPC method signatures without whitespace before parentheses ([0455b12](https://github.com/stoa-platform/stoa/commit/0455b121a9c137d2f206b682611b71062fa2e927))
* **gateway:** parse JSON request bodies with content type parameters ([11a5e90](https://github.com/stoa-platform/stoa/commit/11a5e90b6c027c03f211bc4257333a41544adf0b))
* **gateway:** parse JSON request bodies with content type parameters ([7c0ddf4](https://github.com/stoa-platform/stoa/commit/7c0ddf480e0f4b3141787b566f7ffbc57363ff98))
* **gateway:** parse nested protocolVersion in MCP discovery responses ([265698e](https://github.com/stoa-platform/stoa/commit/265698edf7254aa3c643261c16616b1fb3271063))
* **gateway:** parse nested protocolVersion in MCP discovery responses ([c3fc3e5](https://github.com/stoa-platform/stoa/commit/c3fc3e5ea3c1dc729c8037ecef4844ac7119d4de))
* **gateway:** parse protobuf fields without spaces around equals ([b7d4497](https://github.com/stoa-platform/stoa/commit/b7d4497574bc4efe6d0f62b1dd59357ba61bdec7))
* **gateway:** parse protobuf fields without spaces around equals ([6a2b6d0](https://github.com/stoa-platform/stoa/commit/6a2b6d0640bd795a05be81e5ead2c49e1028c492))
* **gateway:** parse SSE usage data lines without trailing space ([0a5a48c](https://github.com/stoa-platform/stoa/commit/0a5a48cbb2ffdec29f1d54420052e9aba048628a))
* **gateway:** parse SSE usage data lines without trailing space ([54332ec](https://github.com/stoa-platform/stoa/commit/54332ecf108147667200844aecd3e23df79a4ced))
* **gateway:** preserve 2xx response schemas in generated shadow UAC ([fd2169b](https://github.com/stoa-platform/stoa/commit/fd2169bf853b0356bdf61cb939941af27b1c35ac))
* **gateway:** preserve 2xx response schemas in generated shadow UAC ([925d614](https://github.com/stoa-platform/stoa/commit/925d614c63195b58c35780deb9f812bcfc06cec5))
* **gateway:** preserve CDATA values in successful SOAP responses ([99d540b](https://github.com/stoa-platform/stoa/commit/99d540b29c92e004893af07d761018018e726c48))
* **gateway:** preserve CDATA values in successful SOAP responses ([5229fa5](https://github.com/stoa-platform/stoa/commit/5229fa50b256411547e3483532f65f564d6661b1))
* **gateway:** preserve chronological order on TTL eviction after ring wrap ([d5c160c](https://github.com/stoa-platform/stoa/commit/d5c160c556f8c7b22ce0072a9cf2ece10d2474d6))
* **gateway:** preserve chronological order on TTL eviction after ring wrap ([4085440](https://github.com/stoa-platform/stoa/commit/408544021cf25a7732bc6c1c13bbc53cd718dfd5))
* **gateway:** preserve existing short keys during aggressive token optimization ([947fa98](https://github.com/stoa-platform/stoa/commit/947fa98b4958138b141ecdc95307b3551b917113))
* **gateway:** preserve existing short keys during aggressive token optimization ([05a95bf](https://github.com/stoa-platform/stoa/commit/05a95bfd428e3545c374428b07b7a5cd38b49976))
* **gateway:** preserve explicit SOAPAction values when parsing WSDL bindings ([acb7416](https://github.com/stoa-platform/stoa/commit/acb7416fc69b31a999e63f09afeabf5725089be2))
* **gateway:** preserve explicit SOAPAction values when parsing WSDL bindings ([b0c3838](https://github.com/stoa-platform/stoa/commit/b0c3838e3ef99a5fd137504ff7a126fc69975a35))
* **gateway:** preserve HTTP status prefix for MCP fallback errors ([c970b2b](https://github.com/stoa-platform/stoa/commit/c970b2bfbdd6dad739b69c12fd484641ecde2811))
* **gateway:** preserve mixed text and CDATA in SOAP faults ([cec92ad](https://github.com/stoa-platform/stoa/commit/cec92ad6392709c149324944c569a811a6c769c9))
* **gateway:** preserve mixed text and CDATA in SOAP faults ([8dd6ea0](https://github.com/stoa-platform/stoa/commit/8dd6ea0a1270cbabc1bf9eb11e31eb63a9e823e5))
* **gateway:** preserve protobuf request types containing returns ([b1fc2ea](https://github.com/stoa-platform/stoa/commit/b1fc2ea82a2ee8c29ded2cffd91419945cf2321b))
* **gateway:** preserve protobuf request types containing returns ([2c5356f](https://github.com/stoa-platform/stoa/commit/2c5356f72910a5599d373b111a73e3790a4760d3))
* **gateway:** preserve schema property names during aggressive optimization ([4d69d14](https://github.com/stoa-platform/stoa/commit/4d69d14ecc93050fcb3268203a5edcbb7cb2a4ae))
* **gateway:** preserve schema property names during aggressive optimization ([7a44b0e](https://github.com/stoa-platform/stoa/commit/7a44b0ec622dace61573d059b3bb2fe865ffe038))
* **gateway:** preserve STC arrays with non-identifier keys ([b3241fa](https://github.com/stoa-platform/stoa/commit/b3241fa345ba8fa27e2e5c810b6ac59ff77addde))
* **gateway:** preserve STC arrays with non-identifier keys ([f191b6b](https://github.com/stoa-platform/stoa/commit/f191b6b29c57b62a93384480e0e3525788bb759e))
* **gateway:** preserve token usage in multiline SSE events ([e3527a6](https://github.com/stoa-platform/stoa/commit/e3527a60198f3e77b61d7a98022be67e30696bc7))
* **gateway:** preserve token usage in multiline SSE events ([254fc92](https://github.com/stoa-platform/stoa/commit/254fc929913a2f8f965e56a3da46c57a7e359d72))
* **gateway:** preserve UTF-8 boundaries in WebSocket frame previews ([b0bf2a5](https://github.com/stoa-platform/stoa/commit/b0bf2a5e7409ac941d37e00895e498e884668fe5))
* **gateway:** preserve UTF-8 boundaries in WebSocket frame previews ([8233d9e](https://github.com/stoa-platform/stoa/commit/8233d9e5f47a011eafb3a1ecc56e37bc98731192))
* **gateway:** preserve weighted round-robin ratios when upstreams are unhealthy ([870c110](https://github.com/stoa-platform/stoa/commit/870c110882f2216ec42f22c60247250805256ecf))
* **gateway:** preserve weighted round-robin ratios when upstreams are unhealthy ([1dfac3e](https://github.com/stoa-platform/stoa/commit/1dfac3e51e714c1b507ec6a7f34ff5384c680edb))
* **gateway:** preserve zero total latency in hop diagnostics ([db35be2](https://github.com/stoa-platform/stoa/commit/db35be2bece253d956deea256d6b852e3abb3ad9))
* **gateway:** preserve zero total latency in hop diagnostics ([67ff2bc](https://github.com/stoa-platform/stoa/commit/67ff2bce3ea55de9f54c38cfed101fe4ccf6ba36))
* **gateway:** prevent HTTP responses from being parsed as shadow requests ([e3dd342](https://github.com/stoa-platform/stoa/commit/e3dd342be4996e7e335db96b56beb7d24f1c1589))
* **gateway:** prevent HTTP responses from being parsed as shadow requests ([599bbb3](https://github.com/stoa-platform/stoa/commit/599bbb3cd21298e3ee7cd5fc9d1ad08cf3abcdcb))
* **gateway:** prevent i64 overflow in metering compute_cost ([796cec2](https://github.com/stoa-platform/stoa/commit/796cec24d7ee06424719a6e0d33bd517c1c77fc1))
* **gateway:** prevent i64 overflow in metering compute_cost ([e29b85e](https://github.com/stoa-platform/stoa/commit/e29b85e65ec397866b01fb49ea641cc5de777513))
* **gateway:** prevent least-connection counter underflow ([b9daa15](https://github.com/stoa-platform/stoa/commit/b9daa15f7c559b565bfab55c937a54ed00508cfb))
* **gateway:** prevent least-connection counter underflow ([ebe597c](https://github.com/stoa-platform/stoa/commit/ebe597c5bffb0584606563aac6cb022ca5646f31))
* **gateway:** prevent least-connections counter wraparound ([403e654](https://github.com/stoa-platform/stoa/commit/403e654675a1ad52e47d613e52bb6b3b26833a6e))
* **gateway:** prevent least-connections counter wraparound ([237f594](https://github.com/stoa-platform/stoa/commit/237f59459d726b4970dcc636bdedcc7de2d7d1e0))
* **gateway:** prevent reduction percentage underflow after pagination ([8bbdee1](https://github.com/stoa-platform/stoa/commit/8bbdee19dbe700cbc29b679c642f5c573c909122))
* **gateway:** prevent reduction percentage underflow after pagination ([96e64f3](https://github.com/stoa-platform/stoa/commit/96e64f39a516098fdf05f68faa090faf0838975b))
* **gateway:** prevent retry backoff exponent overflow ([025aa4d](https://github.com/stoa-platform/stoa/commit/025aa4d51c95f9bc5a0429f6c2e1cf9de724b660))
* **gateway:** prevent retry backoff exponent overflow ([d9484f7](https://github.com/stoa-platform/stoa/commit/d9484f77799b7306aac4f523ef0e97bce9cc3764))
* **gateway:** recursively paginate retained elements of truncated arrays ([f91cb11](https://github.com/stoa-platform/stoa/commit/f91cb11f6667cf9d2e8a50f8665f57e8e00cde1d))
* **gateway:** recursively paginate retained elements of truncated arrays ([39134a9](https://github.com/stoa-platform/stoa/commit/39134a98375179f3bf923ff58e363666ffdd5aa8))
* **gateway:** reduce identity fields in runtime events (CAB-3103) ([98b4051](https://github.com/stoa-platform/stoa/commit/98b4051b91bd7bbd2b4b9d09064701ae2d5e2992))
* **gateway:** reduce identity fields in runtime events (CAB-3103) ([7ce2b1c](https://github.com/stoa-platform/stoa/commit/7ce2b1c4c4abfbcfdf4888aa19e825f9c3f41b4e))
* **gateway:** reject blank Azure deployment and API version values ([4639b04](https://github.com/stoa-platform/stoa/commit/4639b0489eb3205bfbd8a16eb59d90c55dab0264))
* **gateway:** reject blank Azure deployment and API version values ([479598c](https://github.com/stoa-platform/stoa/commit/479598c14ad0132ded23a1b3f232522297813815))
* **gateway:** reject non-ASCII fingerprint hex instead of panicking (CAB-3116) ([f5a881b](https://github.com/stoa-platform/stoa/commit/f5a881b21f4837b9e8909a0c8579fe2a435f6058))
* **gateway:** reject non-ASCII fingerprint hex instead of panicking (CAB-3116) ([dc48947](https://github.com/stoa-platform/stoa/commit/dc48947337e804e265ddd2a84cd80d6877d76ba0))
* **gateway:** reject non-object GraphQL introspection schemas ([f7a9218](https://github.com/stoa-platform/stoa/commit/f7a9218897fbf73f379c6319e4b967bc15c16d80))
* **gateway:** reject non-object GraphQL introspection schemas ([f6e4ada](https://github.com/stoa-platform/stoa/commit/f6e4ada8c6580dff86abcf18d50a4a0c4483990f))
* **gateway:** reject reserved traceparent version ff ([cf5373a](https://github.com/stoa-platform/stoa/commit/cf5373a776f171e4ea761fbe7b6fb05b763249f4))
* **gateway:** reject reserved traceparent version ff ([2561052](https://github.com/stoa-platform/stoa/commit/25610522c5fb88fab96f8532a28cc24da3191a14))
* **gateway:** reject zero quota sync interval when enforcement is enabled ([4850965](https://github.com/stoa-platform/stoa/commit/4850965fe86c2f4023a49c4593fe0936afaffc43))
* **gateway:** reject zero quota sync interval when enforcement is enabled ([0399599](https://github.com/stoa-platform/stoa/commit/0399599c6f0f489ab6dd213cd8ed80cb5b82e436))
* **gateway:** release active upstream counter with a guard ([43e3848](https://github.com/stoa-platform/stoa/commit/43e384882f4f581ace639318efdb2d77ea283243))
* **gateway:** release active upstream counter with a guard ([5342071](https://github.com/stoa-platform/stoa/commit/534207199058e1c630bfa75004e4c91ec2eaf6f2))
* **gateway:** reserve unknown in tenant validation (CAB-2675) ([b52cf56](https://github.com/stoa-platform/stoa/commit/b52cf5631a52105d74a552aafcf147627d1c0403))
* **gateway:** reserve unknown in tenant validation (CAB-2675) ([7447110](https://github.com/stoa-platform/stoa/commit/7447110db942d0cc57cf434877ca29afbb10d53b))
* **gateway:** respect zero quality values in MCP SSE content negotiation ([e3defc1](https://github.com/stoa-platform/stoa/commit/e3defc105b647eced2f895b90a6318efc5692a89))
* **gateway:** respect zero quality values in MCP SSE content negotiation ([55e245a](https://github.com/stoa-platform/stoa/commit/55e245a67c92b3b0f9b0adc12836244b9068c2e0))
* **gateway:** restrict tenant sharing to mcp tool keys (CAB-2676) ([e2b3cf6](https://github.com/stoa-platform/stoa/commit/e2b3cf6a0a81d10962276978d8ea1682a1a5cfda))
* **gateway:** restrict tenant sharing to mcp tool keys (CAB-2676) ([7a14dcd](https://github.com/stoa-platform/stoa/commit/7a14dcd87f844182a6335f7abd1e724dbe1ed7c8))
* **gateway:** reuse catalog API path validation in api_spec ([bbea7c7](https://github.com/stoa-platform/stoa/commit/bbea7c78f548f156a6079dfc89cfc35f457a18c5))
* **gateway:** reuse catalog API path validation in api_spec ([215f109](https://github.com/stoa-platform/stoa/commit/215f1098459baca28bcb125d6ad62a4fba09708a))
* **gateway:** round rate-limit retry delay up to whole seconds ([22d985d](https://github.com/stoa-platform/stoa/commit/22d985d96ecad3fe42da13c0b50c9c5f44ab3353))
* **gateway:** round rate-limit retry delay up to whole seconds ([7f4a0d7](https://github.com/stoa-platform/stoa/commit/7f4a0d7dbcc2552c6c085a20af9eeac727f1637a))
* **gateway:** run once when max_attempts is zero ([c4dd0b8](https://github.com/stoa-platform/stoa/commit/c4dd0b887314575ef210424a073cb22d95724b4a))
* **gateway:** run once when max_attempts is zero ([fc7ccd2](https://github.com/stoa-platform/stoa/commit/fc7ccd206a9acfb08294d2763e2d700da2fb31e8))
* **gateway:** scope tool permission rules per server (CAB-2541) ([be16e96](https://github.com/stoa-platform/stoa/commit/be16e96c3b53ca5581f72b09543ccd20b64c54da))
* **gateway:** scope tool permission rules per server (CAB-2541) ([1d57a76](https://github.com/stoa-platform/stoa/commit/1d57a76cb421a5e32a04fa9d326368417fc56596))
* **gateway:** separate decision journal trust JWKS and harden key loading ([25472d2](https://github.com/stoa-platform/stoa/commit/25472d29f4a1faa9d89a6cca9cc362c864f96230))
* **gateway:** share exact infrastructure path matching across middleware ([32527a6](https://github.com/stoa-platform/stoa/commit/32527a626a39631f8dd8ed4047eb02b9a2dc8ff0))
* **gateway:** skip empty RAG context injection ([ee9833b](https://github.com/stoa-platform/stoa/commit/ee9833be4cfee98a851ef1d097744b74097abf8b))
* **gateway:** skip empty RAG context injection ([a0db8a8](https://github.com/stoa-platform/stoa/commit/a0db8a80495456dcc9756004fdd2736b11179fb8))
* **gateway:** skip empty XFF entries before numbering diagnostic hops ([ca4cc7c](https://github.com/stoa-platform/stoa/commit/ca4cc7cf052fd2221a3832ae2006fa7a73109284))
* **gateway:** skip empty XFF entries before numbering diagnostic hops ([a77f82a](https://github.com/stoa-platform/stoa/commit/a77f82a2bbb31c184739cdcd9db10e0f628cf019))
* **gateway:** standardize operational messages (CAB-3101) ([3ae47a3](https://github.com/stoa-platform/stoa/commit/3ae47a3d1e98588c98e2235ca3b49bcfc1d79e78))
* **gateway:** standardize operational messages (CAB-3101) ([adb9373](https://github.com/stoa-platform/stoa/commit/adb93737e06b28211ed1ff19c0e302fa755135ac))
* **gateway:** strip internal identity headers consistently across proxy paths ([66853e5](https://github.com/stoa-platform/stoa/commit/66853e548185e34f26da23f6776aea6096c47c5b))
* **gateway:** strip internal identity headers consistently across proxy paths ([4d0ae8e](https://github.com/stoa-platform/stoa/commit/4d0ae8e3a137d00730fc468d518643a64d2ad1b8))
* **gateway:** track api key quotas and audit by subscription (CAB-3041) ([6a372ad](https://github.com/stoa-platform/stoa/commit/6a372ad9d09aa601e8b00e5fd204efe95ca9fdea))
* **gateway:** track policy readiness per configured boot tenant ([fb1bbe5](https://github.com/stoa-platform/stoa/commit/fb1bbe54ac764f70cf8a1a5b46510f386a9f9c6d))
* **gateway:** track policy readiness per configured boot tenant ([7148a7e](https://github.com/stoa-platform/stoa/commit/7148a7eaac42e932e7907afdfbfa8c6d9361bf30))
* **gateway:** truncate A2A response previews at UTF-8 boundaries ([71e286f](https://github.com/stoa-platform/stoa/commit/71e286f88024284938f08365a5c3f30f6d5ae608))
* **gateway:** truncate A2A response previews at UTF-8 boundaries ([7498017](https://github.com/stoa-platform/stoa/commit/7498017872f860056a7a4571c13a76cb08333734))
* **gateway:** truncate RAG context on UTF-8 character boundaries ([1f8a76f](https://github.com/stoa-platform/stoa/commit/1f8a76f946eb76c474aabd487a62f9bc18ad78ee))
* **gateway:** truncate RAG context on UTF-8 character boundaries ([41a84d6](https://github.com/stoa-platform/stoa/commit/41a84d6e384bac2988a1ed07e5a3ff414f75a192))
* **gateway:** unwrap 3 ofType levels in GraphQL introspection for [Type!]! ([380a333](https://github.com/stoa-platform/stoa/commit/380a3332d9277fbcabfe40720e8896bbb1453051))
* **gateway:** URL-encode status and category filters in MCP catalog list ([0023865](https://github.com/stoa-platform/stoa/commit/0023865e809bf72f4a66309100522f313b242410))
* **gateway:** URL-encode status and category filters in MCP catalog list ([4a3ffeb](https://github.com/stoa-platform/stoa/commit/4a3ffeb360bfb03a0eafae40b4d0e251f2dca494))
* **gateway:** use try_update for least-connection counter decrement ([f5ef77f](https://github.com/stoa-platform/stoa/commit/f5ef77fa15dd27ba42cdcbfaf0be85cc907f42e1))
* **gateway:** validate bearer token and tenant before websocket upgrade ([0809045](https://github.com/stoa-platform/stoa/commit/0809045d3fce4cdb06524b8cf2704d55dcb67689))
* **gateway:** validate bearer token and tenant before WebSocket upgrade ([2b24902](https://github.com/stoa-platform/stoa/commit/2b2490246a4f5c0854934c4fe8170c0d5735d663))
* **gateway:** verify agent identity before marking hegemon messages read ([7b6f449](https://github.com/stoa-platform/stoa/commit/7b6f449cc6260ef3c68338371e873b83e5dc52da))
* **gateway:** verify agent identity before marking hegemon messages read ([89df4dd](https://github.com/stoa-platform/stoa/commit/89df4dd4a9e6d62178366c072d2bc85e2d29e05b))
* **observability:** handle missing permission series in alerts (CAB-2754) ([7389bf6](https://github.com/stoa-platform/stoa/commit/7389bf695aaf73520c7bec816c2b46e11bd294bf))
* **observability:** handle missing permission series in alerts (CAB-2754) ([51c89c1](https://github.com/stoa-platform/stoa/commit/51c89c13eeca027645cfba09edb5833825c0ec3f))
* **security:** address minor review follow-ups (CAB-3047) ([385ae93](https://github.com/stoa-platform/stoa/commit/385ae93b92bc816b197cbb9931d4d3ec1e506088))
* **security:** address minor review follow-ups (CAB-3047) ([9b11109](https://github.com/stoa-platform/stoa/commit/9b1110944556e75505e329786baf78d49c2e2a62))
* **stoa-gateway:** avoid subsecond truncation in claim staleness check ([6cff9d2](https://github.com/stoa-platform/stoa/commit/6cff9d2910d6ec62aa21e33cad9112222fcde133))
* **stoa-gateway:** avoid subsecond truncation in claim staleness check ([7551578](https://github.com/stoa-platform/stoa/commit/7551578a5d135abcce95058036131749c76b30d9))
* **stoa-gateway:** exclude expired events in EventBuffer query ([b1caec6](https://github.com/stoa-platform/stoa/commit/b1caec61ac1957b894b616db131e404399bc2509))
* **stoa-gateway:** exclude expired events in EventBuffer query ([7f59496](https://github.com/stoa-platform/stoa/commit/7f59496051e754392a538f990eba5990a3eefeb9))

## [0.9.63](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.62...stoa-gateway-v0.9.63) (2026-12-18)


### Bug Fixes

* **auth:** require gateway identity for subscription validation ([1e0902a](https://github.com/stoa-platform/stoa/commit/1e0902a56640d6075d89c23e8282bf32b26fd3d7))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([e4559d8](https://github.com/stoa-platform/stoa/commit/e4559d82437b4df9875f4650849147d20e248a00))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([4380140](https://github.com/stoa-platform/stoa/commit/4380140f5dcaee5d13b02a09a09cf808601930ec))
* **observability:** handle missing permission series in alerts (CAB-2754) ([7389bf6](https://github.com/stoa-platform/stoa/commit/7389bf695aaf73520c7bec816c2b46e11bd294bf))
* **observability:** handle missing permission series in alerts (CAB-2754) ([51c89c1](https://github.com/stoa-platform/stoa/commit/51c89c13eeca027645cfba09edb5833825c0ec3f))
* **security:** address minor review follow-ups (CAB-3047) ([385ae93](https://github.com/stoa-platform/stoa/commit/385ae93b92bc816b197cbb9931d4d3ec1e506088))
* **security:** address minor review follow-ups (CAB-3047) ([9b11109](https://github.com/stoa-platform/stoa/commit/9b1110944556e75505e329786baf78d49c2e2a62))

## [0.9.62](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.61...stoa-gateway-v0.9.62) (2026-12-17)


### Bug Fixes

* **gateway:** align tenant warnings and cover cache misses (CAB-2634) ([a1c1f6d](https://github.com/stoa-platform/stoa/commit/a1c1f6d7030f4adc0e521109e62cd11765ff9d24))
* **gateway:** bound lookups for unknown API keys (CAB-3040) ([ed85a07](https://github.com/stoa-platform/stoa/commit/ed85a07ec39e8658daa22dec3705adeb365105cd))
* **gateway:** bound lookups for unknown API keys (CAB-3040) ([e276667](https://github.com/stoa-platform/stoa/commit/e27666758d9ed4d785a5c3ce5e52214f4dfb940d))
* **gateway:** gateway mcp (CAB-2634) ([5127915](https://github.com/stoa-platform/stoa/commit/5127915cde998557933f27b4cdea1f8e294d7307))
* **gateway:** gateway mcp (CAB-2634) ([a655460](https://github.com/stoa-platform/stoa/commit/a655460538d6cfbb78f8e451d46dcb88191c5f7b))
* **gateway:** hide cross-tenant proxy tools and limit refusal logs ([6bb7e4f](https://github.com/stoa-platform/stoa/commit/6bb7e4fc54cea6767201f1568a28084db6a2b173))
* **gateway:** logs tenant (CAB-3057) ([0b81d46](https://github.com/stoa-platform/stoa/commit/0b81d46c147015b6992392c3cd6455b838049ba4))
* **gateway:** logs tenant (CAB-3057) ([c33cccc](https://github.com/stoa-platform/stoa/commit/c33cccc3654a93f1985bb1146395dd7346710834))
* **gateway:** match exempt health paths exactly ([7063922](https://github.com/stoa-platform/stoa/commit/706392256e21e2966965bf5d4811dd7914d9b6b9))
* **gateway:** match exempt health paths exactly ([e0f508f](https://github.com/stoa-platform/stoa/commit/e0f508f0c9a1de95900e7f0397a2578ab7951191))
* **gateway:** omit tenant owner from federated tool denial logs ([241ef3f](https://github.com/stoa-platform/stoa/commit/241ef3fcfbeee31d777f7c0b7d38f26cbc7ed779))
* **gateway:** reserve unknown in tenant validation (CAB-2675) ([b52cf56](https://github.com/stoa-platform/stoa/commit/b52cf5631a52105d74a552aafcf147627d1c0403))
* **gateway:** reserve unknown in tenant validation (CAB-2675) ([7447110](https://github.com/stoa-platform/stoa/commit/7447110db942d0cc57cf434877ca29afbb10d53b))
* **gateway:** restrict tenant sharing to mcp tool keys (CAB-2676) ([e2b3cf6](https://github.com/stoa-platform/stoa/commit/e2b3cf6a0a81d10962276978d8ea1682a1a5cfda))
* **gateway:** restrict tenant sharing to mcp tool keys (CAB-2676) ([7a14dcd](https://github.com/stoa-platform/stoa/commit/7a14dcd87f844182a6335f7abd1e724dbe1ed7c8))
* **gateway:** share exact infrastructure path matching across middleware ([32527a6](https://github.com/stoa-platform/stoa/commit/32527a626a39631f8dd8ed4047eb02b9a2dc8ff0))
* **gateway:** tenants routes (CAB-2662) ([8f70235](https://github.com/stoa-platform/stoa/commit/8f702356f4b186a7920953898720f2c83ee34370))

## [0.9.61](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.60...stoa-gateway-v0.9.61) (2026-12-15)


### Bug Fixes

* **gateway:** apply ticket acceptance criteria (CAB-3042) ([4059cb9](https://github.com/stoa-platform/stoa/commit/4059cb93806d0c33ffa2e05786c6ab694071dd46))
* **gateway:** apply ticket acceptance criteria (CAB-3042) ([de9ab81](https://github.com/stoa-platform/stoa/commit/de9ab810e43b32f8095373611a2d614f6cf0f304))
* **gateway:** apply ticket acceptance criteria (CAB-3042) ([391b328](https://github.com/stoa-platform/stoa/commit/391b328676ca4257f0491bfeae7974e5b7c06cd0))
* **gateway:** warn on skipped API key cache invalidation (CAB-3042) ([32b7ef6](https://github.com/stoa-platform/stoa/commit/32b7ef6c77f53e021d116b8c153026054b0250a2))

## [0.9.60](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.59...stoa-gateway-v0.9.60) (2026-12-15)


### Features

* enforce consumer subscriptions on authenticated published routes (CAB-2971) ([85941cb](https://github.com/stoa-platform/stoa/commit/85941cb7985ebe1d97f460da9ea33319235fe2e4))
* enforce consumer subscriptions on authenticated published routes (CAB-2971) ([f6df4d5](https://github.com/stoa-platform/stoa/commit/f6df4d566f47e054c16501caf936dda918702029))


### Bug Fixes

* enforce tool allowlists for aliases and canonical names (CAB-2531) ([e3ff492](https://github.com/stoa-platform/stoa/commit/e3ff492a2f264b5a27b4c09400cf8393d1c727d5))
* enforce tool allowlists for aliases and canonical names (CAB-2531) ([08fddf0](https://github.com/stoa-platform/stoa/commit/08fddf0399fde32a0b9688c8bd619a5c6ded9b85))
* **gateway:** bound subscription caches and verify OAuth identity (CAB-2971) ([0b0ea47](https://github.com/stoa-platform/stoa/commit/0b0ea47c94898aa533ac09b79b14cd53bcf2267d))
* **gateway:** distinguish subscription lookup failures in logs (CAB-2971) ([62ee8b2](https://github.com/stoa-platform/stoa/commit/62ee8b22251558ae82214443418122669385fcbf))
* supervise gateway tool policy refreshes (CAB-2730) ([67d473e](https://github.com/stoa-platform/stoa/commit/67d473e9cdb84aae1e7fb54cf8a33c55ef2572d8))
* supervise gateway tool policy refreshes (CAB-2730) ([f719bdb](https://github.com/stoa-platform/stoa/commit/f719bdb4bc7247d8211c88e5d11045e4f5bac250))

## [0.9.59](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.58...stoa-gateway-v0.9.59) (2026-12-14)


### Features

* **gateway:** return and log a request id on every response (CAB-3011) ([#3593](https://github.com/stoa-platform/stoa/issues/3593)) ([291fbd8](https://github.com/stoa-platform/stoa/commit/291fbd8f27dc594c02b6594f9c8e630f5be08d5d))

## [0.9.58](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.57...stoa-gateway-v0.9.58) (2026-12-14)


### Features

* **gateway:** deny anonymous calls on published routes by default (CAB-2970) ([#3589](https://github.com/stoa-platform/stoa/issues/3589)) ([6177922](https://github.com/stoa-platform/stoa/commit/61779228adaaebc76edc970e4e4250886783020e))


### Bug Fixes

* **gateway:** apply ticket acceptance criteria (CAB-2536) ([#3610](https://github.com/stoa-platform/stoa/issues/3610)) ([66beeba](https://github.com/stoa-platform/stoa/commit/66beeba4e9641052a83fb59caf5bae9d5487f924))

## [0.9.57](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.56...stoa-gateway-v0.9.57) (2026-12-13)


### Bug Fixes

* **gateway:** return X-Stoa-Request-Id on /apis/ and log it (CAB-2982) ([#3595](https://github.com/stoa-platform/stoa/issues/3595)) ([ddd80b1](https://github.com/stoa-platform/stoa/commit/ddd80b1765e0c2d05053682cccaa16d9c8cf768a))

## [0.9.56](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.55...stoa-gateway-v0.9.56) (2026-12-08)


### Features

* **demo:** serve the demo-httpbin UAC operation through MCP (CAB-2998) ([#3576](https://github.com/stoa-platform/stoa/issues/3576)) ([a5259a8](https://github.com/stoa-platform/stoa/commit/a5259a8ae0f3dee620ab741c535d64aa06c52da4))

## [0.9.55](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.54...stoa-gateway-v0.9.55) (2026-12-07)


### Bug Fixes

* **demo:** stabilize signed MCP on verified multi-arch images ([#3567](https://github.com/stoa-platform/stoa/issues/3567)) ([1d17e48](https://github.com/stoa-platform/stoa/commit/1d17e48809d07544c6e41541e8562b525c213263))

## [0.9.54](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.53...stoa-gateway-v0.9.54) (2026-12-07)


### Bug Fixes

* **security:** combine gateway and runtime dependency fixes ([#3563](https://github.com/stoa-platform/stoa/issues/3563)) ([d7ecbf2](https://github.com/stoa-platform/stoa/commit/d7ecbf2fb09e7327b8d62505c47ce94d4c1eae0b))

## [0.9.53](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.52...stoa-gateway-v0.9.53) (2026-12-04)


### Features

* **gateway:** let a published route declare that authentication is required (CAB-2968) ([#3554](https://github.com/stoa-platform/stoa/issues/3554)) ([7d4799b](https://github.com/stoa-platform/stoa/commit/7d4799b84c928826397162ce79a5af0b0fb12eac))

## [0.9.52](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.51...stoa-gateway-v0.9.52) (2026-12-04)


### Bug Fixes

* **gateway:** keep contract routes control plane route table (CAB-2990) ([#3535](https://github.com/stoa-platform/stoa/issues/3535)) ([866fd7d](https://github.com/stoa-platform/stoa/commit/866fd7d95789251d29b4c45c57c358deae0569a9))

## [0.9.51](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.50...stoa-gateway-v0.9.51) (2026-12-04)


### Features

* **gateway:** add a healthcheck subcommand usable in the distroless image (CAB-2963) ([#3529](https://github.com/stoa-platform/stoa/issues/3529)) ([4dd2eef](https://github.com/stoa-platform/stoa/commit/4dd2eefb37a3588943d3d9cd22132acb65ed4fa1))


### Bug Fixes

* **gateway:** accept upper-case and mixed-case log level values (CAB-2959) ([#3531](https://github.com/stoa-platform/stoa/issues/3531)) ([7d8b566](https://github.com/stoa-platform/stoa/commit/7d8b566b4231b0695e67b6ec735c2aa8f512dd0c))

## [0.9.50](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.49...stoa-gateway-v0.9.50) (2026-12-03)


### Features

* **gateway:** forward a single traceparent upstream (CAB-2919) ([#3494](https://github.com/stoa-platform/stoa/issues/3494)) ([0afeb5b](https://github.com/stoa-platform/stoa/commit/0afeb5b8430afe4df043f1801264f0ec44e2c6f2))

## [0.9.49](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.48...stoa-gateway-v0.9.49) (2026-12-03)


### Bug Fixes

* **gateway:** default log filter to info, add STOA_LOG_LEVEL allowlist (CAB-2917) ([#3489](https://github.com/stoa-platform/stoa/issues/3489)) ([ca90cd8](https://github.com/stoa-platform/stoa/commit/ca90cd82e3025ed6876e53ee54d4d08425ff978b))

## [0.9.48](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.47...stoa-gateway-v0.9.48) (2026-12-03)


### Bug Fixes

* **gateway:** remove unimplemented native tools from the catalog (CAB-2875) ([#3458](https://github.com/stoa-platform/stoa/issues/3458)) ([c5c34c2](https://github.com/stoa-platform/stoa/commit/c5c34c2c86e1483e65c4c31dd5882169356f6845))

## [0.9.47](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.46...stoa-gateway-v0.9.47) (2026-12-03)


### Bug Fixes

* **gateway:** apply ticket acceptance criteria (CAB-2851) ([#3432](https://github.com/stoa-platform/stoa/issues/3432)) ([2662d0e](https://github.com/stoa-platform/stoa/commit/2662d0e5739e9098c6f858392a65d7454481c1aa))

## [0.9.46](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.45...stoa-gateway-v0.9.46) (2026-12-03)


### Bug Fixes

* **gateway:** empty control plane url (CAB-2816) ([#3403](https://github.com/stoa-platform/stoa/issues/3403)) ([da46b04](https://github.com/stoa-platform/stoa/commit/da46b040de08daf02598f107ea39c75240c77166))

## [0.9.45](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.44...stoa-gateway-v0.9.45) (2026-12-03)


### Features

* **gateway:** add jittered refresh delay helper (CAB-2809) ([#3394](https://github.com/stoa-platform/stoa/issues/3394)) ([20dcde4](https://github.com/stoa-platform/stoa/commit/20dcde405bcd1a598aa32e1fd0525a0eae723519))

## [0.9.44](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.43...stoa-gateway-v0.9.44) (2026-12-03)


### Bug Fixes

* **gateway:** contract routes gateway (CAB-2799) ([#3383](https://github.com/stoa-platform/stoa/issues/3383)) ([aa4fe10](https://github.com/stoa-platform/stoa/commit/aa4fe102627db37ffbaed4ec86b435bba7111884))

## [0.9.43](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.42...stoa-gateway-v0.9.43) (2026-12-02)


### Bug Fixes

* **gateway:** proxy mode route path (CAB-2778) ([#3358](https://github.com/stoa-platform/stoa/issues/3358)) ([639c280](https://github.com/stoa-platform/stoa/commit/639c2804a9e22cf8335421456bb80cf03cc4722b))

## [0.9.42](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.41...stoa-gateway-v0.9.42) (2026-12-02)


### Bug Fixes

* **gateway:** apply ticket acceptance criteria (CAB-2769) ([#3342](https://github.com/stoa-platform/stoa/issues/3342)) ([2cede7c](https://github.com/stoa-platform/stoa/commit/2cede7cc187601ced6f16625ae2780dc8a671b7a))

## [0.9.41](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.40...stoa-gateway-v0.9.41) (2026-12-02)


### Bug Fixes

* **gateway:** skip route loop control plane url (CAB-2765) ([#3338](https://github.com/stoa-platform/stoa/issues/3338)) ([7cf42f7](https://github.com/stoa-platform/stoa/commit/7cf42f7632db2d2e99dc32438bacd1d1230bc979))

## [0.9.40](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.39...stoa-gateway-v0.9.40) (2026-12-02)


### Bug Fixes

* **gateway:** key tool permissions by server and tool name (CAB-2749) ([#3335](https://github.com/stoa-platform/stoa/issues/3335)) ([8b23eaa](https://github.com/stoa-platform/stoa/commit/8b23eaa3ca3c1cc47a45d9ee1ae5adc2a347ea59))

## [0.9.39](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.38...stoa-gateway-v0.9.39) (2026-12-02)


### Bug Fixes

* **gateway:** apply ticket acceptance criteria (CAB-2759) ([#3332](https://github.com/stoa-platform/stoa/issues/3332)) ([aef98b0](https://github.com/stoa-platform/stoa/commit/aef98b06005abd86ede7c0e1c489e8103b521daa))

## [0.9.38](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.37...stoa-gateway-v0.9.38) (2026-12-02)


### Features

* **gateway:** add tool policy (CAB-2756) ([#3328](https://github.com/stoa-platform/stoa/issues/3328)) ([814bf4e](https://github.com/stoa-platform/stoa/commit/814bf4e7dd7c0d0ba2c62ece26d8f6ca30b4fe00))

## [0.9.37](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.36...stoa-gateway-v0.9.37) (2026-12-01)


### Bug Fixes

* **gateway:** apply ticket acceptance criteria (CAB-2751) ([#3324](https://github.com/stoa-platform/stoa/issues/3324)) ([db6d6bb](https://github.com/stoa-platform/stoa/commit/db6d6bbe6b8f2562937f139c0cca37a65d3cee63))

## [0.9.36](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.35...stoa-gateway-v0.9.36) (2026-12-01)


### Bug Fixes

* **gateway:** gateway tests control plane url test (CAB-2752) ([#3321](https://github.com/stoa-platform/stoa/issues/3321)) ([ce1290a](https://github.com/stoa-platform/stoa/commit/ce1290a7284e3184633b737af1971547808a0f73))
* **gateway:** keep rate (CAB-2753) ([#3320](https://github.com/stoa-platform/stoa/issues/3320)) ([4f8ea95](https://github.com/stoa-platform/stoa/commit/4f8ea95a8b4669d913bc4bfdcc6a91462383bd24))

## [0.9.35](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.34...stoa-gateway-v0.9.35) (2026-12-01)


### Features

* **gateway:** add metrics policy load tenant log failed (CAB-2537) ([#3308](https://github.com/stoa-platform/stoa/issues/3308)) ([78b9c0d](https://github.com/stoa-platform/stoa/commit/78b9c0d3040d0eaee9ef2f53c644e8a39aba807b))


### Bug Fixes

* **gateway:** apply ticket acceptance criteria (CAB-2738) ([#3310](https://github.com/stoa-platform/stoa/issues/3310)) ([1af41bc](https://github.com/stoa-platform/stoa/commit/1af41bcd8e60d1115923609b2c973b6f15b8d769))
* **gateway:** gateway tests tenant (CAB-2737) ([#3311](https://github.com/stoa-platform/stoa/issues/3311)) ([c4e44eb](https://github.com/stoa-platform/stoa/commit/c4e44ebf18e3ac786d571c0315d884314f6e606b))
* **gateway:** restore test permissions service (CAB-2740) ([#3312](https://github.com/stoa-platform/stoa/issues/3312)) ([5355fe9](https://github.com/stoa-platform/stoa/commit/5355fe9a63cf93f1ad70c5effc4bfc62003bdb03))

## [0.9.34](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.33...stoa-gateway-v0.9.34) (2026-12-01)


### Bug Fixes

* **gateway:** after mcp filtering (CAB-2723) ([#3303](https://github.com/stoa-platform/stoa/issues/3303)) ([d5532b5](https://github.com/stoa-platform/stoa/commit/d5532b5a2167700eab115b73964dfb22a96b12e4))
* **gateway:** apply ticket acceptance criteria (CAB-2729) ([#3305](https://github.com/stoa-platform/stoa/issues/3305)) ([62efacc](https://github.com/stoa-platform/stoa/commit/62efacc3fe7f54c5289d610f5fbc123d606defa3))
* **gateway:** build backend identity headers from the token only (CAB-2427) ([#3294](https://github.com/stoa-platform/stoa/issues/3294)) ([0c8c983](https://github.com/stoa-platform/stoa/commit/0c8c9839847df4d2f38c8c4c168d26e9764df8bf))
* **gateway:** changes (CAB-2726) ([#3300](https://github.com/stoa-platform/stoa/issues/3300)) ([37f4cb7](https://github.com/stoa-platform/stoa/commit/37f4cb73f1315e636a94fa7c18fb90e63375dcf3))
* **gateway:** reject tenant existing error missing keep gateway mapping (CAB-2731) ([#3304](https://github.com/stoa-platform/stoa/issues/3304)) ([96b2cd3](https://github.com/stoa-platform/stoa/commit/96b2cd3cda55f71b2dda620758210704dbd71a02))
* **gateway:** tenant check regression test (CAB-2717) ([#3295](https://github.com/stoa-platform/stoa/issues/3295)) ([ce064f4](https://github.com/stoa-platform/stoa/commit/ce064f4156fd08f11fbab5aeca3936a7638faf97))

## [0.9.33](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.32...stoa-gateway-v0.9.33) (2026-12-01)


### Bug Fixes

* **gateway:** apply tools/call filtering to native_tool list and search (CAB-2715) ([#3287](https://github.com/stoa-platform/stoa/issues/3287)) ([21be76c](https://github.com/stoa-platform/stoa/commit/21be76cebff5c495de5ec5ead1759aee8adf6e67))
* **gateway:** use canonical tool names in allowlists and tenant-scoped A2A lookup (CAB-2430) ([#3288](https://github.com/stoa-platform/stoa/issues/3288)) ([4445e04](https://github.com/stoa-platform/stoa/commit/4445e049421b27cc5779b9644bb132619cdd977b))

## [0.9.32](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.31...stoa-gateway-v0.9.32) (2026-11-30)


### Bug Fixes

* **gateway:** enforce control-plane tenant ID format at JWT decoding ([#3272](https://github.com/stoa-platform/stoa/issues/3272)) ([4842f16](https://github.com/stoa-platform/stoa/commit/4842f166386da61e4391986e437742937826dd50))

## [0.9.31](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.30...stoa-gateway-v0.9.31) (2026-11-30)


### Bug Fixes

* **gateway:** filter MCP tool catalog with tool permissions ([#3270](https://github.com/stoa-platform/stoa/issues/3270)) ([40c7346](https://github.com/stoa-platform/stoa/commit/40c7346d7b69d9b8b0e0454ad987f392347eae2d))
* **keycloak:** upgrade base image to 26.8.2 and sign the theme image (CAB-2353) ([#3274](https://github.com/stoa-platform/stoa/issues/3274)) ([7d4fd73](https://github.com/stoa-platform/stoa/commit/7d4fd7355277e5d99a47f8374fb6feec70b05e7b))

## [0.9.30](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.29...stoa-gateway-v0.9.30) (2026-11-29)


### Bug Fixes

* **gateway:** static musl binary on distroless/static (CAB-2353) ([#3252](https://github.com/stoa-platform/stoa/issues/3252)) ([2985f96](https://github.com/stoa-platform/stoa/commit/2985f96b19122c615b62c8ab0f29bb0fee4f718d))

## [0.9.29](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.28...stoa-gateway-v0.9.29) (2026-11-29)


### Features

* **gateway:** agent refusal suite with my-limits tool (CAB-2682) ([#3247](https://github.com/stoa-platform/stoa/issues/3247)) ([d8d4e45](https://github.com/stoa-platform/stoa/commit/d8d4e45db016630130c3cbba61c842339f0a3717))
* **gateway:** agent roles PoC first slice (RS256, DPoP, delegation, compose) ([#3230](https://github.com/stoa-platform/stoa/issues/3230)) ([cfa8f13](https://github.com/stoa-platform/stoa/commit/cfa8f137438635d94e5d6ba56e60612fbc522273))
* **gateway:** idle timeouts, connection cap and backpressure hysteresis ([#3236](https://github.com/stoa-platform/stoa/issues/3236)) ([6f13d75](https://github.com/stoa-platform/stoa/commit/6f13d752dc895d45f7151aedccb67b49d0a5f806))


### Bug Fixes

* **gateway:** enforce route tenant on JWT-protected contract routes ([#3235](https://github.com/stoa-platform/stoa/issues/3235)) ([a1134c7](https://github.com/stoa-platform/stoa/commit/a1134c73fbb805f808af064b56bc36a2bfbdf135))
* **gateway:** honor STOA_HOST for listener bind address ([#3246](https://github.com/stoa-platform/stoa/issues/3246)) ([d31a5a0](https://github.com/stoa-platform/stoa/commit/d31a5a08369ecb3c79587507f652ac483eadace7))
* **gateway:** recover from sustained memory backpressure (CAB-2628) ([#3249](https://github.com/stoa-platform/stoa/issues/3249)) ([dae9555](https://github.com/stoa-platform/stoa/commit/dae95552b3e425be6d45cdae4537c1281bcc3927))
* **gateway:** secure defaults for REST contract routes ([#3232](https://github.com/stoa-platform/stoa/issues/3232)) ([7fb3d69](https://github.com/stoa-platform/stoa/commit/7fb3d69bd6dc9498e6356786184413ce9aa86036))

## [0.9.28](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.27...stoa-gateway-v0.9.28) (2026-11-23)


### Bug Fixes

* **gateway:** allow a clean local dev start without a control plane ([#3217](https://github.com/stoa-platform/stoa/issues/3217)) ([ec62b10](https://github.com/stoa-platform/stoa/commit/ec62b1089782ffef3f0c964bd3f82bf15c1a0f5c))

## [0.9.27](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.26...stoa-gateway-v0.9.27) (2026-11-22)


### Bug Fixes

* **deps:** bump url to 2.5.9 ([#3213](https://github.com/stoa-platform/stoa/issues/3213)) ([1f0b3cd](https://github.com/stoa-platform/stoa/commit/1f0b3cd8fd306239c55b3f00b66728a998b086aa))

## [0.9.26](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.25...stoa-gateway-v0.9.26) (2026-11-22)


### Features

* **api:** lifecycle SSE propagation and Envoy policy translation ([592a731](https://github.com/stoa-platform/stoa/commit/592a731a6599611e6b08894e3d3bca83d242b6bb))
* **gateway:** accept both validated scp scope formats ([40fb61d](https://github.com/stoa-platform/stoa/commit/40fb61d10aa75d5db4669db99c9691e0f7430930))
* **gateway:** adapt Authorization Check to the decision engine ([eeb9c00](https://github.com/stoa-platform/stoa/commit/eeb9c00a0d54225a4e6063fda59a5a6b91e410e4))
* **gateway:** add a durable audit spool ([#2792](https://github.com/stoa-platform/stoa/issues/2792)) ([89ebcdc](https://github.com/stoa-platform/stoa/commit/89ebcdc9fd48ef9504ae68cccf0b6946df80f875))
* **gateway:** classify ext_authz denials in decision trace ([#2941](https://github.com/stoa-platform/stoa/issues/2941)) ([91419c9](https://github.com/stoa-platform/stoa/commit/91419c96bba1de5963e40e42cce817efb3720c4f))
* **gateway:** compile vendored Envoy protos with protox offline ([56c645e](https://github.com/stoa-platform/stoa/commit/56c645ee63e0ad9ab5a88b9c1c87947b95237351))
* **gateway:** define the JWT profile for ext_authz ([47d5122](https://github.com/stoa-platform/stoa/commit/47d5122b2e5c72e93d51d0e59487ddca8ca43c10))
* **gateway:** enforce jwt_validation on published REST routes ([#2856](https://github.com/stoa-platform/stoa/issues/2856)) ([2e20c60](https://github.com/stoa-platform/stoa/commit/2e20c609233d03e583f1b1ac0e1948bbcfc810f0))
* **gateway:** enforce policy signer trust on tool calls and readiness ([#3033](https://github.com/stoa-platform/stoa/issues/3033)) ([85c080a](https://github.com/stoa-platform/stoa/commit/85c080af815ab7de8196e92963214228cfe0fbb7))
* **gateway:** exercise JWT and tenant denials via tonic ([31e14af](https://github.com/stoa-platform/stoa/commit/31e14afa569c00248775af487d7657675149690f))
* **gateway:** finalize ext_authz generation and supervision ([61c925c](https://github.com/stoa-platform/stoa/commit/61c925c4f926fd22610cb84700139a530c959ccd))
* **gateway:** load and validate policy signer trust sets ([#3032](https://github.com/stoa-platform/stoa/issues/3032)) ([7eebd1e](https://github.com/stoa-platform/stoa/commit/7eebd1ede36966c4b440a372c04f3b358522a7ba))
* **gateway:** port the MCP smoke test to API 2.x and lift the wait pin ([#2840](https://github.com/stoa-platform/stoa/issues/2840)) ([71a9f40](https://github.com/stoa-platform/stoa/commit/71a9f4099862c916cbf7df90cbc82fc6ffc0ad22))
* **gateway:** supervise the ext_authz listener and its availability ([7c75299](https://github.com/stoa-platform/stoa/commit/7c75299504f00751aa27139ae7a9421fb4487fd3))
* **gateway:** verify signed tool-policy artifacts against the pinned trust set ([#3037](https://github.com/stoa-platform/stoa/issues/3037)) ([25e3214](https://github.com/stoa-platform/stoa/commit/25e321445655b2d7899a6d472eb6dccf3ed8cd5f))
* **migration:** generate Camel XML from synthetic constant-map flows ([#3096](https://github.com/stoa-platform/stoa/issues/3096)) ([1c99a76](https://github.com/stoa-platform/stoa/commit/1c99a76d0345356ce16d0b20aade2c61e1fc8c21))
* **quickstart:** prove gateway access control ([#2858](https://github.com/stoa-platform/stoa/issues/2858)) ([b107e74](https://github.com/stoa-platform/stoa/commit/b107e7404608b48f4bb344e6028f8578cd4662a5))
* **stoactl:** ownership-safe gateway contract reconciliation ([#3101](https://github.com/stoa-platform/stoa/issues/3101)) ([375adcc](https://github.com/stoa-platform/stoa/commit/375adccc8f9cda3f476f3aecfc47ff341a0d47ee))

### Bug Fixes

* **a2a:** bind task ownership to validated tenant and subject ([f042df9](https://github.com/stoa-platform/stoa/commit/f042df9e8f1ddec2323ff54a867affd4b41c68cd))
* **a2a:** reject unverified bindings and separate federated owners ([63adbe2](https://github.com/stoa-platform/stoa/commit/63adbe237ff8f41016c6580b941b630254438ee1))
* **api:** replace python-jose with PyJWT ([#3028](https://github.com/stoa-platform/stoa/issues/3028)) ([72029b7](https://github.com/stoa-platform/stoa/commit/72029b7084a674c177be550a7293a09ead5f43f4))
* **auth:** authenticate MCP REST before edge policies ([b610265](https://github.com/stoa-platform/stoa/commit/b6102655c98e9791f5bc573eb89b8ea995f9e629))
* **auth:** run identity checks before protected route policies ([a300ec7](https://github.com/stoa-platform/stoa/commit/a300ec76c830870c2f1689b45736ad143d96d4a4))
* **ci:** pin base images and recognize immutable SBOM digests ([#2974](https://github.com/stoa-platform/stoa/issues/2974)) ([4e0d2b1](https://github.com/stoa-platform/stoa/commit/4e0d2b142330a83ac26bca08295af19ca457b6d8))
* enforce patched zlib in runtime images ([#3144](https://github.com/stoa-platform/stoa/issues/3144)) ([b542a43](https://github.com/stoa-platform/stoa/commit/b542a4393de2a7d61509dc745bb26e313ec21bb3))
* **gateway:** align published image with chart capabilities ([#3102](https://github.com/stoa-platform/stoa/issues/3102)) ([3fda02f](https://github.com/stoa-platform/stoa/commit/3fda02ff5bbd5daed5148c821497deac1179ddd5))
* **gateway:** align tool authorization across names and tenants ([#3058](https://github.com/stoa-platform/stoa/issues/3058)) ([d8bcef0](https://github.com/stoa-platform/stoa/commit/d8bcef0eb1087550e5a3e9f2c3428d29b9800082))
* **gateway:** apply JWT guards with MethodRouter::layer ([50af9ad](https://github.com/stoa-platform/stoa/commit/50af9adc34ea7d40aef7245fe07b37fac2e0b9e8))
* **gateway:** authorize fallback tool execution ([#3017](https://github.com/stoa-platform/stoa/issues/3017)) ([abcf281](https://github.com/stoa-platform/stoa/commit/abcf2818fee27bdcd69cb3a7ecaa4e03d8980205))
* **gateway:** decouple /ready from tool-permission fetch ([#2796](https://github.com/stoa-platform/stoa/issues/2796)) ([9974574](https://github.com/stoa-platform/stoa/commit/9974574af8918d9c61182ed35350b947dcee1fcb))
* **gateway:** derive A2A ownership from verified claims ([#3011](https://github.com/stoa-platform/stoa/issues/3011)) ([eb6efc1](https://github.com/stoa-platform/stoa/commit/eb6efc13a597f824e9becdb0955ae2afe914d680))
* **gateway:** derive SOAP tenant from authenticated context ([#3016](https://github.com/stoa-platform/stoa/issues/3016)) ([044f702](https://github.com/stoa-platform/stoa/commit/044f702b0be5192b7d2045d2e09e544a03135254))
* **gateway:** enforce backend access requirements ([9127fbf](https://github.com/stoa-platform/stoa/commit/9127fbf64e65d8c1be95d79460a3f7b34c78bfba))
* **gateway:** enforce sub-account allowlist on fallback targets ([#3041](https://github.com/stoa-platform/stoa/issues/3041)) ([c11fe53](https://github.com/stoa-platform/stoa/commit/c11fe53669858553801a92066475c79016b7860b))
* **gateway:** evaluate tool permissions on the canonical tool name ([#3015](https://github.com/stoa-platform/stoa/issues/3015)) ([9f30617](https://github.com/stoa-platform/stoa/commit/9f306177111e780907375d492bcce09e82db2837))
* **gateway:** fail-closed policy boot in regulated profiles ([#2789](https://github.com/stoa-platform/stoa/issues/2789)) ([22da987](https://github.com/stoa-platform/stoa/commit/22da98748ae2c6a1d2e1b34d07cc9f9292e775ce))
* **gateway:** fail-closed tool permissions on cp outage ([#2787](https://github.com/stoa-platform/stoa/issues/2787)) ([5f3e6dc](https://github.com/stoa-platform/stoa/commit/5f3e6dc47e39c8b74a721418f76439b121393507))
* **gateway:** forward the internal gateway key ([cef4b9f](https://github.com/stoa-platform/stoa/commit/cef4b9f24f688c7c0ad501b7dd58d38f171575eb))
* **gateway:** gate readiness on startup tool policy load ([#3020](https://github.com/stoa-platform/stoa/issues/3020)) ([d971a4b](https://github.com/stoa-platform/stoa/commit/d971a4b5f39b6739a1b3a8103faf1db73e7529a2))
* **gateway:** handle dynamic proxy client initialization errors ([#3104](https://github.com/stoa-platform/stoa/issues/3104)) ([bc84f8e](https://github.com/stoa-platform/stoa/commit/bc84f8eef6bc97b8a65cf1c072fa5509e34fe054))
* **gateway:** ignore client tenant headers in MCP transports ([#3010](https://github.com/stoa-platform/stoa/issues/3010)) ([2bcb2b6](https://github.com/stoa-platform/stoa/commit/2bcb2b677a351c039921074a3a6e7bc2944bbc2f))
* **gateway:** ignore tenant headers in ext-authz input ([#3013](https://github.com/stoa-platform/stoa/issues/3013)) ([c352f01](https://github.com/stoa-platform/stoa/commit/c352f014d95ac7990fc2a2601e3f84684dc26926))
* **gateway:** pin Tokio and honor the lockfile ([2771ce7](https://github.com/stoa-platform/stoa/commit/2771ce7f502227874de98d3cb803ca07565dab7a))
* **gateway:** preserve valid JWKS during discovery outages ([#3070](https://github.com/stoa-platform/stoa/issues/3070)) ([f3c3519](https://github.com/stoa-platform/stoa/commit/f3c3519c2ccc31ed11edba948d992e4bcf1d5ec9))
* **gateway:** read the scp claim only in the ext_authz profile ([bf5423b](https://github.com/stoa-platform/stoa/commit/bf5423b0acec74554fef88dcaf00ec1b491e2c70))
* **gateway:** require explicit tool permissions ([#3012](https://github.com/stoa-platform/stoa/issues/3012)) ([38d2739](https://github.com/stoa-platform/stoa/commit/38d2739b6a2f1b0c579e6ee4c1b88e17db9cf65b))
* **gateway:** require fresh signed tool policies ([#3157](https://github.com/stoa-platform/stoa/issues/3157)) ([493f875](https://github.com/stoa-platform/stoa/commit/493f875651a147216159db4b1062647d96684e5d))
* **gateway:** require JWT for A2A and protected API proxy requests ([f5405d6](https://github.com/stoa-platform/stoa/commit/f5405d667fa8d58a362e44b29c1dfd47514ec2ea))
* **gateway:** restore metrics conversions and copy build inputs in images ([5424443](https://github.com/stoa-platform/stoa/commit/5424443448f9161192753daed2ea8ac2e1a8160c))
* **gateway:** use a single request header filter in the API proxy ([a1bdf1a](https://github.com/stoa-platform/stoa/commit/a1bdf1ae35f1c9c179b31ad1a11160171c7b415e))
* **proxy:** define explicit backend access requirements ([a14c5a0](https://github.com/stoa-platform/stoa/commit/a14c5a050a00c62d54adaae531f129d452aa0222))
* **proxy:** enforce allowed path segment boundaries ([aa6a9c2](https://github.com/stoa-platform/stoa/commit/aa6a9c2e5d8963464189437b70e7b63d9a612675))
* **proxy:** tighten path handling and diagnostics ([4309e61](https://github.com/stoa-platform/stoa/commit/4309e617a77827cec212aec69acfeb7392c5f3ea))
* **proxy:** validate identity before edge policies ([e250a59](https://github.com/stoa-platform/stoa/commit/e250a5977c51ae57b193d0bcce42cc56458fb1ed))
* **security:** upgrade wasmtime to 48.0.7 ([#2982](https://github.com/stoa-platform/stoa/issues/2982)) ([591c836](https://github.com/stoa-platform/stoa/commit/591c8367a4a29d796a0d8353e96abff728f1cb71))

## [0.9.25](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.24...stoa-gateway-v0.9.25) (2026-05-12)


### Features

* **infra:** CAB-2220 phase 6.6 guardrails runtime smoke harness ([#2768](https://github.com/stoa-platform/stoa/issues/2768)) ([801be09](https://github.com/stoa-platform/stoa/commit/801be09401df3baecc1e21a74f02056aa5bd5398))

## [0.9.24](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.23...stoa-gateway-v0.9.24) (2026-05-11)


### Features

* **gateway:** CAB-2215 phase 6.1 guardrails metric contract + A13 producer presence ([#2762](https://github.com/stoa-platform/stoa/issues/2762)) ([d8d4cda](https://github.com/stoa-platform/stoa/commit/d8d4cda072bbe80cdf2e47f178021c0b9fe5291c))
* **gateway:** CAB-2216 phase 6.2 MCP guardrail metrics ([#2764](https://github.com/stoa-platform/stoa/issues/2764)) ([570a692](https://github.com/stoa-platform/stoa/commit/570a692a4e9413ca7c06ccca142bcdbe81ef6659))
* **observability:** add gateway runtime telemetry probe (phase 5B) ([#2753](https://github.com/stoa-platform/stoa/issues/2753)) ([4e9dba2](https://github.com/stoa-platform/stoa/commit/4e9dba28e01d9246af553927452c7164112f0713))

## [0.9.23](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.22...stoa-gateway-v0.9.23) (2026-05-06)


### Bug Fixes

* **observability:** add gateway trace log correlation ([#2707](https://github.com/stoa-platform/stoa/issues/2707)) ([ea3fd19](https://github.com/stoa-platform/stoa/commit/ea3fd192fd06dbd759b2dab05d295f51bf22772f))

## [0.9.22](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.21...stoa-gateway-v0.9.22) (2026-05-06)


### Bug Fixes

* **gateway:** reduce Prometheus metric cardinality ([#2705](https://github.com/stoa-platform/stoa/issues/2705)) ([101411f](https://github.com/stoa-platform/stoa/commit/101411fe154e267ea94f20129a77dc4df92a8f75))

## [0.9.21](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.20...stoa-gateway-v0.9.21) (2026-05-04)


### Bug Fixes

* **gateway:** keep scoped discovery counts authoritative ([#2684](https://github.com/stoa-platform/stoa/issues/2684)) ([7acfd7d](https://github.com/stoa-platform/stoa/commit/7acfd7d0b00e1e5ddb2897a5cf869bc72874f5eb))

## [0.9.20](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.19...stoa-gateway-v0.9.20) (2026-05-03)


### Bug Fixes

* **gateway:** filter route reload by gateway name ([#2675](https://github.com/stoa-platform/stoa/issues/2675)) ([1a46ad2](https://github.com/stoa-platform/stoa/commit/1a46ad21a6920da043517b1349fcf5382f147d5b))

## [0.9.19](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.18...stoa-gateway-v0.9.19) (2026-05-01)


### Bug Fixes

* **gateways:** surface external URLs for link and connect ([#2642](https://github.com/stoa-platform/stoa/issues/2642)) ([132de10](https://github.com/stoa-platform/stoa/commit/132de10d7515fc15d7c03a70ab38fa3753ee6a42))

## [0.9.18](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.17...stoa-gateway-v0.9.18) (2026-05-01)


### Bug Fixes

* **subscriptions:** align Portal Console Gateway UAC flow ([61b8f2e](https://github.com/stoa-platform/stoa/commit/61b8f2edf5a8b40c714c39e938505d7198e94d72))

## [0.9.17](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.16...stoa-gateway-v0.9.17) (2026-04-25)


### Bug Fixes

* **demo:** expose proxy request metric for smoke ([#2557](https://github.com/stoa-platform/stoa/issues/2557)) ([c9d8fbb](https://github.com/stoa-platform/stoa/commit/c9d8fbbcb0ef2c33f3e0a70b6bdee7cd0932ea91))

## [0.9.16](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.15...stoa-gateway-v0.9.16) (2026-04-24)


### Bug Fixes

* **gateway:** close CAB-2165 GW-3 cleanup — 3 bundles (enum migration + path warn + DpopConfig docs) ([#2529](https://github.com/stoa-platform/stoa/issues/2529)) ([599b138](https://github.com/stoa-platform/stoa/commit/599b13814c0267e9588775f9bc4c63871a9b7b71))

## [0.9.15](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.14...stoa-gateway-v0.9.15) (2026-04-24)


### Bug Fixes

* **gateway:** close GW-2 bug hunt batch — 10 config hardening items ([#2523](https://github.com/stoa-platform/stoa/issues/2523)) ([5d0af28](https://github.com/stoa-platform/stoa/commit/5d0af28dd3898f8d8507db2282b6a23dd31cdb84))

## [0.9.14](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.13...stoa-gateway-v0.9.14) (2026-04-24)


### Bug Fixes

* **gateway:** GW-1 P2 batch — 8 admin cleanup items (GW-1 CLOSED) ([#2512](https://github.com/stoa-platform/stoa/issues/2512)) ([0fe3465](https://github.com/stoa-platform/stoa/commit/0fe3465c1361e2fa6b65820477040d4f0b1b2f5e))

## [0.9.13](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.12...stoa-gateway-v0.9.13) (2026-04-24)


### Bug Fixes

* **gateway:** GW-1 P1 — skills health endpoints stop creating state on read ([#2508](https://github.com/stoa-platform/stoa/issues/2508)) ([775d6cb](https://github.com/stoa-platform/stoa/commit/775d6cbdb032440c319748fa2dd46100f9a520ee))

## [0.9.12](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.11...stoa-gateway-v0.9.12) (2026-04-24)


### Bug Fixes

* **gateway:** GW-1 P1 — admin input validation + OAuth2 URL parsing ([#2504](https://github.com/stoa-platform/stoa/issues/2504)) ([8401481](https://github.com/stoa-platform/stoa/commit/8401481e24ab5fbc76a64cf5f0845769c5591d79))
* **gateway:** GW-1 P1 — tactical admin audit log middleware ([#2506](https://github.com/stoa-platform/stoa/issues/2506)) ([5442a44](https://github.com/stoa-platform/stoa/commit/5442a443b904e64c6a6d38ac346c5846a043b313))

## [0.9.11](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.10...stoa-gateway-v0.9.11) (2026-04-24)


### Bug Fixes

* **gateway:** GW-1 P0 batch — constant-time admin auth + route orphan + reload leak + admin rate-limit ([#2501](https://github.com/stoa-platform/stoa/issues/2501)) ([0efc78f](https://github.com/stoa-platform/stoa/commit/0efc78f4a48753e3a38e63d9af935c7bb7493b3e))
* **gateway:** GW-1 P1 — contract consistency (bind-first upsert / unbind-first delete) ([#2502](https://github.com/stoa-platform/stoa/issues/2502)) ([23d9f72](https://github.com/stoa-platform/stoa/commit/23d9f72a707ccb84d330099d6407c4c9d598fc84))

## [0.9.10](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.9...stoa-gateway-v0.9.10) (2026-04-20)


### Bug Fixes

* **gateway:** require JWT on /mcp/* protected routes (CAB-2121) ([#2433](https://github.com/stoa-platform/stoa/issues/2433)) ([360eb1b](https://github.com/stoa-platform/stoa/commit/360eb1b9f494af8fd27d41e52a49a25083d8b783))

## [0.9.9](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.8...stoa-gateway-v0.9.9) (2026-04-19)


### Features

* **gateway:** consume /apis/expanded + path-param substitution (CAB-2113) ([#2420](https://github.com/stoa-platform/stoa/issues/2420)) ([3e57435](https://github.com/stoa-platform/stoa/commit/3e57435dff98c6d75f0c3789a54c8242c90f2ac4))
* **gateway:** tool-expansion observability + runbook (CAB-2113 PR3) ([#2422](https://github.com/stoa-platform/stoa/issues/2422)) ([cd99417](https://github.com/stoa-platform/stoa/commit/cd9941741c234f3b6fd0b6bde4afad480615aa27))


### Bug Fixes

* **gateway:** public per-op tools now surface in standard discovery (CAB-2123) ([#2426](https://github.com/stoa-platform/stoa/issues/2426)) ([3a0614b](https://github.com/stoa-platform/stoa/commit/3a0614bcadb86b032eb487d03be7f57512db1c34))
* **mcp:** restore temperature=0 + add tool-name bijection in phase05 bench (CAB-2116) ([#2428](https://github.com/stoa-platform/stoa/issues/2428)) ([0d6eccc](https://github.com/stoa-platform/stoa/commit/0d6eccc75830b29edccc79a963842982ec643b24))

## [0.9.8](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.7...stoa-gateway-v0.9.8) (2026-04-18)


### Bug Fixes

* **gateway:** drop non-dict experimental.transports from InitializeResult (CAB-2112) ([#2414](https://github.com/stoa-platform/stoa/issues/2414)) ([3570f39](https://github.com/stoa-platform/stoa/commit/3570f39193c85ae803c2fc72f3234093e061a1eb))

## [0.9.7](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.6...stoa-gateway-v0.9.7) (2026-04-17)


### Bug Fixes

* **gateway:** unblock /mcp/sse capability-negotiation discovery methods (CAB-2109) ([#2411](https://github.com/stoa-platform/stoa/issues/2411)) ([fb082f8](https://github.com/stoa-platform/stoa/commit/fb082f8cfac6c5eb5bcf6b48249653653c7beebe))

## [0.9.6](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.5...stoa-gateway-v0.9.6) (2026-04-17)


### Bug Fixes

* **gateway:** honor Accept: text/event-stream on /mcp/sse (CAB-2106) ([#2402](https://github.com/stoa-platform/stoa/issues/2402)) ([bd28686](https://github.com/stoa-platform/stoa/commit/bd2868675d744e9aa34969630a110690e5fbbe40))

## [0.9.5](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.4...stoa-gateway-v0.9.5) (2026-04-16)


### Bug Fixes

* **ci:** restore Gateway CI + Performance Gate on main ([#2388](https://github.com/stoa-platform/stoa/issues/2388)) ([fd0d1ff](https://github.com/stoa-platform/stoa/commit/fd0d1ff38e05f7137d9585b880942652fe949b75))

## [0.9.4](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.3...stoa-gateway-v0.9.4) (2026-04-15)


### Bug Fixes

* **gateway:** correct insta redaction path for mcp-capabilities ([#2322](https://github.com/stoa-platform/stoa/issues/2322)) ([96b1202](https://github.com/stoa-platform/stoa/commit/96b1202b35b6c5b575faa0a2cfaed51ee02efc7e))

## [0.9.3](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.2...stoa-gateway-v0.9.3) (2026-04-11)


### Features

* **gateway:** add tracing spans for JWKS fetch and token proxy ([#2288](https://github.com/stoa-platform/stoa/issues/2288)) ([bba9d74](https://github.com/stoa-platform/stoa/commit/bba9d74cce8029ff149974abe41c9fe1c9b17947))

## [0.9.2](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.1...stoa-gateway-v0.9.2) (2026-04-09)


### Features

* add target_gateway_url to gateway detail panel ([#2069](https://github.com/stoa-platform/stoa/issues/2069)) ([c07557f](https://github.com/stoa-platform/stoa/commit/c07557feb537c2f029909763e62cf719eacb18db))
* **api,ui,gateway:** traffic seed link/connect + Call Flow interactive filters (CAB-1997) ([#2228](https://github.com/stoa-platform/stoa/issues/2228)) ([627dcbe](https://github.com/stoa-platform/stoa/commit/627dcbe03ec0c0259ce56bbe9e40dac5f3890c53))
* **api:** gateway enabled flag + visibility + soft disable (CAB-1979) ([#2201](https://github.com/stoa-platform/stoa/issues/2201)) ([0136dd7](https://github.com/stoa-platform/stoa/commit/0136dd749acfb8b4d0e64be3a5a3388c4f6b17b8))
* **api:** OpenSearch traces router + gateway OTel spans (CAB-1997) ([#2221](https://github.com/stoa-platform/stoa/issues/2221)) ([0c30d06](https://github.com/stoa-platform/stoa/commit/0c30d068d7d95990aa47810c4978af39a6c14396))
* **api:** OpenSearch-first monitoring with native Prometheus metrics (CAB-1997) ([0c30d06](https://github.com/stoa-platform/stoa/commit/0c30d068d7d95990aa47810c4978af39a6c14396))
* **gateway,api,ui:** MCP Streamable HTTP endpoint + platform tool auto-sync ([#2245](https://github.com/stoa-platform/stoa/issues/2245)) ([fd7b408](https://github.com/stoa-platform/stoa/commit/fd7b4087ee21bfb83aa9fdc1e8d1cad1bb28abdf))
* **gateway,ui:** wire gateway metrics on all request types (CAB-1997) ([#2229](https://github.com/stoa-platform/stoa/issues/2229)) ([946a819](https://github.com/stoa-platform/stoa/commit/946a8191cb2b453184a2eb596634fe099e4172df))
* **gateway:** add github_* config fields alongside gitlab_* (CAB-1891) ([#2042](https://github.com/stoa-platform/stoa/issues/2042)) ([de4e88f](https://github.com/stoa-platform/stoa/commit/de4e88f63a6dd4ea8fe57194b7bca708f2808620))
* **gateway:** add STC compression plugin + SDK body extension (CAB-1936) ([#2108](https://github.com/stoa-platform/stoa/issues/2108)) ([68d685a](https://github.com/stoa-platform/stoa/commit/68d685abe146dc424a8d9ae17e9e282459cb9c79))
* **gateway:** dispatch shadow mode git client by git_provider config (CAB-1891) ([#2050](https://github.com/stoa-platform/stoa/issues/2050)) ([ce48b3f](https://github.com/stoa-platform/stoa/commit/ce48b3f2d5dbcbda9121c38f7d55e6621262aa95))
* **gateway:** full OTel span coverage + status codes + client IP (CAB-1997) ([#2219](https://github.com/stoa-platform/stoa/issues/2219)) ([2efbe42](https://github.com/stoa-platform/stoa/commit/2efbe42fa312852963114f82414971b5befcd886))
* **gateway:** GitHubClient + GitProvider dispatch (CAB-1891) ([#2045](https://github.com/stoa-platform/stoa/issues/2045)) ([dc9ccfb](https://github.com/stoa-platform/stoa/commit/dc9ccfbbbc27f391dbb4abb535605c816174e25a))
* **gateway:** report git_provider in health endpoint (CAB-1891) ([#2053](https://github.com/stoa-platform/stoa/issues/2053)) ([4e2c825](https://github.com/stoa-platform/stoa/commit/4e2c825c39ce6269d6e4870c7032938b744af6cf))


### Bug Fixes

* **api,gateway,go:** normalize health check payloads (CAB-1916) ([#2008](https://github.com/stoa-platform/stoa/issues/2008)) ([0366d18](https://github.com/stoa-platform/stoa/commit/0366d18066aad1610cab0cacc15e554d26ebe0de))
* **api,gateway,ui:** sequential span waterfall display (CAB-1997) ([#2223](https://github.com/stoa-platform/stoa/issues/2223)) ([68c7012](https://github.com/stoa-platform/stoa/commit/68c70125784bcd8820fdfe85af22d217eeee177b))
* **api:** bridge git_provider DI with legacy test patches ([#2076](https://github.com/stoa-platform/stoa/issues/2076)) ([a6b2a10](https://github.com/stoa-platform/stoa/commit/a6b2a1062d75644aa8b02644ab7e98a39c7982d2))
* **gateway,api:** scope API discovery by gateway mode + gateway_id filter (CAB-1940) ([#2121](https://github.com/stoa-platform/stoa/issues/2121)) ([a01b245](https://github.com/stoa-platform/stoa/commit/a01b245e69f8dc5f2574762098e8d9ed361df930))
* **gateway,ui:** broaden discovery gate + discovery banner in GatewayDetail (CAB-1949) ([#2134](https://github.com/stoa-platform/stoa/issues/2134)) ([c2c4f42](https://github.com/stoa-platform/stoa/commit/c2c4f4284109e14dd1c48e4f8a2b8786fbed5d61))
* **gateway:** add admin input validation + SSRF pre-check (CAB-1920) ([#2013](https://github.com/stoa-platform/stoa/issues/2013)) ([6e05b46](https://github.com/stoa-platform/stoa/commit/6e05b469c0e643fdffd264a5aad9bd92d9618513))
* **gateway:** add registration retry with exponential backoff (CAB-1915) ([#2005](https://github.com/stoa-platform/stoa/issues/2005)) ([2d52644](https://github.com/stoa-platform/stoa/commit/2d526441e330b518b7e6c0e835680b8ab425a366))
* **gateway:** explicit OTLP batch config for Tempo (CAB-1974) ([#2193](https://github.com/stoa-platform/stoa/issues/2193)) ([80d09cd](https://github.com/stoa-platform/stoa/commit/80d09cdf0a96b5f882ae35f0859c85e58f586368))
* **gateway:** fix trace_id in access logs + remove eprintln diagnostics (CAB-1866) ([#2024](https://github.com/stoa-platform/stoa/issues/2024)) ([770a042](https://github.com/stoa-platform/stoa/commit/770a04287026624da8430007dbea62d4a5022f2c))
* **gateway:** pass gateway_id in API catalog sync + fallback (CAB-1940) ([#2122](https://github.com/stoa-platform/stoa/issues/2122)) ([8163187](https://github.com/stoa-platform/stoa/commit/8163187b941644a730fceb276d176a5bf52790fe))
* **gateway:** re-register on heartbeat 404 after CP auto-purge ([#2103](https://github.com/stoa-platform/stoa/issues/2103)) ([12fac24](https://github.com/stoa-platform/stoa/commit/12fac2494c620cdfbbc9f0ff62dfe071dbabcd65))
* **gateway:** URL-decode path before route matching (CAB-1964) ([#2170](https://github.com/stoa-platform/stoa/issues/2170)) ([6269c5e](https://github.com/stoa-platform/stoa/commit/6269c5e4a0813862323469735b1e0de907f09b03))
* **ui:** show gateway URLs for all modes + fix stoa-link hostname (CAB-1953) ([#2160](https://github.com/stoa-platform/stoa/issues/2160)) ([3ee4c66](https://github.com/stoa-platform/stoa/commit/3ee4c66397b89d506bbfcd6829637f0bc46ee563))


### Performance

* **gateway,api:** eliminate circular proxy in tool call path ([#2230](https://github.com/stoa-platform/stoa/issues/2230)) ([61e963c](https://github.com/stoa-platform/stoa/commit/61e963c55d824600aeb8ac4168c3ca93e7452916))

## [0.9.1](https://github.com/stoa-platform/stoa/compare/stoa-gateway-v0.9.0...stoa-gateway-v0.9.1) (2026-03-25)


### Features

* **api,ui,gateway:** deployment verification — tags, route reload, test button ([#1938](https://github.com/stoa-platform/stoa/issues/1938)) ([3d81e83](https://github.com/stoa-platform/stoa/commit/3d81e8351e264196220d14b008c90887f65baf9d))
* **api,ui:** add mark deployed button for promoting promotions (CAB-1706) ([#1586](https://github.com/stoa-platform/stoa/issues/1586)) ([c2537dd](https://github.com/stoa-platform/stoa/commit/c2537dd17cf3f56f4b3179239c0c099ccc6046cf))
* **api,ui:** surface cost/token metrics in AI Factory dashboard (CAB-1666) ([#1487](https://github.com/stoa-platform/stoa/issues/1487)) ([9d385a1](https://github.com/stoa-platform/stoa/commit/9d385a16f0b11f5fc6c62abb563dde4664cde02d))
* **api:** add POST /contracts/{id}/publish endpoint ([#1906](https://github.com/stoa-platform/stoa/issues/1906)) ([87a7bcb](https://github.com/stoa-platform/stoa/commit/87a7bcb76d3d81263874501e998a1cc612eca3b5))
* **api:** adopt ArgoCD entries on gateway registration (CAB-1771) ([#1658](https://github.com/stoa-platform/stoa/issues/1658)) ([af45581](https://github.com/stoa-platform/stoa/commit/af455812305ff3cf2a89e965d54582ac9864c908))
* **api:** route chat assistant through Stoa Gateway LLM proxy (CAB-1822) ([#1759](https://github.com/stoa-platform/stoa/issues/1759)) ([83f0bfd](https://github.com/stoa-platform/stoa/commit/83f0bfd9d86178e52d4ca9f957b4b4013536d94d))
* **api:** switch LLM cost dashboard to DB-backed queries (CAB-1822) ([#1771](https://github.com/stoa-platform/stoa/issues/1771)) ([f872831](https://github.com/stoa-platform/stoa/commit/f872831f809b49e7de173e99c4826dd80e3c7089))
* **gateway,ui:** add consumer_id label to Prometheus metrics (CAB-1782) ([#1667](https://github.com/stoa-platform/stoa/issues/1667)) ([1cb43f5](https://github.com/stoa-platform/stoa/commit/1cb43f5bf4e8c5d2f5e7306cab9abc45b2661834))
* **gateway:** A2A protocol support (CAB-1754) ([#1600](https://github.com/stoa-platform/stoa/issues/1600)) ([a9a59d6](https://github.com/stoa-platform/stoa/commit/a9a59d629981f53e13a7763f114083580f094e47))
* **gateway:** add A2A v1.0 protocol with MCP tool bridge (CAB-1754) ([#1746](https://github.com/stoa-platform/stoa/issues/1746)) ([022d51f](https://github.com/stoa-platform/stoa/commit/022d51f4f5a62315540cf0b8f328ff3c11c3a44c))
* **gateway:** add dispatch status endpoint + enable HEGEMON (CAB-1709) ([#1552](https://github.com/stoa-platform/stoa/issues/1552)) ([01aec8c](https://github.com/stoa-platform/stoa/commit/01aec8c90f3b22265c85de18c298a1336d5b8c49))
* **gateway:** add error snapshot capture with PII masking (CAB-1645) ([#1875](https://github.com/stoa-platform/stoa/issues/1875)) ([c40cd7f](https://github.com/stoa-platform/stoa/commit/c40cd7f86e39ade8a9df1c61dc6f697bc0024022))
* **gateway:** add generic WebSocket proxy with governance (CAB-1758) ([#1751](https://github.com/stoa-platform/stoa/issues/1751)) ([c936e25](https://github.com/stoa-platform/stoa/commit/c936e25a926cbe366ec57d119fa9b83dc85a0854))
* **gateway:** add GraphQL + Kafka bridge (CAB-1756, CAB-1757) ([#1763](https://github.com/stoa-platform/stoa/issues/1763)) ([43d1f87](https://github.com/stoa-platform/stoa/commit/43d1f87b8704e2a59d8aff7675e7288194ad09d7))
* **gateway:** add gRPC protocol support with proto parser and MCP bridge (CAB-1755) ([#1757](https://github.com/stoa-platform/stoa/issues/1757)) ([c221fef](https://github.com/stoa-platform/stoa/commit/c221fefeb9a412b456ce63277d29166d63094e9c))
* **gateway:** add HEGEMON agent identity + registry (CAB-1710, CAB-1711) ([#1536](https://github.com/stoa-platform/stoa/issues/1536)) ([fc871cd](https://github.com/stoa-platform/stoa/commit/fc871cd8be60cb2c0f4f6b86b5631f4f9f88f218))
* **gateway:** add HEGEMON inter-agent messaging (CAB-1709 Phase 6) ([#1544](https://github.com/stoa-platform/stoa/issues/1544)) ([d237cb3](https://github.com/stoa-platform/stoa/commit/d237cb3f6fc3ed4102cda62eaf0e6d4d086bcd2e))
* **gateway:** add HEGEMON per-agent budget tracker (CAB-1716) ([#1540](https://github.com/stoa-platform/stoa/issues/1540)) ([d99628e](https://github.com/stoa-platform/stoa/commit/d99628ec4eceb6720b73a8e48aed5963a61893e8))
* **gateway:** add memory budget & backpressure (CAB-1829) ([#1779](https://github.com/stoa-platform/stoa/issues/1779)) ([dd7a565](https://github.com/stoa-platform/stoa/commit/dd7a565c8f5ab9d7111cf1f56cb1f4e60f75409f))
* **gateway:** add Plugin SDK with hot-reload (CAB-1759) ([#1764](https://github.com/stoa-platform/stoa/issues/1764)) ([fe6f9bf](https://github.com/stoa-platform/stoa/commit/fe6f9bf208705b27b08bad6266ec3f8e7e51ec2a))
* **gateway:** add Prompt Guard + RAG Injector for LLM security (CAB-1761) ([#1755](https://github.com/stoa-platform/stoa/issues/1755)) ([fd14124](https://github.com/stoa-platform/stoa/commit/fd141248d8384711e35cd6f8988120550248436a))
* **gateway:** add SOAP/XML bridge with WSDL parser and proxy (CAB-1762) ([#1752](https://github.com/stoa-platform/stoa/issues/1752)) ([d035608](https://github.com/stoa-platform/stoa/commit/d03560826d982f1e4b010e0bd6b5092eafc172a2))
* **gateway:** API proxy config + credential injection (CAB-1723, CAB-1724) ([#1516](https://github.com/stoa-platform/stoa/issues/1516)) ([f8abfd1](https://github.com/stoa-platform/stoa/commit/f8abfd11970b61db3fec6c342b203d204ebdbdaa))
* **gateway:** arena OpenSearch persistence + L1 admin endpoints (CAB-1752) ([#1576](https://github.com/stoa-platform/stoa/issues/1576)) ([bbee40e](https://github.com/stoa-platform/stoa/commit/bbee40e6c3707d5b2d93a5f10cfeaf9574a09f72))
* **gateway:** arena stoa-minimal + configurable proxy perf toggles ([#1960](https://github.com/stoa-platform/stoa/issues/1960)) ([3d2f17c](https://github.com/stoa-platform/stoa/commit/3d2f17cae26fe836f5d330e0f6a01030a5025e90))
* **gateway:** circuit breaker + rate limiter + metrics for API proxy (CAB-1726) ([#1521](https://github.com/stoa-platform/stoa/issues/1521)) ([b0818f8](https://github.com/stoa-platform/stoa/commit/b0818f8d15fd9ff7f896c7009ba07e52c16bdf7e))
* **gateway:** connection pool instrumentation + H2 ALPN (CAB-1832) ([#1784](https://github.com/stoa-platform/stoa/issues/1784)) ([bad192b](https://github.com/stoa-platform/stoa/commit/bad192b272dbaba01b55f962e394d62db153f28d))
* **gateway:** eBPF gateway admin API integration — UAC policy sync (CAB-1848) ([#1797](https://github.com/stoa-platform/stoa/issues/1797)) ([045ed8c](https://github.com/stoa-platform/stoa/commit/045ed8cd5185eb905075e422069d9facd67ac2c6))
* **gateway:** embedded pingora connection pool (CAB-1849) ([#1801](https://github.com/stoa-platform/stoa/issues/1801)) ([8bbf03a](https://github.com/stoa-platform/stoa/commit/8bbf03afa780b543ebdbc363311ab78fca21461a))
* **gateway:** enable OTEL tracing by default (CAB-1831) ([#1782](https://github.com/stoa-platform/stoa/issues/1782)) ([9009d84](https://github.com/stoa-platform/stoa/commit/9009d84e73a5595ae1e710b46250160c61a2d324))
* **gateway:** extract AgentIdentity from JWT claims (CAB-1710) ([#1517](https://github.com/stoa-platform/stoa/issues/1517)) ([d128f6a](https://github.com/stoa-platform/stoa/commit/d128f6a9bae5ea09210c6370b076e2dda573922b))
* **gateway:** flexible UAC contract deserialization for arena L1 (CAB-1706) ([#1585](https://github.com/stoa-platform/stoa/issues/1585)) ([7603e42](https://github.com/stoa-platform/stoa/commit/7603e42f5960b35722a6b59645ee48ecf95dcfb8))
* **gateway:** HEGEMON claim coordination endpoints (CAB-1718) ([#1542](https://github.com/stoa-platform/stoa/issues/1542)) ([1b3c692](https://github.com/stoa-platform/stoa/commit/1b3c692cbe029fccb309978c83de4599d055c9f4))
* **gateway:** HEGEMON dispatch + result endpoints (CAB-1713, CAB-1714) ([#1539](https://github.com/stoa-platform/stoa/issues/1539)) ([faa6c45](https://github.com/stoa-platform/stoa/commit/faa6c45a80cb7cad03ec6732082f5790ca010049))
* **gateway:** HEGEMON metering + fleet dashboard (CAB-1720, CAB-1721) ([#1543](https://github.com/stoa-platform/stoa/issues/1543)) ([0184c58](https://github.com/stoa-platform/stoa/commit/0184c58c9f0aabb23bc8fb4b34e1c22b0c3118a4))
* **gateway:** multi-span latency tracing with Server-Timing header (CAB-1790) ([#1687](https://github.com/stoa-platform/stoa/issues/1687)) ([b1ab0e6](https://github.com/stoa-platform/stoa/commit/b1ab0e60c964276de7d333b542fec9803c47cd38))
* **gateway:** multi-upstream load balancing (CAB-1833) ([#1783](https://github.com/stoa-platform/stoa/issues/1783)) ([a16ade8](https://github.com/stoa-platform/stoa/commit/a16ade8170a37daea4a956178c0f4b6ce330223f))
* **gateway:** request lifecycle phases — ProxyPhase trait + PhaseChain (CAB-1834) ([#1785](https://github.com/stoa-platform/stoa/issues/1785)) ([16a07d6](https://github.com/stoa-platform/stoa/commit/16a07d60f60d89d910255724cb49e68241f7114b))
* **gateway:** RFC 7523 JWT Bearer client authentication (CAB-1740) ([#1531](https://github.com/stoa-platform/stoa/issues/1531)) ([8973240](https://github.com/stoa-platform/stoa/commit/8973240b328815fab71da0691505584f1fbfb7b9))
* **gateway:** route hot-reload with arc-swap (CAB-1828) ([#1780](https://github.com/stoa-platform/stoa/issues/1780)) ([f89c1e7](https://github.com/stoa-platform/stoa/commit/f89c1e7753cb70a0a86f244834611f83f7404a13))
* **gateway:** security profile enforcement middleware (CAB-1744) ([#1553](https://github.com/stoa-platform/stoa/issues/1553)) ([4696d59](https://github.com/stoa-platform/stoa/commit/4696d59bf6ae3da988f9254e40609f60256a90fa))
* **gateway:** service graph call flow visualization (CAB-1842) ([#1794](https://github.com/stoa-platform/stoa/issues/1794)) ([e0dff82](https://github.com/stoa-platform/stoa/commit/e0dff8218837574419a48f3eed3414aa8642b078))
* **gateway:** TCP early filtering pre-TLS (CAB-1830) ([#1781](https://github.com/stoa-platform/stoa/issues/1781)) ([86df95c](https://github.com/stoa-platform/stoa/commit/86df95c8d389d79b26b20cdd9e6e4934b4e10711))
* **gateway:** trace propagation + guardrail headers for L1 arena score (CAB-1752) ([#1578](https://github.com/stoa-platform/stoa/issues/1578)) ([8ce9956](https://github.com/stoa-platform/stoa/commit/8ce99563886ff011a93df8ed857d98691261d091))
* **gateway:** wasm plugin runtime — wasmtime integration (CAB-1644) ([#1787](https://github.com/stoa-platform/stoa/issues/1787)) ([9d3a471](https://github.com/stoa-platform/stoa/commit/9d3a4712d3bda74f84c9b262c9628114e3b28277))
* **gateway:** wire PingoraPool into proxy path (CAB-1849) ([#1905](https://github.com/stoa-platform/stoa/issues/1905)) ([ba39741](https://github.com/stoa-platform/stoa/commit/ba397419b0eae445ccf29b7c0b8d0f0f2d4733e8))
* **helm:** resource lifecycle label taxonomy + Kyverno enforcement (CAB-1877) ([#1864](https://github.com/stoa-platform/stoa/issues/1864)) ([49c186f](https://github.com/stoa-platform/stoa/commit/49c186f9765aef2ba389fe3a99ea77ef1f5610a4))
* **infra:** migrate 4 low-risk backends to STOA Gateway proxy (CAB-1728) ([#1524](https://github.com/stoa-platform/stoa/issues/1524)) ([6615a0b](https://github.com/stoa-platform/stoa/commit/6615a0bd5ea3db263a8d8d0d5ed909c475e3b976))
* **infra:** migrate high-risk consumers to STOA Gateway proxy (CAB-1729) ([#1527](https://github.com/stoa-platform/stoa/issues/1527)) ([662ebfb](https://github.com/stoa-platform/stoa/commit/662ebfb8241dd4bf7e3088cefb24b084b65b2a5e))
* **security:** fapi 2.0 phase 1 — PAR proxy, KC unify, OTel toggle (CAB-1733) ([#1526](https://github.com/stoa-platform/stoa/issues/1526)) ([e38be76](https://github.com/stoa-platform/stoa/commit/e38be76fa78e0d1d8eadec0a17f2a33caade6a4e))
* subscription OAuth2 overhaul — remove API keys, use client_credentials flow ([#1458](https://github.com/stoa-platform/stoa/issues/1458)) ([705859f](https://github.com/stoa-platform/stoa/commit/705859f81b357f955fca1fe537d701a3bc20c80c))
* **ui:** add contextual sub-navigation for hidden pages (CAB-1785) ([#1678](https://github.com/stoa-platform/stoa/issues/1678)) ([6f2f8d1](https://github.com/stoa-platform/stoa/commit/6f2f8d1ee3caef9ae9c2c22b809bc7ce52c65acc))


### Bug Fixes

* **api,gateway:** add internal tool discovery with X-Gateway-Key auth (CAB-1817) ([#1739](https://github.com/stoa-platform/stoa/issues/1739)) ([7ca4769](https://github.com/stoa-platform/stoa/commit/7ca476956fc472fd4e88aa71d442e236e153f0b0))
* **api,gateway:** fix gateway health check + inline app creation (CAB-1907) ([#1963](https://github.com/stoa-platform/stoa/issues/1963)) ([cdc15b5](https://github.com/stoa-platform/stoa/commit/cdc15b510a88b3e619d1d4cbe7bcf030ab3ba033))
* **api:** support KEYCLOAK_ADMIN_PASSWORD env var fallback ([#1444](https://github.com/stoa-platform/stoa/issues/1444)) ([add2c97](https://github.com/stoa-platform/stoa/commit/add2c974313f43130daef0c3424388af69989ee5))
* **arena:** add gateway pre-check and cooldown between runs ([#1597](https://github.com/stoa-platform/stoa/issues/1597)) ([e5df1c4](https://github.com/stoa-platform/stoa/commit/e5df1c47f1502d5bd9669584ffbd6c7f887bd8a9))
* **auth:** add production redirect URIs to opensearch-dashboards OIDC client ([#1684](https://github.com/stoa-platform/stoa/issues/1684)) ([5f59fee](https://github.com/stoa-platform/stoa/commit/5f59fee8b6512dc7808d34d336ca7b3f1f5056dd))
* **ci:** break L3 dispatch loop — dedup + merged PR check ([#1512](https://github.com/stoa-platform/stoa/issues/1512)) ([a206d5d](https://github.com/stoa-platform/stoa/commit/a206d5da96a1b08e93deedccfbe154124fd7c114))
* **ci:** decouple Docker build/deploy from CI on main push ([#1511](https://github.com/stoa-platform/stoa/issues/1511)) ([57cedad](https://github.com/stoa-platform/stoa/commit/57cedadb51bcb21feba21fe04fd1906acbcbbe6d))
* **ci:** fix Arena L0/L2 failures and add serverless GHA benchmark ([#1950](https://github.com/stoa-platform/stoa/issues/1950)) ([0cc0548](https://github.com/stoa-platform/stoa/commit/0cc0548c24521979236471acb6cd189c8ca4c479))
* **ci:** gate docker/deploy jobs on CI success ([#1629](https://github.com/stoa-platform/stoa/issues/1629)) ([3f579ff](https://github.com/stoa-platform/stoa/commit/3f579ff633f7ae872e586b493c57da6d227a46a8))
* **ci:** promote CUJ-02 and CUJ-05 to demo blockers ([#1592](https://github.com/stoa-platform/stoa/issues/1592)) ([8160f86](https://github.com/stoa-platform/stoa/commit/8160f86965171e0ec9441f4ccb628a5f777f31a8))
* **ci:** report actual CI result in reusable workflows ([#1623](https://github.com/stoa-platform/stoa/issues/1623)) ([d65897e](https://github.com/stoa-platform/stoa/commit/d65897e036e8533ccebdb5716d9a09054208b385))
* **gateway:** add deployment_mode span attribute for Tempo service graph (CAB-1842) ([#1811](https://github.com/stoa-platform/stoa/issues/1811)) ([c2fd6db](https://github.com/stoa-platform/stoa/commit/c2fd6db1f6f3ad726e54460b9c7ca67fd758c2c3))
* **gateway:** audit remediations — SSE panic, RwLock poisoning, mode accessors ([#1633](https://github.com/stoa-platform/stoa/issues/1633)) ([d69580a](https://github.com/stoa-platform/stoa/commit/d69580a63d3985bb6bc2f682b0c4b17ebbfba7ee))
* **gateway:** diagnose OTel init failure with eprintln (CAB-1866) ([#1819](https://github.com/stoa-platform/stoa/issues/1819)) ([c593f54](https://github.com/stoa-platform/stoa/commit/c593f544919f233a15a3cec3f4d076d6b6eef534))
* **gateway:** stabilize flaky timestamp test ([#1790](https://github.com/stoa-platform/stoa/issues/1790)) ([ed2c68c](https://github.com/stoa-platform/stoa/commit/ed2c68ce4e20db1dfcc247d689e178253210f78f))
* **gateway:** use advertise URL for registration (CAB-1895) ([#1946](https://github.com/stoa-platform/stoa/issues/1946)) ([7f05e99](https://github.com/stoa-platform/stoa/commit/7f05e99933bff841d8bcfff27a4bb11f9649ad56))
* **gateway:** use internal Keycloak URL for OIDC token endpoint (CAB-1690) ([#1492](https://github.com/stoa-platform/stoa/issues/1492)) ([7781e7a](https://github.com/stoa-platform/stoa/commit/7781e7a7848be9da0b3fe717e0e0d22dbe365873))
* **gateway:** use keycloak_internal_url for OAuth proxy endpoints ([#1814](https://github.com/stoa-platform/stoa/issues/1814)) ([6151440](https://github.com/stoa-platform/stoa/commit/6151440f0d45b12f8b86694521365df438425d8e))
* **gateway:** use stable instance name for CP registration ([#1652](https://github.com/stoa-platform/stoa/issues/1652)) ([01ef203](https://github.com/stoa-platform/stoa/commit/01ef20312f288dd3e1e75ce702cbf831de434d34))
* **gateway:** wire stoa.deployment_mode to OTel Resource (CAB-1842) ([#1805](https://github.com/stoa-platform/stoa/issues/1805)) ([b4fcf3f](https://github.com/stoa-platform/stoa/commit/b4fcf3fc3cb2d367b90d398ea91e6e74a5aea7e7))
* **security:** persist opensearch security config + dashboard in git (CAB-1866) ([#1863](https://github.com/stoa-platform/stoa/issues/1863)) ([78ad9de](https://github.com/stoa-platform/stoa/commit/78ad9de2b19b144a28dacbdd087e7211298bb8aa))
* **security:** resolve 31 CodeQL and Trivy scan alerts ([#1565](https://github.com/stoa-platform/stoa/issues/1565)) ([fee5e7b](https://github.com/stoa-platform/stoa/commit/fee5e7b7fb0c550de18ad7f995ab392633fcd46c))
* **security:** resolve 7 CodeQL code scanning alerts ([#1749](https://github.com/stoa-platform/stoa/issues/1749)) ([ac9e39b](https://github.com/stoa-platform/stoa/commit/ac9e39b0d21d7eb6131e745ca27f5a6d36a845fc))
* **ui,gateway:** fix Call Flow queries + async span instrument (CAB-1866) ([#1844](https://github.com/stoa-platform/stoa/issues/1844)) ([6568f41](https://github.com/stoa-platform/stoa/commit/6568f41c1931710e63714e0c0d6bc5448f8233f4))
* **ui:** correct gateway instances API endpoint path ([#1533](https://github.com/stoa-platform/stoa/issues/1533)) ([1169783](https://github.com/stoa-platform/stoa/commit/11697832a8df442811e63571e479e7fbf5c674e8))
* **ui:** remove env guards from cross-env pages (CAB-1731) ([#1518](https://github.com/stoa-platform/stoa/issues/1518)) ([16c2dba](https://github.com/stoa-platform/stoa/commit/16c2dba9fedb360f01051f8c134f9c863c307aba))
* **ui:** resolve stoa-gateway text ambiguity in OperationsDashboard test ([#1634](https://github.com/stoa-platform/stoa/issues/1634)) ([4884664](https://github.com/stoa-platform/stoa/commit/4884664104d1a1751dc3bcd33f5798d83c186b04))


### Performance

* **gateway:** short-circuit proxy hot path (CAB-1893) ([#1924](https://github.com/stoa-platform/stoa/issues/1924)) ([b9dc6ff](https://github.com/stoa-platform/stoa/commit/b9dc6ffca512a58f23f36407dae3aea8f97fe7bc))
