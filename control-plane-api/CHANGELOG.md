# Changelog

## [1.30.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.30.0...control-plane-api-v1.30.1) (2027-01-02)


### Bug Fixes

* **monitoring:** preserve empty route searches and verify live tenant traffic ([7560fa6](https://github.com/stoa-platform/stoa/commit/7560fa6fd165ea356a446755f403833f3b8ebe3a))

## [1.30.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.29.0...control-plane-api-v1.30.0) (2027-01-01)


### Features

* **gateway:** enforce RFC 9396 authorization_details on MCP tools ([2aa1cb1](https://github.com/stoa-platform/stoa/commit/2aa1cb1cddfbfacb991966170a18f950822ed933))
* **gateway:** enforce RFC 9396 authorization_details on MCP tools ([fab673c](https://github.com/stoa-platform/stoa/commit/fab673cf71cd5214320c1c41cd1bf6bdd29f2f3b))
* **gateway:** enforce RFC 9470 step-up auth on MCP tools ([515fdee](https://github.com/stoa-platform/stoa/commit/515fdee8c070f6c2d376b4016b5e973bacddfe01))
* **gateway:** enforce RFC 9470 step-up auth on MCP tools ([5a8560b](https://github.com/stoa-platform/stoa/commit/5a8560bb73644c107aed9b495b60a4efaef28f32))


### Bug Fixes

* **connect:** remove undeployed APIs from webMethods ([3e20954](https://github.com/stoa-platform/stoa/commit/3e209541f3c68d84958af6f87e8b79cb5c4dcf19))

## [1.29.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.28.0...control-plane-api-v1.29.0) (2026-12-31)


### Features

* **api:** define the versioned subscription snapshot (CAB-3348) ([eb286c1](https://github.com/stoa-platform/stoa/commit/eb286c10a7015b0ea3b41db8a5a2d2fc0eb9b2cb))
* **api:** define the versioned subscription snapshot (CAB-3348) ([adb863e](https://github.com/stoa-platform/stoa/commit/adb863ed6cf6e38a945225d2560e34a05f1e4919))
* **api:** produce a gateway's subscription snapshot (CAB-3348) ([ba8c5a1](https://github.com/stoa-platform/stoa/commit/ba8c5a1cc10c881c3b55fa6dbfe04a2a0c074674))
* **api:** produce a gateway's subscription snapshot (CAB-3348) ([10ccc4c](https://github.com/stoa-platform/stoa/commit/10ccc4c41fa49736b3cbee9c100f4e3757f1f701))
* **api:** report a subscription whose plan no longer exists (CAB-3348) ([b6ede58](https://github.com/stoa-platform/stoa/commit/b6ede583ce1cfc6accac315aae52d1610a5e2294))
* **api:** serve the subscription snapshot to its gateway (CAB-3348) ([78fced4](https://github.com/stoa-platform/stoa/commit/78fced4fe818956b54f70503e3b1134bf5299ef9))
* **api:** serve the subscription snapshot to its gateway (CAB-3348) ([78db268](https://github.com/stoa-platform/stoa/commit/78db268ba1c342502dd665bc15144d2aeeb904cd))


### Bug Fixes

* **api:** accept the catalog UUID when validating an OAuth subscription ([bc1a4ee](https://github.com/stoa-platform/stoa/commit/bc1a4eec879591c66191e70c18120ff0e5f6781a))
* **api:** accept the catalog UUID when validating an OAuth subscription ([3676ce2](https://github.com/stoa-platform/stoa/commit/3676ce20bddbde5d667d8fd184f024d96cf26fc3))
* **api:** audit cross-tenant snapshot work as the platform's ([2a164eb](https://github.com/stoa-platform/stoa/commit/2a164ebe629823737dc1adb20d3ab42b690ac34a))
* **api:** bind each application to its provisioning gateway ([677130a](https://github.com/stoa-platform/stoa/commit/677130a044b00b36d7c5dc2b43418a27b8f8cee8))
* **api:** bound the list of masked fields in a snapshot ([df40732](https://github.com/stoa-platform/stoa/commit/df40732c4d8fc4dda9841c8fb5ae107631f1af0e))
* **api:** bound the masking of nested forms ([80edf0a](https://github.com/stoa-platform/stoa/commit/80edf0a942c04b4c69f9a62611b1d7bb4ae41f41))
* **api:** check the owner first and validate tools in both syncs ([d0424b9](https://github.com/stoa-platform/stoa/commit/d0424b9ff9737a1ec52493518917c7362dc8adb7))
* **api:** declare gateway log fields at installation (CAB-3324) ([da7603c](https://github.com/stoa-platform/stoa/commit/da7603cae771e1cf0d851be6cf838475041ecbbe))
* **api:** declare gateway log identifiers before writing (CAB-3324) ([094a206](https://github.com/stoa-platform/stoa/commit/094a206d27113f5bdab12361e40aa70512e25151))
* **api:** decouple the contract from package releases (CAB-3362) ([891ee01](https://github.com/stoa-platform/stoa/commit/891ee011b5ad85961bbd8ddc893cdad4675b6394))
* **api:** derive the docs download from the public contract (CAB-3362) ([bad948d](https://github.com/stoa-platform/stoa/commit/bad948dfad79daa80252dcd99c32b546d95cd2f6))
* **api:** derive the docs download from the public contract (CAB-3362) ([d525e09](https://github.com/stoa-platform/stoa/commit/d525e09d97c05066afd348949a853cd046f54acc))
* **api:** do not overwrite unseen contract changes (CAB-3346) ([6fa5097](https://github.com/stoa-platform/stoa/commit/6fa50972bf1182b50fa27155eba78f2631cc1b7f))
* **api:** do not overwrite unseen contract changes (CAB-3346) ([a521b5f](https://github.com/stoa-platform/stoa/commit/a521b5f78c3930b64c40fa518d67608428ad333f))
* **api:** drain telemetry batches within a shutdown deadline ([4ef80f8](https://github.com/stoa-platform/stoa/commit/4ef80f852a5ab0e294c45a3d46b8a5c6d80cd213))
* **api:** drain telemetry batches within a shutdown deadline ([4add095](https://github.com/stoa-platform/stoa/commit/4add0955dd9ae6a84f4ba9d2482003e475decac8))
* **api:** file error snapshots under the signed-in user's tenant ([0094a4f](https://github.com/stoa-platform/stoa/commit/0094a4f3b3aa89c3c1254513086a15866c838359))
* **api:** file error snapshots under the signed-in user's tenant ([df76a77](https://github.com/stoa-platform/stoa/commit/df76a77096d3e24468eb40263bbc0ae8e655a20b))
* **api:** isolate public openapi regeneration and drift tests (CAB-3362) ([83fdfe1](https://github.com/stoa-platform/stoa/commit/83fdfe106f1740454a0db7a80ecfef87b37ba4cd))
* **api:** isolate public openapi regeneration and drift tests (CAB-3362) ([4e4b2e8](https://github.com/stoa-platform/stoa/commit/4e4b2e8a6b457534d825443f7aa985ba7be377b9))
* **api:** keep a contract changed by someone else (CAB-3346) ([77ce5a0](https://github.com/stoa-platform/stoa/commit/77ce5a0956a91621d85179e8b873701dca5d377d))
* **api:** keep gateway log entries that hold a very long value (CAB-3324) ([111fcf4](https://github.com/stoa-platform/stoa/commit/111fcf468e3e466d723dd78119c5377158df178d))
* **api:** keep only route, status and duration of private exchanges ([1681369](https://github.com/stoa-platform/stoa/commit/16813698888943e832d96003c096bf1e59e2f244))
* **api:** keep platform details out of tenant snapshots ([371d65d](https://github.com/stoa-platform/stoa/commit/371d65d4920cb8313500657ee4057061835b2066))
* **api:** keep raw MCP tool names out of sync errors ([7441670](https://github.com/stoa-platform/stoa/commit/7441670c53d65c35f48d221666ed2c4513128ca9))
* **api:** keep telemetry entries without a tenant unreadable (CAB-3324) ([0499ac3](https://github.com/stoa-platform/stoa/commit/0499ac31c55ec84fe0526f63b65aa2e9247aa571))
* **api:** keep telemetry index names under control (CAB-3324) ([215b0d5](https://github.com/stoa-platform/stoa/commit/215b0d5d888d5fd2e03f7a47997ba8bc856804ff))
* **api:** keep telemetry index names under control (CAB-3324) ([dd942e3](https://github.com/stoa-platform/stoa/commit/dd942e34bdd20ea2a91218b7074226e7a55e29e9))
* **api:** keep the event loop free while Vault does not answer ([cea5cea](https://github.com/stoa-platform/stoa/commit/cea5ceafceea18224bab04df00b91060f1da0987))
* **api:** keep the event loop free while Vault does not answer ([7dcf1c6](https://github.com/stoa-platform/stoa/commit/7dcf1c6e6891f48fd0f3319f802f8d431b6b3c94))
* **api:** keep the gateway contract when a binding is enabled ([d1ccb29](https://github.com/stoa-platform/stoa/commit/d1ccb296008d4d1e3b07c2490c527de4d745a9d7))
* **api:** keep the gateway contract when a binding is enabled ([48a15f2](https://github.com/stoa-platform/stoa/commit/48a15f2dcf9ceb86873b400444bf11a63809b41a))
* **api:** keep the owner of a synced mcp server ([f9fca1e](https://github.com/stoa-platform/stoa/commit/f9fca1ebda9bf4d6ecc4630f52b1dba5402fc009))
* **api:** keep the owner of a synced mcp server ([8063713](https://github.com/stoa-platform/stoa/commit/80637133f0c570f7f0fbe267db20bcce77de422c))
* **api:** keep unusual gateway log values out of tenant names (CAB-3324) ([7e37620](https://github.com/stoa-platform/stoa/commit/7e3762099296825221aeb957219eaaae1b07a4d9))
* **api:** leave out only the inconsistent subscription (CAB-3348) ([605417b](https://github.com/stoa-platform/stoa/commit/605417bbf9076606b2a5926a26150e94fbc3cdce))
* **api:** leave private contents out of error snapshots ([581752c](https://github.com/stoa-platform/stoa/commit/581752c04e7668eedfb9e436545ae3d4f8f91d70))
* **api:** let only a tenant change its own snapshots ([1fcbdcc](https://github.com/stoa-platform/stoa/commit/1fcbdcc8be4f6e313320b9ec26155b3657f4e599))
* **api:** load sample data only when asked (CAB-3319) ([7a876c1](https://github.com/stoa-platform/stoa/commit/7a876c1f454dde7449bbfe2c8b177586f644250e))
* **api:** load sample data only when asked (CAB-3319) ([9005ffa](https://github.com/stoa-platform/stoa/commit/9005ffaf59df3dc886eefd652d53992faf28ee87))
* **api:** mark the downloaded client secret as a placeholder (CAB-3362) ([d11540a](https://github.com/stoa-platform/stoa/commit/d11540adfed0ec7abf5413b327b0e2fdd853242e))
* **api:** mark the snapshots whose contents were withheld ([59a80c7](https://github.com/stoa-platform/stoa/commit/59a80c77e6fe55010f005fa64513886e0efe0b61))
* **api:** mask every key in error snapshots and keep admin work apart ([2136267](https://github.com/stoa-platform/stoa/commit/2136267801c845dbc8d22e47caf3f388d84de2d2))
* **api:** mask snapshot forms field by field and keep counters readable ([c4df5ad](https://github.com/stoa-platform/stoa/commit/c4df5ada8e1cd454be34b243fbf6380e4b398afc))
* **api:** mask snapshot forms in place ([c4c3354](https://github.com/stoa-platform/stoa/commit/c4c3354542fac4a44a0a1d15ac61804873fc32f6))
* **api:** mask snapshot text in linear time ([12db81b](https://github.com/stoa-platform/stoa/commit/12db81bbdd1dfc41c01088cac18bf32075d4971a))
* **api:** merge explicit placeholder into the download (CAB-3362) ([8dfc3ce](https://github.com/stoa-platform/stoa/commit/8dfc3cef3c3c18463c12eb142909c40d84874390))
* **api:** merge release-safe generation into docs export (CAB-3362) ([43deb34](https://github.com/stoa-platform/stoa/commit/43deb34913c0446354a01a45abf9e419afc815aa))
* **api:** merge remaining placeholder fixes into download (CAB-3362) ([5f4e427](https://github.com/stoa-platform/stoa/commit/5f4e427f7aff2dda8efd2be883b6f42b71a7f7c1))
* **api:** merge updated schema examples into the download (CAB-3362) ([e5fb0d3](https://github.com/stoa-platform/stoa/commit/e5fb0d34788e7a9217b7196e42cf52341acdc1bf))
* **api:** name the deleted contract in the answer ([624e4a5](https://github.com/stoa-platform/stoa/commit/624e4a5a9aebaabe6c322efc1338334afd48a02b))
* **api:** prevent legacy deployment retries from bypassing teardown ([0a14281](https://github.com/stoa-platform/stoa/commit/0a142810dbc5ccea4f42b09ff28b6c9ebc53f822))
* **api:** promote from the gateway that serves the API (CAB-3319) ([bae86f8](https://github.com/stoa-platform/stoa/commit/bae86f82b0c7937b7df811452a5768646e6a72a6))
* **api:** promote from the gateway that serves the API (CAB-3319) ([3e9aa50](https://github.com/stoa-platform/stoa/commit/3e9aa503ab4106e6857cfd62e3c3097fa070b522))
* **api:** recognise secrets by name and keep snapshot contents for admins ([21f1409](https://github.com/stoa-platform/stoa/commit/21f14096c17263df1c93c8365f3c36decb9aec90))
* **api:** reconcile late gateway pushes with removal (PR [#4609](https://github.com/stoa-platform/stoa/issues/4609)) ([efb12c9](https://github.com/stoa-platform/stoa/commit/efb12c9b31fb7acf56614994a0ea79a9b295a939))
* **api:** record the status the caller really received ([003ae13](https://github.com/stoa-platform/stoa/commit/003ae137ab5abe7d2fad005ef49f158f3a50622f))
* **api:** refuse search callers before opening the backend ([fd5e8aa](https://github.com/stoa-platform/stoa/commit/fd5e8aa30d0e22006357da00ba5e39c73d676733))
* **api:** refuse to replay a snapshot recorded without its contents ([aa16753](https://github.com/stoa-platform/stoa/commit/aa167538ef0722056d5a10451031c9c4e1d5e10c))
* **api:** reject ambiguous subscription route IDs ([#4585](https://github.com/stoa-platform/stoa/issues/4585)) ([cd5cccc](https://github.com/stoa-platform/stoa/commit/cd5ccccd98ed1b4d95b48bfe16ab225385037ab6))
* **api:** reject unsupported route removal and require transactional SSE ([b91635e](https://github.com/stoa-platform/stoa/commit/b91635ed501efc043c50262329e9627fc1c5a7dd))
* **api:** remove the routes and subscriptions of a deleted API ([600f3ec](https://github.com/stoa-platform/stoa/commit/600f3eca4b71e26858abd99dad44462882a38063))
* **api:** remove the routes and subscriptions of a deleted API ([a047989](https://github.com/stoa-platform/stoa/commit/a0479895453f9107ec955587a5ef9448b273b7aa))
* **api:** report every refused mcp declaration ([a923f13](https://github.com/stoa-platform/stoa/commit/a923f13d053f0af1b8292ad5545332f74e4c6309))
* **api:** report where a deleted contract is still served ([db1bf73](https://github.com/stoa-platform/stoa/commit/db1bf739c185e9f4f664e89b8e6a160adb440a5c))
* **api:** report where a deleted contract is still served ([7fd2a21](https://github.com/stoa-platform/stoa/commit/7fd2a21bc03b74f33190ebde6704623f4e36c2c2))
* **api:** require a signed-in user on the tool search ([f38c06b](https://github.com/stoa-platform/stoa/commit/f38c06bce51498ab59cbb9da7de6e4bef0f0c3d4))
* **api:** require a signed-in user on the tool search ([b10eae8](https://github.com/stoa-platform/stoa/commit/b10eae81062cb4d715524578ad90b1a0f1e8d15e))
* **api:** respect tenant visibility before contract dispatch ([#4578](https://github.com/stoa-platform/stoa/issues/4578)) ([879ebaf](https://github.com/stoa-platform/stoa/commit/879ebaf8e11e0371188296c7b8202e9ca100bab9))
* **api:** sanitize token examples and defer route docs to lint (CAB-3362) ([a39ce09](https://github.com/stoa-platform/stoa/commit/a39ce092a2216b20270d986186956ed9620ec7a9))
* **api:** scope and verify the docs download on every change (CAB-3362) ([622c5fe](https://github.com/stoa-platform/stoa/commit/622c5feb0db26db9ff9f0400e0b2c75f2ef2018d))
* **api:** serialize subscription writes with catalog deletion ([c1e850c](https://github.com/stoa-platform/stoa/commit/c1e850c5ee712748b4e35afd5026b65d589ac61d))
* **api:** store telemetry identifiers as text (CAB-3324) ([323058a](https://github.com/stoa-platform/stoa/commit/323058a2b26b92712ad4f7ab45ae614b3ec5160a))
* **api:** update synced tools in place and report a refused name ([823f10e](https://github.com/stoa-platform/stoa/commit/823f10ee8514e5266a5fe75c5ea51551731c2829))
* **api:** use explicit placeholders in public schema examples (CAB-3362) ([76e62e5](https://github.com/stoa-platform/stoa/commit/76e62e518103da78ec8f53727ef5a9bf1c897870))
* **api:** use the documented api key placeholder (CAB-3362) ([897d391](https://github.com/stoa-platform/stoa/commit/897d391d01fc86c145b71e42ce362c37ba7bfbb5))
* **api:** validate download scope before writing contracts (CAB-3362) ([a91724d](https://github.com/stoa-platform/stoa/commit/a91724ddcb0bd1f176d147879e28e73a01cd4e55))
* **api:** validate explicit gateway visibility and sync (CAB-3319) ([54d879c](https://github.com/stoa-platform/stoa/commit/54d879c06d19e6d5167a429bb20736974b0dd111))
* **api:** validate explicit gateway visibility and sync (CAB-3319) ([efe8894](https://github.com/stoa-platform/stoa/commit/efe889412ff7c555ce069b5e2c90a6184f7c6471))
* **api:** validate synced tools before writing anything ([bf9a334](https://github.com/stoa-platform/stoa/commit/bf9a3343d63abbe158cfb9906f738c50e366053a))

## [1.28.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.27.1...control-plane-api-v1.28.0) (2026-12-31)


### Features

* **api:** define the versioned subscription snapshot (CAB-3348) ([eb286c1](https://github.com/stoa-platform/stoa/commit/eb286c10a7015b0ea3b41db8a5a2d2fc0eb9b2cb))
* **api:** define the versioned subscription snapshot (CAB-3348) ([adb863e](https://github.com/stoa-platform/stoa/commit/adb863ed6cf6e38a945225d2560e34a05f1e4919))
* **api:** produce a gateway's subscription snapshot (CAB-3348) ([ba8c5a1](https://github.com/stoa-platform/stoa/commit/ba8c5a1cc10c881c3b55fa6dbfe04a2a0c074674))
* **api:** produce a gateway's subscription snapshot (CAB-3348) ([10ccc4c](https://github.com/stoa-platform/stoa/commit/10ccc4c41fa49736b3cbee9c100f4e3757f1f701))
* **api:** report a subscription whose plan no longer exists (CAB-3348) ([b6ede58](https://github.com/stoa-platform/stoa/commit/b6ede583ce1cfc6accac315aae52d1610a5e2294))
* **api:** serve the subscription snapshot to its gateway (CAB-3348) ([78fced4](https://github.com/stoa-platform/stoa/commit/78fced4fe818956b54f70503e3b1134bf5299ef9))
* **api:** serve the subscription snapshot to its gateway (CAB-3348) ([78db268](https://github.com/stoa-platform/stoa/commit/78db268ba1c342502dd665bc15144d2aeeb904cd))


### Bug Fixes

* **api:** accept the catalog UUID when validating an OAuth subscription ([bc1a4ee](https://github.com/stoa-platform/stoa/commit/bc1a4eec879591c66191e70c18120ff0e5f6781a))
* **api:** accept the catalog UUID when validating an OAuth subscription ([3676ce2](https://github.com/stoa-platform/stoa/commit/3676ce20bddbde5d667d8fd184f024d96cf26fc3))
* **api:** audit cross-tenant snapshot work as the platform's ([2a164eb](https://github.com/stoa-platform/stoa/commit/2a164ebe629823737dc1adb20d3ab42b690ac34a))
* **api:** bind each application to its provisioning gateway ([677130a](https://github.com/stoa-platform/stoa/commit/677130a044b00b36d7c5dc2b43418a27b8f8cee8))
* **api:** bound the list of masked fields in a snapshot ([df40732](https://github.com/stoa-platform/stoa/commit/df40732c4d8fc4dda9841c8fb5ae107631f1af0e))
* **api:** bound the masking of nested forms ([80edf0a](https://github.com/stoa-platform/stoa/commit/80edf0a942c04b4c69f9a62611b1d7bb4ae41f41))
* **api:** declare gateway log fields at installation (CAB-3324) ([da7603c](https://github.com/stoa-platform/stoa/commit/da7603cae771e1cf0d851be6cf838475041ecbbe))
* **api:** declare gateway log identifiers before writing (CAB-3324) ([094a206](https://github.com/stoa-platform/stoa/commit/094a206d27113f5bdab12361e40aa70512e25151))
* **api:** decouple the contract from package releases (CAB-3362) ([891ee01](https://github.com/stoa-platform/stoa/commit/891ee011b5ad85961bbd8ddc893cdad4675b6394))
* **api:** derive the docs download from the public contract (CAB-3362) ([bad948d](https://github.com/stoa-platform/stoa/commit/bad948dfad79daa80252dcd99c32b546d95cd2f6))
* **api:** derive the docs download from the public contract (CAB-3362) ([d525e09](https://github.com/stoa-platform/stoa/commit/d525e09d97c05066afd348949a853cd046f54acc))
* **api:** do not overwrite unseen contract changes (CAB-3346) ([6fa5097](https://github.com/stoa-platform/stoa/commit/6fa50972bf1182b50fa27155eba78f2631cc1b7f))
* **api:** do not overwrite unseen contract changes (CAB-3346) ([a521b5f](https://github.com/stoa-platform/stoa/commit/a521b5f78c3930b64c40fa518d67608428ad333f))
* **api:** drain telemetry batches within a shutdown deadline ([4ef80f8](https://github.com/stoa-platform/stoa/commit/4ef80f852a5ab0e294c45a3d46b8a5c6d80cd213))
* **api:** drain telemetry batches within a shutdown deadline ([4add095](https://github.com/stoa-platform/stoa/commit/4add0955dd9ae6a84f4ba9d2482003e475decac8))
* **api:** file error snapshots under the signed-in user's tenant ([0094a4f](https://github.com/stoa-platform/stoa/commit/0094a4f3b3aa89c3c1254513086a15866c838359))
* **api:** file error snapshots under the signed-in user's tenant ([df76a77](https://github.com/stoa-platform/stoa/commit/df76a77096d3e24468eb40263bbc0ae8e655a20b))
* **api:** isolate public openapi regeneration and drift tests (CAB-3362) ([83fdfe1](https://github.com/stoa-platform/stoa/commit/83fdfe106f1740454a0db7a80ecfef87b37ba4cd))
* **api:** isolate public openapi regeneration and drift tests (CAB-3362) ([4e4b2e8](https://github.com/stoa-platform/stoa/commit/4e4b2e8a6b457534d825443f7aa985ba7be377b9))
* **api:** keep a contract changed by someone else (CAB-3346) ([77ce5a0](https://github.com/stoa-platform/stoa/commit/77ce5a0956a91621d85179e8b873701dca5d377d))
* **api:** keep gateway log entries that hold a very long value (CAB-3324) ([111fcf4](https://github.com/stoa-platform/stoa/commit/111fcf468e3e466d723dd78119c5377158df178d))
* **api:** keep only route, status and duration of private exchanges ([1681369](https://github.com/stoa-platform/stoa/commit/16813698888943e832d96003c096bf1e59e2f244))
* **api:** keep platform details out of tenant snapshots ([371d65d](https://github.com/stoa-platform/stoa/commit/371d65d4920cb8313500657ee4057061835b2066))
* **api:** keep telemetry entries without a tenant unreadable (CAB-3324) ([0499ac3](https://github.com/stoa-platform/stoa/commit/0499ac31c55ec84fe0526f63b65aa2e9247aa571))
* **api:** keep telemetry index names under control (CAB-3324) ([215b0d5](https://github.com/stoa-platform/stoa/commit/215b0d5d888d5fd2e03f7a47997ba8bc856804ff))
* **api:** keep telemetry index names under control (CAB-3324) ([dd942e3](https://github.com/stoa-platform/stoa/commit/dd942e34bdd20ea2a91218b7074226e7a55e29e9))
* **api:** keep the event loop free while Vault does not answer ([cea5cea](https://github.com/stoa-platform/stoa/commit/cea5ceafceea18224bab04df00b91060f1da0987))
* **api:** keep the event loop free while Vault does not answer ([7dcf1c6](https://github.com/stoa-platform/stoa/commit/7dcf1c6e6891f48fd0f3319f802f8d431b6b3c94))
* **api:** keep unusual gateway log values out of tenant names (CAB-3324) ([7e37620](https://github.com/stoa-platform/stoa/commit/7e3762099296825221aeb957219eaaae1b07a4d9))
* **api:** leave out only the inconsistent subscription (CAB-3348) ([605417b](https://github.com/stoa-platform/stoa/commit/605417bbf9076606b2a5926a26150e94fbc3cdce))
* **api:** leave private contents out of error snapshots ([581752c](https://github.com/stoa-platform/stoa/commit/581752c04e7668eedfb9e436545ae3d4f8f91d70))
* **api:** let only a tenant change its own snapshots ([1fcbdcc](https://github.com/stoa-platform/stoa/commit/1fcbdcc8be4f6e313320b9ec26155b3657f4e599))
* **api:** load sample data only when asked (CAB-3319) ([7a876c1](https://github.com/stoa-platform/stoa/commit/7a876c1f454dde7449bbfe2c8b177586f644250e))
* **api:** load sample data only when asked (CAB-3319) ([9005ffa](https://github.com/stoa-platform/stoa/commit/9005ffaf59df3dc886eefd652d53992faf28ee87))
* **api:** mark the downloaded client secret as a placeholder (CAB-3362) ([d11540a](https://github.com/stoa-platform/stoa/commit/d11540adfed0ec7abf5413b327b0e2fdd853242e))
* **api:** mark the snapshots whose contents were withheld ([59a80c7](https://github.com/stoa-platform/stoa/commit/59a80c77e6fe55010f005fa64513886e0efe0b61))
* **api:** mask every key in error snapshots and keep admin work apart ([2136267](https://github.com/stoa-platform/stoa/commit/2136267801c845dbc8d22e47caf3f388d84de2d2))
* **api:** mask snapshot forms field by field and keep counters readable ([c4df5ad](https://github.com/stoa-platform/stoa/commit/c4df5ada8e1cd454be34b243fbf6380e4b398afc))
* **api:** mask snapshot forms in place ([c4c3354](https://github.com/stoa-platform/stoa/commit/c4c3354542fac4a44a0a1d15ac61804873fc32f6))
* **api:** mask snapshot text in linear time ([12db81b](https://github.com/stoa-platform/stoa/commit/12db81bbdd1dfc41c01088cac18bf32075d4971a))
* **api:** merge explicit placeholder into the download (CAB-3362) ([8dfc3ce](https://github.com/stoa-platform/stoa/commit/8dfc3cef3c3c18463c12eb142909c40d84874390))
* **api:** merge release-safe generation into docs export (CAB-3362) ([43deb34](https://github.com/stoa-platform/stoa/commit/43deb34913c0446354a01a45abf9e419afc815aa))
* **api:** merge remaining placeholder fixes into download (CAB-3362) ([5f4e427](https://github.com/stoa-platform/stoa/commit/5f4e427f7aff2dda8efd2be883b6f42b71a7f7c1))
* **api:** merge updated schema examples into the download (CAB-3362) ([e5fb0d3](https://github.com/stoa-platform/stoa/commit/e5fb0d34788e7a9217b7196e42cf52341acdc1bf))
* **api:** name the deleted contract in the answer ([624e4a5](https://github.com/stoa-platform/stoa/commit/624e4a5a9aebaabe6c322efc1338334afd48a02b))
* **api:** prevent legacy deployment retries from bypassing teardown ([0a14281](https://github.com/stoa-platform/stoa/commit/0a142810dbc5ccea4f42b09ff28b6c9ebc53f822))
* **api:** promote from the gateway that serves the API (CAB-3319) ([bae86f8](https://github.com/stoa-platform/stoa/commit/bae86f82b0c7937b7df811452a5768646e6a72a6))
* **api:** promote from the gateway that serves the API (CAB-3319) ([3e9aa50](https://github.com/stoa-platform/stoa/commit/3e9aa503ab4106e6857cfd62e3c3097fa070b522))
* **api:** recognise secrets by name and keep snapshot contents for admins ([21f1409](https://github.com/stoa-platform/stoa/commit/21f14096c17263df1c93c8365f3c36decb9aec90))
* **api:** reconcile late gateway pushes with removal (PR [#4609](https://github.com/stoa-platform/stoa/issues/4609)) ([efb12c9](https://github.com/stoa-platform/stoa/commit/efb12c9b31fb7acf56614994a0ea79a9b295a939))
* **api:** record the status the caller really received ([003ae13](https://github.com/stoa-platform/stoa/commit/003ae137ab5abe7d2fad005ef49f158f3a50622f))
* **api:** refuse search callers before opening the backend ([fd5e8aa](https://github.com/stoa-platform/stoa/commit/fd5e8aa30d0e22006357da00ba5e39c73d676733))
* **api:** refuse to replay a snapshot recorded without its contents ([aa16753](https://github.com/stoa-platform/stoa/commit/aa167538ef0722056d5a10451031c9c4e1d5e10c))
* **api:** reject ambiguous subscription route IDs ([#4585](https://github.com/stoa-platform/stoa/issues/4585)) ([cd5cccc](https://github.com/stoa-platform/stoa/commit/cd5ccccd98ed1b4d95b48bfe16ab225385037ab6))
* **api:** reject unsupported route removal and require transactional SSE ([b91635e](https://github.com/stoa-platform/stoa/commit/b91635ed501efc043c50262329e9627fc1c5a7dd))
* **api:** remove the routes and subscriptions of a deleted API ([600f3ec](https://github.com/stoa-platform/stoa/commit/600f3eca4b71e26858abd99dad44462882a38063))
* **api:** remove the routes and subscriptions of a deleted API ([a047989](https://github.com/stoa-platform/stoa/commit/a0479895453f9107ec955587a5ef9448b273b7aa))
* **api:** report where a deleted contract is still served ([db1bf73](https://github.com/stoa-platform/stoa/commit/db1bf739c185e9f4f664e89b8e6a160adb440a5c))
* **api:** report where a deleted contract is still served ([7fd2a21](https://github.com/stoa-platform/stoa/commit/7fd2a21bc03b74f33190ebde6704623f4e36c2c2))
* **api:** require a signed-in user on the tool search ([f38c06b](https://github.com/stoa-platform/stoa/commit/f38c06bce51498ab59cbb9da7de6e4bef0f0c3d4))
* **api:** require a signed-in user on the tool search ([b10eae8](https://github.com/stoa-platform/stoa/commit/b10eae81062cb4d715524578ad90b1a0f1e8d15e))
* **api:** sanitize token examples and defer route docs to lint (CAB-3362) ([a39ce09](https://github.com/stoa-platform/stoa/commit/a39ce092a2216b20270d986186956ed9620ec7a9))
* **api:** scope and verify the docs download on every change (CAB-3362) ([622c5fe](https://github.com/stoa-platform/stoa/commit/622c5feb0db26db9ff9f0400e0b2c75f2ef2018d))
* **api:** serialize subscription writes with catalog deletion ([c1e850c](https://github.com/stoa-platform/stoa/commit/c1e850c5ee712748b4e35afd5026b65d589ac61d))
* **api:** store telemetry identifiers as text (CAB-3324) ([323058a](https://github.com/stoa-platform/stoa/commit/323058a2b26b92712ad4f7ab45ae614b3ec5160a))
* **api:** use explicit placeholders in public schema examples (CAB-3362) ([76e62e5](https://github.com/stoa-platform/stoa/commit/76e62e518103da78ec8f53727ef5a9bf1c897870))
* **api:** use the documented api key placeholder (CAB-3362) ([897d391](https://github.com/stoa-platform/stoa/commit/897d391d01fc86c145b71e42ce362c37ba7bfbb5))
* **api:** validate download scope before writing contracts (CAB-3362) ([a91724d](https://github.com/stoa-platform/stoa/commit/a91724ddcb0bd1f176d147879e28e73a01cd4e55))
* **api:** validate explicit gateway visibility and sync (CAB-3319) ([54d879c](https://github.com/stoa-platform/stoa/commit/54d879c06d19e6d5167a429bb20736974b0dd111))
* **api:** validate explicit gateway visibility and sync (CAB-3319) ([efe8894](https://github.com/stoa-platform/stoa/commit/efe889412ff7c555ce069b5e2c90a6184f7c6471))

## [1.27.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.27.0...control-plane-api-v1.27.1) (2026-12-26)


### Bug Fixes

* **api:** accept only http and https urls for gateways and uac contracts ([018656d](https://github.com/stoa-platform/stoa/commit/018656d6fe8472a06ba0834cdb3871c7f2806e18))
* **api:** accept only http and https urls for gateways and uac contracts ([285c716](https://github.com/stoa-platform/stoa/commit/285c716ee469cf3a51b108c3e6291b930382e4e5))
* **api:** accept only http and https urls for webhooks and backends ([e135bce](https://github.com/stoa-platform/stoa/commit/e135bce96b4910071e7cb29184d123686eb1962d))
* **api:** accept only http and https urls for webhooks and backends ([39ef9f4](https://github.com/stoa-platform/stoa/commit/39ef9f4ee0b9bc0e014c652c77047499b856d9b5))
* **api:** leave out non-http documentation urls when syncing from git ([bcf8aa4](https://github.com/stoa-platform/stoa/commit/bcf8aa440c6a5f99e6bfa84317fbb4893dc5b9ea))
* **api:** leave out non-http documentation urls when syncing from git ([b9e4a11](https://github.com/stoa-platform/stoa/commit/b9e4a119dead776552ba88a13ce85d81b12efd77))

## [1.27.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.26.1...control-plane-api-v1.27.0) (2026-12-25)


### Features

* **api:** read operator header keys from their own setting ([456c038](https://github.com/stoa-platform/stoa/commit/456c03850d03313166cb155461a2ae9b89a71558))
* **api:** read operator header keys from their own setting ([d04ff35](https://github.com/stoa-platform/stoa/commit/d04ff35ec3d01095409ffd36acbd27961c4dba07))
* **api:** reject reserved MCP tool names in UAC contracts ([24bdca1](https://github.com/stoa-platform/stoa/commit/24bdca1284162992d218cbf859b1ab73cf748f64))
* **api:** reject reserved MCP tool names in UAC contracts ([62eeb7a](https://github.com/stoa-platform/stoa/commit/62eeb7a2ecf15c27cd2cf00f5df895d5bb1ca789))
* **api:** require the backend encryption key in production by default ([afb39c3](https://github.com/stoa-platform/stoa/commit/afb39c3d71986d491e61bb7d8024667774fe2877))
* **api:** require the backend encryption key in production by default ([83536ac](https://github.com/stoa-platform/stoa/commit/83536ac2bbc78bce56dae71e3259f63dd44e2912))
* **api:** require the internal audit hmac secret in production ([f873c8c](https://github.com/stoa-platform/stoa/commit/f873c8ce973e664f11ccaa33d758a82d3438bc0d))
* **api:** require the internal audit hmac secret in production ([24d0ce5](https://github.com/stoa-platform/stoa/commit/24d0ce5010c66282d314ca2b80158bbcc09b9f3a))


### Bug Fixes

* **api:** accept only http and https urls for contracts and mcp servers ([24d2ae7](https://github.com/stoa-platform/stoa/commit/24d2ae7171a0bfda18dabb09627ff9ca8790c805))
* **api:** accept only http and https urls for contracts and mcp servers ([1f3baad](https://github.com/stoa-platform/stoa/commit/1f3baad530409adcfe7aece7384e0720c535040e))
* **api:** align the MCP client and scan completion with tenant scope ([a978986](https://github.com/stoa-platform/stoa/commit/a97898688398f1ac9f8324c4b7a0b2a0cee728a4))
* **api:** align the MCP client and scans with tenant scope ([f73df91](https://github.com/stoa-platform/stoa/commit/f73df915b8d03bd45995c84572c6b3e9902131a6))
* **api:** align webhook reads with the caller role ([46712dd](https://github.com/stoa-platform/stoa/commit/46712dd44ba67ce8d4b9458bdeba264a43e37278))
* **api:** align webhook reads with the caller role ([a0418ce](https://github.com/stoa-platform/stoa/commit/a0418ce65363e105bc57cd875e73941c433eedab))
* **api:** apply the role matrix to tenant write routes ([9f906a7](https://github.com/stoa-platform/stoa/commit/9f906a78c7e9dc43e8f8e2ccecc824f000ee2364))
* **api:** apply the role matrix to tenant write routes ([9ae05eb](https://github.com/stoa-platform/stoa/commit/9ae05eb5ef2413ca82344a1eb57180b8b2f35715))
* **api:** bound list parameters and refuse malformed filters ([fde2863](https://github.com/stoa-platform/stoa/commit/fde2863dd0a26abe12cdba2d402db1868f5a6d36))
* **api:** bound list parameters and refuse malformed filters ([dfeca73](https://github.com/stoa-platform/stoa/commit/dfeca73d9739f0e3fdc3ae4a9e9d02cbadc84327))
* **api:** create no demo API or gateway with the none seed profile ([ecdfafb](https://github.com/stoa-platform/stoa/commit/ecdfafb3ddc593cf56171ef8fc935af4ab949b7a))
* **api:** create no demo API or gateway with the none seed profile ([5b8fbf3](https://github.com/stoa-platform/stoa/commit/5b8fbf36d9c1b9e669893397092127de6624f570))
* **api:** extend the outbound address check ([60400a7](https://github.com/stoa-platform/stoa/commit/60400a7c210f1fefeff4a21bfe0f2042639e6c71))
* **api:** fit request paths to the audit columns ([5a8c342](https://github.com/stoa-platform/stoa/commit/5a8c34207d38d9896d86a220de26fe556ce663e8))
* **api:** fit request paths to the audit columns ([41d6eba](https://github.com/stoa-platform/stoa/commit/41d6ebac8aad1f240f3204568e547b1f8d74e910))
* **api:** keep a Kong removal until its agent confirms it ([df43676](https://github.com/stoa-platform/stoa/commit/df436769dbbee2e13ba7f908c1c8ceba2352784c))
* **api:** keep a Kong removal until its agent confirms it ([f173bde](https://github.com/stoa-platform/stoa/commit/f173bde6c29e7f52bdf7fed0192f052a08708a0f))
* **api:** keep chat tools and MCP subscriptions in the tenant ([a062170](https://github.com/stoa-platform/stoa/commit/a0621704139bb9f8ff39b1cc63ee6669912bc73f))
* **api:** keep chat tools and MCP subscriptions in the tenant ([d1e26cc](https://github.com/stoa-platform/stoa/commit/d1e26cc78c2d2b64aca60b9fa4a715a84af7fab5))
* **api:** keep exception text and input out of error responses ([99320cf](https://github.com/stoa-platform/stoa/commit/99320cf47e3f1b6b3557c32081ef77421c45b39f))
* **api:** keep exception text and input out of error responses ([7a92cbf](https://github.com/stoa-platform/stoa/commit/7a92cbf67cb76ffaabff458a6e32190a7832df2e))
* **api:** keep lookups by id inside the tenant ([dc69638](https://github.com/stoa-platform/stoa/commit/dc696385ec10d58c137a782d315328689a4b8b28))
* **api:** keep lookups by id inside the tenant ([ee8b796](https://github.com/stoa-platform/stoa/commit/ee8b796be84b0c5bf4787ed0ace2ef639ab3cde7))
* **api:** keep malformed business samples unknown and log exception class only ([8b18e8c](https://github.com/stoa-platform/stoa/commit/8b18e8cd2127bccbaa810a853171ea7689318b8a))
* **api:** keep personal service accounts out of the applications ([3a0dc8d](https://github.com/stoa-platform/stoa/commit/3a0dc8d74d34ba7700c0f14181fd59de0a741e0f))
* **api:** keep prometheus and loki urls and queries out of logs ([b43ac03](https://github.com/stoa-platform/stoa/commit/b43ac03a3bc0c39c9d13de6985effc61ce7484b0))
* **api:** keep prometheus and loki urls and queries out of logs ([f1867f9](https://github.com/stoa-platform/stoa/commit/f1867f93ac450e993ad63682579e428c61819b32))
* **api:** keep the gateways in use when migration 079 is rolled back ([068cd37](https://github.com/stoa-platform/stoa/commit/068cd37e30f7c5900b2f7d7b5f90676822f8600e))
* **api:** keep the gateways in use when migration 079 is rolled back ([29c14cc](https://github.com/stoa-platform/stoa/commit/29c14ccc19e631738be6f4dbbfd0319d3794adfe))
* **api:** list only named tools from a vector in the top APIs ([c737b10](https://github.com/stoa-platform/stoa/commit/c737b1091bdf31f3b08f1819662e0f6fd6b7101b))
* **api:** match PromQL tokens in linear time ([515605d](https://github.com/stoa-platform/stoa/commit/515605dedbccb28b57f0a1f6c86b8e14dc4bed8e))
* **api:** normalize incoming correlation ids ([58b1e7f](https://github.com/stoa-platform/stoa/commit/58b1e7f7573b0a94460e9ee3575816699e87493f))
* **api:** normalize incoming correlation ids ([5e34180](https://github.com/stoa-platform/stoa/commit/5e34180abfbcb8998d328e1f7d122c60e5c41673))
* **api:** omit exception text from operations warning log ([2f2d7bb](https://github.com/stoa-platform/stoa/commit/2f2d7bb86488c1d3c6306a36446dbcbe0006b29d))
* **api:** read the webhook caller as a user and check the tenant ([d3fcd2a](https://github.com/stoa-platform/stoa/commit/d3fcd2a2ba8ed9f0f52e9b77672ff4e02c34d9f9))
* **api:** refuse a negative number of calls in the top APIs ([74845ce](https://github.com/stoa-platform/stoa/commit/74845ce0cc922b11ee6503d67f00757ef6cc2ddf))
* **api:** refuse the unusable answers of Prometheus and Loki ([ef32d8b](https://github.com/stoa-platform/stoa/commit/ef32d8bba29f74f63fdff0ec48981ded3e63bd33))
* **api:** refuse the unusable answers of Prometheus and Loki ([3cbc16e](https://github.com/stoa-platform/stoa/commit/3cbc16e5457937dbf3dded10aca35edfe550f1b1))
* **api:** refuse UAC endpoint paths without a leading slash ([99be376](https://github.com/stoa-platform/stoa/commit/99be376b7c349736bb43786423d7992803a2f9a3))
* **api:** refuse UAC endpoint paths without a leading slash ([2016b27](https://github.com/stoa-platform/stoa/commit/2016b272fc6075256dfb981b231f72e07fb7be5f))
* **api:** refuse unknown product roles on OAuth client registration ([06b5895](https://github.com/stoa-platform/stoa/commit/06b5895a4c913105ea9dd0e3c1c80d9065bf1996))
* **api:** refuse unknown product roles on OAuth client registration ([9c4c330](https://github.com/stoa-platform/stoa/commit/9c4c330f9cfbf8ae2c64d2ab372d396d0d7fa899))
* **api:** report missing business metrics as unknown ([e9e0640](https://github.com/stoa-platform/stoa/commit/e9e0640f4fe84540be6582806ba003f1b520e72d))
* **api:** report missing business metrics as unknown ([8f0bd30](https://github.com/stoa-platform/stoa/commit/8f0bd30cfbfd18cb164e19b3d5c12a9763625332))
* **api:** report top APIs as unavailable when no sample is usable ([d05448f](https://github.com/stoa-platform/stoa/commit/d05448f500a5d601da3019f96538951b35d240ad))
* **api:** report top APIs as unavailable when no sample is usable ([eeb62cb](https://github.com/stoa-platform/stoa/commit/eeb62cbc9b04cb0aed0baf921001ab8879ac1d72))
* **api:** report unavailable usage data instead of zero calls ([36a37b4](https://github.com/stoa-platform/stoa/commit/36a37b40106287b2e7138c9582c95c5c09f4a19c))
* **api:** report unavailable usage data instead of zero calls ([13fd006](https://github.com/stoa-platform/stoa/commit/13fd006dc228878ddd3ed5025ae1f06309a3b14c))
* **api:** report unreachable operations metrics as unknown ([c953207](https://github.com/stoa-platform/stoa/commit/c953207e81a7bc597e9096210f7f0a1d866ec08d))
* **api:** report unreachable operations metrics as unknown ([cdb8146](https://github.com/stoa-platform/stoa/commit/cdb8146264dd2fbfebc95f482478f73ade9523ac))
* **api:** reserve the whole stoa_ prefix for platform tools ([5c1458d](https://github.com/stoa-platform/stoa/commit/5c1458dba5be457998d1f1d37170951fb4a493a0))
* **api:** reserve the whole stoa_ prefix for platform tools ([7f12be0](https://github.com/stoa-platform/stoa/commit/7f12be06b156e6cfe8d85dd8056bcfc8746d1407))
* **api:** respect the gateway visibility when a target is selected ([41f1be3](https://github.com/stoa-platform/stoa/commit/41f1be3d309732359f28c4d6c96920e29e2f942f))
* **api:** retry webhook deliveries after a DNS failure ([87b16d9](https://github.com/stoa-platform/stoa/commit/87b16d91f6ad6e1ab440e1a14f0303484abe5480))
* **api:** save a subscription revocation before announcing it ([676ce96](https://github.com/stoa-platform/stoa/commit/676ce96a9bb396393a367cf210b406aa9bb2e8e6))
* **api:** save a subscription revocation before announcing it ([d9372d6](https://github.com/stoa-platform/stoa/commit/d9372d6d2a0fb5d91e647269588cc392497e0714))
* **api:** save the settings sent in a tenant update ([2c98c3b](https://github.com/stoa-platform/stoa/commit/2c98c3bce823d902e43c6443064f96994c0c073e))
* **api:** save the settings sent in a tenant update ([bbb1f23](https://github.com/stoa-platform/stoa/commit/bbb1f2331cc0609941c5987ef34155c977b9c381))
* **api:** scope every selector of a tenant metrics query ([38387dd](https://github.com/stoa-platform/stoa/commit/38387ddb8352e07bad3cdf0f7496b85f10b0ad67))
* **api:** scope every selector of a tenant metrics query ([a97a273](https://github.com/stoa-platform/stoa/commit/a97a273dc225e9e489d02acd35517d81d9b9c9d7))
* **api:** select the only healthy gateway when a promotion names none ([df87e13](https://github.com/stoa-platform/stoa/commit/df87e134503ef5b1d1bab67f8e4347767edd8899))
* **api:** select the only healthy gateway when a promotion names none ([98f4070](https://github.com/stoa-platform/stoa/commit/98f407065a94b24997672df45829819ec90b59cb))
* **api:** send declared paths with each gateway route ([16442de](https://github.com/stoa-platform/stoa/commit/16442de10bd02617c2f3165e81c3fe98671e1934))
* **api:** send declared paths with each gateway route ([fa0fb49](https://github.com/stoa-platform/stoa/commit/fa0fb4938ef0a470c9c10edb24c442f397e6443a))
* **api:** send webhooks through the outbound URL client ([67ce74e](https://github.com/stoa-platform/stoa/commit/67ce74e89a7cb5286ed8eafe7e6ab615eeb160c0))
* **api:** serve tenant webhooks under /v1 ([c29b309](https://github.com/stoa-platform/stoa/commit/c29b3098ecb2700543ee1fba33fd6147ba9e28de))
* **api:** serve tenant webhooks under /v1 ([9f231d4](https://github.com/stoa-platform/stoa/commit/9f231d452b5fc3ec2c2a4ba597a8037307aea437))
* **api:** serve tenant webhooks under /v1 with a real user ([89f7812](https://github.com/stoa-platform/stoa/commit/89f7812ecdffd7935df5293863c06204f68c7011))
* **api:** tell a missing answer from zero in the usage routes ([29397e1](https://github.com/stoa-platform/stoa/commit/29397e102a58292b3d755342901a7ce79062a95d))
* **api:** tell unusable usage history from an empty one ([6cd01b1](https://github.com/stoa-platform/stoa/commit/6cd01b1f4720e76b7f4070201b54a9a6666dba20))
* **api:** treat an unusable count or log answer as unavailable ([441dcda](https://github.com/stoa-platform/stoa/commit/441dcdada304155bfe4a508578bd3a09f5d7d6b8))
* **api:** use the shared access rules on the remaining routes ([bdc6018](https://github.com/stoa-platform/stoa/commit/bdc6018dc481acbbcb86a2fe04678a6c1971630e))
* **api:** use the shared access rules on the remaining routes ([62e5674](https://github.com/stoa-platform/stoa/commit/62e5674a9332d34e4b684f189ef357f40f150596))
* **api:** use the standard access rules on two more routes ([e891b18](https://github.com/stoa-platform/stoa/commit/e891b18043b2c03e631d5bbbee6132b221d19065))
* **api:** use the standard access rules on two more routes ([96ca10e](https://github.com/stoa-platform/stoa/commit/96ca10e8f55c8aacb76e3ada5f900b49d4a00a78))
* **api:** write the postgresql audit trail without opensearch ([524715d](https://github.com/stoa-platform/stoa/commit/524715d74c389a64d0a1bd609b0dcffebe675bf1))
* **api:** write the postgresql audit trail without opensearch ([6af1948](https://github.com/stoa-platform/stoa/commit/6af19486d81228a0d47c656bb6da0d7770f0dd86))
* **gateway:** reserve the Kafka bridge tool names ([05e8749](https://github.com/stoa-platform/stoa/commit/05e8749ae8c514a733e6acb16464499283cef044))
* **gateway:** reserve the Kafka bridge tool names ([e3ab19a](https://github.com/stoa-platform/stoa/commit/e3ab19a7c035088cc15ce6b8e3fa1fc3bfdc3da5))

## [1.26.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.26.0...control-plane-api-v1.26.1) (2026-12-23)


### Bug Fixes

* make single source schema test (CAB-3225) ([0488643](https://github.com/stoa-platform/stoa/commit/04886432211540560c604d9b9531255571dc6ff1))
* make single source schema test (CAB-3225) ([387d0c1](https://github.com/stoa-platform/stoa/commit/387d0c10aa56ca4297edb22d3264fb725c2f3c3f))

## [1.26.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.25.0...control-plane-api-v1.26.0) (2026-12-23)


### Features

* **api:** identify Envoy gateways and publish sync state (CAB-3302) ([c0fcdab](https://github.com/stoa-platform/stoa/commit/c0fcdab92099fdb7e96a1313d0399a7ecff272ac))
* **api:** identify Envoy gateways and publish sync state (CAB-3302) ([143a6a3](https://github.com/stoa-platform/stoa/commit/143a6a3d6296e6810aa88282b052b1cb59e18d1e))
* **api:** resolve subscription entitlements by tenant and API (CAB-3304) ([173f7cb](https://github.com/stoa-platform/stoa/commit/173f7cbd89767467a8492f69701a8dc9130d5003))
* **api:** resolve subscription entitlements by tenant and API (CAB-3304) ([7c2e04b](https://github.com/stoa-platform/stoa/commit/7c2e04b918b8ad4f2cb21bb4ba26435272711052))
* **traces:** add CSV export endpoint with source=envoy filter (CAB-3298) ([ba33d3f](https://github.com/stoa-platform/stoa/commit/ba33d3f7c35893c24fafccecd40dadd8dce24410))
* **traces:** add CSV export endpoint with source=envoy filter (CAB-3298) ([580d542](https://github.com/stoa-platform/stoa/commit/580d5427044805e3601c7ca8579cb7cf4c807a52))


### Bug Fixes

* **api:** add xDS sync schemas to OpenAPI snapshot and regenerate API types (CAB-3302) ([8e35c60](https://github.com/stoa-platform/stoa/commit/8e35c6067866e5432bf2f3afc6d5739d124e686a))
* **api:** enforce tenant isolation and xDS timestamp bounds (CAB-3302) ([f9202f1](https://github.com/stoa-platform/stoa/commit/f9202f1d6b7509a81c305fa5a56de371150d0fda))
* **api:** enforce tenant scoping on gateway deployments and metrics (CAB-3302) ([e72ed80](https://github.com/stoa-platform/stoa/commit/e72ed807e9f22c63770e9ee97276ce904a9d0e13))
* **api:** normalize application logging fields (CAB-3109) ([6ea0f4e](https://github.com/stoa-platform/stoa/commit/6ea0f4ecac72b7b36fcb62c6af1d37ecad710a29))
* **api:** normalize application logging fields (CAB-3109) ([ec143fa](https://github.com/stoa-platform/stoa/commit/ec143fa6a8c87d3070f55990712dff95d88f7ec3))
* **api:** update OpenAPI snapshot for Envoy gateway schemas (CAB-3302) ([bc8aec6](https://github.com/stoa-platform/stoa/commit/bc8aec644da789a7dbebb245891f207ed67d572f))
* **control-plane-api:** add regression test and sync generated API types ([5adc746](https://github.com/stoa-platform/stoa/commit/5adc74641a54aa5cf0e45f727d7208f6ff411014))
* **control-plane-api:** guard ArgoCD gateway adoption by tenant_id ([db6a843](https://github.com/stoa-platform/stoa/commit/db6a843d91ae1d5c279db7b8638ebbcc2ae38078))
* **control-plane-api:** preserve active HA replicas on gateway self-registration ([21b544c](https://github.com/stoa-platform/stoa/commit/21b544ce7af7b5518c2af97cba2ec11482dfb5e5))
* **control-plane-api:** preserve active HA replicas on gateway self-registration ([81ce2f7](https://github.com/stoa-platform/stoa/commit/81ce2f740584c4b65f6caa5fcf6e7a30e65c7dde))
* **control-plane-api:** scope HA replica cleanup by tenant_id ([a589987](https://github.com/stoa-platform/stoa/commit/a58998747b37f67bc34703ad2a7824c8345df818))

## [1.25.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.24.0...control-plane-api-v1.25.0) (2026-12-22)


### Features

* **traces:** add CSV export endpoint with source=envoy filter (CAB-3298) ([ba33d3f](https://github.com/stoa-platform/stoa/commit/ba33d3f7c35893c24fafccecd40dadd8dce24410))
* **traces:** add CSV export endpoint with source=envoy filter (CAB-3298) ([580d542](https://github.com/stoa-platform/stoa/commit/580d5427044805e3601c7ca8579cb7cf4c807a52))


### Bug Fixes

* **control-plane-api:** add regression test and sync generated API types ([5adc746](https://github.com/stoa-platform/stoa/commit/5adc74641a54aa5cf0e45f727d7208f6ff411014))
* **control-plane-api:** guard ArgoCD gateway adoption by tenant_id ([db6a843](https://github.com/stoa-platform/stoa/commit/db6a843d91ae1d5c279db7b8638ebbcc2ae38078))
* **control-plane-api:** preserve active HA replicas on gateway self-registration ([21b544c](https://github.com/stoa-platform/stoa/commit/21b544ce7af7b5518c2af97cba2ec11482dfb5e5))
* **control-plane-api:** preserve active HA replicas on gateway self-registration ([81ce2f7](https://github.com/stoa-platform/stoa/commit/81ce2f740584c4b65f6caa5fcf6e7a30e65c7dde))
* **control-plane-api:** scope HA replica cleanup by tenant_id ([a589987](https://github.com/stoa-platform/stoa/commit/a58998747b37f67bc34703ad2a7824c8345df818))

## [1.24.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.23.0...control-plane-api-v1.24.0) (2026-12-22)


### Features

* **api:** add SHA-256 hash-chained transfer journal and independent verifier ([d079acd](https://github.com/stoa-platform/stoa/commit/d079acddc0156fbd9afb3e9338eea8cfc194a469))
* **api:** add SHA-256 hash-chained transfer journal and independent verifier (CAB-2250) ([8e635d6](https://github.com/stoa-platform/stoa/commit/8e635d6b9ed958e58245706949c557d907edd6da))
* **audit:** expose broken_at_seq in transfer chain verification (CAB-3292) ([6a5205e](https://github.com/stoa-platform/stoa/commit/6a5205e8eef98a3d799ddec53af037eb89c9f3f5))
* **audit:** expose broken_at_seq in transfer chain verification (CAB-3292) ([108ee5a](https://github.com/stoa-platform/stoa/commit/108ee5a6edaeb0ddf6359cf1541c48b9916c3ced))
* **cp-api:** add authenticated POST /v1/audit/transfers/verify endpoint (CAB-3148) ([ce57995](https://github.com/stoa-platform/stoa/commit/ce57995b26204faa0aa3b7ec2cf5022bae870daa))
* **cp-api:** add authenticated POST /v1/audit/transfers/verify endpoint (CAB-3148) ([43c6243](https://github.com/stoa-platform/stoa/commit/43c62435e755e3866df0027d3f028c3510acd5ff))
* **monitoring:** add service_type=envoy and trace_id filters on transactions (CAB-3285) ([f186b74](https://github.com/stoa-platform/stoa/commit/f186b749c44261a62355749588e23a8476908545))
* **monitoring:** filter transactions by service_type=envoy and trace_id (CAB-3285) ([a8f891e](https://github.com/stoa-platform/stoa/commit/a8f891e8de078849312921bd430b23aad5103000))
* **observability:** apply LOG_TRACE_SAMPLE_RATE to OpenTelemetry export (CAB-3282) ([a216eb2](https://github.com/stoa-platform/stoa/commit/a216eb2d870c3196fe3a4c9843192da825275b9d))
* **observability:** apply LOG_TRACE_SAMPLE_RATE with ParentBased sampler (CAB-3282) ([968ded4](https://github.com/stoa-platform/stoa/commit/968ded4cf6bb2724fb4d4f4a6aca5e5dc7a94e30))
* **traces:** add source=envoy filter on /v1/traces and /v1/traces/live (CAB-3291) ([5d04cf4](https://github.com/stoa-platform/stoa/commit/5d04cf4143a3dbf180eebf59a70331e6fcce9c75))
* **traces:** filter /v1/traces and /v1/traces/live by source=envoy (CAB-3291) ([2b4a4ca](https://github.com/stoa-platform/stoa/commit/2b4a4caabc11e733f9db9304943fc86ef2c4ebbb))


### Bug Fixes

* **api:** accept valid flow-style YAML OpenAPI contracts ([cde2432](https://github.com/stoa-platform/stoa/commit/cde243257c13eaaafaf798ed5f3e2806355e6748))
* **api:** accept valid flow-style YAML OpenAPI contracts ([4373e57](https://github.com/stoa-platform/stoa/commit/4373e57cdcfc2dfd1770b1e05556c09037a65028))
* **api:** add deterministic tie-breaker to quota usage pagination ([2da2d1b](https://github.com/stoa-platform/stoa/commit/2da2d1bf3d516aeab615eb8e3729987d3677d088))
* **api:** add deterministic tie-breaker to quota usage pagination ([a7f2b87](https://github.com/stoa-platform/stoa/commit/a7f2b87f8c1ba1a48b2078e66da9b01a49998fed))
* **api:** align trial expiration status with grace period enforcement ([d700f0b](https://github.com/stoa-platform/stoa/commit/d700f0b3db50893e8ffeca0de6d97ef16c4af13d))
* **api:** align trial expiration status with grace period enforcement ([58f8911](https://github.com/stoa-platform/stoa/commit/58f8911f6d62287c5b847d675f69a236e1baefcd))
* **api:** anchor admin log lookback to end_time and reject inverted windows ([19aae12](https://github.com/stoa-platform/stoa/commit/19aae12c08c1469338641addeaace88466798500))
* **api:** anchor admin log lookback to end_time and reject inverted windows ([d16d27c](https://github.com/stoa-platform/stoa/commit/d16d27c850f19815e2e02c8d893a646a03355f54))
* **api:** bound consumer logs pagination window to 10000 ([70d665d](https://github.com/stoa-platform/stoa/commit/70d665dca48a5109a6bb66ff3d9abb1cea4866d0))
* **api:** correct inclusive Prometheus daily usage window ([f312dae](https://github.com/stoa-platform/stoa/commit/f312dae1967a704108594afb950c2ab2a926a4a5))
* **api:** correct inclusive Prometheus daily usage window ([5a2bcfe](https://github.com/stoa-platform/stoa/commit/5a2bcfec2854f67e64cebf208fc83a0287135496))
* **api:** deduplicate llms-only documentation search results ([5dcba9f](https://github.com/stoa-platform/stoa/commit/5dcba9ff606ef45d5fc586318daf3c144a47ad9f))
* **api:** deduplicate llms-only documentation search results ([a4e4995](https://github.com/stoa-platform/stoa/commit/a4e49951093a6e7fa6edc3230e3fa2190bba6b3d))
* **api:** derive default consumer logs start_time from end_time ([ba92ff7](https://github.com/stoa-platform/stoa/commit/ba92ff7cc3044a902b7f12b3068ff56036c283cb))
* **api:** derive default consumer logs start_time from end_time ([f683593](https://github.com/stoa-platform/stoa/commit/f683593e33c22906003383d63189dcfc98e94a69))
* **api:** disambiguate non-Latin API titles with a deterministic hash suffix ([c29c0e7](https://github.com/stoa-platform/stoa/commit/c29c0e7e66e532728950877891ca4edcc4ac08fb))
* **api:** disambiguate non-Latin API titles with a deterministic hash suffix ([1529ade](https://github.com/stoa-platform/stoa/commit/1529ade37d3bc6724930bbfa808fa5a325b73ca6))
* **api:** enforce strict hex characters in APIKeyService.validate_format (CAB-3240) ([898879e](https://github.com/stoa-platform/stoa/commit/898879e59f7588be59b722d2dd6e3be0e419a05d))
* **api:** enforce strict hex characters in APIKeyService.validate_format (CAB-3240) ([0c9c215](https://github.com/stoa-platform/stoa/commit/0c9c215c3f96df3c312bcc064d3c1aee7e999739))
* **api:** enforce TTLCache capacity for small caches and preserve entries on overwrite ([07201af](https://github.com/stoa-platform/stoa/commit/07201aff697c63fff74b289275e522a3c77e44de))
* **api:** enforce TTLCache capacity for small caches and preserve entries on overwrite ([80790ec](https://github.com/stoa-platform/stoa/commit/80790ececd4e23faf40400e5a4de42522d8a2392))
* **api:** escape LogQL labels in recent activity queries ([d43a09d](https://github.com/stoa-platform/stoa/commit/d43a09d152daf027ccfa53427ad3ff1b220f5528))
* **api:** escape LogQL labels in recent activity queries ([4f83324](https://github.com/stoa-platform/stoa/commit/4f8332450955166c95b30c206e2ff0aaa1a91120))
* **api:** escape LogQL values in recent calls queries ([f91b3ce](https://github.com/stoa-platform/stoa/commit/f91b3ce1a3e64939cdddc72f1b62f8dbc896e696))
* **api:** escape LogQL values in recent calls queries ([dbcc135](https://github.com/stoa-platform/stoa/commit/dbcc1350287be63b821f6cbd11e5bc8a0c5bdd76))
* **api:** escape Slack mrkdwn in deployment failure notifications ([2272707](https://github.com/stoa-platform/stoa/commit/2272707e7ac1d9c7d06ca2314d6c39e36c3be8a6))
* **api:** escape Slack mrkdwn in deployment failure notifications ([33667d8](https://github.com/stoa-platform/stoa/commit/33667d87deda77704629ce6d65a4c2c09c5da4bd))
* **api:** escape user fields in Slack notification templates ([5224b2c](https://github.com/stoa-platform/stoa/commit/5224b2c4f6f5cb3d360721af2249746592bb717c))
* **api:** escape user fields in Slack notification templates ([ae4cf16](https://github.com/stoa-platform/stoa/commit/ae4cf165b48f881a0fb45c4492e535c154e70acb))
* **api:** fall back to API ID in deployment success notifications ([0baf68a](https://github.com/stoa-platform/stoa/commit/0baf68ad46f7f30a68acfab60696c319db79f14b))
* **api:** fall back to API ID in deployment success notifications ([deb20df](https://github.com/stoa-platform/stoa/commit/deb20df2eda6dcba1d99f8c6316c9c3a0b94baa0))
* **api:** fall back to api_id when deployment notification api_name is empty ([b4984aa](https://github.com/stoa-platform/stoa/commit/b4984aa39967880cb3cba1a986eebc12e7d78618))
* **api:** fall back to api_id when deployment notification api_name is empty ([0e300b1](https://github.com/stoa-platform/stoa/commit/0e300b19bf20c9bf9087a8a18d3a42630e3331ac))
* **api:** guard non-dict scalar entries in gateway metrics extraction ([2e8f69a](https://github.com/stoa-platform/stoa/commit/2e8f69affab9c80a2729fef7e6a46a242d2b31a5))
* **api:** guard non-dict scalar entries in gateway metrics extraction ([1b655ce](https://github.com/stoa-platform/stoa/commit/1b655cee657180682958d205d5f496e096538f2c))
* **api:** guard non-finite Prometheus values in _extract_tool_stats ([b233be3](https://github.com/stoa-platform/stoa/commit/b233be3553a735b1e121f16cde60fc35e9eca361))
* **api:** guard non-finite values in prometheus daily stats ([96b20e8](https://github.com/stoa-platform/stoa/commit/96b20e8ab3b925c3b4b46df5b4fe620b83582b73))
* **api:** guard non-finite values in prometheus daily stats ([c02f637](https://github.com/stoa-platform/stoa/commit/c02f637e87ca4797e759e008b1026e5474ede82f))
* **api:** handle non-finite Prometheus token counts (CAB-3178) ([6ac5c43](https://github.com/stoa-platform/stoa/commit/6ac5c43f31b1f4ea189935497173e18e604afa37))
* **api:** handle non-finite Prometheus token counts (CAB-3178) ([aeecd45](https://github.com/stoa-platform/stoa/commit/aeecd4520de4418a1bbe70a178ef9f67bad62a21))
* **api:** handle non-finite Prometheus tool counts ([d4c39ef](https://github.com/stoa-platform/stoa/commit/d4c39ef609f658869b7dcf6309f4b42033cc29fe))
* **api:** handle overflow in Prometheus sample parsing ([df7f319](https://github.com/stoa-platform/stoa/commit/df7f319f1899e766f492018ca245819de17d3cd7))
* **api:** handle overflow in Prometheus sample parsing ([6d476d9](https://github.com/stoa-platform/stoa/commit/6d476d904bb8a5ece249041dfe5659a55e9a290b))
* **api:** honor pagination offset in consumer logs ([1f22d2a](https://github.com/stoa-platform/stoa/commit/1f22d2a31ba76a2784e09ce8d52697a31e30eda4))
* **api:** honor pagination offset in consumer logs ([75bcf58](https://github.com/stoa-platform/stoa/commit/75bcf5804fe10afea01e4f00c0054b3d3560af07))
* **api:** ignore blank deployment environment keys ([7d98e5f](https://github.com/stoa-platform/stoa/commit/7d98e5f86f6d9404f69154129172514b0da03387))
* **api:** ignore blank deployment environment keys ([d0c0cf6](https://github.com/stoa-platform/stoa/commit/d0c0cf6c754c7d4f436cbfdd150c06d6deeced9a))
* **api:** ignore blank gateway aliases when parsing catalog targets ([b94edd4](https://github.com/stoa-platform/stoa/commit/b94edd425ddabc0ecc139f67f5a498e2334ab839))
* **api:** ignore blank gateway aliases when parsing catalog targets ([d5c3a4a](https://github.com/stoa-platform/stoa/commit/d5c3a4a8a9000dc2b5f147f212ff3da33a8f2ec8))
* **api:** ignore unnamed Server-Timing stages ([1d7f36d](https://github.com/stoa-platform/stoa/commit/1d7f36d85d785f6564aa2b404aee3047d4e6e8b5))
* **api:** ignore unnamed Server-Timing stages ([e736b44](https://github.com/stoa-platform/stoa/commit/e736b44def43a0ac2a35669b92e09294ae4b115b))
* **api:** include status codes above 504 in monitoring error filters ([e7bb108](https://github.com/stoa-platform/stoa/commit/e7bb1086cdb1b44d0d42b64bb5a53b5f5037339d))
* **api:** include status codes above 504 in monitoring error filters ([a68989e](https://github.com/stoa-platform/stoa/commit/a68989e35712be2ab00db340fdbfdd0af00a9921))
* **api:** keep validate_format diff minimal to preserve existing lines (CAB-3240) ([c55397d](https://github.com/stoa-platform/stoa/commit/c55397dd8a78a35efd9d171012448ac8ba2567a6))
* **api:** match HTTP error source prefixes on path boundaries ([4d3a127](https://github.com/stoa-platform/stoa/commit/4d3a1275095653398f9f05a41b45517a6c0c4733))
* **api:** match HTTP error source prefixes on path boundaries ([aff739d](https://github.com/stoa-platform/stoa/commit/aff739d4ba217e9f44f1fa68c059f1b5986bb891))
* **api:** normalize accented UAC contract names to ASCII ([bb74f6a](https://github.com/stoa-platform/stoa/commit/bb74f6a4ec809a52a7cb01d78438b4d99c46eae2))
* **api:** normalize accented UAC contract names to ASCII ([0388942](https://github.com/stoa-platform/stoa/commit/0388942a4c41d446cd114ab86b251a758d471a72))
* **api:** normalize consumer log timestamps before range validation ([6fa79d5](https://github.com/stoa-platform/stoa/commit/6fa79d5042666b823b27fab60fc52351f1e00a95))
* **api:** normalize consumer log timestamps before range validation ([bb28eb8](https://github.com/stoa-platform/stoa/commit/bb28eb8ba88ee006c1dff481d5b5514d5a6dfc9b))
* **api:** normalize infinite Prometheus cost timeseries samples ([008409c](https://github.com/stoa-platform/stoa/commit/008409ca41ec3444822ae14af2c10e82a05d9512))
* **api:** normalize infinite Prometheus cost timeseries samples ([e738c2d](https://github.com/stoa-platform/stoa/commit/e738c2d81a8b26ed718e93a81e0b4ff33f912e23))
* **api:** normalize naive datetime filters in demo log export ([1e59b24](https://github.com/stoa-platform/stoa/commit/1e59b2447ff3e69e44cad27f8eb6cb5367891969))
* **api:** normalize naive datetime filters in demo log export ([8051a5f](https://github.com/stoa-platform/stoa/commit/8051a5f9ca4ddc13efe9940c1fa2e6b5bf60beec))
* **api:** normalize tenant slugs in Prometheus endpoint labels (CAB-3156) ([797e7eb](https://github.com/stoa-platform/stoa/commit/797e7eb4ceeadee1f57a8fe2c8201c9d5c0bb26c))
* **api:** normalize tenant slugs in Prometheus endpoint labels (CAB-3156) ([d76f43b](https://github.com/stoa-platform/stoa/commit/d76f43b267a908d338168d87745ee7db73a30f94))
* **api:** preserve AI session cost deltas on empty periods (CAB-3168) ([b6f5311](https://github.com/stoa-platform/stoa/commit/b6f531182c13bc92a129b467be916d2aad530b5e))
* **api:** preserve AI session cost deltas on empty periods (CAB-3168) ([42b1553](https://github.com/stoa-platform/stoa/commit/42b15531a038259c205ee2cfba3b712fc53c04d8))
* **api:** preserve falsy span attribute values in tempo mapper ([49acb07](https://github.com/stoa-platform/stoa/commit/49acb0722ee9ac3d720ed7ecd824accec2826539))
* **api:** preserve falsy span attribute values in tempo mapper ([864245d](https://github.com/stoa-platform/stoa/commit/864245dc02c64354364707fbc6aa099ba46551e3))
* **api:** preserve Gravitee logs when timestamps are out of range ([d6ecc0b](https://github.com/stoa-platform/stoa/commit/d6ecc0b3995c3b276072f467758962bfcb9c83b1))
* **api:** preserve Gravitee logs when timestamps are out of range ([de9be45](https://github.com/stoa-platform/stoa/commit/de9be457ea121aa31131eeb075cee82e104fd581))
* **api:** preserve hop count from X-Stoa-Timing without Via ([a69b2e8](https://github.com/stoa-platform/stoa/commit/a69b2e8fcbd5d9c4052c62c5aefaa3c431111d15))
* **api:** preserve hop count from X-Stoa-Timing without Via ([0937f82](https://github.com/stoa-platform/stoa/commit/0937f82ed8e869711904f5ab533c0468ddd2ed0a))
* **api:** preserve HTTP route in Tempo root span mapping ([d62281e](https://github.com/stoa-platform/stoa/commit/d62281e1649bf03d88b9eedcd6a6e85ecd393a22))
* **api:** preserve HTTP route in Tempo root span mapping ([e6667a6](https://github.com/stoa-platform/stoa/commit/e6667a6b2fc7c1c3d7553c28140914381a8d3ddc))
* **api:** preserve IPv6 brackets in gateway overview backend URLs ([f7cc5a4](https://github.com/stoa-platform/stoa/commit/f7cc5a44512264b5c6d2bf43709c82045cc04fac))
* **api:** preserve IPv6 brackets in gateway overview backend URLs ([953f30e](https://github.com/stoa-platform/stoa/commit/953f30e2b10b79644db154dabba954a7283b210e))
* **api:** preserve operations metric default when Prometheus value is missing ([e4573ac](https://github.com/stoa-platform/stoa/commit/e4573ace6a0caad7edb5496792cea3e2bb6557ac))
* **api:** preserve operations metric default when Prometheus value is missing ([ba9e7c0](https://github.com/stoa-platform/stoa/commit/ba9e7c07a1d5c515b3e9fe9e43887e1fb1f6dc52))
* **api:** preserve Prometheus samples with spaces in label values ([e7b3b00](https://github.com/stoa-platform/stoa/commit/e7b3b00f14c45e9093fa5167a35db96d035bbab1))
* **api:** preserve Prometheus samples with spaces in label values ([b2f6352](https://github.com/stoa-platform/stoa/commit/b2f635244ef7db3d9a1ebf73a3a4ea783da7a8ca))
* **api:** preserve quoted delimiters when parsing Server-Timing ([1de4ed6](https://github.com/stoa-platform/stoa/commit/1de4ed6970eb3bcb0cb2f3147b47297148f805f3))
* **api:** preserve quoted delimiters when parsing Server-Timing ([b788867](https://github.com/stoa-platform/stoa/commit/b788867876bc84ff670a252ba5ae0d8d1af2363a))
* **api:** preserve sub-millisecond precision in Tempo spans ([76422b9](https://github.com/stoa-platform/stoa/commit/76422b9b26c0d1ec6e95c14e5e52abf8679e25ed))
* **api:** preserve sub-millisecond precision in Tempo spans ([dea6b77](https://github.com/stoa-platform/stoa/commit/dea6b77e42aa7234cbec61261237d1b3200f0d09))
* **api:** preserve webMethods fallback status when responseCode is null ([ea1c9b2](https://github.com/stoa-platform/stoa/commit/ea1c9b24df670003d01d433e1afcf75de449c19d))
* **api:** preserve webMethods fallback status when responseCode is null ([4dc6a39](https://github.com/stoa-platform/stoa/commit/4dc6a398b772c32e37be264fe62e78b8f94a3dac))
* **api:** preserve zero duration_ms in TraceService.update_step ([2742ba8](https://github.com/stoa-platform/stoa/commit/2742ba8d1e67afb55213ffc0683781d7f719a975))
* **api:** preserve zero duration_ms in TraceService.update_step ([4af0c3c](https://github.com/stoa-platform/stoa/commit/4af0c3cbb33f628fd0ca4c166a96143d45ad97e0))
* **api:** preserve zero timing averages in prospect metrics ([cf8add3](https://github.com/stoa-platform/stoa/commit/cf8add3499e5a18fa939a69807f5ee557aa456a2))
* **api:** preserve zero-duration values in admin logs ([3cf7160](https://github.com/stoa-platform/stoa/commit/3cf716002d5cacad8edf9d95a62e96109b8e9703))
* **api:** preserve zero-duration values in admin logs ([f70febe](https://github.com/stoa-platform/stoa/commit/f70febee45f64ae4437dd095abddbb388eaff5fc))
* **api:** prevent duplicate SSE endpoint suffixes ([85b0f11](https://github.com/stoa-platform/stoa/commit/85b0f115da4797da816349eb566dcb4a3e64a8b9))
* **api:** prevent duplicate SSE endpoint suffixes ([a3b2305](https://github.com/stoa-platform/stoa/commit/a3b23058fedf44a9b49f05aad9064aa67946b28f))
* **api:** prevent expired cache writes from evicting valid entries ([15e1a02](https://github.com/stoa-platform/stoa/commit/15e1a02e2f2071351e3b117feb4456971e20a7bd))
* **api:** prevent expired cache writes from evicting valid entries ([aa9ed9e](https://github.com/stoa-platform/stoa/commit/aa9ed9ee9b4b1202909465545660eff23f6b6251))
* **api:** reject blank service account names before provisioning (CAB-3160) ([b57a277](https://github.com/stoa-platform/stoa/commit/b57a2777b6cc64a6dc0e18e2af68261112e20ce7))
* **api:** reject blank service account names before provisioning (CAB-3160) ([7451564](https://github.com/stoa-platform/stoa/commit/7451564aad1e04c2f2b4313fccc573163392f0e3))
* **api:** reject invalid AI session ingest statuses (CAB-3172) ([0cd89d7](https://github.com/stoa-platform/stoa/commit/0cd89d7ce1196cb451707ec726c447c520cdb1ec))
* **api:** reject invalid AI session ingest statuses (CAB-3172) ([d8dbb6c](https://github.com/stoa-platform/stoa/commit/d8dbb6c3f19fb3bf492fd8991d0e71d1a72678f5))
* **api:** reject inverted consumer log time ranges ([34a456c](https://github.com/stoa-platform/stoa/commit/34a456cbd1cac82abbfafa16ae4bcc7097fdbc85))
* **api:** reject inverted consumer log time ranges ([0c79c4e](https://github.com/stoa-platform/stoa/commit/0c79c4ef30d998f93f8265cfc72bcda20afbe7fc))
* **api:** reject malformed OpenAPI 3.x versions during draft validation ([45208eb](https://github.com/stoa-platform/stoa/commit/45208eb31ecb73bef622f17261271c0ce80d8718))
* **api:** reject negative infinity in business metrics scalar extraction ([51401d1](https://github.com/stoa-platform/stoa/commit/51401d193d10b5bb90190f324032aa70af9eadda))
* **api:** reject negative infinity in business metrics scalar extraction ([8ce4681](https://github.com/stoa-platform/stoa/commit/8ce4681c72bed785c7753a2f4a412609060d43cf))
* **api:** reject negative infinity in operations scalar metrics ([008ba1b](https://github.com/stoa-platform/stoa/commit/008ba1bb20d117fef1ed9be4e1fbe3baa861de7f))
* **api:** reject negative infinity in operations scalar metrics ([5cb203f](https://github.com/stoa-platform/stoa/commit/5cb203fe0ec9ccc1b822fa7754db149e034ba189))
* **api:** reject non-finite Server-Timing durations ([79a40f6](https://github.com/stoa-platform/stoa/commit/79a40f690b2a1ca1f68081eb3829aeb82cb5b4cb))
* **api:** reject non-finite Server-Timing durations ([2b315d5](https://github.com/stoa-platform/stoa/commit/2b315d56c694f923da44f54d6c4995fdba1630f7))
* **api:** reject non-string OpenAPI path item keys ([8cbf0d6](https://github.com/stoa-platform/stoa/commit/8cbf0d6ddac2eba87a13ed63eec1724e7c4ac66d))
* **api:** reject non-string OpenAPI path item keys ([87cff41](https://github.com/stoa-platform/stoa/commit/87cff41290390e2fe11f271b6fd1047974a5cfec))
* **api:** reject unsupported multi-digit OpenAPI major versions ([137933a](https://github.com/stoa-platform/stoa/commit/137933a5d8c3e833badc48a6b54432b0d1189c2b))
* **api:** reject unsupported multi-digit OpenAPI major versions ([48b0088](https://github.com/stoa-platform/stoa/commit/48b0088fd2264b888a79c146fc20bfe16c081a78))
* **api:** reject whitespace in GitOps catalog paths ([ec5eeb7](https://github.com/stoa-platform/stoa/commit/ec5eeb7655982b4727204890c1e5ef49de2d8064))
* **api:** reject whitespace in GitOps catalog paths ([137c30a](https://github.com/stoa-platform/stoa/commit/137c30a46e96dbdf73a85e220929058896122b1d))
* **api:** report audit export failures instead of returning empty files (CAB-3164) ([f424019](https://github.com/stoa-platform/stoa/commit/f4240198097da3d59cf0b92c4845d2570ff21482))
* **api:** report audit export failures instead of returning empty files (CAB-3164) ([dd41045](https://github.com/stoa-platform/stoa/commit/dd41045d8275509deaa46ee24efb865e255db8ed))
* **api:** resolve template variables inside nested lists ([1b0458a](https://github.com/stoa-platform/stoa/commit/1b0458af14457096f524174ab2339cd5b85658d7))
* **api:** resolve template variables inside nested lists ([0c9edb9](https://github.com/stoa-platform/stoa/commit/0c9edb95b850d07807ded14f336bb9a084ba362f))
* **api:** restrict chat token usage statistics to the requested number of calendar days ([5afcaa0](https://github.com/stoa-platform/stoa/commit/5afcaa07c7431a161e24bff0ec3318b11bc36e37))
* **api:** restrict openapi spec version validation to ASCII digits ([054a472](https://github.com/stoa-platform/stoa/commit/054a472af6db4f8d65930241f7a7836e78914cb4))
* **api:** restrict openapi spec version validation to ASCII digits ([de280d4](https://github.com/stoa-platform/stoa/commit/de280d4a0ec667323620f56d8524cd98a5e374fc))
* **api:** round AWS usage-plan rate back to whole requests per minute (CAB-3121) ([e787129](https://github.com/stoa-platform/stoa/commit/e78712976d419a7b88a1a65f3ac993032cf48822))
* **api:** round AWS usage-plan rate back to whole requests per minute (CAB-3121) ([a67cfb7](https://github.com/stoa-platform/stoa/commit/a67cfb71979d606345494a3a81bb0183c2caa908))
* **api:** sanitize non-finite Prometheus provider costs ([33fcd6b](https://github.com/stoa-platform/stoa/commit/33fcd6b79cd3aaa63d8be481092bc372d03ce29a))
* **api:** sanitize non-finite Prometheus provider costs ([093c95e](https://github.com/stoa-platform/stoa/commit/093c95e91bb09ed2a107cc300f05169c5231a5c1))
* **api:** skip malformed Loki streams without dropping valid entries ([a73c49a](https://github.com/stoa-platform/stoa/commit/a73c49aa62d5849a7e1eb635fde9832448813c11))
* **api:** skip malformed Loki streams without dropping valid entries ([74950b6](https://github.com/stoa-platform/stoa/commit/74950b6118b8c20cffc0f392531c27616464f044))
* **api:** skip non-sequence pairs in Loki log entry extraction ([e7f9465](https://github.com/stoa-platform/stoa/commit/e7f94656fbcef1e7152b77172e121dc880e40ede))
* **api:** skip non-sequence pairs in Loki log entry extraction ([77c55c2](https://github.com/stoa-platform/stoa/commit/77c55c24fc7a8983e95ea94c60ac889654186541))
* **api:** sort Loki calls across streams before pagination (CAB-3176) ([75840b2](https://github.com/stoa-platform/stoa/commit/75840b2350e636976b4000f762b1c2aa5a44c49c))
* **api:** sort Loki calls across streams before pagination (CAB-3176) ([df9eaff](https://github.com/stoa-platform/stoa/commit/df9eaff62e6e1b0bee11f3b61d2b38ae70b812cc))
* **api:** tolerate non-string Tempo root trace names ([bae67a5](https://github.com/stoa-platform/stoa/commit/bae67a5f9b95f4ee145ab2e751b82a496de79808))
* **api:** tolerate non-string Tempo root trace names ([fceb8b3](https://github.com/stoa-platform/stoa/commit/fceb8b36e1083d5035c39df89672f254fdb7e892))
* **api:** tolerate null or malformed Kong service ([a251785](https://github.com/stoa-platform/stoa/commit/a251785cde5a68757ec75c877d9c465644d39400))
* **api:** tolerate null or malformed Kong service ([57084c9](https://github.com/stoa-platform/stoa/commit/57084c96d27063637db5d6b470e4dc49572a3409))
* **api:** trim whitespace in SSE event type filters ([2ae8da7](https://github.com/stoa-platform/stoa/commit/2ae8da7eb0ecc9fc6d70cd223555551019519739))
* **api:** trim whitespace in SSE event type filters ([2ed52fa](https://github.com/stoa-platform/stoa/commit/2ed52fa8f13e2c026593553d66f48cb4e3f385c7))
* **api:** use structlog logger in environment_guard to return 403 instead of 500 (CAB-3249) ([46903c7](https://github.com/stoa-platform/stoa/commit/46903c75208512de37c81e3ec0781e5e8355c12e))
* **api:** use structlog logger in environment_guard to return 403 instead of 500 (CAB-3249) ([28d48fb](https://github.com/stoa-platform/stoa/commit/28d48fb20f6223145ce8a90a874d73ef13b11803))
* **api:** use timezone-aware UTC defaults for Loki queries ([cbc8841](https://github.com/stoa-platform/stoa/commit/cbc884143a2040c7a15155b6e5f6b5978e0f2e51))
* **api:** use timezone-aware UTC defaults for Loki queries ([592004f](https://github.com/stoa-platform/stoa/commit/592004fbd5d8194b06eaf8c42c4db8e59a9271e5))
* **api:** validate service filter in admin logs query ([25328c9](https://github.com/stoa-platform/stoa/commit/25328c9c52faad53e442a6dddc4a2c5033a2d644))
* **api:** validate service filter in admin logs query ([ed7e2dc](https://github.com/stoa-platform/stoa/commit/ed7e2dc38c88e192f9bf1c065ba6ec8b49c4ad2a))
* **api:** validate Slack console links and neutralize mrkdwn formatting ([d170a01](https://github.com/stoa-platform/stoa/commit/d170a01795811a63c77a931fa6346343f0cf5001))
* **api:** validate Slack console links and neutralize mrkdwn formatting ([f9ef602](https://github.com/stoa-platform/stoa/commit/f9ef602732cbe9218807efe9dff60f7229155620))
* **api:** validate tenant_id filter before building LogQL query ([7f82318](https://github.com/stoa-platform/stoa/commit/7f8231851bd4b64fa4fa34bbbbffa373c6ab5b9c))
* **api:** validate tenant_id filter before building LogQL query ([c993834](https://github.com/stoa-platform/stoa/commit/c99383477777f6137ad576feb034798ef93bbbbc))
* **ci:** merge main and align the release-please pin for [#3730](https://github.com/stoa-platform/stoa/issues/3730) ([d5f8429](https://github.com/stoa-platform/stoa/commit/d5f84296f6661ba8303d8dfaaaf8860674e0579d))
* **control-plane-api:** compute weighted average latency per API ([6401e07](https://github.com/stoa-platform/stoa/commit/6401e071f5c07174dcd1eada536e00408125c598))
* **control-plane-api:** compute weighted average latency per API ([e6ec68b](https://github.com/stoa-platform/stoa/commit/e6ec68b2660c0adeaf72a9c04e93924d8a2fe78d))
* **control-plane-api:** count OpenAPI TRACE operations in portal ([6e80dfc](https://github.com/stoa-platform/stoa/commit/6e80dfc857d9b30251e57514e5dd5bb946844ce9))
* **control-plane-api:** count OpenAPI TRACE operations in portal ([2117b58](https://github.com/stoa-platform/stoa/commit/2117b5896eec9ba0074dd472fce175431ee5017d))
* **control-plane-api:** return 422 for invalid backend API status filter ([6139012](https://github.com/stoa-platform/stoa/commit/6139012c47e53c267ab9a01a2dec67a2b83a0ddb))
* **control-plane-api:** return 422 for invalid backend API status filter ([397dc6d](https://github.com/stoa-platform/stoa/commit/397dc6dede124c4c3a63b600bd1bc97797eaf2ad))
* **control-plane:** apply ticket acceptance criteria (CAB-2561) ([9acacb1](https://github.com/stoa-platform/stoa/commit/9acacb1aad764b19231a1237dfb0f58a4d151b42))
* **control-plane:** apply ticket acceptance criteria (CAB-2561) ([4a07ff2](https://github.com/stoa-platform/stoa/commit/4a07ff2424611cfdd4a0d2075e6a523a6139c43b))
* **control-plane:** apply ticket acceptance criteria (CAB-3183) ([9605730](https://github.com/stoa-platform/stoa/commit/960573095097778a2d802e06cf3bda4ac4e22861))
* **control-plane:** apply ticket acceptance criteria (CAB-3183) ([ad15c90](https://github.com/stoa-platform/stoa/commit/ad15c90c7dc0e6ef26ecea5f23e690b25f64beed))
* **cp-api:** preserve Unicode separators when reading transfer audit JSONL (CAB-3152) ([1cd95d1](https://github.com/stoa-platform/stoa/commit/1cd95d1860cbe97727f827b3102704a46296e915))
* **cp-api:** preserve Unicode separators when reading transfer audit JSONL (CAB-3152) ([40a72d9](https://github.com/stoa-platform/stoa/commit/40a72d994d3acead40e58abd0a4f7a57a1eb6deb))
* **demo:** count authenticated REST completions in personal usage (CAB-3279) ([1154ac3](https://github.com/stoa-platform/stoa/commit/1154ac39147723115799a0d0ec06d2d30b17a36b))
* **demo:** make the client and prospect journey reproducible (CAB-3279) ([ae2be38](https://github.com/stoa-platform/stoa/commit/ae2be38dd4b0b8d3c7cac2df6d99f2fbdeaa8c96))
* **demo:** project signups and synthetic prospects in Console (CAB-3279) ([bc081e3](https://github.com/stoa-platform/stoa/commit/bc081e33481c15693e9b0d8d988da44fd83b4173))
* **demo:** seed and verify the shared gateway route on approval (CAB-3279) ([b83946b](https://github.com/stoa-platform/stoa/commit/b83946b1412d502a9669868f06644241f64e5693))
* **security:** enforce tenant access on usage, plan status, and demo rate limits (CAB-3279) ([a6a0203](https://github.com/stoa-platform/stoa/commit/a6a0203a0cd4fa96b5e7f214990095087bd59c89))
* **security:** enforce tenant isolation before source check in _list_recent_traces (CAB-3291) ([7b2cba1](https://github.com/stoa-platform/stoa/commit/7b2cba16e95de08b185687e516b04abb7e58400f))
* **security:** enforce tenant isolation on child spans unconditionally (CAB-3285) ([f1428df](https://github.com/stoa-platform/stoa/commit/f1428dfcfa770d0454b00a7eaeedffb078a1ada4))
* **security:** neutralize CSV formula injection in prospects export (CAB-3279) ([1703cbd](https://github.com/stoa-platform/stoa/commit/1703cbdd435c9385a32584996f6acfa9cb3f253e))
* **security:** treat ntpstat exit code 1 as explicit unsynced clock rejection (CAB-2561) ([b99c8e2](https://github.com/stoa-platform/stoa/commit/b99c8e2b1ba7cfe7f4b3178a681ac8a1d86b7330))
* **security:** validate plan ownership and existence before subscription approval (CAB-3279) ([1c3ab96](https://github.com/stoa-platform/stoa/commit/1c3ab96aa494f69753fd32239774310b769e8ed8))

## [1.23.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.7...control-plane-api-v1.23.0) (2026-12-19)


### Features

* **api:** fill portal api detail deployments from gateway (CAB-3012) ([#3592](https://github.com/stoa-platform/stoa/issues/3592)) ([84040ca](https://github.com/stoa-platform/stoa/commit/84040ca991887f5d02dcb0836f0ae42ab5cc22d8))
* **api:** mark routes sent to the gateway as requiring authentication (CAB-2969) ([#3584](https://github.com/stoa-platform/stoa/issues/3584)) ([014f183](https://github.com/stoa-platform/stoa/commit/014f183970e0c2dde846e9464ab1176661095559))
* **control-plane:** add seed profile to skip demo gateway and API seeds (CAB-2980) ([#3537](https://github.com/stoa-platform/stoa/issues/3537)) ([b68a5cb](https://github.com/stoa-platform/stoa/commit/b68a5cb48cd45bcac02792c1c8889a9ce19eebab))
* **control-plane:** deployment endpoints path (CAB-2975) ([#3552](https://github.com/stoa-platform/stoa/issues/3552)) ([a97bd9c](https://github.com/stoa-platform/stoa/commit/a97bd9cf19a3515eb70e5c3aec4988365e5bd03f))
* enforce consumer subscriptions on authenticated published routes (CAB-2971) ([85941cb](https://github.com/stoa-platform/stoa/commit/85941cb7985ebe1d97f460da9ea33319235fe2e4))


### Bug Fixes

* address review findings (CAB-3031) ([4bf4180](https://github.com/stoa-platform/stoa/commit/4bf41809820bbc011f86cc00707046a18f917b08))
* address review findings (CAB-3034) ([d7cfbf9](https://github.com/stoa-platform/stoa/commit/d7cfbf910916358fedfeb2c48bcc861e961c6dbb))
* **api:** accept legacy rate-limit keys in webmethods mapper (CAB-2955) ([#3591](https://github.com/stoa-platform/stoa/issues/3591)) ([1fb40ae](https://github.com/stoa-platform/stoa/commit/1fb40ae7143833902e6958f697c560a7bbcfcfd9))
* **api:** add deterministic tie-breaker to quota usage pagination ([2da2d1b](https://github.com/stoa-platform/stoa/commit/2da2d1bf3d516aeab615eb8e3729987d3677d088))
* **api:** add deterministic tie-breaker to quota usage pagination ([a7f2b87](https://github.com/stoa-platform/stoa/commit/a7f2b87f8c1ba1a48b2078e66da9b01a49998fed))
* **api:** align trial expiration status with grace period enforcement ([d700f0b](https://github.com/stoa-platform/stoa/commit/d700f0b3db50893e8ffeca0de6d97ef16c4af13d))
* **api:** align trial expiration status with grace period enforcement ([58f8911](https://github.com/stoa-platform/stoa/commit/58f8911f6d62287c5b847d675f69a236e1baefcd))
* **api:** anchor admin log lookback to end_time and reject inverted windows ([19aae12](https://github.com/stoa-platform/stoa/commit/19aae12c08c1469338641addeaace88466798500))
* **api:** anchor admin log lookback to end_time and reject inverted windows ([d16d27c](https://github.com/stoa-platform/stoa/commit/d16d27c850f19815e2e02c8d893a646a03355f54))
* **api:** bind application-key fallback and subscription creation to the application tenant and owner (CAB-3049) ([2832839](https://github.com/stoa-platform/stoa/commit/283283927310d4d2f1e3f2218dd1f2adb73af766))
* **api:** correct inclusive Prometheus daily usage window ([f312dae](https://github.com/stoa-platform/stoa/commit/f312dae1967a704108594afb950c2ab2a926a4a5))
* **api:** correct inclusive Prometheus daily usage window ([5a2bcfe](https://github.com/stoa-platform/stoa/commit/5a2bcfec2854f67e64cebf208fc83a0287135496))
* **api:** derive default consumer logs start_time from end_time ([ba92ff7](https://github.com/stoa-platform/stoa/commit/ba92ff7cc3044a902b7f12b3068ff56036c283cb))
* **api:** derive default consumer logs start_time from end_time ([f683593](https://github.com/stoa-platform/stoa/commit/f683593e33c22906003383d63189dcfc98e94a69))
* **api:** disambiguate non-Latin API titles with a deterministic hash suffix ([c29c0e7](https://github.com/stoa-platform/stoa/commit/c29c0e7e66e532728950877891ca4edcc4ac08fb))
* **api:** disambiguate non-Latin API titles with a deterministic hash suffix ([1529ade](https://github.com/stoa-platform/stoa/commit/1529ade37d3bc6724930bbfa808fa5a325b73ca6))
* **api:** enforce tenant scoping on transaction detail lookup (CAB-2870) ([#3580](https://github.com/stoa-platform/stoa/issues/3580)) ([1b24ca5](https://github.com/stoa-platform/stoa/commit/1b24ca5d2315f8b4544b435385e141b624d39f72))
* **api:** enforce TTLCache capacity for small caches and preserve entries on overwrite ([07201af](https://github.com/stoa-platform/stoa/commit/07201aff697c63fff74b289275e522a3c77e44de))
* **api:** enforce TTLCache capacity for small caches and preserve entries on overwrite ([80790ec](https://github.com/stoa-platform/stoa/commit/80790ececd4e23faf40400e5a4de42522d8a2392))
* **api:** escape LogQL labels in recent activity queries ([d43a09d](https://github.com/stoa-platform/stoa/commit/d43a09d152daf027ccfa53427ad3ff1b220f5528))
* **api:** escape LogQL labels in recent activity queries ([4f83324](https://github.com/stoa-platform/stoa/commit/4f8332450955166c95b30c206e2ff0aaa1a91120))
* **api:** escape Slack mrkdwn in deployment failure notifications ([2272707](https://github.com/stoa-platform/stoa/commit/2272707e7ac1d9c7d06ca2314d6c39e36c3be8a6))
* **api:** escape Slack mrkdwn in deployment failure notifications ([33667d8](https://github.com/stoa-platform/stoa/commit/33667d87deda77704629ce6d65a4c2c09c5da4bd))
* **api:** escape user fields in Slack notification templates ([5224b2c](https://github.com/stoa-platform/stoa/commit/5224b2c4f6f5cb3d360721af2249746592bb717c))
* **api:** escape user fields in Slack notification templates ([ae4cf16](https://github.com/stoa-platform/stoa/commit/ae4cf165b48f881a0fb45c4492e535c154e70acb))
* **api:** fall back to api_id when deployment notification api_name is empty ([b4984aa](https://github.com/stoa-platform/stoa/commit/b4984aa39967880cb3cba1a986eebc12e7d78618))
* **api:** fall back to api_id when deployment notification api_name is empty ([0e300b1](https://github.com/stoa-platform/stoa/commit/0e300b19bf20c9bf9087a8a18d3a42630e3331ac))
* **api:** guard non-dict scalar entries in gateway metrics extraction ([2e8f69a](https://github.com/stoa-platform/stoa/commit/2e8f69affab9c80a2729fef7e6a46a242d2b31a5))
* **api:** guard non-dict scalar entries in gateway metrics extraction ([1b655ce](https://github.com/stoa-platform/stoa/commit/1b655cee657180682958d205d5f496e096538f2c))
* **api:** guard non-finite Prometheus values in _extract_tool_stats ([b233be3](https://github.com/stoa-platform/stoa/commit/b233be3553a735b1e121f16cde60fc35e9eca361))
* **api:** guard non-finite values in prometheus daily stats ([96b20e8](https://github.com/stoa-platform/stoa/commit/96b20e8ab3b925c3b4b46df5b4fe620b83582b73))
* **api:** guard non-finite values in prometheus daily stats ([c02f637](https://github.com/stoa-platform/stoa/commit/c02f637e87ca4797e759e008b1026e5474ede82f))
* **api:** handle negative infinity in Prometheus scalar extraction ([8c7781a](https://github.com/stoa-platform/stoa/commit/8c7781aacaa30e2ed27084c73556546fe18a6b43))
* **api:** handle negative infinity in Prometheus scalar extraction ([c73b526](https://github.com/stoa-platform/stoa/commit/c73b5268b82685992faad6e1daabbdd2b942c5d9))
* **api:** handle non-finite Prometheus tool counts ([d4c39ef](https://github.com/stoa-platform/stoa/commit/d4c39ef609f658869b7dcf6309f4b42033cc29fe))
* **api:** handle non-object JSON in admin log entries ([308ddd9](https://github.com/stoa-platform/stoa/commit/308ddd9f23dbaff1c077a320e1446a9a259fc883))
* **api:** handle non-object JSON in admin log entries ([0db989a](https://github.com/stoa-platform/stoa/commit/0db989a777d1efe3d318fa8eb329cfe081a1de3a))
* **api:** handle null audit latency percentiles ([e71ca82](https://github.com/stoa-platform/stoa/commit/e71ca82162d470a31fd69d982e4dc8837622eded))
* **api:** handle null transaction latency percentiles ([fafcabb](https://github.com/stoa-platform/stoa/commit/fafcabb29c2679a27b18e4e410fd8e3602e52e70))
* **api:** honor row limits in audit demo exports ([3f0b836](https://github.com/stoa-platform/stoa/commit/3f0b8369ec83e52e95d69348c357963042b9f623))
* **api:** honor row limits in audit demo exports ([ae32294](https://github.com/stoa-platform/stoa/commit/ae3229463bf8896cde91277032711a618487cc16))
* **api:** let Portal consumers subscribe and call with an application key (CAB-3049) ([6dc6d5f](https://github.com/stoa-platform/stoa/commit/6dc6d5f8dad5ada28cc9e96822fe674a74602341))
* **api:** let Portal consumers subscribe and call with an application key (CAB-3049) ([03345ce](https://github.com/stoa-platform/stoa/commit/03345ce67e6ba272e1f15cbc2956c9b0c03ec598))
* **api:** normalize accented UAC contract names to ASCII ([bb74f6a](https://github.com/stoa-platform/stoa/commit/bb74f6a4ec809a52a7cb01d78438b4d99c46eae2))
* **api:** normalize accented UAC contract names to ASCII ([0388942](https://github.com/stoa-platform/stoa/commit/0388942a4c41d446cd114ab86b251a758d471a72))
* **api:** normalize consumer log timestamps before range validation ([6fa79d5](https://github.com/stoa-platform/stoa/commit/6fa79d5042666b823b27fab60fc52351f1e00a95))
* **api:** normalize consumer log timestamps before range validation ([bb28eb8](https://github.com/stoa-platform/stoa/commit/bb28eb8ba88ee006c1dff481d5b5514d5a6dfc9b))
* **api:** omit internal fields from portal plans (CAB-3046) ([04aa3dc](https://github.com/stoa-platform/stoa/commit/04aa3dc0e07ba90772a3409d96b270ce80d14672))
* **api:** omit internal fields from portal plans (CAB-3046) ([6117bc4](https://github.com/stoa-platform/stoa/commit/6117bc4c339362d23206c719c464eae95006c8ce))
* **api:** parse Tempo durationMs without intermediate conversion ([7561400](https://github.com/stoa-platform/stoa/commit/7561400b8607ef890875e43e14b55af8ba9b9a5a))
* **api:** parse Tempo durationMs without intermediate conversion ([76c4414](https://github.com/stoa-platform/stoa/commit/76c4414b846879e00095b596d3f8a303267b6d8c))
* **api:** preserve falsy span attribute values in tempo mapper ([49acb07](https://github.com/stoa-platform/stoa/commit/49acb0722ee9ac3d720ed7ecd824accec2826539))
* **api:** preserve falsy span attribute values in tempo mapper ([864245d](https://github.com/stoa-platform/stoa/commit/864245dc02c64354364707fbc6aa099ba46551e3))
* **api:** preserve HTTP route in Tempo root span mapping ([d62281e](https://github.com/stoa-platform/stoa/commit/d62281e1649bf03d88b9eedcd6a6e85ecd393a22))
* **api:** preserve HTTP route in Tempo root span mapping ([e6667a6](https://github.com/stoa-platform/stoa/commit/e6667a6b2fc7c1c3d7553c28140914381a8d3ddc))
* **api:** preserve request IDs and latency in consumer log CSV exports ([b13996e](https://github.com/stoa-platform/stoa/commit/b13996eb6ca72fb1b1ae5562d0ac9844a23396bf))
* **api:** preserve request IDs and latency in consumer log CSV exports ([971384c](https://github.com/stoa-platform/stoa/commit/971384c79908ac9057c765c34b0fc49a600a1a44))
* **api:** preserve zero average duration in execution error taxonomy ([87db47f](https://github.com/stoa-platform/stoa/commit/87db47f7464c9ed2cd15c25e75f75f4db66a2102))
* **api:** preserve zero average duration in execution error taxonomy ([5f80d3f](https://github.com/stoa-platform/stoa/commit/5f80d3f3c9f357375be5dd820b4f218f94aefc0b))
* **api:** preserve zero duration_ms in TraceService.update_step ([2742ba8](https://github.com/stoa-platform/stoa/commit/2742ba8d1e67afb55213ffc0683781d7f719a975))
* **api:** preserve zero duration_ms in TraceService.update_step ([4af0c3c](https://github.com/stoa-platform/stoa/commit/4af0c3cbb33f628fd0ca4c166a96143d45ad97e0))
* **api:** preserve zero durations in AI session CSV exports ([5911955](https://github.com/stoa-platform/stoa/commit/5911955e7f4501baae82d326363515849b835f5a))
* **api:** preserve zero durations in AI session CSV exports ([430b711](https://github.com/stoa-platform/stoa/commit/430b7114ed83f2f7b8cc06afe8dc1919cf963e22))
* **api:** preserve zero timing averages in prospect metrics ([cf8add3](https://github.com/stoa-platform/stoa/commit/cf8add3499e5a18fa939a69807f5ee557aa456a2))
* **api:** preserve zero timing averages in prospect metrics ([ca441f4](https://github.com/stoa-platform/stoa/commit/ca441f4d4f24f79e240a29b5e4b6a8aa908e1e88))
* **api:** preserve zero-millisecond durations in diagnostic reports ([7226865](https://github.com/stoa-platform/stoa/commit/72268653136547df7541bb05801557387b2b2be5))
* **api:** preserve zero-millisecond durations in diagnostic reports ([b35c738](https://github.com/stoa-platform/stoa/commit/b35c738023add54e1d971145f8b1ac035a171d36))
* **api:** reject malformed OpenAPI 3.x versions during draft validation ([45208eb](https://github.com/stoa-platform/stoa/commit/45208eb31ecb73bef622f17261271c0ce80d8718))
* **api:** reject malformed OpenAPI 3.x versions during draft validation ([69a0a34](https://github.com/stoa-platform/stoa/commit/69a0a34eda89fb4c31651d5e3e8851487d726e95))
* **api:** reject non-finite Server-Timing durations ([79a40f6](https://github.com/stoa-platform/stoa/commit/79a40f690b2a1ca1f68081eb3829aeb82cb5b4cb))
* **api:** reject non-finite Server-Timing durations ([2b315d5](https://github.com/stoa-platform/stoa/commit/2b315d56c694f923da44f54d6c4995fdba1630f7))
* **api:** reject unsupported Swagger 2.x versions ([c21cc4c](https://github.com/stoa-platform/stoa/commit/c21cc4c9c0861c027c339108583759cefe7548ff))
* **api:** reject unsupported Swagger 2.x versions ([5edf587](https://github.com/stoa-platform/stoa/commit/5edf587816e51d48fcc1d23bf2293066db7ad55f))
* **api:** restrict chat token usage statistics to the requested number of calendar days ([5afcaa0](https://github.com/stoa-platform/stoa/commit/5afcaa07c7431a161e24bff0ec3318b11bc36e37))
* **api:** restrict chat token usage statistics to the requested number of calendar days ([8d140ab](https://github.com/stoa-platform/stoa/commit/8d140abf877842af6be9530d3a1c5c22e0916bd9))
* **api:** restrict openapi spec version validation to ASCII digits ([054a472](https://github.com/stoa-platform/stoa/commit/054a472af6db4f8d65930241f7a7836e78914cb4))
* **api:** restrict openapi spec version validation to ASCII digits ([de280d4](https://github.com/stoa-platform/stoa/commit/de280d4a0ec667323620f56d8524cd98a5e374fc))
* **api:** return subscription deadlines and stored OAuth identity (CAB-2971) ([868d05a](https://github.com/stoa-platform/stoa/commit/868d05ac2b31efa0df4469689057dbb269c22a90))
* **api:** scope LLM provider deletion to tenant ([3aab811](https://github.com/stoa-platform/stoa/commit/3aab81134d1ce504bee8f019ce4e934a654487f7))
* **api:** scope LLM provider deletion to tenant ([1e819fa](https://github.com/stoa-platform/stoa/commit/1e819fa53fe9d0ed0f9be0d80afac521c0b17ff8))
* **api:** skip malformed Loki entries without dropping subsequent logs ([5f56757](https://github.com/stoa-platform/stoa/commit/5f5675741c11988b3bd153414de94782555cb81f))
* **api:** skip malformed Loki entries without dropping subsequent logs ([8f52b3c](https://github.com/stoa-platform/stoa/commit/8f52b3c21b61a81516f4cf62b34305390c2b1818))
* **api:** skip malformed Loki streams without dropping valid entries ([a73c49a](https://github.com/stoa-platform/stoa/commit/a73c49aa62d5849a7e1eb635fde9832448813c11))
* **api:** skip malformed Loki streams without dropping valid entries ([74950b6](https://github.com/stoa-platform/stoa/commit/74950b6118b8c20cffc0f392531c27616464f044))
* **api:** skip non-sequence pairs in Loki log entry extraction ([e7f9465](https://github.com/stoa-platform/stoa/commit/e7f94656fbcef1e7152b77172e121dc880e40ede))
* **api:** skip non-sequence pairs in Loki log entry extraction ([77c55c2](https://github.com/stoa-platform/stoa/commit/77c55c24fc7a8983e95ea94c60ac889654186541))
* **api:** validate service filter in admin logs query ([25328c9](https://github.com/stoa-platform/stoa/commit/25328c9c52faad53e442a6dddc4a2c5033a2d644))
* **api:** validate service filter in admin logs query ([ed7e2dc](https://github.com/stoa-platform/stoa/commit/ed7e2dc38c88e192f9bf1c065ba6ec8b49c4ad2a))
* **api:** validate tenant_id filter before building LogQL query ([7f82318](https://github.com/stoa-platform/stoa/commit/7f8231851bd4b64fa4fa34bbbbffa373c6ab5b9c))
* **api:** validate tenant_id filter before building LogQL query ([c993834](https://github.com/stoa-platform/stoa/commit/c99383477777f6137ad576feb034798ef93bbbbc))
* **auth:** align tenant claim validation between API and gateway ([c3e323f](https://github.com/stoa-platform/stoa/commit/c3e323f12816dd4255fab6a294295d9cd384cd5c))
* **auth:** align tenant claim validation between API and gateway ([10aac5b](https://github.com/stoa-platform/stoa/commit/10aac5b6c8d6b94989538e72501e407b129b3b61))
* **auth:** require gateway identity for subscription validation ([1e0902a](https://github.com/stoa-platform/stoa/commit/1e0902a56640d6075d89c23e8282bf32b26fd3d7))
* **auth:** require gateway identity for subscription validation ([e4db4c7](https://github.com/stoa-platform/stoa/commit/e4db4c78591c74f59bf89aa2b87a47e57a19dcfe))
* **control-plane-api:** compute weighted average latency per API ([6401e07](https://github.com/stoa-platform/stoa/commit/6401e071f5c07174dcd1eada536e00408125c598))
* **control-plane-api:** compute weighted average latency per API ([e6ec68b](https://github.com/stoa-platform/stoa/commit/e6ec68b2660c0adeaf72a9c04e93924d8a2fe78d))
* **control-plane-api:** count OpenAPI TRACE operations in portal ([6e80dfc](https://github.com/stoa-platform/stoa/commit/6e80dfc857d9b30251e57514e5dd5bb946844ce9))
* **control-plane-api:** count OpenAPI TRACE operations in portal ([2117b58](https://github.com/stoa-platform/stoa/commit/2117b5896eec9ba0074dd472fce175431ee5017d))
* **control-plane-api:** mask connector URLs and credentials in exports, logs, and validation errors ([147e85e](https://github.com/stoa-platform/stoa/commit/147e85e86d7fe8cf4da91b740d9d0ba8f3b696f8))
* **control-plane-api:** mask connector URLs and credentials in exports, logs, and validation errors ([eea76be](https://github.com/stoa-platform/stoa/commit/eea76bedaa4fbc26be2ee3799124c114a57736c1))
* **control-plane-api:** return 422 for invalid backend API status filter ([6139012](https://github.com/stoa-platform/stoa/commit/6139012c47e53c267ab9a01a2dec67a2b83a0ddb))
* **control-plane-api:** return 422 for invalid backend API status filter ([397dc6d](https://github.com/stoa-platform/stoa/commit/397dc6dede124c4c3a63b600bd1bc97797eaf2ad))
* **control-plane:** apply ticket acceptance criteria (CAB-2762) ([c082241](https://github.com/stoa-platform/stoa/commit/c082241dc4b611464e1ce743ab87eaae4ebabcfa))
* **control-plane:** apply ticket acceptance criteria (CAB-2762) ([a1d194b](https://github.com/stoa-platform/stoa/commit/a1d194b705c36bebf800dd6d60b961bbf73ddd33))
* **control-plane:** apply ticket acceptance criteria (CAB-3031) ([2958da5](https://github.com/stoa-platform/stoa/commit/2958da594b1ab81266f47fa5660326dbaaf6e679))
* **control-plane:** apply ticket acceptance criteria (CAB-3032) ([e385b36](https://github.com/stoa-platform/stoa/commit/e385b36b79975bcbb3dfeac12b6187caba23c041))
* **control-plane:** apply ticket acceptance criteria (CAB-3032) ([38a5e27](https://github.com/stoa-platform/stoa/commit/38a5e27d5f8e2fdf08602c0b0889a6fde0b90014))
* **control-plane:** apply ticket acceptance criteria (CAB-3032) ([6fa6235](https://github.com/stoa-platform/stoa/commit/6fa6235cc07035c14f6c4a04e5bb319151e718af))
* **control-plane:** apply ticket acceptance criteria (CAB-3032) ([456945b](https://github.com/stoa-platform/stoa/commit/456945b29345d298d31924d3c00d537d22a7149f))
* **control-plane:** apply ticket acceptance criteria (CAB-3033) ([6db716d](https://github.com/stoa-platform/stoa/commit/6db716dc61cf91069ac57147d9c0d1df3e4e6b3a))
* **control-plane:** apply ticket acceptance criteria (CAB-3033) ([dbfbac3](https://github.com/stoa-platform/stoa/commit/dbfbac3bf4183c8738abcaca77ead0b80dcb6e58))
* **control-plane:** apply ticket acceptance criteria (CAB-3034) ([205cd7f](https://github.com/stoa-platform/stoa/commit/205cd7fd6ab93b99dbd2a0b9a22ab598734d133e))
* **control-plane:** apply ticket acceptance criteria (CAB-3034) ([57c52a9](https://github.com/stoa-platform/stoa/commit/57c52a91cbb8dd580e420a831f96f27ae6e22e47))
* **control-plane:** apply ticket acceptance criteria (CAB-3035) ([e0f57eb](https://github.com/stoa-platform/stoa/commit/e0f57ebdaaa8a34ff090e4c265f459c4230d803f))
* **control-plane:** apply ticket acceptance criteria (CAB-3035) ([2cd5111](https://github.com/stoa-platform/stoa/commit/2cd5111e7bcdbd98363e9dbe1795119363420704))
* **control-plane:** apply ticket acceptance criteria (CAB-3036) ([b16ec4b](https://github.com/stoa-platform/stoa/commit/b16ec4b9933d03dfffacca2e5e16417d7b59ee2d))
* **control-plane:** apply ticket acceptance criteria (CAB-3036) ([a53500b](https://github.com/stoa-platform/stoa/commit/a53500ba19596630be07af2ed792661935fda463))
* **control-plane:** apply ticket acceptance criteria (CAB-3036) ([e72569a](https://github.com/stoa-platform/stoa/commit/e72569a36e1768592fa157a9b55794e08afc5361))
* **control-plane:** apply ticket acceptance criteria (CAB-3037) ([b787f35](https://github.com/stoa-platform/stoa/commit/b787f358e9ddb96fe57def85ae7455625ef64a69))
* **control-plane:** apply ticket acceptance criteria (CAB-3037) ([60d08d9](https://github.com/stoa-platform/stoa/commit/60d08d92c1917a9830f48beedb3c8aafa92e0db5))
* **control-plane:** apply ticket acceptance criteria (CAB-3043) ([80a6dcc](https://github.com/stoa-platform/stoa/commit/80a6dcc634fca4215ee28d285c2a2161f4e83841))
* **control-plane:** apply ticket acceptance criteria (CAB-3043) ([d678592](https://github.com/stoa-platform/stoa/commit/d678592e486b0e77cdcab2b2740e4343793f3466))
* **control-plane:** apply ticket acceptance criteria (CAB-3043) ([3554713](https://github.com/stoa-platform/stoa/commit/35547138aea8e0e0a64a9c5b659d94c69f142183))
* **control-plane:** apply ticket acceptance criteria (CAB-3050) ([1f3f2f4](https://github.com/stoa-platform/stoa/commit/1f3f2f4e85e0f713e7aff5e0d15615fc6ebc93e6))
* **control-plane:** apply ticket acceptance criteria (CAB-3050) ([a077d53](https://github.com/stoa-platform/stoa/commit/a077d5397f3e064e0bea7818b2177ad7b937cde5))
* **control-plane:** bound guardrails events query params (CAB-2767) ([2c5aed2](https://github.com/stoa-platform/stoa/commit/2c5aed27c0f57b426e0a1b9f1ac0a01e7d31d9d3))
* **control-plane:** bound guardrails events query params (CAB-2767) ([96479d1](https://github.com/stoa-platform/stoa/commit/96479d1422c52fdd4b63e53d91783040337d358d))
* **control-plane:** control plane fix (CAB-2852) ([#3441](https://github.com/stoa-platform/stoa/issues/3441)) ([824224d](https://github.com/stoa-platform/stoa/commit/824224d8373b08a50073563cd12016ba0f02484d))
* **control-plane:** control plane rate limit policy (CAB-2861) ([#3550](https://github.com/stoa-platform/stoa/issues/3550)) ([f0ce752](https://github.com/stoa-platform/stoa/commit/f0ce7521a9fbe1f6e7bf510996a3128d040eda64))
* **control-plane:** control plane rate limit policy (CAB-2862) ([#3547](https://github.com/stoa-platform/stoa/issues/3547)) ([697c1d6](https://github.com/stoa-platform/stoa/commit/697c1d65d168846dc087215bbdfa104419597f0e))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([e4559d8](https://github.com/stoa-platform/stoa/commit/e4559d82437b4df9875f4650849147d20e248a00))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([4380140](https://github.com/stoa-platform/stoa/commit/4380140f5dcaee5d13b02a09a09cf808601930ec))
* **control-plane:** keep Kong rate limits at or below the requested rate (CAB-2956) ([#3532](https://github.com/stoa-platform/stoa/issues/3532)) ([ed39b4b](https://github.com/stoa-platform/stoa/commit/ed39b4bc89451d699bd76aa51a9126eeae28ccc6))
* **control-plane:** list admin endpoint (CAB-2974) ([#3544](https://github.com/stoa-platform/stoa/issues/3544)) ([0382c42](https://github.com/stoa-platform/stoa/commit/0382c421d82e7692dabf263e570c40a980086721))
* **control-plane:** require auth on certificate endpoints (CAB-2768) ([693f4e1](https://github.com/stoa-platform/stoa/commit/693f4e160673d68d90e211fe95b4cea4139b9aa8))
* **control-plane:** require auth on certificate endpoints (CAB-2768) ([d0014f7](https://github.com/stoa-platform/stoa/commit/d0014f7b9f722deb58fd4feee90c71877d25cb8f))
* **control-plane:** require explicit allowed flag on tool permission writes ([c456f60](https://github.com/stoa-platform/stoa/commit/c456f6029b8d3f753b15d15acbbcdcc815f446d6))
* **control-plane:** require explicit allowed flag on tool permission writes ([fa8ed47](https://github.com/stoa-platform/stoa/commit/fa8ed47eee65c7eae50b24e6110ce8283c014d01))
* cover authentication parity between route push and reload (CAB-2969) ([fa23d60](https://github.com/stoa-platform/stoa/commit/fa23d60ec8df2b08b2c81ad79c8706a1a51532c5))
* cover authentication parity between route push and reload (CAB-2969) ([997a391](https://github.com/stoa-platform/stoa/commit/997a3913ccf3af64ad95f799116a44bab5fefb2a))
* cover missing API during promotion auto-deploy (CAB-2905) ([b6bf7d0](https://github.com/stoa-platform/stoa/commit/b6bf7d01a6231dc61f87fa8681143e5c38036c9d))
* keep Kafka publishing off the event loop (CAB-2269) ([#3629](https://github.com/stoa-platform/stoa/issues/3629)) ([6744a7d](https://github.com/stoa-platform/stoa/commit/6744a7d1e46c86ca059e5273dd2eee6b5ce0f0c4))
* limit new tenant IDs to 64 characters (CAB-2686) ([#3631](https://github.com/stoa-platform/stoa/issues/3631)) ([b3698a6](https://github.com/stoa-platform/stoa/commit/b3698a6e4ffaeaff797914519927016a885078aa))
* **security:** combine gateway and runtime dependency fixes ([#3563](https://github.com/stoa-platform/stoa/issues/3563)) ([d7ecbf2](https://github.com/stoa-platform/stoa/commit/d7ecbf2fb09e7327b8d62505c47ce94d4c1eae0b))
* **ui:** align tool permission matrix with deny-by-default ([e5f7b60](https://github.com/stoa-platform/stoa/commit/e5f7b60de91f730dddebe05a190e6e331c45139c))
* **ui:** align tool permission matrix with deny-by-default ([6d84185](https://github.com/stoa-platform/stoa/commit/6d84185ef6be27d669156b814d42e63b04be9329))

## [1.22.7](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.6...control-plane-api-v1.22.7) (2026-12-18)


### Bug Fixes

* **auth:** require gateway identity for subscription validation ([1e0902a](https://github.com/stoa-platform/stoa/commit/1e0902a56640d6075d89c23e8282bf32b26fd3d7))
* **auth:** require gateway identity for subscription validation ([e4db4c7](https://github.com/stoa-platform/stoa/commit/e4db4c78591c74f59bf89aa2b87a47e57a19dcfe))
* **control-plane:** bound guardrails events query params (CAB-2767) ([2c5aed2](https://github.com/stoa-platform/stoa/commit/2c5aed27c0f57b426e0a1b9f1ac0a01e7d31d9d3))
* **control-plane:** bound guardrails events query params (CAB-2767) ([96479d1](https://github.com/stoa-platform/stoa/commit/96479d1422c52fdd4b63e53d91783040337d358d))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([e4559d8](https://github.com/stoa-platform/stoa/commit/e4559d82437b4df9875f4650849147d20e248a00))
* **control-plane:** guard outbound contract fetches (CAB-2777) ([4380140](https://github.com/stoa-platform/stoa/commit/4380140f5dcaee5d13b02a09a09cf808601930ec))
* **control-plane:** require auth on certificate endpoints (CAB-2768) ([693f4e1](https://github.com/stoa-platform/stoa/commit/693f4e160673d68d90e211fe95b4cea4139b9aa8))
* **control-plane:** require auth on certificate endpoints (CAB-2768) ([d0014f7](https://github.com/stoa-platform/stoa/commit/d0014f7b9f722deb58fd4feee90c71877d25cb8f))

## [1.22.6](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.5...control-plane-api-v1.22.6) (2026-12-17)


### Bug Fixes

* address review findings (CAB-3034) ([d7cfbf9](https://github.com/stoa-platform/stoa/commit/d7cfbf910916358fedfeb2c48bcc861e961c6dbb))
* **api:** bind application-key fallback and subscription creation to the application tenant and owner (CAB-3049) ([2832839](https://github.com/stoa-platform/stoa/commit/283283927310d4d2f1e3f2218dd1f2adb73af766))
* **api:** let Portal consumers subscribe and call with an application key (CAB-3049) ([6dc6d5f](https://github.com/stoa-platform/stoa/commit/6dc6d5f8dad5ada28cc9e96822fe674a74602341))
* **api:** let Portal consumers subscribe and call with an application key (CAB-3049) ([03345ce](https://github.com/stoa-platform/stoa/commit/03345ce67e6ba272e1f15cbc2956c9b0c03ec598))
* **api:** omit internal fields from portal plans (CAB-3046) ([04aa3dc](https://github.com/stoa-platform/stoa/commit/04aa3dc0e07ba90772a3409d96b270ce80d14672))
* **api:** omit internal fields from portal plans (CAB-3046) ([6117bc4](https://github.com/stoa-platform/stoa/commit/6117bc4c339362d23206c719c464eae95006c8ce))
* **control-plane:** apply ticket acceptance criteria (CAB-3034) ([205cd7f](https://github.com/stoa-platform/stoa/commit/205cd7fd6ab93b99dbd2a0b9a22ab598734d133e))
* **control-plane:** apply ticket acceptance criteria (CAB-3034) ([57c52a9](https://github.com/stoa-platform/stoa/commit/57c52a91cbb8dd580e420a831f96f27ae6e22e47))
* **control-plane:** apply ticket acceptance criteria (CAB-3035) ([e0f57eb](https://github.com/stoa-platform/stoa/commit/e0f57ebdaaa8a34ff090e4c265f459c4230d803f))
* **control-plane:** apply ticket acceptance criteria (CAB-3035) ([2cd5111](https://github.com/stoa-platform/stoa/commit/2cd5111e7bcdbd98363e9dbe1795119363420704))
* **control-plane:** apply ticket acceptance criteria (CAB-3036) ([b16ec4b](https://github.com/stoa-platform/stoa/commit/b16ec4b9933d03dfffacca2e5e16417d7b59ee2d))
* **control-plane:** apply ticket acceptance criteria (CAB-3036) ([a53500b](https://github.com/stoa-platform/stoa/commit/a53500ba19596630be07af2ed792661935fda463))
* **control-plane:** apply ticket acceptance criteria (CAB-3036) ([e72569a](https://github.com/stoa-platform/stoa/commit/e72569a36e1768592fa157a9b55794e08afc5361))
* **control-plane:** apply ticket acceptance criteria (CAB-3037) ([b787f35](https://github.com/stoa-platform/stoa/commit/b787f358e9ddb96fe57def85ae7455625ef64a69))
* **control-plane:** apply ticket acceptance criteria (CAB-3037) ([60d08d9](https://github.com/stoa-platform/stoa/commit/60d08d92c1917a9830f48beedb3c8aafa92e0db5))
* **control-plane:** apply ticket acceptance criteria (CAB-3050) ([1f3f2f4](https://github.com/stoa-platform/stoa/commit/1f3f2f4e85e0f713e7aff5e0d15615fc6ebc93e6))
* **control-plane:** apply ticket acceptance criteria (CAB-3050) ([a077d53](https://github.com/stoa-platform/stoa/commit/a077d5397f3e064e0bea7818b2177ad7b937cde5))

## [1.22.5](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.4...control-plane-api-v1.22.5) (2026-12-15)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-3033) ([6db716d](https://github.com/stoa-platform/stoa/commit/6db716dc61cf91069ac57147d9c0d1df3e4e6b3a))
* **control-plane:** apply ticket acceptance criteria (CAB-3033) ([dbfbac3](https://github.com/stoa-platform/stoa/commit/dbfbac3bf4183c8738abcaca77ead0b80dcb6e58))

## [1.22.4](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.3...control-plane-api-v1.22.4) (2026-12-15)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-3032) ([e385b36](https://github.com/stoa-platform/stoa/commit/e385b36b79975bcbb3dfeac12b6187caba23c041))

## [1.22.3](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.2...control-plane-api-v1.22.3) (2026-12-15)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-3043) ([80a6dcc](https://github.com/stoa-platform/stoa/commit/80a6dcc634fca4215ee28d285c2a2161f4e83841))

## [1.22.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.1...control-plane-api-v1.22.2) (2026-12-15)


### Bug Fixes

* address review findings (CAB-3031) ([4bf4180](https://github.com/stoa-platform/stoa/commit/4bf41809820bbc011f86cc00707046a18f917b08))
* **control-plane:** apply ticket acceptance criteria (CAB-3031) ([2958da5](https://github.com/stoa-platform/stoa/commit/2958da594b1ab81266f47fa5660326dbaaf6e679))

## [1.22.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.22.0...control-plane-api-v1.22.1) (2026-12-15)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-2762) ([c082241](https://github.com/stoa-platform/stoa/commit/c082241dc4b611464e1ce743ab87eaae4ebabcfa))
* **control-plane:** apply ticket acceptance criteria (CAB-2762) ([a1d194b](https://github.com/stoa-platform/stoa/commit/a1d194b705c36bebf800dd6d60b961bbf73ddd33))

## [1.22.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.21.0...control-plane-api-v1.22.0) (2026-12-15)


### Features

* enforce consumer subscriptions on authenticated published routes (CAB-2971) ([85941cb](https://github.com/stoa-platform/stoa/commit/85941cb7985ebe1d97f460da9ea33319235fe2e4))


### Bug Fixes

* **api:** return subscription deadlines and stored OAuth identity (CAB-2971) ([868d05a](https://github.com/stoa-platform/stoa/commit/868d05ac2b31efa0df4469689057dbb269c22a90))
* cover missing API during promotion auto-deploy (CAB-2905) ([b6bf7d0](https://github.com/stoa-platform/stoa/commit/b6bf7d01a6231dc61f87fa8681143e5c38036c9d))
* limit new tenant IDs to 64 characters (CAB-2686) ([#3631](https://github.com/stoa-platform/stoa/issues/3631)) ([b3698a6](https://github.com/stoa-platform/stoa/commit/b3698a6e4ffaeaff797914519927016a885078aa))

## [1.21.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.20.0...control-plane-api-v1.21.0) (2026-12-14)


### Features

* **api:** fill portal api detail deployments from gateway (CAB-3012) ([#3592](https://github.com/stoa-platform/stoa/issues/3592)) ([84040ca](https://github.com/stoa-platform/stoa/commit/84040ca991887f5d02dcb0836f0ae42ab5cc22d8))


### Bug Fixes

* **api:** accept legacy rate-limit keys in webmethods mapper (CAB-2955) ([#3591](https://github.com/stoa-platform/stoa/issues/3591)) ([1fb40ae](https://github.com/stoa-platform/stoa/commit/1fb40ae7143833902e6958f697c560a7bbcfcfd9))

## [1.20.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.19.2...control-plane-api-v1.20.0) (2026-12-14)


### Features

* **api:** mark routes sent to the gateway as requiring authentication (CAB-2969) ([#3584](https://github.com/stoa-platform/stoa/issues/3584)) ([014f183](https://github.com/stoa-platform/stoa/commit/014f183970e0c2dde846e9464ab1176661095559))

## [1.19.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.19.1...control-plane-api-v1.19.2) (2026-12-10)


### Bug Fixes

* **api:** enforce tenant scoping on transaction detail lookup (CAB-2870) ([#3580](https://github.com/stoa-platform/stoa/issues/3580)) ([1b24ca5](https://github.com/stoa-platform/stoa/commit/1b24ca5d2315f8b4544b435385e141b624d39f72))
* **control-plane:** control plane rate limit policy (CAB-2861) ([#3550](https://github.com/stoa-platform/stoa/issues/3550)) ([f0ce752](https://github.com/stoa-platform/stoa/commit/f0ce7521a9fbe1f6e7bf510996a3128d040eda64))

## [1.19.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.19.0...control-plane-api-v1.19.1) (2026-12-07)


### Bug Fixes

* **security:** combine gateway and runtime dependency fixes ([#3563](https://github.com/stoa-platform/stoa/issues/3563)) ([d7ecbf2](https://github.com/stoa-platform/stoa/commit/d7ecbf2fb09e7327b8d62505c47ce94d4c1eae0b))

## [1.19.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.18.0...control-plane-api-v1.19.0) (2026-12-04)


### Features

* **control-plane:** deployment endpoints path (CAB-2975) ([#3552](https://github.com/stoa-platform/stoa/issues/3552)) ([a97bd9c](https://github.com/stoa-platform/stoa/commit/a97bd9cf19a3515eb70e5c3aec4988365e5bd03f))

## [1.18.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.8...control-plane-api-v1.18.0) (2026-12-04)


### Features

* **control-plane:** add seed profile to skip demo gateway and API seeds (CAB-2980) ([#3537](https://github.com/stoa-platform/stoa/issues/3537)) ([b68a5cb](https://github.com/stoa-platform/stoa/commit/b68a5cb48cd45bcac02792c1c8889a9ce19eebab))


### Bug Fixes

* **control-plane:** control plane rate limit policy (CAB-2862) ([#3547](https://github.com/stoa-platform/stoa/issues/3547)) ([697c1d6](https://github.com/stoa-platform/stoa/commit/697c1d65d168846dc087215bbdfa104419597f0e))
* **control-plane:** list admin endpoint (CAB-2974) ([#3544](https://github.com/stoa-platform/stoa/issues/3544)) ([0382c42](https://github.com/stoa-platform/stoa/commit/0382c421d82e7692dabf263e570c40a980086721))

## [1.17.8](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.7...control-plane-api-v1.17.8) (2026-12-04)


### Bug Fixes

* **control-plane:** keep Kong rate limits at or below the requested rate (CAB-2956) ([#3532](https://github.com/stoa-platform/stoa/issues/3532)) ([ed39b4b](https://github.com/stoa-platform/stoa/commit/ed39b4bc89451d699bd76aa51a9126eeae28ccc6))

## [1.17.7](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.6...control-plane-api-v1.17.7) (2026-12-03)


### Bug Fixes

* **control-plane:** control plane fix (CAB-2852) ([#3441](https://github.com/stoa-platform/stoa/issues/3441)) ([824224d](https://github.com/stoa-platform/stoa/commit/824224d8373b08a50073563cd12016ba0f02484d))

## [1.17.6](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.5...control-plane-api-v1.17.6) (2026-12-02)


### Bug Fixes

* **control-plane:** control plane keep webhook tasks log (CAB-2792) ([#3375](https://github.com/stoa-platform/stoa/issues/3375)) ([3c39964](https://github.com/stoa-platform/stoa/commit/3c3996416579b4dbee972b2dc9c30e28b9819fe1))
* **control-plane:** usage admin (CAB-2800) ([#3377](https://github.com/stoa-platform/stoa/issues/3377)) ([2cb16e8](https://github.com/stoa-platform/stoa/commit/2cb16e84c0820a872e51ac45259365d7aa347329))

## [1.17.5](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.4...control-plane-api-v1.17.5) (2026-12-02)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-2782) ([#3361](https://github.com/stoa-platform/stoa/issues/3361)) ([e82f34e](https://github.com/stoa-platform/stoa/commit/e82f34ec6e5e51a2968d19493f95c33e93ee00dd))

## [1.17.4](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.3...control-plane-api-v1.17.4) (2026-12-02)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-2763) ([#3345](https://github.com/stoa-platform/stoa/issues/3345)) ([ebe60dd](https://github.com/stoa-platform/stoa/commit/ebe60dd2a0e986e3be7ce301a486c281fcefbf90))
* **control-plane:** apply ticket acceptance criteria (CAB-2774) ([#3350](https://github.com/stoa-platform/stoa/issues/3350)) ([3fa222b](https://github.com/stoa-platform/stoa/commit/3fa222bb78c3b65bc57ba19f07749b1b25a5995f))

## [1.17.3](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.2...control-plane-api-v1.17.3) (2026-12-02)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-2764) ([#3343](https://github.com/stoa-platform/stoa/issues/3343)) ([54c4713](https://github.com/stoa-platform/stoa/commit/54c471369aba0c0bdd0c7b1165887f2ced792a31))

## [1.17.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.1...control-plane-api-v1.17.2) (2026-12-02)


### Bug Fixes

* **control-plane:** apply ticket acceptance criteria (CAB-2758) ([#3325](https://github.com/stoa-platform/stoa/issues/3325)) ([43e5d2b](https://github.com/stoa-platform/stoa/commit/43e5d2b3b22bdc06d5c3e795d1ab82ac94692b4f))

## [1.17.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.17.0...control-plane-api-v1.17.1) (2026-12-02)


### Bug Fixes

* **control-plane:** control plane make admin tenant routes (CAB-2747) ([#3316](https://github.com/stoa-platform/stoa/issues/3316)) ([26f918e](https://github.com/stoa-platform/stoa/commit/26f918e17d1c6ebd7f1cb229083ec247a9c9f82f))

## [1.17.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.16.4...control-plane-api-v1.17.0) (2026-12-01)


### Features

* **control-plane:** add Prometheus counter for tenant deprovisioning failures (CAB-2734) ([#3306](https://github.com/stoa-platform/stoa/issues/3306)) ([49e0a85](https://github.com/stoa-platform/stoa/commit/49e0a8525c3716e0ea50b7f67091a2a4d0deadef))


### Bug Fixes

* **control-plane:** hide backend credentials in the connector admin (CAB-2395) ([#3299](https://github.com/stoa-platform/stoa/issues/3299)) ([e10360c](https://github.com/stoa-platform/stoa/commit/e10360c5a29edf43864a89abff4057ca91151da1))
* **gateway:** apply ticket acceptance criteria (CAB-2729) ([#3305](https://github.com/stoa-platform/stoa/issues/3305)) ([62efacc](https://github.com/stoa-platform/stoa/commit/62efacc3fe7f54c5289d610f5fbc123d606defa3))

## [1.16.4](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.16.3...control-plane-api-v1.16.4) (2026-12-01)


### Bug Fixes

* **control-plane:** prompt with tenant model (CAB-2718) ([#3286](https://github.com/stoa-platform/stoa/issues/3286)) ([e1284a4](https://github.com/stoa-platform/stoa/commit/e1284a4b95cd907c4bb04b5f16842c6a3927047b))

## [1.16.3](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.16.2...control-plane-api-v1.16.3) (2026-11-30)


### Bug Fixes

* **api:** widen tenant id columns to 128 characters ([#3278](https://github.com/stoa-platform/stoa/issues/3278)) ([eb29d2b](https://github.com/stoa-platform/stoa/commit/eb29d2b2dc4ffc448f2dae1dda953f82fe4df056))

## [1.16.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.16.1...control-plane-api-v1.16.2) (2026-11-30)


### Bug Fixes

* **control-plane:** update control plane behavior ([#3277](https://github.com/stoa-platform/stoa/issues/3277)) ([fa26969](https://github.com/stoa-platform/stoa/commit/fa269690e10cc3733ac9737adf6caf6b50372a8a))

## [1.16.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.16.0...control-plane-api-v1.16.1) (2026-11-30)


### Bug Fixes

* update implementation ([#3269](https://github.com/stoa-platform/stoa/issues/3269)) ([47c5535](https://github.com/stoa-platform/stoa/commit/47c5535fad5e3492d47d4780ca38181114d47c6d))

## [1.16.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.15.1...control-plane-api-v1.16.0) (2026-11-29)


### Features

* **api:** optional startup refusal and pre-deployment check for the backend encryption key ([#3239](https://github.com/stoa-platform/stoa/issues/3239)) ([ce2b0e8](https://github.com/stoa-platform/stoa/commit/ce2b0e8ad38b08d8399c612f804c7ca81badabf6))


### Bug Fixes

* **api:** bound secret-store checks in readiness and client timeout ([#3238](https://github.com/stoa-platform/stoa/issues/3238)) ([c94a5ae](https://github.com/stoa-platform/stoa/commit/c94a5ae6d0f322f9c15b9c7b592d2911dbe3063f))
* **api:** refuse MCP server writes when credentials cannot be stored ([#3240](https://github.com/stoa-platform/stoa/issues/3240)) ([e6c1ac3](https://github.com/stoa-platform/stoa/commit/e6c1ac3848d3b09ee11efd0e003ee5cd4e3d27d5))
* **cp-api:** forward inbound auth and public flag to gateway contracts ([#3233](https://github.com/stoa-platform/stoa/issues/3233)) ([00d61bd](https://github.com/stoa-platform/stoa/commit/00d61bd79d6bd78e0b2fd3c298a606334109ac74))

## [1.15.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.15.0...control-plane-api-v1.15.1) (2026-11-23)


### Bug Fixes

* inject the release tag version into component images ([#3216](https://github.com/stoa-platform/stoa/issues/3216)) ([4e91528](https://github.com/stoa-platform/stoa/commit/4e91528d49285907d8a3d1d6ee73d6905b107c25))

## [1.15.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.14.1...control-plane-api-v1.15.0) (2026-11-22)


### Features

* **api:** add a monotonic tool policy version ([#3030](https://github.com/stoa-platform/stoa/issues/3030)) ([0aea220](https://github.com/stoa-platform/stoa/commit/0aea22060bf1be92a2309e52a804746baa76b76a))
* **api:** add a stable uuid column to tenants ([#3038](https://github.com/stoa-platform/stoa/issues/3038)) ([0962f50](https://github.com/stoa-platform/stoa/commit/0962f506ddf9d2b88f7efdfdea2d22e3ddb13741))
* **api:** add an audit emit endpoint ([#2793](https://github.com/stoa-platform/stoa/issues/2793)) ([3450b0e](https://github.com/stoa-platform/stoa/commit/3450b0e8e411857aaa2df70c0fe505bc792d0859))
* **api:** add compact policy artifact signing ([#3031](https://github.com/stoa-platform/stoa/issues/3031)) ([b1f90fc](https://github.com/stoa-platform/stoa/commit/b1f90fc3c6b9d86bd3b1637cf16718f6a0b3cc71))
* **api:** add issuer, audience and tenant uuid to tool policy ([#3040](https://github.com/stoa-platform/stoa/issues/3040)) ([e14852f](https://github.com/stoa-platform/stoa/commit/e14852f1a696cd6bdae3df7caeaa171391b4053a))
* **api:** add per-tenant tool policy snapshot service ([#3036](https://github.com/stoa-platform/stoa/issues/3036)) ([41136f8](https://github.com/stoa-platform/stoa/commit/41136f828f7d0ecd5a3f7919924e43046f650dcb))
* **api:** add audit immutability and pseudonymization migration ([#2780](https://github.com/stoa-platform/stoa/issues/2780)) ([41e03dd](https://github.com/stoa-platform/stoa/commit/41e03dd2cb43974f643153396e3aa25f3cabf7f4))
* **api:** lifecycle SSE propagation and Envoy policy translation ([592a731](https://github.com/stoa-platform/stoa/commit/592a731a6599611e6b08894e3d3bca83d242b6bb))
* **api:** validate tool permission policy bounds ([#3026](https://github.com/stoa-platform/stoa/issues/3026)) ([03a7956](https://github.com/stoa-platform/stoa/commit/03a7956230648d5d5d74cb1da1465bf63b8d0030))
* **auth:** read bootstrap input privately and exercise contracts in CI ([89b85a0](https://github.com/stoa-platform/stoa/commit/89b85a0ad9f68f5760c9f734a3c4afa9f992c5bf))
* **auth:** require invitations for self-service signup by default ([b72d08b](https://github.com/stoa-platform/stoa/commit/b72d08b2751faf5947d2eb3a946705b6c7d0dea1))
* **cp-api:** serve signed tool-policy artifacts ([#3100](https://github.com/stoa-platform/stoa/issues/3100)) ([fb2db91](https://github.com/stoa-platform/stoa/commit/fb2db91bbf896bcb150d04e4ddb06d0a440adc43))
* **deploy:** add OpenBao to reference deployments and an hvac CI test ([#3133](https://github.com/stoa-platform/stoa/issues/3133)) ([feb63d9](https://github.com/stoa-platform/stoa/commit/feb63d927e5d3445e2d66b7db5cb800ef18a7c84))
* **migration:** generate Camel XML from synthetic constant-map flows ([#3096](https://github.com/stoa-platform/stoa/issues/3096)) ([1c99a76](https://github.com/stoa-platform/stoa/commit/1c99a76d0345356ce16d0b20aade2c61e1fc8c21))

### Bug Fixes

* **api:** apply tenant access checks ([d1d16b9](https://github.com/stoa-platform/stoa/commit/d1d16b91e455149157a7ce8573816a13448c8f2d))
* **api:** block lifecycle production deploys without git commit ([#3108](https://github.com/stoa-platform/stoa/issues/3108)) ([d07feea](https://github.com/stoa-platform/stoa/commit/d07feeacecf504b87e0ac378e635cf3e985295a0))
* **api:** deprovision retry loop with DEPROVISIONING_FAILED state ([#2782](https://github.com/stoa-platform/stoa/issues/2782)) ([90a0aa9](https://github.com/stoa-platform/stoa/commit/90a0aa99ac4b7f9710150a1c550802dfb6b90f72))
* **api:** distinguish operator calls in audit records ([854455b](https://github.com/stoa-platform/stoa/commit/854455b2907a145d3bba944f94efb2c7b64da636))
* **api:** drop the OAuth client id from the subscription creation log ([#3189](https://github.com/stoa-platform/stoa/issues/3189)) ([37e6869](https://github.com/stoa-platform/stoa/commit/37e68691dda1cd7d7d85429078c2974d0c52cd7a))
* **api:** emit webhooks on subscription suspend and reactivate ([#2784](https://github.com/stoa-platform/stoa/issues/2784)) ([6c4c0ea](https://github.com/stoa-platform/stoa/commit/6c4c0eae058140541789393aac326ec9c1b2630b))
* **api:** enforce write roles on tenant CRUD endpoints ([#3061](https://github.com/stoa-platform/stoa/issues/3061)) ([f7401e6](https://github.com/stoa-platform/stoa/commit/f7401e62353c84a566c57666759df22908780099))
* **api:** guard consumer lifecycle and certificate writes ([#3072](https://github.com/stoa-platform/stoa/issues/3072)) ([99d7143](https://github.com/stoa-platform/stoa/commit/99d71433e7cd3c1d72ce066d97cfd67562ce3dc0))
* **api:** isolate Swagger and ReDoc CSP from the API ([#3148](https://github.com/stoa-platform/stoa/issues/3148)) ([93ed7df](https://github.com/stoa-platform/stoa/commit/93ed7df1bcb6144ee058eb3c0965aa51437da653))
* **api:** preserve audit privacy state during migration rollback ([#3124](https://github.com/stoa-platform/stoa/issues/3124)) ([29b21c8](https://github.com/stoa-platform/stoa/commit/29b21c83295cec7cf396786e8ee87d64d5eee4f4))
* **api:** protect internal gateway reads ([05e8d0f](https://github.com/stoa-platform/stoa/commit/05e8d0f3823ade91a7537675f495c99e66dd68b9))
* **api:** recover existing Keycloak tenant provisioning ([#2940](https://github.com/stoa-platform/stoa/issues/2940)) ([9d18a09](https://github.com/stoa-platform/stoa/commit/9d18a096926b3451ebca931f85ce2cec8e53f993))
* **api:** refuse non-public targets in discovery URL detection (SSRF) ([#3182](https://github.com/stoa-platform/stoa/issues/3182)) ([d185513](https://github.com/stoa-platform/stoa/commit/d185513fd77fa7f4f00e6ca2013db270de42f025))
* **api:** replace python-jose with PyJWT ([#3028](https://github.com/stoa-platform/stoa/issues/3028)) ([72029b7](https://github.com/stoa-platform/stoa/commit/72029b7084a674c177be550a7293a09ead5f43f4))
* **api:** require explicit tool permission allows ([#3125](https://github.com/stoa-platform/stoa/issues/3125)) ([a912eea](https://github.com/stoa-platform/stoa/commit/a912eea1e979d46257834579d807752a3d0d9b52))
* **api:** reuse timing-safe gateway key checks ([9591303](https://github.com/stoa-platform/stoa/commit/9591303baa2188a8c79bfdfceccb03f5bed90d0a))
* **api:** select the installed psycopg2 migration driver ([#2973](https://github.com/stoa-platform/stoa/issues/2973)) ([46f0b33](https://github.com/stoa-platform/stoa/commit/46f0b338f427750eb0a663ea92ee4529f0846fc9))
* **api:** stop logging the subscriber's e-mail when a subscription is created ([#3188](https://github.com/stoa-platform/stoa/issues/3188)) ([cf95375](https://github.com/stoa-platform/stoa/commit/cf95375013aff5ae07599cf8b50dbe100b82704f))
* **api:** strengthen gateway literal drift guards ([#2946](https://github.com/stoa-platform/stoa/issues/2946)) ([72296a6](https://github.com/stoa-platform/stoa/commit/72296a691cd0ba4a7d7beb1a01dad1db07532d21))
* **auth:** compare configured operator keys using digests ([3b61e7b](https://github.com/stoa-platform/stoa/commit/3b61e7bde07b22f11941373b9e8979812df341c8))
* **auth:** harden sender-constrained proof validation ([#3052](https://github.com/stoa-platform/stoa/issues/3052)) ([6297254](https://github.com/stoa-platform/stoa/commit/629725406cc2c7cd736f70ca370f97584b0558b0))
* **auth:** tighten proof verification policy ([#3003](https://github.com/stoa-platform/stoa/issues/3003)) ([662c1b8](https://github.com/stoa-platform/stoa/commit/662c1b8381e959b8c7e96fe160397e2e3cbfda9d))
* **ci:** move the stoa-bench lock out of .github/workflows ([#3192](https://github.com/stoa-platform/stoa/issues/3192)) ([72ee0ab](https://github.com/stoa-platform/stoa/commit/72ee0ab83ad4f0b0a82e5ec232dce8e46f414213))
* **ci:** pin base images and recognize immutable SBOM digests ([#2974](https://github.com/stoa-platform/stoa/issues/2974)) ([4e0d2b1](https://github.com/stoa-platform/stoa/commit/4e0d2b142330a83ac26bca08295af19ca457b6d8))
* **ci:** run control-plane-api and stoa-operator tests on pytest 9 ([#3181](https://github.com/stoa-platform/stoa/issues/3181)) ([0b285f9](https://github.com/stoa-platform/stoa/commit/0b285f925866aa15934090fd65b85b7a85278b35))
* **connectors:** improve dependency error handling ([#3002](https://github.com/stoa-platform/stoa/issues/3002)) ([d0519fa](https://github.com/stoa-platform/stoa/commit/d0519fadebdc0549c2e6039811eeab6c27ff472f))
* **control-plane-api:** pin pytest-asyncio below 1.0 after a resolver drift broke the CI suite ([#2813](https://github.com/stoa-platform/stoa/issues/2813)) ([912e9eb](https://github.com/stoa-platform/stoa/commit/912e9eb8873cbe59682b25063669c64a797ef693))
* **control-plane-api:** upgrade python-multipart to 0.0.32 ([#2812](https://github.com/stoa-platform/stoa/issues/2812)) ([5221649](https://github.com/stoa-platform/stoa/commit/52216491eefcc70ca8c21cc19749f28e2994741e))
* **control-plane-api:** validate tenant claims ([#3014](https://github.com/stoa-platform/stoa/issues/3014)) ([a6f7f0f](https://github.com/stoa-platform/stoa/commit/a6f7f0fd96892ca34f22fe40b7f33c6bae858dc5))
* **cp:** bound audit metadata and tenant attribution ([d4a105b](https://github.com/stoa-platform/stoa/commit/d4a105b81e4afa8c6a3fb785814ee762b8858257))
* **cp:** cover embedded audit network addresses ([dca48ae](https://github.com/stoa-platform/stoa/commit/dca48ae61486f0333ef3c0a46c2b9b6784f005d2))
* **cp:** minimise audit network identifiers ([4a2f1ce](https://github.com/stoa-platform/stoa/commit/4a2f1ce30aeee8112254117645954f47acb823d8))
* **cp:** require tenant scope before MCP repository access ([d620b3d](https://github.com/stoa-platform/stoa/commit/d620b3dc8f6e307382289c3cc4a7b68c96a44d6f))
* **cp:** scope policy operations to authenticated tenant ([030a193](https://github.com/stoa-platform/stoa/commit/030a193985d4812bedff3d03a90c26dc1199b269))
* enforce patched zlib in runtime images ([#3144](https://github.com/stoa-platform/stoa/issues/3144)) ([b542a43](https://github.com/stoa-platform/stoa/commit/b542a4393de2a7d61509dc745bb26e313ec21bb3))
* **events:** close SSE listeners when streams end ([8ff7ec8](https://github.com/stoa-platform/stoa/commit/8ff7ec8fcae66fcd722c2b698720ae8df30ba836))
* **policies:** check tenant ownership of binding targets ([c18b30e](https://github.com/stoa-platform/stoa/commit/c18b30e71b2d31d08e2eacee05b7ebc4dde09c8e))
* **security:** address CodeQL findings in control-plane-api and CI scripts ([#3183](https://github.com/stoa-platform/stoa/issues/3183)) ([17d3595](https://github.com/stoa-platform/stoa/commit/17d3595ec83baf4d4267fc6950dc07d79180c8d6))
* **security:** restrict landing-api list access and API key delivery ([#2990](https://github.com/stoa-platform/stoa/issues/2990)) ([03d2070](https://github.com/stoa-platform/stoa/commit/03d2070e8d1af6c5de5783c352ad9001723c7e31))
* **security:** upgrade pip to 26.2.0 and setuptools to 84.1.0 in the Python image, and stop exposing stack traces ([#2983](https://github.com/stoa-platform/stoa/issues/2983)) ([2d34d24](https://github.com/stoa-platform/stoa/commit/2d34d24725c4c69530b2d67830e565d3766a5f09))
* **stoa-go:** enforce policy contract in connect adapters ([1f34a3f](https://github.com/stoa-platform/stoa/commit/1f34a3fad015809c9af30dd85b285e31b162c595))

## [1.14.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.14.0...control-plane-api-v1.14.1) (2026-05-13)


### Bug Fixes

* **api:** ttl extension uses commit not flush ([#2778](https://github.com/stoa-platform/stoa/issues/2778)) ([4fd4bb8](https://github.com/stoa-platform/stoa/commit/4fd4bb8500a37b4593d5870f57037a68bf11de82))

## [1.14.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.13.1...control-plane-api-v1.14.0) (2026-05-13)


### Features

* **api,infra:** audit consumer implementation ([#2726](https://github.com/stoa-platform/stoa/issues/2726)) ([6400f51](https://github.com/stoa-platform/stoa/commit/6400f51a51b32e4f3fb9d2b8010a90dc9d2ae8cc))
* **api:** audit log /stats /actions + actor resolution + demo fallback gate ([#2737](https://github.com/stoa-platform/stoa/issues/2737)) ([bd408bb](https://github.com/stoa-platform/stoa/commit/bd408bbb49e07545d3158ab2aa86b96400564d40))
* **api:** CAB-2218 phase 6.4 cp-api reader + 5-state precedence + E6 stale_reason enum ([#2765](https://github.com/stoa-platform/stoa/issues/2765)) ([77a8a5d](https://github.com/stoa-platform/stoa/commit/77a8a5d3185681fb977ee1b7cbeb0275251e4585))
* **api:** control-plane audit pipeline probe (phase 5A) ([#2750](https://github.com/stoa-platform/stoa/issues/2750)) ([bfb1c84](https://github.com/stoa-platform/stoa/commit/bfb1c84cb0e7a95ec70ea604a172ca73d6d61309))
* **api:** guardrails /config endpoint + metrics freshness ([#2742](https://github.com/stoa-platform/stoa/issues/2742)) ([ae52ff9](https://github.com/stoa-platform/stoa/commit/ae52ff9cbcd142eb9965fb22d7a53599398c5f6e))
* **api:** observability audit fixtures gated by profile (phase 2) ([#2748](https://github.com/stoa-platform/stoa/issues/2748)) ([286fc84](https://github.com/stoa-platform/stoa/commit/286fc84ec96f261edb169627da6b65692570ad00))
* **observability:** add gateway runtime telemetry probe (phase 5B) ([#2753](https://github.com/stoa-platform/stoa/issues/2753)) ([4e9dba2](https://github.com/stoa-platform/stoa/commit/4e9dba28e01d9246af553927452c7164112f0713))


### Bug Fixes

* **api:** cp-api transactions list under-counts spans (phase 0.5b) ([#2755](https://github.com/stoa-platform/stoa/issues/2755)) ([08e93e4](https://github.com/stoa-platform/stoa/commit/08e93e4abfcb5ff34374d1c15337b6997962e727))
* **audit:** default audit trail consumer off ([#2730](https://github.com/stoa-platform/stoa/issues/2730)) ([cd889da](https://github.com/stoa-platform/stoa/commit/cd889da00ecfb4a652def7baddc9a6ce7e8f0f4b))

## [1.13.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.13.0...control-plane-api-v1.13.1) (2026-05-06)


### Bug Fixes

* **observability:** add PromQL compatibility readers ([#2703](https://github.com/stoa-platform/stoa/issues/2703)) ([5eae10d](https://github.com/stoa-platform/stoa/commit/5eae10daa24731539f528afb05a4f5bffc264cec))

## [1.13.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.12.3...control-plane-api-v1.13.0) (2026-05-06)


### Features

* **api:** add gateway overview read model ([#2697](https://github.com/stoa-platform/stoa/issues/2697)) ([7796397](https://github.com/stoa-platform/stoa/commit/779639737f40b473ed4a3e8dde2837e5e331a9ea))

## [1.12.3](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.12.2...control-plane-api-v1.12.3) (2026-05-04)


### Bug Fixes

* **console:** surface lifecycle runtime status ([f527e6b](https://github.com/stoa-platform/stoa/commit/f527e6b55fec5682da6eb1b252c21650b4af0566))
* **control-plane-api:** CAB-1917 complete synced replayed promotions ([f07c040](https://github.com/stoa-platform/stoa/commit/f07c040aed194536dacfac446f8dd65b663b28b4))
* **gateway:** decouple edge MCP tools from API discovery ([#2687](https://github.com/stoa-platform/stoa/issues/2687)) ([6e91a66](https://github.com/stoa-platform/stoa/commit/6e91a66bf6dfdded69cac8389388409a77ca7964))
* **gateway:** decouple native runtime tools from API discovery ([#2690](https://github.com/stoa-platform/stoa/issues/2690)) ([155d2bc](https://github.com/stoa-platform/stoa/commit/155d2bc7d6e7c2dc6d8aeead79fd53127c1d8967))
* **gateways:** CAB-2240 canonicalize webMethods UI URLs ([c84a597](https://github.com/stoa-platform/stoa/commit/c84a597692d3659ec99c014deb266aaa29a8e1d6))

## [1.12.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.12.1...control-plane-api-v1.12.2) (2026-05-02)


### Bug Fixes

* adopt catalog git identity collisions ([#2665](https://github.com/stoa-platform/stoa/issues/2665)) ([8a28158](https://github.com/stoa-platform/stoa/commit/8a2815886a35dd7412d8d0c4a6829e26558deffa))
* allow catalog identity reuse after soft delete ([9b1026a](https://github.com/stoa-platform/stoa/commit/9b1026a7a36af3e27b408e5fc932900f682c2e20))
* **api:** block webMethods-incompatible OpenAPI schemas ([11b519a](https://github.com/stoa-platform/stoa/commit/11b519a84db7ca1ea5eb1a1b2d84eb8ebcac22f3))
* **api:** preserve deployment status during gateway outages ([2275757](https://github.com/stoa-platform/stoa/commit/227575753281387150abe4891421e7c58a7067bd))
* **gateways:** expose webMethods URLs for all envs ([#2668](https://github.com/stoa-platform/stoa/issues/2668)) ([e23f5e2](https://github.com/stoa-platform/stoa/commit/e23f5e26756abf276063bcf7545fee0a0b96ff42))
* **gateways:** isolate webMethods staging target ([#2664](https://github.com/stoa-platform/stoa/issues/2664)) ([15ed930](https://github.com/stoa-platform/stoa/commit/15ed930ee77e8269ddc2655533f8b4ee97c521c3))
* project catalog OpenAPI specs from Git ([754a687](https://github.com/stoa-platform/stoa/commit/754a687c6e8e3c6579ce24e37df84c493cd9b15b))
* reconcile prod promotion migrations ([149396c](https://github.com/stoa-platform/stoa/commit/149396c0ecae26ea3129e6592072c43ba72ee332))
* **ui:** clarify gateway URL surfaces (CAB-2240) ([0665591](https://github.com/stoa-platform/stoa/commit/0665591e0e0e8d11b544ab560a683d94ddbd4041))
* use Git OpenAPI specs as API truth ([0f6c2ca](https://github.com/stoa-platform/stoa/commit/0f6c2cae7d9ae0e83e696bdf3c5525a8839280a7))

## [1.12.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.12.0...control-plane-api-v1.12.1) (2026-05-02)


### Bug Fixes

* **api:** backfill gateway external urls ([#2662](https://github.com/stoa-platform/stoa/issues/2662)) ([7871024](https://github.com/stoa-platform/stoa/commit/7871024a67752779a442b036d63cd240df1fc5f7))

## [1.12.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.11.3...control-plane-api-v1.12.0) (2026-05-01)


### Features

* **api:** add catalog release versioning ([e3bd495](https://github.com/stoa-platform/stoa/commit/e3bd4956623003945f4b7443f1e60af998ad6b18))


### Bug Fixes

* **api:** reconcile gateway deployment targets ([#2651](https://github.com/stoa-platform/stoa/issues/2651)) ([47ea94c](https://github.com/stoa-platform/stoa/commit/47ea94c81cbf71f2c4bf98c909eb6c4d398d9a70))
* **gateway:** isolate webMethods URLs by environment ([c804b9b](https://github.com/stoa-platform/stoa/commit/c804b9b6b37fb3cf4d7cbc9aa74d107df40c4499))
* **gateways:** surface external URLs for link and connect ([#2642](https://github.com/stoa-platform/stoa/issues/2642)) ([132de10](https://github.com/stoa-platform/stoa/commit/132de10d7515fc15d7c03a70ab38fa3753ee6a42))
* **portal:** expose provider plans for subscriptions ([#2652](https://github.com/stoa-platform/stoa/issues/2652)) ([497bb7d](https://github.com/stoa-platform/stoa/commit/497bb7dbb674b829c06734ad4bc800aa10c8837e))
* **sync:** enforce route ack step consistency ([#2654](https://github.com/stoa-platform/stoa/issues/2654)) ([4c7e1e6](https://github.com/stoa-platform/stoa/commit/4c7e1e641b5bf4497a349dc9e40c90a02b98290f))

## [1.11.3](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.11.2...control-plane-api-v1.11.3) (2026-05-01)


### Bug Fixes

* **api:** fail-closed env + base_domain validators (cab-2199 3-a) ([1e4d845](https://github.com/stoa-platform/stoa/commit/1e4d8454eb4bb2c8c65f3849abb45641fc699623))
* **api:** harden snapshot conflict scanner (cab-2199 3-b) ([3e08fef](https://github.com/stoa-platform/stoa/commit/3e08fef35ddf8a3e2b16e294f4b4b101185f4a91))
* **subscriptions:** align Portal Console Gateway UAC flow ([61b8f2e](https://github.com/stoa-platform/stoa/commit/61b8f2edf5a8b40c714c39e938505d7198e94d72))

## [1.11.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.11.1...control-plane-api-v1.11.2) (2026-05-01)


### Bug Fixes

* **api:** backfill API catalog GitOps state ([c16c0ae](https://github.com/stoa-platform/stoa/commit/c16c0aee7c85967e947b2fac04409c9361db57f4))
* **api:** preflight admin gateway deployments ([#2628](https://github.com/stoa-platform/stoa/issues/2628)) ([6df062c](https://github.com/stoa-platform/stoa/commit/6df062c55ad56422c27595286eabd17f7fc299fc))
* **api:** preserve synced route steps on failed re-ack ([#2626](https://github.com/stoa-platform/stoa/issues/2626)) ([f9e812d](https://github.com/stoa-platform/stoa/commit/f9e812d50aff0a3a4bf79e34de2baf32b50b1d73))
* **api:** reconcile catalog gateway deployments ([#2632](https://github.com/stoa-platform/stoa/issues/2632)) ([6c01cae](https://github.com/stoa-platform/stoa/commit/6c01cae603d2a786189355923dc43eb0567b9727))

## [1.11.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.11.0...control-plane-api-v1.11.1) (2026-04-27)


### Bug Fixes

* **api:** allow recreating archived tenant after failed bootstrap (CAB-2196) ([#2611](https://github.com/stoa-platform/stoa/issues/2611)) ([677787e](https://github.com/stoa-platform/stoa/commit/677787ee4240e75cf0654e93170975e0cb186d96))
* **api:** pin KC auth to master realm via user_realm_name (CAB-2195) ([#2610](https://github.com/stoa-platform/stoa/issues/2610)) ([22e1723](https://github.com/stoa-platform/stoa/commit/22e172336c33269615d650153bea9fc6764fbfe7))

## [1.11.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.10.2...control-plane-api-v1.11.0) (2026-04-27)


### Features

* **api-creation-gitops:** Phase 4-2 — orchestration (create_api flow + reconciler + handler) ([#2608](https://github.com/stoa-platform/stoa/issues/2608)) ([a8fc1ae](https://github.com/stoa-platform/stoa/commit/a8fc1ae5defa198523e95b754a52c7705694332b))
* **api:** phase 3 scaffold for gitops create-api rewrite ([#2605](https://github.com/stoa-platform/stoa/issues/2605)) ([d4a182e](https://github.com/stoa-platform/stoa/commit/d4a182e4e94476c53645765d7d9b54af90d3f9f7))
* **api:** phase 4-1 primitives for gitops create-api rewrite ([#2607](https://github.com/stoa-platform/stoa/issues/2607)) ([115e433](https://github.com/stoa-platform/stoa/commit/115e4339ad2cc8dae95bc8c3641656fe6e419ec5))

## [1.10.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.10.1...control-plane-api-v1.10.2) (2026-04-27)


### Bug Fixes

* **uac:** remove stale spec_hash from hand-authored demo contract ([#2598](https://github.com/stoa-platform/stoa/issues/2598)) ([e9af40c](https://github.com/stoa-platform/stoa/commit/e9af40c9a37d35767b90d286b4e06cb78cf0c023))

## [1.10.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.10.0...control-plane-api-v1.10.1) (2026-04-26)


### Bug Fixes

* **deployments:** materialize UAC catalog contract ([880682d](https://github.com/stoa-platform/stoa/commit/880682dc7a9ac4a7e39456e7309f4907abd5d83f))

## [1.10.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.9.0...control-plane-api-v1.10.0) (2026-04-26)


### Features

* **uac:** enrich MCP tool description with endpoint.llm metadata ([#2585](https://github.com/stoa-platform/stoa/issues/2585)) ([82c5ebb](https://github.com/stoa-platform/stoa/commit/82c5ebb4934b25e4ee0ee3d32d8679a513b2139f))


### Bug Fixes

* **deployments:** expose Git desired state freshness ([#2583](https://github.com/stoa-platform/stoa/issues/2583)) ([0da3768](https://github.com/stoa-platform/stoa/commit/0da37680380f8bd4ef554470ff677a5364a1c222))

## [1.9.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.7...control-plane-api-v1.9.0) (2026-04-26)


### Features

* **api:** add Console deployment contract endpoint ([#2565](https://github.com/stoa-platform/stoa/issues/2565)) ([4f1996d](https://github.com/stoa-platform/stoa/commit/4f1996d3d49d0ab993d0ae1601e8d3f0f2d60bf7))


### Bug Fixes

* **api:** keep synced route ack stable ([#2567](https://github.com/stoa-platform/stoa/issues/2567)) ([f25e79a](https://github.com/stoa-platform/stoa/commit/f25e79abd69ce9f89d2182fe064230593416eaeb))
* **api:** preflight gateway deployment specs ([#2577](https://github.com/stoa-platform/stoa/issues/2577)) ([549470b](https://github.com/stoa-platform/stoa/commit/549470b79c42a9ec02172f742342ca8abb09ce2e))

## [1.8.7](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.6...control-plane-api-v1.8.7) (2026-04-25)


### Bug Fixes

* **demo:** bridge route sync for smoke ([#2553](https://github.com/stoa-platform/stoa/issues/2553)) ([f6d6497](https://github.com/stoa-platform/stoa/commit/f6d649728ae04412ea454d68d5c4f003192dffe9))

## [1.8.6](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.5...control-plane-api-v1.8.6) (2026-04-25)


### Bug Fixes

* **cp-api:** deliver routes to self-registered agents by hostname ([7926b0d](https://github.com/stoa-platform/stoa/commit/7926b0de07439ab02a6a9aecabb3804a92663f6e))
* **demo:** align smoke payloads with runtime models ([#2549](https://github.com/stoa-platform/stoa/issues/2549)) ([0e49393](https://github.com/stoa-platform/stoa/commit/0e4939343ec349b31880caac912f3c61f841e033))

## [1.8.5](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.4...control-plane-api-v1.8.5) (2026-04-24)


### Bug Fixes

* **demo:** add bounded auth bypass for smoke ([#2546](https://github.com/stoa-platform/stoa/issues/2546)) ([1e55659](https://github.com/stoa-platform/stoa/commit/1e55659546aeab2ed59abed985138b126fcc09b2))

## [1.8.4](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.3...control-plane-api-v1.8.4) (2026-04-24)


### Bug Fixes

* **api:** prevent GET /v1/admin/gateways 500 on enum drift (CAB-2169) ([#2544](https://github.com/stoa-platform/stoa/issues/2544)) ([6719957](https://github.com/stoa-platform/stoa/commit/671995743105d8c4cf0b3f41c70b242de84fc976))

## [1.8.3](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.2...control-plane-api-v1.8.3) (2026-04-24)


### Bug Fixes

* **demo:** make AT-0 health probes observable ([#2541](https://github.com/stoa-platform/stoa/issues/2541)) ([90ef5a7](https://github.com/stoa-platform/stoa/commit/90ef5a7deafdaa2aed8117427ae27282b9902b9f))

## [1.8.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.1...control-plane-api-v1.8.2) (2026-04-24)


### Bug Fixes

* **demo:** return one-time api key for smoke ([#2535](https://github.com/stoa-platform/stoa/issues/2535)) ([a18ed9a](https://github.com/stoa-platform/stoa/commit/a18ed9a7c4266d8addeb095a2939cbbd6a463e9e))

## [1.8.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.8.0...control-plane-api-v1.8.1) (2026-04-24)


### Bug Fixes

* **cp-1:** close 5 P2 cleanup findings (CP-1 CLOSED) ([#2500](https://github.com/stoa-platform/stoa/issues/2500)) ([48360db](https://github.com/stoa-platform/stoa/commit/48360dbb851d49a7bb971a3a4cabb134eb9623f7))
* **cp-api:** close CP-1 P0 batch on git provider rewrite ([#2496](https://github.com/stoa-platform/stoa/issues/2496)) ([4ed8085](https://github.com/stoa-platform/stoa/commit/4ed80850b066a160e2b3fe501db9efa497599728))
* **cp-api:** close CP-1 P1 hardening batch ([#2499](https://github.com/stoa-platform/stoa/issues/2499)) ([b58bdca](https://github.com/stoa-platform/stoa/commit/b58bdca4084c31458ec29a11ae8b6939ff3d88b8))

## [1.8.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.7.0...control-plane-api-v1.8.0) (2026-04-22)


### Features

* **api:** demo reset CLI entry point (CAB-2149 c/3) ([#2468](https://github.com/stoa-platform/stoa/issues/2468)) ([f26a03b](https://github.com/stoa-platform/stoa/commit/f26a03b1a73043418cf10942ba755780b406b4c1))
* **api:** demo reset service with tenant isolation (CAB-2149 b/3) ([#2467](https://github.com/stoa-platform/stoa/issues/2467)) ([4674fbf](https://github.com/stoa-platform/stoa/commit/4674fbf8625173e964abc0d2fc6912711c7749a6))

## [1.7.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.6.4...control-plane-api-v1.7.0) (2026-04-22)


### Features

* **api:** demo seed fixtures (CAB-2149 a/3) ([#2466](https://github.com/stoa-platform/stoa/issues/2466)) ([1c28332](https://github.com/stoa-platform/stoa/commit/1c283329d6184347114cc66a7794f3e5eaac62a7))


### Bug Fixes

* **api:** close GitProvider leaks in iam_sync + deployment orch (CAB-1889) ([#2469](https://github.com/stoa-platform/stoa/issues/2469)) ([b6607f3](https://github.com/stoa-platform/stoa/commit/b6607f35050d38bd38605653de765640e6312d56))
* **api:** close OpenAPI contract gaps blocking UI-1-Wave2 (CAB-2159) ([#2473](https://github.com/stoa-platform/stoa/issues/2473)) ([c6abef8](https://github.com/stoa-platform/stoa/commit/c6abef8f2cef776d09db34f8a3ea1c9628416b5d))

## [1.6.4](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.6.3...control-plane-api-v1.6.4) (2026-04-22)


### Bug Fixes

* **security:** tighten CORS methods/headers + strip localhost in prod (CAB-2142) ([#2450](https://github.com/stoa-platform/stoa/issues/2450)) ([cd0635a](https://github.com/stoa-platform/stoa/commit/cd0635aec2bdbd0cc28c1a52c596d05ade6f7160))

## [1.6.3](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.6.2...control-plane-api-v1.6.3) (2026-04-21)


### Bug Fixes

* **security:** gate sensitive debug flags on prod boot (CAB-2145) ([#2452](https://github.com/stoa-platform/stoa/issues/2452)) ([811e8ec](https://github.com/stoa-platform/stoa/commit/811e8ecfeff502d879f2810e10296cba700c2d94))
* **security:** rate-limit keying collapses all JWT users (CAB-2146) ([#2449](https://github.com/stoa-platform/stoa/issues/2449)) ([1c99a62](https://github.com/stoa-platform/stoa/commit/1c99a62188aec0344634a0853aa1dbbf3a019391))

## [1.6.2](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.6.1...control-plane-api-v1.6.2) (2026-04-20)


### Bug Fixes

* **api:** honor github catalog repo for override lookup (CAB-1889) ([#2445](https://github.com/stoa-platform/stoa/issues/2445)) ([a69da30](https://github.com/stoa-platform/stoa/commit/a69da302ceec34fadc3006b172bea1f08cc6aee6))
* **api:** preserve spec.tags and spec.category in catalog normalization (CAB-2135) ([#2447](https://github.com/stoa-platform/stoa/issues/2447)) ([3519aa7](https://github.com/stoa-platform/stoa/commit/3519aa73dacf9f5fc119b215da6c7376650ed8c4))

## [1.6.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.6.0...control-plane-api-v1.6.1) (2026-04-20)


### Bug Fixes

* **api:** drop gitlab _project deref in catalog sync (CAB-1889) ([#2439](https://github.com/stoa-platform/stoa/issues/2439)) ([0c01ba3](https://github.com/stoa-platform/stoa/commit/0c01ba318e0794b7a5deb1281110746e5e38ba62))
* **api:** scrub stack traces + axios/follow-redirects bumps (CAB-2138) ([#2441](https://github.com/stoa-platform/stoa/issues/2441)) ([ab2a26b](https://github.com/stoa-platform/stoa/commit/ab2a26b303c7baf86a8eea77f62edd3d8a534b8c))

## [1.6.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.5.1...control-plane-api-v1.6.0) (2026-04-19)


### Features

* **cp-api:** /v1/internal/catalog/apis/expanded overlay (CAB-2113) ([#2415](https://github.com/stoa-platform/stoa/issues/2415)) ([28a3a17](https://github.com/stoa-platform/stoa/commit/28a3a17fccfbd8c571f8b628dd1b1f2ee9168287))
* **gateway:** tool-expansion observability + runbook (CAB-2113 PR3) ([#2422](https://github.com/stoa-platform/stoa/issues/2422)) ([cd99417](https://github.com/stoa-platform/stoa/commit/cd9941741c234f3b6fd0b6bde4afad480615aa27))


### Bug Fixes

* **mcp:** restore temperature=0 + add tool-name bijection in phase05 bench (CAB-2116) ([#2428](https://github.com/stoa-platform/stoa/issues/2428)) ([0d6eccc](https://github.com/stoa-platform/stoa/commit/0d6eccc75830b29edccc79a963842982ec643b24))

## [1.5.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.5.0...control-plane-api-v1.5.1) (2026-04-17)


### Bug Fixes

* **api:** restore CP API Integration Tests (unblock release 1.5.1) ([#2406](https://github.com/stoa-platform/stoa/issues/2406)) ([3f05a00](https://github.com/stoa-platform/stoa/commit/3f05a00547fef8cc10e1822e18666bdd387cff9c))
* **api:** split Keycloak public vs internal URL (CAB-2094) ([#2399](https://github.com/stoa-platform/stoa/issues/2399)) ([d300949](https://github.com/stoa-platform/stoa/commit/d300949ba9317cae4d5fed238156b67d47f5e4e6))

## [1.5.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.4.1...control-plane-api-v1.5.0) (2026-04-16)


### Features

* **api:** drop execution_logs table (CAB-1977) [MIGRATION ONLY] ([#2297](https://github.com/stoa-platform/stoa/issues/2297)) ([a3b8454](https://github.com/stoa-platform/stoa/commit/a3b84545b0986f96fc5671df1dfb0fe643151969))


### Bug Fixes

* **api:** alembic 094 paramstyle — CAST(:desired_state AS JSONB) (CAB-1977) ([#2390](https://github.com/stoa-platform/stoa/issues/2390)) ([e95e64a](https://github.com/stoa-platform/stoa/commit/e95e64a324afe803736a8fc8bdc8004b4c790866))
* **api:** alembic merge migration 095 to reconcile heads 092 + 094 (CAB-1977) ([#2386](https://github.com/stoa-platform/stoa/issues/2386)) ([d0c7ca8](https://github.com/stoa-platform/stoa/commit/d0c7ca838b51a4c9da7790f7f9f4abb1e2d44bfc))
* **api:** enforce JWT issuer + cache Keycloak public key (CAB-2082) ([#2393](https://github.com/stoa-platform/stoa/issues/2393)) ([9fef152](https://github.com/stoa-platform/stoa/commit/9fef15230c065f8e8fc2113c53d9776a74ce4655))
* **api:** exclude CHANGELOG.md from Parzival literal scan (CAB-2083) ([#2396](https://github.com/stoa-platform/stoa/issues/2396)) ([d0744d1](https://github.com/stoa-platform/stoa/commit/d0744d19f537d6359a396e914071622d24af328f))
* **api:** isolate Kafka consumers from test boot path (CAB-2085) ([#2395](https://github.com/stoa-platform/stoa/issues/2395)) ([1b7daf8](https://github.com/stoa-platform/stoa/commit/1b7daf882d83235bd6f71d5008cedf8de996a4fe))
* **api:** restore CP API CI green — schema + seeder + test fixtures ([#2387](https://github.com/stoa-platform/stoa/issues/2387)) ([61dcf56](https://github.com/stoa-platform/stoa/commit/61dcf5671be2c57041f03b1610a71eeb54c1dd91))
* **e2e:** kill ***TENANT_ADMIN_PASSWORD_REMOVED*** hardcoded fallback (CAB-2083) ([#2394](https://github.com/stoa-platform/stoa/issues/2394)) ([4b211e0](https://github.com/stoa-platform/stoa/commit/4b211e08d3a9fdf74ae75f5e703edbda3c2f590d))

## [1.4.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.4.0...control-plane-api-v1.4.1) (2026-04-15)


### Bug Fixes

* **ui:** Gateway Dashboard Inconsistencies — unified status, remove mocks, aggregated multi-gateway overview (CAB-1887) ([#2365](https://github.com/stoa-platform/stoa/issues/2365)) ([db2c4af](https://github.com/stoa-platform/stoa/commit/db2c4aff42b583251a02570368b92c6b3f6fadb6))

## [1.4.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.3.1...control-plane-api-v1.4.0) (2026-04-15)


### Features

* **local:** Tilt + k3d local environment + Alembic migration fixes ([#2359](https://github.com/stoa-platform/stoa/issues/2359)) ([86392f8](https://github.com/stoa-platform/stoa/commit/86392f891154071cc2201a26a85967fd91065c62))


### Bug Fixes

* **api:** resolve mypy no-any-return in clients (CAB-2053 phase 2) ([#2329](https://github.com/stoa-platform/stoa/issues/2329)) ([75bc669](https://github.com/stoa-platform/stoa/commit/75bc669ec2220c1167359bf1705c67dd00c1ed8f))
* **api:** skip flaky openapi snapshot tests blocking CD (CAB-2055) ([#2333](https://github.com/stoa-platform/stoa/issues/2333)) ([e9e4239](https://github.com/stoa-platform/stoa/commit/e9e4239c5b4c7b3f17c142ba30ef4e2af6bb71ef))

## [1.3.1](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.3.0...control-plane-api-v1.3.1) (2026-04-11)


### Bug Fixes

* **api:** resolve 24 failing tests on main (CI P0) ([#2293](https://github.com/stoa-platform/stoa/issues/2293)) ([5e35661](https://github.com/stoa-platform/stoa/commit/5e35661421f3030d7c73751eebd72981cbba1a5f))
* **security:** follow-up to CAB-2052 — 3 remaining leaks + ArgoCD spam ([#2302](https://github.com/stoa-platform/stoa/issues/2302)) ([e6a4b38](https://github.com/stoa-platform/stoa/commit/e6a4b38d92ff209a2c51de33489ef3cdbeaa3c3a))
* **security:** remove default credentials, enforce Vault (CAB-2052) ([#2296](https://github.com/stoa-platform/stoa/issues/2296)) ([c953ae3](https://github.com/stoa-platform/stoa/commit/c953ae3cc63f74aebb7dad2fbe8546ced52cde0c))

## [1.3.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.2.0...control-plane-api-v1.3.0) (2026-04-09)


### Features

* **api:** add GitOps observability metrics (CAB-2026) ([#2266](https://github.com/stoa-platform/stoa/issues/2266)) ([23c22d7](https://github.com/stoa-platform/stoa/commit/23c22d77ca70d57bdeae8301102dcbc216a06679))
* **api:** add GitSyncWorker for async Git commits on API CRUD (CAB-2012) ([#2261](https://github.com/stoa-platform/stoa/issues/2261)) ([f1f9056](https://github.com/stoa-platform/stoa/commit/f1f9056e80aaa829b77f1025bb951405b134d7fc))
* **api:** add write methods to GitHubService (CAB-2011) ([#2258](https://github.com/stoa-platform/stoa/issues/2258)) ([0dec963](https://github.com/stoa-platform/stoa/commit/0dec963e57f1e8ccfc0f93f47ac5b7ed769c99cd))
* **api:** multi-environment support with per-API overrides (CAB-2015) ([#2265](https://github.com/stoa-platform/stoa/issues/2265)) ([a57bcf8](https://github.com/stoa-platform/stoa/commit/a57bcf8116252e273ae9a8fbbdfb3c04afff5b46))
* **api:** reverse-sync drift detection + auto-repair Git↔Gateway (CAB-2016) ([#2264](https://github.com/stoa-platform/stoa/issues/2264)) ([a7ab6bc](https://github.com/stoa-platform/stoa/commit/a7ab6bc30d52cd551fbabd1577a2d2377c9645ca))
* **api:** seed gateway_deployments for catalog APIs (CAB-2034) ([#2278](https://github.com/stoa-platform/stoa/issues/2278)) ([81bfee7](https://github.com/stoa-platform/stoa/commit/81bfee76dc07d5ebad841c2cdd456526fc994e0b))


### Bug Fixes

* **api:** add api_catalog_id to migration 094 desired_state (CAB-2034) ([#2279](https://github.com/stoa-platform/stoa/issues/2279)) ([7446f74](https://github.com/stoa-platform/stoa/commit/7446f74f8bd8b953138db8ad438c130f544fb446))
* **api:** align seeder url_path with gateway route prefix (CAB-2034) ([#2280](https://github.com/stoa-platform/stoa/issues/2280)) ([bcf2ffb](https://github.com/stoa-platform/stoa/commit/bcf2ffb2fa58c2fb03cbe70e6d90cf7e02eed41e))
* **api:** Observability RBAC — tenant isolation Phase 1 (CAB-2027) ([#2272](https://github.com/stoa-platform/stoa/issues/2272)) ([2e71af6](https://github.com/stoa-platform/stoa/commit/2e71af6ffa7042db4a5ededae75e409dff0ec1f3))
* **api:** observability RBAC phase 2 (CAB-2031, CAB-2032) ([#2274](https://github.com/stoa-platform/stoa/issues/2274)) ([407438b](https://github.com/stoa-platform/stoa/commit/407438ba3ad1761e3d53f31219389164ee15afba))
* **api:** use 'online' enum value for gateway status (CAB-2007) ([#2254](https://github.com/stoa-platform/stoa/issues/2254)) ([f2d4753](https://github.com/stoa-platform/stoa/commit/f2d47533e4966db825b2b93cb344dcdf4fd5a5f8))
* **api:** use JSON object for gateway visibility column (CAB-2007) ([#2252](https://github.com/stoa-platform/stoa/issues/2252)) ([c3a4676](https://github.com/stoa-platform/stoa/commit/c3a4676e1a1909fd7f75aa73c10a1016d2b2c973))
* **security:** upgrade base image packages to fix OpenSSL CVEs ([#2256](https://github.com/stoa-platform/stoa/issues/2256)) ([c451415](https://github.com/stoa-platform/stoa/commit/c45141526e567c3357e61b24d4f14ea8abd645fc))

## [1.2.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.1.0...control-plane-api-v1.2.0) (2026-04-08)


### Features

* add target_gateway_url to gateway detail panel ([#2069](https://github.com/stoa-platform/stoa/issues/2069)) ([c07557f](https://github.com/stoa-platform/stoa/commit/c07557feb537c2f029909763e62cf719eacb18db))
* **api,gateway:** generation-based sync reconciliation (CAB-1950) ([#2132](https://github.com/stoa-platform/stoa/issues/2132)) ([d78db2b](https://github.com/stoa-platform/stoa/commit/d78db2b087becfd7a8ae4bf6862f23f5fbb5545e))
* **api,portal:** admin visibility for seeded portal data ([#2232](https://github.com/stoa-platform/stoa/issues/2232)) ([3531aa5](https://github.com/stoa-platform/stoa/commit/3531aa544a326c1b9e4f87975d6e6364f640dd16))
* **api,ui,gateway:** traffic seed link/connect + Call Flow interactive filters (CAB-1997) ([#2228](https://github.com/stoa-platform/stoa/issues/2228)) ([627dcbe](https://github.com/stoa-platform/stoa/commit/627dcbe03ec0c0259ce56bbe9e40dac5f3890c53))
* **api,ui:** add ui_url field to GatewayInstance for admin UI links (CAB-1953) ([#2149](https://github.com/stoa-platform/stoa/issues/2149)) ([725dffa](https://github.com/stoa-platform/stoa/commit/725dffa72e55e05d2befe77644d3985f18ae865d))
* **api,ui:** gitops tenant auto-provision + admin cross-tenant API view ([#2114](https://github.com/stoa-platform/stoa/issues/2114)) ([8cebf8b](https://github.com/stoa-platform/stoa/commit/8cebf8b5352c20a215c10414a2762e67b69bfbc4))
* **api,ui:** proxy gateway MCP tools to Console via CP API (CAB-1962) ([#2154](https://github.com/stoa-platform/stoa/issues/2154)) ([11e3d90](https://github.com/stoa-platform/stoa/commit/11e3d9023d114abd8dd518cdeb51e88e35f7e3a9))
* **api:** add GIT_PROVIDER + GITHUB_* to K8s configmap and deploy envs (CAB-1890) ([#2063](https://github.com/stoa-platform/stoa/issues/2063)) ([92c94d3](https://github.com/stoa-platform/stoa/commit/92c94d3bd68dc7f7378d794f0f4c0dfefed58a1f))
* **api:** add GitHub webhook endpoint with HMAC-SHA256 (CAB-1890) ([#2049](https://github.com/stoa-platform/stoa/issues/2049)) ([966da8c](https://github.com/stoa-platform/stoa/commit/966da8ca5a66d1bb9b1b117884b259778cf81d9d))
* **api:** add GitHubService(GitProvider) with PyGithub (CAB-1890) ([#2046](https://github.com/stoa-platform/stoa/issues/2046)) ([ef2edc5](https://github.com/stoa-platform/stoa/commit/ef2edc5876e0e690a388bcde8bfa4b5c30ab48a6))
* **api:** add GitProvider ABC + factory + GitHub config (CAB-1890) ([#2040](https://github.com/stoa-platform/stoa/issues/2040)) ([9785668](https://github.com/stoa-platform/stoa/commit/97856686241571ee0977e21b5d477fa47596104b))
* **api:** add SyncStepTracker + sync_steps column (CAB-1945) ([#2129](https://github.com/stoa-platform/stoa/issues/2129)) ([440117f](https://github.com/stoa-platform/stoa/commit/440117f3e0c90ca516bb1ad1233c33a91cbbf2c9))
* **api:** gateway enabled flag + visibility + soft disable (CAB-1979) ([#2198](https://github.com/stoa-platform/stoa/issues/2198)) ([c0a1539](https://github.com/stoa-platform/stoa/commit/c0a1539ca0b3ca03e6c47ebe526d11e1cf5ed660))
* **api:** gateway enabled flag + visibility + soft disable (CAB-1979) ([#2201](https://github.com/stoa-platform/stoa/issues/2201)) ([0136dd7](https://github.com/stoa-platform/stoa/commit/0136dd749acfb8b4d0e64be3a5a3388c4f6b17b8))
* **api:** instrument SyncEngine with SyncStepTracker (CAB-1946) ([#2128](https://github.com/stoa-platform/stoa/issues/2128)) ([de3b7b3](https://github.com/stoa-platform/stoa/commit/de3b7b35416dc1af4e4dba37ba9fa8c000866515))
* **api:** OpenSearch traces router + gateway OTel spans (CAB-1997) ([#2221](https://github.com/stoa-platform/stoa/issues/2221)) ([0c30d06](https://github.com/stoa-platform/stoa/commit/0c30d068d7d95990aa47810c4978af39a6c14396))
* **api:** OpenSearch-first monitoring with native Prometheus metrics (CAB-1997) ([0c30d06](https://github.com/stoa-platform/stoa/commit/0c30d068d7d95990aa47810c4978af39a6c14396))
* **api:** outbound-only connect — webmethods lifecycle + OpenAPI spec delivery (CAB-1929) ([#2025](https://github.com/stoa-platform/stoa/issues/2025)) ([0fb3266](https://github.com/stoa-platform/stoa/commit/0fb326683f159da2da42aa16f9f145d8f48bc6e3))
* **api:** promotion deploy chain — state machine, route-sync-ack, verify+activate ([#2034](https://github.com/stoa-platform/stoa/issues/2034)) ([fe242c8](https://github.com/stoa-platform/stoa/commit/fe242c821b2a412b94b84614f607f0d8f3ade21a))
* **api:** register STOA Gateway as platform MCP server (CAB-2003) ([#2241](https://github.com/stoa-platform/stoa/issues/2241)) ([9512340](https://github.com/stoa-platform/stoa/commit/9512340395842d5387407ed5caefb96cc7ed512f))
* **api:** remove mock data + add Tempo trace proxy (CAB-1984) ([#2199](https://github.com/stoa-platform/stoa/issues/2199)) ([f5c192b](https://github.com/stoa-platform/stoa/commit/f5c192b2b574ab34fddc85f4fbc65269ac725d7b))
* **api:** SSE deploy single path + DEPLOY_MODE flag (CAB-1931) ([#2072](https://github.com/stoa-platform/stoa/issues/2072)) ([437c9ae](https://github.com/stoa-platform/stoa/commit/437c9ae23fcc0ff6cf814185086e5ce6844b4c93))
* **api:** switch GIT_PROVIDER default to github (CAB-1889) ([#2068](https://github.com/stoa-platform/stoa/issues/2068)) ([061c20b](https://github.com/stoa-platform/stoa/commit/061c20be18d29341b7a83af9ed7b4015b6c57a22))
* **api:** tenant tool permissions model + CRUD + cache (CAB-1980) ([#2202](https://github.com/stoa-platform/stoa/issues/2202)) ([ce1c146](https://github.com/stoa-platform/stoa/commit/ce1c146550ba7656ee6229e0163a30860d4e47d8))
* **api:** unified Docker seeder with environment profiles ([#2246](https://github.com/stoa-platform/stoa/issues/2246)) ([44f51cf](https://github.com/stoa-platform/stoa/commit/44f51cf4b054fc3395f6cdec0a348ddc307adadf))
* **api:** wire git_provider_factory + FastAPI DI (CAB-1890) ([#2048](https://github.com/stoa-platform/stoa/issues/2048)) ([7b2a24c](https://github.com/stoa-platform/stoa/commit/7b2a24c58983438c1a853ca2e4850dc593bf968f))
* **api:** wrap GitLabService behind GitProvider ABC (CAB-1890) ([#2043](https://github.com/stoa-platform/stoa/issues/2043)) ([4c5c7e8](https://github.com/stoa-platform/stoa/commit/4c5c7e86e8a6b8051bf44fb00ae09d462f788483))
* **e2e:** subscription auth audit + observability fixes ([#2194](https://github.com/stoa-platform/stoa/issues/2194)) ([a77c0a2](https://github.com/stoa-platform/stoa/commit/a77c0a2bc4c0133df61ed8503ac18022f46eb349))
* **gateway,api,ui:** MCP Streamable HTTP endpoint + platform tool auto-sync ([#2245](https://github.com/stoa-platform/stoa/issues/2245)) ([fd7b408](https://github.com/stoa-platform/stoa/commit/fd7b4087ee21bfb83aa9fdc1e8d1cad1bb28abdf))
* **gateway,ui:** wire gateway metrics on all request types (CAB-1997) ([#2229](https://github.com/stoa-platform/stoa/issues/2229)) ([946a819](https://github.com/stoa-platform/stoa/commit/946a8191cb2b453184a2eb596634fe099e4172df))
* **gateway:** add ui_url + public_url to stoa-connect registration (CAB-1953) ([#2167](https://github.com/stoa-platform/stoa/issues/2167)) ([0bdbe08](https://github.com/stoa-platform/stoa/commit/0bdbe08bf0f17827e4fd6be645aed0adeffc9341))
* **gateway:** agent-side sync step tracking (CAB-1947) ([#2130](https://github.com/stoa-platform/stoa/issues/2130)) ([5eaa4e4](https://github.com/stoa-platform/stoa/commit/5eaa4e4e710787b6745f3cbcc482f145254dd7ce))
* **gateway:** STOA Connect webMethods bridge — POC March 31 ([#1992](https://github.com/stoa-platform/stoa/issues/1992)) ([ccd1c3c](https://github.com/stoa-platform/stoa/commit/ccd1c3cafa7911c08912f0e113fbf9c3090d51a0))
* **gateway:** traffic seed with all 5 auth modes (CAB-1997) ([#2216](https://github.com/stoa-platform/stoa/issues/2216)) ([9115bda](https://github.com/stoa-platform/stoa/commit/9115bda87d812dadfeb57401c43df912ba8bbec7))
* **ui:** chat usage dashboard with Recharts (CAB-1868) ([#2026](https://github.com/stoa-platform/stoa/issues/2026)) ([4b3fe35](https://github.com/stoa-platform/stoa/commit/4b3fe35fb2756565b8e0b9ce7f5caa5fd259c58d))


### Bug Fixes

* **api,gateway,go:** normalize health check payloads (CAB-1916) ([#2008](https://github.com/stoa-platform/stoa/issues/2008)) ([0366d18](https://github.com/stoa-platform/stoa/commit/0366d18066aad1610cab0cacc15e554d26ebe0de))
* **api,gateway,ui:** sequential span waterfall display (CAB-1997) ([#2223](https://github.com/stoa-platform/stoa/issues/2223)) ([68c7012](https://github.com/stoa-platform/stoa/commit/68c70125784bcd8820fdfe85af22d217eeee177b))
* **api,ui:** server-side route filter for Call Flow top routes (CAB-1997) ([#2231](https://github.com/stoa-platform/stoa/issues/2231)) ([9218089](https://github.com/stoa-platform/stoa/commit/92180897bc229c60dd8f550e1d6ed4531d6679f1))
* **api:** add generation fields to remaining test mocks (CAB-1950) ([#2143](https://github.com/stoa-platform/stoa/issues/2143)) ([a05ab98](https://github.com/stoa-platform/stoa/commit/a05ab980c9f7a1c8c565d3435fd84401ecce0b1a))
* **api:** add generation fields to sync engine test mocks (CAB-1950) ([#2135](https://github.com/stoa-platform/stoa/issues/2135)) ([70773a7](https://github.com/stoa-platform/stoa/commit/70773a765fa7114ad49bb7829aa84f66ed4dc37f))
* **api:** add missing AsyncMock for cancel-and-replace repo method in tests ([#1998](https://github.com/stoa-platform/stoa/issues/1998)) ([13dcd1a](https://github.com/stoa-platform/stoa/commit/13dcd1aafad65823a784457fea3aea71dd2c819b))
* **api:** add missing ui_url field to gateway test mocks (CAB-1953) ([#2162](https://github.com/stoa-platform/stoa/issues/2162)) ([b0acfdd](https://github.com/stoa-platform/stoa/commit/b0acfdd641a2aa5aea5d3ce591d03d0323e57507))
* **api:** align Alembic docstring Revises with down_revision values ([#2165](https://github.com/stoa-platform/stoa/issues/2165)) ([84457ae](https://github.com/stoa-platform/stoa/commit/84457ae6c784950920a776f109fcba879515ed8d))
* **api:** align tests with git provider migration and schema changes ([#2104](https://github.com/stoa-platform/stoa/issues/2104)) ([8aff704](https://github.com/stoa-platform/stoa/commit/8aff70451a251d86297987f65615c740c95bfbb9))
* **api:** align upsert conflict clauses with partial indexes (CAB-1938) ([#2112](https://github.com/stoa-platform/stoa/issues/2112)) ([c5a797c](https://github.com/stoa-platform/stoa/commit/c5a797ce502460a726c6d57b99da01b41179824c))
* **api:** auto-skip integration tests without DATABASE_URL (CAB-1939) ([#2117](https://github.com/stoa-platform/stoa/issues/2117)) ([7acb63a](https://github.com/stoa-platform/stoa/commit/7acb63aa0dac08dada82f7bd975851c4680487d4))
* **api:** bridge git_provider DI with legacy test patches ([#2076](https://github.com/stoa-platform/stoa/issues/2076)) ([a6b2a10](https://github.com/stoa-platform/stoa/commit/a6b2a1062d75644aa8b02644ab7e98a39c7982d2))
* **api:** centralized self_register guard for all gateway HTTP calls ([#2038](https://github.com/stoa-platform/stoa/issues/2038)) ([4bb9a6b](https://github.com/stoa-platform/stoa/commit/4bb9a6b981d8ecd76a719ad67c283497c5fbd241))
* **api:** correct mypy type: ignore comment ([#2133](https://github.com/stoa-platform/stoa/issues/2133)) ([f121be9](https://github.com/stoa-platform/stoa/commit/f121be9a8e6929ec34e9cecc8704bc8016f7c225))
* **api:** drift detector grace period for fresh syncs (CAB-1951) ([#2166](https://github.com/stoa-platform/stoa/issues/2166)) ([fdd12e0](https://github.com/stoa-platform/stoa/commit/fdd12e0101e204f5f26e26c8c9bac0f7fbae1676))
* **api:** eager-load tools on MCP server create (CAB-1976) ([#2222](https://github.com/stoa-platform/stoa/issues/2222)) ([126afd5](https://github.com/stoa-platform/stoa/commit/126afd58d8861b50b70989346e3a72c27b3b9813))
* **api:** enforce tenant-admin role on subscription write endpoints ([#2174](https://github.com/stoa-platform/stoa/issues/2174)) ([2282814](https://github.com/stoa-platform/stoa/commit/2282814ba7b26f1bd4a5c618ddb59f2f6f87b0f5))
* **api:** expose sync_steps in gateway deployment API response (CAB-1951) ([#2155](https://github.com/stoa-platform/stoa/issues/2155)) ([797e4a3](https://github.com/stoa-platform/stoa/commit/797e4a3235f669248794e828e68110306e78d266))
* **api:** filter routes + validate gateway_id in ack (CAB-1938) ([#2119](https://github.com/stoa-platform/stoa/issues/2119)) ([082673b](https://github.com/stoa-platform/stoa/commit/082673b32b796010624ee978f2b28332d681631a))
* **api:** fix Alembic migration chain + console KC build args ([#2200](https://github.com/stoa-platform/stoa/issues/2200)) ([25b6c81](https://github.com/stoa-platform/stoa/commit/25b6c817270a98d4dd3c2ce52c9a87f7116e6b88))
* **api:** fix API creation pipeline core issues (CAB-1919) ([#2012](https://github.com/stoa-platform/stoa/issues/2012)) ([af9150c](https://github.com/stoa-platform/stoa/commit/af9150c8f19be7c399ad58a19d24e7b84b85d298))
* **api:** improve deployment reliability — sync, drift, policies (CAB-1921) ([#2015](https://github.com/stoa-platform/stoa/issues/2015)) ([df24dff](https://github.com/stoa-platform/stoa/commit/df24dff43164c2be1c943f27066ba99e4987e3d2))
* **api:** include openapi_spec in GatewayDeployment desired_state ([#2035](https://github.com/stoa-platform/stoa/issues/2035)) ([b67eb2c](https://github.com/stoa-platform/stoa/commit/b67eb2c3352786c40d7252e8fe089f1fc4db6af1))
* **api:** include version column in portal search filter (CAB-1965) ([#2172](https://github.com/stoa-platform/stoa/issues/2172)) ([1ae66d0](https://github.com/stoa-platform/stoa/commit/1ae66d093e0b34ee2ea78b35ebe4be9677cdca79))
* **api:** make webMethods sync_api idempotent (CAB-1938) ([#2113](https://github.com/stoa-platform/stoa/issues/2113)) ([5457c6f](https://github.com/stoa-platform/stoa/commit/5457c6f6231ea38bc39185f6dbc714786a037f86))
* **api:** narrow self_register guard to gateway_type=stoa only ([#2044](https://github.com/stoa-platform/stoa/issues/2044)) ([f672453](https://github.com/stoa-platform/stoa/commit/f672453c6998a77d085d942cc137932b95090924))
* **api:** normalize webMethods list_apis + upsert sync_api (CAB-1938) ([#2115](https://github.com/stoa-platform/stoa/issues/2115)) ([c3b05ea](https://github.com/stoa-platform/stoa/commit/c3b05ea6c46e1ea2bb5898802252645ed4042884))
* **api:** patch _ensure_tenant_from_git in catalog sync tests ([#2116](https://github.com/stoa-platform/stoa/issues/2116)) ([41f3518](https://github.com/stoa-platform/stoa/commit/41f3518ff5a3d77eccc5db169b72d2fdc577e9c9))
* **api:** preserve health_details on failed gateway health check ([#1999](https://github.com/stoa-platform/stoa/issues/1999)) ([ac32c96](https://github.com/stoa-platform/stoa/commit/ac32c96f0aae3844eccd2cdd979b2c2382c98b66))
* **api:** register STOA gateway mode variants in adapter registry (CAB-1966) ([#2171](https://github.com/stoa-platform/stoa/issues/2171)) ([257599f](https://github.com/stoa-platform/stoa/commit/257599f47968aecbe69281cbc6ba6f42ca98865b))
* **api:** remove exception chaining to prevent stack trace exposure ([#2192](https://github.com/stoa-platform/stoa/issues/2192)) ([b47677f](https://github.com/stoa-platform/stoa/commit/b47677f5b0674fa7608c3184bfd77fdfeae1f74b))
* **api:** replace GitLab dependency with direct DB operations in apis router ([#2106](https://github.com/stoa-platform/stoa/issues/2106)) ([694670a](https://github.com/stoa-platform/stoa/commit/694670a1e572102b755bb10dde8c98b8834c41ea))
* **api:** resolve webMethods adapter field mismatch in sync_api ([#2102](https://github.com/stoa-platform/stoa/issues/2102)) ([9cdf64b](https://github.com/stoa-platform/stoa/commit/9cdf64bc12938b95e6942f391c08d11b6e6d4df8))
* **api:** resurrect soft-deleted gateway on re-registration (CAB-1937) ([#2105](https://github.com/stoa-platform/stoa/issues/2105)) ([da1b04a](https://github.com/stoa-platform/stoa/commit/da1b04abd764524e3b5499773e6523da7fd4db33))
* **api:** send openapi_spec as JSON object to stoa-connect ([#2036](https://github.com/stoa-platform/stoa/issues/2036)) ([a1fdec1](https://github.com/stoa-platform/stoa/commit/a1fdec199eff563bb9abf6d4e7be3c014548500e))
* **api:** skip keycloak_client_id check for api_key profile apps (CAB-1967) ([#2169](https://github.com/stoa-platform/stoa/issues/2169)) ([327c91e](https://github.com/stoa-platform/stoa/commit/327c91e52c453a4adb480efee04794c4c6cc0fbe))
* **api:** skip push sync for agent-managed gateways (CAB-1921) ([#2022](https://github.com/stoa-platform/stoa/issues/2022)) ([ed3120b](https://github.com/stoa-platform/stoa/commit/ed3120b8601eafac1fb78dc0d00247598c1a8833))
* **api:** slug api_id + name-version uniqueness (CAB-1938) ([#2109](https://github.com/stoa-platform/stoa/issues/2109)) ([d52e1a7](https://github.com/stoa-platform/stoa/commit/d52e1a74db016a67bd1dd8d0f8d204bc580ed488))
* **api:** surface error details in degraded health check response ([#1991](https://github.com/stoa-platform/stoa/issues/1991)) ([a971a1f](https://github.com/stoa-platform/stoa/commit/a971a1f1a80fe688f5e29dcd4d20612458cc658f))
* **api:** unblock CI — health test imports + prettier + mypy ([#2071](https://github.com/stoa-platform/stoa/issues/2071)) ([9ed93d0](https://github.com/stoa-platform/stoa/commit/9ed93d03060d5d03112659f309e2852dfcf2e124))
* **api:** update health check test to expect degraded instead of offline ([#2004](https://github.com/stoa-platform/stoa/issues/2004)) ([7e06ece](https://github.com/stoa-platform/stoa/commit/7e06ecef7be524a0e04b9027eb8f221d09d8af21))
* **gateway,api:** resolve sync drift errors 400/401/500 (CAB-1944) ([#2126](https://github.com/stoa-platform/stoa/issues/2126)) ([65e2384](https://github.com/stoa-platform/stoa/commit/65e2384931d4c2ee5c28508de720a6e0c17920a8))
* **gateway,api:** scope API discovery by gateway mode + gateway_id filter (CAB-1940) ([#2121](https://github.com/stoa-platform/stoa/issues/2121)) ([a01b245](https://github.com/stoa-platform/stoa/commit/a01b245e69f8dc5f2574762098e8d9ed361df930))
* **gateway:** explicit OTLP batch config for Tempo (CAB-1974) ([#2193](https://github.com/stoa-platform/stoa/issues/2193)) ([80d09cd](https://github.com/stoa-platform/stoa/commit/80d09cdf0a96b5f882ae35f0859c85e58f586368))
* **gateway:** strip Swagger 2.0 $ref in responses + per-route sync-ack (CAB-1944) ([#2131](https://github.com/stoa-platform/stoa/issues/2131)) ([8c9f6a5](https://github.com/stoa-platform/stoa/commit/8c9f6a5dbc3e8ce6aa7f3c668ceaa47915eb31d1))
* **ui:** add missing i18n keys for security + guardrails nav items ([#2196](https://github.com/stoa-platform/stoa/issues/2196)) ([3af62a4](https://github.com/stoa-platform/stoa/commit/3af62a412098c86b580df4aeb69d023bdd75e274))
* **ui:** show gateway URLs for all modes + fix stoa-link hostname (CAB-1953) ([#2160](https://github.com/stoa-platform/stoa/issues/2160)) ([3ee4c66](https://github.com/stoa-platform/stoa/commit/3ee4c66397b89d506bbfcd6829637f0bc46ee563))


### Performance

* **gateway,api:** eliminate circular proxy in tool call path ([#2230](https://github.com/stoa-platform/stoa/issues/2230)) ([61e963c](https://github.com/stoa-platform/stoa/commit/61e963c55d824600aeb8ac4168c3ca93e7452916))

## [1.1.0](https://github.com/stoa-platform/stoa/compare/control-plane-api-v1.0.0...control-plane-api-v1.1.0) (2026-03-25)


### Features

* **api,portal:** catalog shows all APIs with deployment environment badges ([#1955](https://github.com/stoa-platform/stoa/issues/1955)) ([0295ad1](https://github.com/stoa-platform/stoa/commit/0295ad1aec8c23de54fc30a79f0e20595af40e74))
* **api,portal:** filter portal APIs by deployment environment ([#1951](https://github.com/stoa-platform/stoa/issues/1951)) ([b85dc00](https://github.com/stoa-platform/stoa/commit/b85dc004bc7d5f4e70a55e0e5f13edf30fc529ba))
* **api,ui,gateway:** deployment verification — tags, route reload, test button ([#1938](https://github.com/stoa-platform/stoa/issues/1938)) ([3d81e83](https://github.com/stoa-platform/stoa/commit/3d81e8351e264196220d14b008c90887f65baf9d))
* **api,ui,portal:** MCP tool observability — gateway binding + usage stats (CAB-1821) ([#1766](https://github.com/stoa-platform/stoa/issues/1766)) ([f370331](https://github.com/stoa-platform/stoa/commit/f3703312dfdc485b1397b9f0911a74ade0ba5d28))
* **api,ui:** add AI Factory dashboard — Hegemon observability (CAB-1666) ([#1442](https://github.com/stoa-platform/stoa/issues/1442)) ([8afd9dc](https://github.com/stoa-platform/stoa/commit/8afd9dcc982e736cae8936b607c99715754a4592))
* **api,ui:** add error source attribution to monitoring transactions ([#1675](https://github.com/stoa-platform/stoa/issues/1675)) ([cc0e4c8](https://github.com/stoa-platform/stoa/commit/cc0e4c87122f93e94fd70d6edc5eae1ec639d2d0))
* **api,ui:** add mark deployed button for promoting promotions (CAB-1706) ([#1586](https://github.com/stoa-platform/stoa/issues/1586)) ([c2537dd](https://github.com/stoa-platform/stoa/commit/c2537dd17cf3f56f4b3179239c0c099ccc6046cf))
* **api,ui:** applications multi-env display + FAPI key management (CAB-1748) ([#1566](https://github.com/stoa-platform/stoa/issues/1566)) ([70a1702](https://github.com/stoa-platform/stoa/commit/70a17024af8ea55bf77c4cd22b239aec59535ce7))
* **api,ui:** deployment observability — error enrichment + detail drawer ([#1931](https://github.com/stoa-platform/stoa/issues/1931)) ([2e0719b](https://github.com/stoa-platform/stoa/commit/2e0719bcdd810411e81a85fe3986d8ff54c67152))
* **api,ui:** environment scoping for Console — traces, policies, deployments (CAB-1664) ([#1439](https://github.com/stoa-platform/stoa/issues/1439)) ([c21f988](https://github.com/stoa-platform/stoa/commit/c21f988be608e62f45034e044bd96595db725e65))
* **api,ui:** environment scoping for gateway deployments (CAB-1664) ([#1554](https://github.com/stoa-platform/stoa/issues/1554)) ([fb91aee](https://github.com/stoa-platform/stoa/commit/fb91aee88cbecaf6abcbdb4d47027044b4b1706f))
* **api,ui:** environment-aware MCP servers with catalog feature flag (CAB-1791) ([#1689](https://github.com/stoa-platform/stoa/issues/1689)) ([efbcb96](https://github.com/stoa-platform/stoa/commit/efbcb965cf0cbae06de3372898a063d43576a756))
* **api,ui:** full environment scoping (CAB-1665) ([#1443](https://github.com/stoa-platform/stoa/issues/1443)) ([4dcf132](https://github.com/stoa-platform/stoa/commit/4dcf13241837327cd76d093fb0f4df1bb9335c4d))
* **api,ui:** persist signed certificates for lifecycle management ([#1907](https://github.com/stoa-platform/stoa/issues/1907)) ([bfb2b38](https://github.com/stoa-platform/stoa/commit/bfb2b3844a2d7a947578b964fd97b84d71e695ff))
* **api,ui:** surface cost/token metrics in AI Factory dashboard (CAB-1666) ([#1487](https://github.com/stoa-platform/stoa/issues/1487)) ([9d385a1](https://github.com/stoa-platform/stoa/commit/9d385a16f0b11f5fc6c62abb563dde4664cde02d))
* **api:** add 5 DCR-capable MCP connectors to catalog (CAB-1790) ([#1729](https://github.com/stoa-platform/stoa/issues/1729)) ([e1f3b25](https://github.com/stoa-platform/stoa/commit/e1f3b25811fa8e5de5f4a8a9f570b72f9ceb8a52))
* **api:** add AI session demo endpoint for Hegemon dashboard ([#1449](https://github.com/stoa-platform/stoa/issues/1449)) ([a389033](https://github.com/stoa-platform/stoa/commit/a389033b10d6f279691655ee6a747f6f6b525253))
* **api:** add environment scoping to usage metering (CAB-1665) ([#1878](https://github.com/stoa-platform/stoa/issues/1878)) ([35370db](https://github.com/stoa-platform/stoa/commit/35370db0aeff34c735b0d14b150de06dbd2d74f0))
* **api:** add gateway telemetry adapters (CAB-1683) ([#1497](https://github.com/stoa-platform/stoa/issues/1497)) ([279b504](https://github.com/stoa-platform/stoa/commit/279b5047b5e5d993c3157eaa1ca5d29a6e0b6a2f))
* **api:** add GDPR Article 17 right to erasure endpoint (CAB-1794) ([#1695](https://github.com/stoa-platform/stoa/issues/1695)) ([0e1aba1](https://github.com/stoa-platform/stoa/commit/0e1aba1a9adfffb6a6278718691e2de9ed9c6b9b))
* **api:** add OS gateway templates + provisioner (CAB-1684, CAB-1685) ([#1499](https://github.com/stoa-platform/stoa/issues/1499)) ([eb1e62e](https://github.com/stoa-platform/stoa/commit/eb1e62e99381d7e3b00a1264e318ac8b21e40ec1))
* **api:** add POST /contracts/{id}/publish endpoint ([#1906](https://github.com/stoa-platform/stoa/issues/1906)) ([87a7bcb](https://github.com/stoa-platform/stoa/commit/87a7bcb76d3d81263874501e998a1cc612eca3b5))
* **api:** add proxy backend registry model + API endpoints (CAB-1725) ([#1519](https://github.com/stoa-platform/stoa/issues/1519)) ([9c2c4e7](https://github.com/stoa-platform/stoa/commit/9c2c4e7693bc4abcaeec70e6005967d8f2267a1f))
* **api:** add slack notifications for promotion approvals (CAB-1706) ([#1584](https://github.com/stoa-platform/stoa/issues/1584)) ([4671f96](https://github.com/stoa-platform/stoa/commit/4671f967c8c15d98cc7ea878ee311d2deb37bd7a))
* **api:** add STOA-bench v1 — CP API benchmark suite (CAB-1591) ([#1876](https://github.com/stoa-platform/stoa/issues/1876)) ([e2fc6de](https://github.com/stoa-platform/stoa/commit/e2fc6def35bfb0638b281cb8595088dca3aed18f))
* **api:** add telemetry subsystem (CAB-1682) ([#1493](https://github.com/stoa-platform/stoa/issues/1493)) ([dabc777](https://github.com/stoa-platform/stoa/commit/dabc777af541fe6044e01d085e54fcf5c138ccb9))
* **api:** add tenant chat settings, source tracking + migration (CAB-1851) ([#1806](https://github.com/stoa-platform/stoa/issues/1806)) ([5a33a17](https://github.com/stoa-platform/stoa/commit/5a33a17abf4cb31fc12d0bf1bfcb4030ccadf2b2))
* **api:** add Vault credential resolver for gateway adapters ([#1964](https://github.com/stoa-platform/stoa/issues/1964)) ([8a5a765](https://github.com/stoa-platform/stoa/commit/8a5a7656dede2607195e284b3635497601ccf733))
* **api:** add Vault/ESO ExternalSecret for ANTHROPIC_API_KEY (CAB-1837) ([#1786](https://github.com/stoa-platform/stoa/issues/1786)) ([445f816](https://github.com/stoa-platform/stoa/commit/445f81643534143173534b4dfd54b6e927ff9e3b))
* **api:** adopt ArgoCD entries on gateway registration (CAB-1771) ([#1658](https://github.com/stoa-platform/stoa/issues/1658)) ([af45581](https://github.com/stoa-platform/stoa/commit/af455812305ff3cf2a89e965d54582ac9864c908))
* **api:** argocd admin + computed diff + 4-eyes guard (CAB-1706 W3) ([#1575](https://github.com/stoa-platform/stoa/issues/1575)) ([11627ce](https://github.com/stoa-platform/stoa/commit/11627cea5428dab19044377783ecefbe57d195f0))
* **api:** ArgoCD gateway reconciler — sync gateway_instances from ArgoCD (CAB-1771) ([#1655](https://github.com/stoa-platform/stoa/issues/1655)) ([36ba986](https://github.com/stoa-platform/stoa/commit/36ba986543367ca4da0e913d611630aa83e7f986))
* **api:** auto-purge stale gateway instances after heartbeat TTL (CAB-1897) ([#1957](https://github.com/stoa-platform/stoa/issues/1957)) ([6283bc1](https://github.com/stoa-platform/stoa/commit/6283bc1039a6c1bbba7e829bd73e8a2244050afc))
* **api:** auto-resolve OAuth creds from DB/env (CAB-1790) ([#1703](https://github.com/stoa-platform/stoa/issues/1703)) ([0c88181](https://github.com/stoa-platform/stoa/commit/0c881813b275c4303bae32ef9813967673b2c04d))
* **api:** chat rate limiting + kill switch (CAB-1655) ([#1548](https://github.com/stoa-platform/stoa/issues/1548)) ([783f998](https://github.com/stoa-platform/stoa/commit/783f99863bcb7357cf918966a7d9d30dbcbb0587))
* **api:** discovery and sync-ack endpoints for stoa-connect (CAB-1817) ([#1767](https://github.com/stoa-platform/stoa/issues/1767)) ([12ff779](https://github.com/stoa-platform/stoa/commit/12ff779fe7b6258e9193d5a89ec5fa1034da9492))
* **api:** extract discovery catalog to YAML files (CAB-1639) ([#1881](https://github.com/stoa-platform/stoa/issues/1881)) ([11e4635](https://github.com/stoa-platform/stoa/commit/11e46357c1fb74e5a01c4ef323d7374608a12a1d))
* **api:** gateway soft-delete + protection + restore (CAB-1749) ([#1567](https://github.com/stoa-platform/stoa/issues/1567)) ([9c2e24d](https://github.com/stoa-platform/stoa/commit/9c2e24dc597e723740ca08c6f729c8437067db9e))
* **api:** MCP OAuth DCR for one-click connector setup (CAB-1790) ([#1714](https://github.com/stoa-platform/stoa/issues/1714)) ([341f925](https://github.com/stoa-platform/stoa/commit/341f925109309823fb68aa9472a6c41cf6d81a98))
* **api:** multi-environment connector promotion (CAB-1812) ([#1733](https://github.com/stoa-platform/stoa/issues/1733)) ([bd92d56](https://github.com/stoa-platform/stoa/commit/bd92d568f5c29d82d66fdf239922593a6070df3e))
* **api:** multi-tenant audit index isolation with DLS (CAB-1789) ([#1686](https://github.com/stoa-platform/stoa/issues/1686)) ([1b6f596](https://github.com/stoa-platform/stoa/commit/1b6f596042dc009895ce2c8303f954d0a6a14fff))
* **api:** parse Server-Timing header into multi-span transaction data (CAB-1790) ([#1688](https://github.com/stoa-platform/stoa/issues/1688)) ([8b2697b](https://github.com/stoa-platform/stoa/commit/8b2697b50a399ab013a3e876b6f3f2c207696400))
* **api:** per-tenant CA keypair generation + CSR signing (CAB-1787) ([#1681](https://github.com/stoa-platform/stoa/issues/1681)) ([b3d769f](https://github.com/stoa-platform/stoa/commit/b3d769f79be25f6a079df330bd8e3eab09071d65))
* **api:** per-worker Pushgateway metrics + cost alert dedup (CAB-1824) ([#1770](https://github.com/stoa-platform/stoa/issues/1770)) ([7fe808c](https://github.com/stoa-platform/stoa/commit/7fe808cfd47d8d8eec13395fee8075cbd2adf5e2))
* **api:** promotion model + schema + repository + migration (CAB-1706 W1) ([#1573](https://github.com/stoa-platform/stoa/issues/1573)) ([c36aa34](https://github.com/stoa-platform/stoa/commit/c36aa34866ea285e726f3b58868999403da43e6e))
* **api:** promotion router + service + RBAC + Kafka (CAB-1706 W2) ([#1574](https://github.com/stoa-platform/stoa/issues/1574)) ([8a53ea5](https://github.com/stoa-platform/stoa/commit/8a53ea5efcafd90372c9b9fc07a8866eafaa3917))
* **api:** Python SDK generation pipeline from OpenAPI spec (CAB-1880) ([#1873](https://github.com/stoa-platform/stoa/issues/1873)) ([1863dff](https://github.com/stoa-platform/stoa/commit/1863dff6eda5e44f7e6c545513eb21b9d88b7c85))
* **api:** realistic traffic seeder for Call Flow Dashboard (CAB-1869) ([#1854](https://github.com/stoa-platform/stoa/issues/1854)) ([09d564f](https://github.com/stoa-platform/stoa/commit/09d564fcc83c5fb36c56ef1b3b3d070cdebdd968))
* **api:** route chat assistant through Stoa Gateway LLM proxy (CAB-1822) ([#1759](https://github.com/stoa-platform/stoa/issues/1759)) ([83f0bfd](https://github.com/stoa-platform/stoa/commit/83f0bfd9d86178e52d4ca9f957b4b4013536d94d))
* **api:** security profile per application (CAB-1744) ([#1541](https://github.com/stoa-platform/stoa/issues/1541)) ([5c70616](https://github.com/stoa-platform/stoa/commit/5c7061690f14ba73cbc28a3f7e7e6960db3bdb9b))
* **api:** seed 5 real APIs + echo fallback for realdata traffic (CAB-1856) ([#1812](https://github.com/stoa-platform/stoa/issues/1812)) ([7186fe9](https://github.com/stoa-platform/stoa/commit/7186fe984ec241622effcdbec1b2be32950f73d5))
* **api:** seed gateway instances for multi-env platform ([#1485](https://github.com/stoa-platform/stoa/issues/1485)) ([51f0543](https://github.com/stoa-platform/stoa/commit/51f0543f1226d14b1bdbabe15eaee7ecc3385111))
* **api:** SSE transport for MCP tool discovery (CAB-1791) ([#1692](https://github.com/stoa-platform/stoa/issues/1692)) ([079a720](https://github.com/stoa-platform/stoa/commit/079a72013adf87659654485e6e9907b9b147c980))
* **api:** switch LLM cost dashboard to DB-backed queries (CAB-1822) ([#1771](https://github.com/stoa-platform/stoa/issues/1771)) ([f872831](https://github.com/stoa-platform/stoa/commit/f872831f809b49e7de173e99c4826dd80e3c7089))
* **api:** type all untyped API responses and clean OpenAPI spec (CAB-1680) ([#1871](https://github.com/stoa-platform/stoa/issues/1871)) ([34ed129](https://github.com/stoa-platform/stoa/commit/34ed1296a760d2cfa929af65348f64028752eeab))
* **api:** type response schemas + clean operationIds (CAB-1680) ([#1486](https://github.com/stoa-platform/stoa/issues/1486)) ([7c4b5d1](https://github.com/stoa-platform/stoa/commit/7c4b5d128d49bc50232de468117a146c67221c7d))
* **api:** vault graceful degradation + config settings (CAB-1792) ([#1691](https://github.com/stoa-platform/stoa/issues/1691)) ([4c8bb1e](https://github.com/stoa-platform/stoa/commit/4c8bb1e36161977ab876b0c2170bb42598fed59b))
* **ci:** multi-agent quality gate for L1 pipeline (CAB-1807) ([#1715](https://github.com/stoa-platform/stoa/issues/1715)) ([de6972d](https://github.com/stoa-platform/stoa/commit/de6972de6c1658c65661c804bbf229cc546c62dd))
* **gateway:** add gRPC protocol support with proto parser and MCP bridge (CAB-1755) ([#1757](https://github.com/stoa-platform/stoa/issues/1757)) ([c221fef](https://github.com/stoa-platform/stoa/commit/c221fefeb9a412b456ce63277d29166d63094e9c))
* **gateway:** API proxy config + credential injection (CAB-1723, CAB-1724) ([#1516](https://github.com/stoa-platform/stoa/issues/1516)) ([f8abfd1](https://github.com/stoa-platform/stoa/commit/f8abfd11970b61db3fec6c342b203d204ebdbdaa))
* **gateway:** wire PingoraPool into proxy path (CAB-1849) ([#1905](https://github.com/stoa-platform/stoa/issues/1905)) ([ba39741](https://github.com/stoa-platform/stoa/commit/ba397419b0eae445ccf29b7c0b8d0f0f2d4733e8))
* **helm:** add shared secrets template + values schema (CAB-1863) ([#1816](https://github.com/stoa-platform/stoa/issues/1816)) ([ab91918](https://github.com/stoa-platform/stoa/commit/ab919181c9131eeb92c853beed6e4cf585d5cb62))
* **helm:** resource lifecycle label taxonomy + Kyverno enforcement (CAB-1877) ([#1864](https://github.com/stoa-platform/stoa/issues/1864)) ([49c186f](https://github.com/stoa-platform/stoa/commit/49c186f9765aef2ba389fe3a99ea77ef1f5610a4))
* **portal,api:** enriched API cards + faceted search with sort and tag filters (CAB-1906) ([#1959](https://github.com/stoa-platform/stoa/issues/1959)) ([c03bd4c](https://github.com/stoa-platform/stoa/commit/c03bd4c6d98f2bb7a9c72ccfaa748433cb1524e2))
* subscription OAuth2 overhaul — remove API keys, use client_credentials flow ([#1458](https://github.com/stoa-platform/stoa/issues/1458)) ([705859f](https://github.com/stoa-platform/stoa/commit/705859f81b357f955fca1fe537d701a3bc20c80c))
* **ui:** add contextual sub-navigation for hidden pages (CAB-1785) ([#1678](https://github.com/stoa-platform/stoa/issues/1678)) ([6f2f8d1](https://github.com/stoa-platform/stoa/commit/6f2f8d1ee3caef9ae9c2c22b809bc7ce52c65acc))
* **ui:** add OAuth setup dialog for MCP connectors (CAB-1790) ([#1704](https://github.com/stoa-platform/stoa/issues/1704)) ([83f4b0c](https://github.com/stoa-platform/stoa/commit/83f4b0cceb0215ef8224e7a3f1705955a6bf9b7a))
* **ui:** API detail page with lifecycle management (CAB-1813) ([#1736](https://github.com/stoa-platform/stoa/issues/1736)) ([843ef2e](https://github.com/stoa-platform/stoa/commit/843ef2e95361ddbbaa7ef2685ef0143066c70255))
* **ui:** consolidate observability dashboard with MCP, arena, and CUJ metrics ([#1659](https://github.com/stoa-platform/stoa/issues/1659)) ([63741e8](https://github.com/stoa-platform/stoa/commit/63741e850ca726b7f027c96d5d629528bf39a56d))
* **ui:** progressive streaming + tool rendering in FloatingChat (CAB-1816) ([#1738](https://github.com/stoa-platform/stoa/issues/1738)) ([2463e63](https://github.com/stoa-platform/stoa/commit/2463e636770aafe10dc8d76898c6c58978272a95))
* **ui:** replace fake Operations panels with Grafana embeds (CAB-1766) ([#1632](https://github.com/stoa-platform/stoa/issues/1632)) ([31488db](https://github.com/stoa-platform/stoa/commit/31488db9dfde6ab5373102edbfb1428ce81fdfa3))


### Bug Fixes

* **api,gateway:** add internal tool discovery with X-Gateway-Key auth (CAB-1817) ([#1739](https://github.com/stoa-platform/stoa/issues/1739)) ([7ca4769](https://github.com/stoa-platform/stoa/commit/7ca476956fc472fd4e88aa71d442e236e153f0b0))
* **api,gateway:** fix gateway health check + inline app creation (CAB-1907) ([#1963](https://github.com/stoa-platform/stoa/issues/1963)) ([cdc15b5](https://github.com/stoa-platform/stoa/commit/cdc15b510a88b3e619d1d4cbe7bcf030ab3ba033))
* **api,portal:** harden API subscription flow with OAuth2 validation ([#1466](https://github.com/stoa-platform/stoa/issues/1466)) ([94126a7](https://github.com/stoa-platform/stoa/commit/94126a7809d995e6a778077dc5d806be4b70ad2b))
* **api,ui:** 2-eyes for staging, 4-eyes for production only (CAB-1706) ([#1581](https://github.com/stoa-platform/stoa/issues/1581)) ([9053a1e](https://github.com/stoa-platform/stoa/commit/9053a1e8ca5727a1a48c50a786544c69b0572599))
* **api,ui:** add demo_mode flag, surface errors, fix tenant storage (CAB-1774) ([#1648](https://github.com/stoa-platform/stoa/issues/1648)) ([e703e1d](https://github.com/stoa-platform/stoa/commit/e703e1df5cdab0f27459acfd4e9d4c3a2c93c7f7))
* **api,ui:** align contracts router with tenant-scoped URL pattern ([#1899](https://github.com/stoa-platform/stoa/issues/1899)) ([a8afb25](https://github.com/stoa-platform/stoa/commit/a8afb250bde1262c99ac8b7d4aad83721cc35fca))
* **api,ui:** align metrics contract and fix polling bug (CAB-1774) ([#1646](https://github.com/stoa-platform/stoa/issues/1646)) ([bad5bd0](https://github.com/stoa-platform/stoa/commit/bad5bd0244eb0aef9615d73bfbbba14ac8dc319c))
* **api,ui:** deploy dialog uses git-synced APIs, not empty catalog cache (CAB-1888) ([#1898](https://github.com/stoa-platform/stoa/issues/1898)) ([c3feb41](https://github.com/stoa-platform/stoa/commit/c3feb411e7a16590dc22cb5860257f7f886f63f9))
* **api,ui:** fix AI Factory dashboard data quality (CAB-1666) ([#1457](https://github.com/stoa-platform/stoa/issues/1457)) ([f4864b8](https://github.com/stoa-platform/stoa/commit/f4864b8f613c80a1a1d384c385fda72e05c94ad4))
* **api,ui:** Keycloak password grant + stabilize flaky tests ([#1447](https://github.com/stoa-platform/stoa/issues/1447)) ([ee65c09](https://github.com/stoa-platform/stoa/commit/ee65c09518fe2382debdf7efc48061a796adb5a3))
* **api,ui:** return 503 when GitLab not configured + Button loading state (CAB-1790) ([#1705](https://github.com/stoa-platform/stoa/issues/1705)) ([72fa545](https://github.com/stoa-platform/stoa/commit/72fa5457e23dc9e845f0c10890352a8f05414a8f))
* **api,ui:** test button shows amber for 4xx, green only for 2xx ([#1945](https://github.com/stoa-platform/stoa/issues/1945)) ([8baf152](https://github.com/stoa-platform/stoa/commit/8baf15279b4ff52bfa0cde36408232b4650c8f2d))
* **api,ui:** use API name for GitLab deployment lookup (CAB-1803) ([#1731](https://github.com/stoa-platform/stoa/issues/1731)) ([201c3d9](https://github.com/stoa-platform/stoa/commit/201c3d972d4d9845a56a01805f77f2bd5802aa61))
* **api:** add connect mode to gateway registration (CAB-1819) ([#1741](https://github.com/stoa-platform/stoa/issues/1741)) ([cb2aaa8](https://github.com/stoa-platform/stoa/commit/cb2aaa8d9bca5518c2fed962a8a5ceb466835d4b))
* **api:** add GITLAB_PROJECT_ID to k8s ConfigMap ([#1453](https://github.com/stoa-platform/stoa/issues/1453)) ([147f517](https://github.com/stoa-platform/stoa/commit/147f51710537a4079ce7f72058efa781cbf853e0))
* **api:** add missing AsyncMock for ArgoCD adoption in gateway tests (CAB-1771) ([#1662](https://github.com/stoa-platform/stoa/issues/1662)) ([7d8e93b](https://github.com/stoa-platform/stoa/commit/7d8e93b0f81b6666631dffbf992902a7deb54361))
* **api:** attribute internal/gateway calls as service actors in audit (CAB-1793) ([#1702](https://github.com/stoa-platform/stoa/issues/1702)) ([ec60338](https://github.com/stoa-platform/stoa/commit/ec60338bd60ae4bd7ad0d17c7cbbd9626c9e8206))
* **api:** connect monitoring to OpenSearch and fix tenant filter ([#1670](https://github.com/stoa-platform/stoa/issues/1670)) ([4ab10ce](https://github.com/stoa-platform/stoa/commit/4ab10ced202c0a49f0e5dc54e523d76cec995f2d))
* **api:** correct migration 058 revision chain (CAB-1725) ([#1528](https://github.com/stoa-platform/stoa/issues/1528)) ([6506886](https://github.com/stoa-platform/stoa/commit/65068864a36a0b09fdebdec9406668542d8a5efb))
* **api:** correct migration 078 revision ID format ([#1910](https://github.com/stoa-platform/stoa/issues/1910)) ([602251f](https://github.com/stoa-platform/stoa/commit/602251f687474fc394de5a1d2a35deaa3088cbc5))
* **api:** correct proxy backend health endpoints (CAB-1725) ([#1530](https://github.com/stoa-platform/stoa/issues/1530)) ([5714005](https://github.com/stoa-platform/stoa/commit/5714005e3e518346a71ed630933ab6e8e268082e))
* **api:** deployment response compatible with ORM + dict (CAB-1888) ([#1921](https://github.com/stoa-platform/stoa/issues/1921)) ([366db12](https://github.com/stoa-platform/stoa/commit/366db1257436b079cd31f315a7a36431ea4dfa65))
* **api:** derive API status from deployment flags + fix prod env filter (CAB-1803) ([#1735](https://github.com/stoa-platform/stoa/issues/1735)) ([3b53c2f](https://github.com/stoa-platform/stoa/commit/3b53c2f7f3996259b90553994a13a0d37075b5ec))
* **api:** enrich chat assistant with accurate platform knowledge ([#1846](https://github.com/stoa-platform/stoa/issues/1846)) ([c171c6b](https://github.com/stoa-platform/stoa/commit/c171c6b900035bad82d9e61206d332312ef65a25))
* **api:** extract audit actor after call_next for JWT attribution (CAB-1793) ([#1693](https://github.com/stoa-platform/stoa/issues/1693)) ([b105ca3](https://github.com/stoa-platform/stoa/commit/b105ca3e29634f22cf550d096fdb5857fae39274))
* **api:** fallback to OpenSearch _id in monitoring detail lookup ([#1676](https://github.com/stoa-platform/stoa/issues/1676)) ([5629c3b](https://github.com/stoa-platform/stoa/commit/5629c3b0b13f1063a2a98cc033c00d656e0af7d5))
* **api:** fix 2 broken test mocks blocking CI pipeline ([#1966](https://github.com/stoa-platform/stoa/issues/1966)) ([5931c17](https://github.com/stoa-platform/stoa/commit/5931c176768e9516ae326710faa519dab875b1bb))
* **api:** fix 25 test failures blocking CI Docker build on main ([#1697](https://github.com/stoa-platform/stoa/issues/1697)) ([5c24f85](https://github.com/stoa-platform/stoa/commit/5c24f85b08ffc1e4f65d05292cc6bc9180f96c36))
* **api:** fix alembic 065 down_revision breaking migration chain ([#1700](https://github.com/stoa-platform/stoa/issues/1700)) ([9f1d22a](https://github.com/stoa-platform/stoa/commit/9f1d22aa2947297f395159258b5533e21fb36afa))
* **api:** fix monitoring test + mypy errors blocking CI on main ([#1683](https://github.com/stoa-platform/stoa/issues/1683)) ([d5974ad](https://github.com/stoa-platform/stoa/commit/d5974add538112cd17cdc2334458672a23c397e0))
* **api:** handle dict-format capabilities in gateway response schema ([#1503](https://github.com/stoa-platform/stoa/issues/1503)) ([d28aa3b](https://github.com/stoa-platform/stoa/commit/d28aa3b451a91d5d459ee7b6706a9da7b83195e6))
* **api:** handle unbound response variable in audit middleware ([#1674](https://github.com/stoa-platform/stoa/issues/1674)) ([8fa4bc7](https://github.com/stoa-platform/stoa/commit/8fa4bc7e8d61d9bf71b8cc3359677efc9a78b19d))
* **api:** improve chat assistant system prompt for accuracy and tone ([#1745](https://github.com/stoa-platform/stoa/issues/1745)) ([75ada53](https://github.com/stoa-platform/stoa/commit/75ada5388c3c2abe102877827f8308ec66d0689c))
* **api:** improve JWT sub claim handling (CAB-1669) ([#1549](https://github.com/stoa-platform/stoa/issues/1549)) ([55d40f7](https://github.com/stoa-platform/stoa/commit/55d40f7505e93531408f2eda2c704dfc743cca69))
* **api:** include connect mode in gateway mode stats (CAB-1819) ([#1758](https://github.com/stoa-platform/stoa/issues/1758)) ([21d8c4a](https://github.com/stoa-platform/stoa/commit/21d8c4a12afc762a56a2be51dc8cfb5dd2738a8a))
* **api:** inline sync deployments on creation (CAB-1888) ([#1918](https://github.com/stoa-platform/stoa/issues/1918)) ([116a6f4](https://github.com/stoa-platform/stoa/commit/116a6f401be62ead3ff0e16292b82ba747bf1331))
* **api:** join gateway info in deployment list response (CAB-1888) ([#1913](https://github.com/stoa-platform/stoa/issues/1913)) ([d89894e](https://github.com/stoa-platform/stoa/commit/d89894e5ef71be0afc981a8b5cd5ed76711845d3))
* **api:** make certificate persistence resilient to missing migration ([#1909](https://github.com/stoa-platform/stoa/issues/1909)) ([b17ab2d](https://github.com/stoa-platform/stoa/commit/b17ab2ddbebbfd76b0530da57bdb53c058fbd8bb))
* **api:** make monitoring demo detail coherent with list status codes ([#1677](https://github.com/stoa-platform/stoa/issues/1677)) ([4a055c3](https://github.com/stoa-platform/stoa/commit/4a055c312e3e002695c55a9bcbc6da365b1aad73))
* **api:** make tenant_id nullable in APITransaction schema ([#1672](https://github.com/stoa-platform/stoa/issues/1672)) ([ac2bd62](https://github.com/stoa-platform/stoa/commit/ac2bd621a21329786d721bc805613ebbc1d29daf))
* **api:** mock session.commit as AsyncMock in traces ingest tests ([#1460](https://github.com/stoa-platform/stoa/issues/1460)) ([b38a572](https://github.com/stoa-platform/stoa/commit/b38a5722a89953a5c6d48bd95a92fdcde2ab6615))
* **api:** move git_service guard after trial limits in create_api (CAB-1790) ([#1708](https://github.com/stoa-platform/stoa/issues/1708)) ([7d920cc](https://github.com/stoa-platform/stoa/commit/7d920cc48a6a1cb669939c5d566e5d61dd2dc8b6))
* **api:** pass client_secret via pending session (CAB-1790) ([#1726](https://github.com/stoa-platform/stoa/issues/1726)) ([6254daa](https://github.com/stoa-platform/stoa/commit/6254daa736450d12321cbfabe64e1286ad1c1b56))
* **api:** populate request.state.user for audit actor attribution (CAB-1793) ([#1699](https://github.com/stoa-platform/stoa/issues/1699)) ([8e02460](https://github.com/stoa-platform/stoa/commit/8e0246085b4f5d2a0e822c30cfdf5d04567d4b2c))
* **api:** prevent false offline status for unreachable external gateways ([#1696](https://github.com/stoa-platform/stoa/issues/1696)) ([589bd6c](https://github.com/stoa-platform/stoa/commit/589bd6c2954a3d17a5d9603c6d4823deb22152b0))
* **api:** raise on empty credential fallback instead of silent 401 (CAB-1908) ([#1973](https://github.com/stoa-platform/stoa/issues/1973)) ([eb67c31](https://github.com/stoa-platform/stoa/commit/eb67c317521b3dd3609aac2654d0a0450d8584ad))
* **api:** register api_gateway_assignments router before apis router (CAB-1888) ([#1903](https://github.com/stoa-platform/stoa/issues/1903)) ([7f8b621](https://github.com/stoa-platform/stoa/commit/7f8b6217e7b90bed2b56aa6b9e19597509db61cc))
* **api:** repair 15 pre-existing test failures blocking CP API pipeline ([#1902](https://github.com/stoa-platform/stoa/issues/1902)) ([109f56e](https://github.com/stoa-platform/stoa/commit/109f56ec7ac21f8e95248f4fe173f01da99cf752))
* **api:** repair Alembic migration chain (059 down_revision) ([#1579](https://github.com/stoa-platform/stoa/issues/1579)) ([8b51c05](https://github.com/stoa-platform/stoa/commit/8b51c05e18b40caff470e443b066b74ed4a1681c))
* **api:** resolve deployments stuck in pending/syncing status ([#1925](https://github.com/stoa-platform/stoa/issues/1925)) ([88594ca](https://github.com/stoa-platform/stoa/commit/88594ca65aebe78a09f10df2dffb24f7c89d5b06))
* **api:** resolve mypy errors blocking CI on main ([#1914](https://github.com/stoa-platform/stoa/issues/1914)) ([98bb16b](https://github.com/stoa-platform/stoa/commit/98bb16b774e2e07b1ac9bb6c601c8f08a4794033))
* **api:** resolve pre-existing mypy errors blocking CP API deploy ([#1463](https://github.com/stoa-platform/stoa/issues/1463)) ([47cdd29](https://github.com/stoa-platform/stoa/commit/47cdd296ca9edf51b921bf0c31ab6908d9fc9e00))
* **api:** set cloudflare proxy backend health to NULL (CAB-1725) ([#1532](https://github.com/stoa-platform/stoa/issues/1532)) ([5941e06](https://github.com/stoa-platform/stoa/commit/5941e068163150f9f590f6a96708e9341d80d83a))
* **api:** set environment on app create (CAB-1667) ([#1448](https://github.com/stoa-platform/stoa/issues/1448)) ([1754ea7](https://github.com/stoa-platform/stoa/commit/1754ea726a17665028cf18eef2919ca31f26cf54))
* **api:** strip timezone from period_start in usage/record (CAB-1822) ([#1768](https://github.com/stoa-platform/stoa/issues/1768)) ([fbd8617](https://github.com/stoa-platform/stoa/commit/fbd861714e4e558df45aa25c21d14bb87b13363e))
* **api:** support KEYCLOAK_ADMIN_PASSWORD env var fallback ([#1444](https://github.com/stoa-platform/stoa/issues/1444)) ([add2c97](https://github.com/stoa-platform/stoa/commit/add2c974313f43130daef0c3424388af69989ee5))
* **api:** update contract tests and OpenAPI snapshot for tenant-scoped routes ([#1901](https://github.com/stoa-platform/stoa/issues/1901)) ([2bbee48](https://github.com/stoa-platform/stoa/commit/2bbee48ac967b049a2a68713c9d226e0cb95ce7b))
* **api:** update deployment flags in GitLab on deploy ([#1454](https://github.com/stoa-platform/stoa/issues/1454)) ([d20a7e8](https://github.com/stoa-platform/stoa/commit/d20a7e8dfb6e33190ebee497599b0b4350bc6917))
* **api:** update OpenAPI snapshot for gateway cleanup + portal enrichment ([#1961](https://github.com/stoa-platform/stoa/issues/1961)) ([129491a](https://github.com/stoa-platform/stoa/commit/129491aa47a5cb87e74b72538479001f4ed1ff49))
* **api:** update OpenAPI snapshot for promotions/complete endpoint ([#1631](https://github.com/stoa-platform/stoa/issues/1631)) ([8a8b550](https://github.com/stoa-platform/stoa/commit/8a8b550535ae49cef6c119ec7a0503877d281c9d))
* **api:** update OpenAPI snapshot for versions endpoint (CAB-1813) ([#1743](https://github.com/stoa-platform/stoa/issues/1743)) ([b8b42ef](https://github.com/stoa-platform/stoa/commit/b8b42efe6178bb3beb7e785040c29cf328c6547b))
* **api:** update platform_info tests for enriched response schema ([#1849](https://github.com/stoa-platform/stoa/issues/1849)) ([5645e62](https://github.com/stoa-platform/stoa/commit/5645e62a23b862b68237d9bbc334e3aff8477c3b))
* **api:** use CAST() for jsonb in migration 057 ([#1491](https://github.com/stoa-platform/stoa/issues/1491)) ([e17dcc6](https://github.com/stoa-platform/stoa/commit/e17dcc61c6b1398c1f3c0b6d107f347ea470de45))
* **api:** use event_id.keyword for transaction detail lookup ([#1685](https://github.com/stoa-platform/stoa/issues/1685)) ([066c71c](https://github.com/stoa-platform/stoa/commit/066c71c684ead82502a79787a1a7169e7297bc63))
* **api:** use full revision slug in migration 057 ([#1488](https://github.com/stoa-platform/stoa/issues/1488)) ([81ecce3](https://github.com/stoa-platform/stoa/commit/81ecce36dbe380f7164e638cb9558b1630b4620d))
* **api:** use getattr for optional GATEWAY_ADMIN_KEY ([#1944](https://github.com/stoa-platform/stoa/issues/1944)) ([5f04472](https://github.com/stoa-platform/stoa/commit/5f044727d3651b078b335862da68081c7b0e6aea))
* **api:** use internal ArgoCD URL and add NetworkPolicies ([#1456](https://github.com/stoa-platform/stoa/issues/1456)) ([1026e18](https://github.com/stoa-platform/stoa/commit/1026e1858a68c380e958a01cca343c473581b1e4))
* **api:** use static ArgoCD API token for platform status ([#1459](https://github.com/stoa-platform/stoa/issues/1459)) ([9ec2bfb](https://github.com/stoa-platform/stoa/commit/9ec2bfb5b6d295ab027f13511b857ced1f2b9808))
* **auth:** add production redirect URIs to opensearch-dashboards OIDC client ([#1684](https://github.com/stoa-platform/stoa/issues/1684)) ([5f59fee](https://github.com/stoa-platform/stoa/commit/5f59fee8b6512dc7808d34d336ca7b3f1f5056dd))
* **ci:** add missing SYNC_ENGINE_INTERVAL_SECONDS mock in worker tests ([#1929](https://github.com/stoa-platform/stoa/issues/1929)) ([b360a7e](https://github.com/stoa-platform/stoa/commit/b360a7e8b6ae5b4ff5fb7beb3db0c9d8e5535d68))
* **ci:** break L3 dispatch loop — dedup + merged PR check ([#1512](https://github.com/stoa-platform/stoa/issues/1512)) ([a206d5d](https://github.com/stoa-platform/stoa/commit/a206d5da96a1b08e93deedccfbe154124fd7c114))
* **ci:** decouple Docker build/deploy from CI on main push ([#1511](https://github.com/stoa-platform/stoa/issues/1511)) ([57cedad](https://github.com/stoa-platform/stoa/commit/57cedadb51bcb21feba21fe04fd1906acbcbbe6d))
* **ci:** fix Arena L0/L2 failures and add serverless GHA benchmark ([#1950](https://github.com/stoa-platform/stoa/issues/1950)) ([0cc0548](https://github.com/stoa-platform/stoa/commit/0cc0548c24521979236471acb6cd189c8ca4c479))
* **ci:** gate docker/deploy jobs on CI success ([#1629](https://github.com/stoa-platform/stoa/issues/1629)) ([3f579ff](https://github.com/stoa-platform/stoa/commit/3f579ff633f7ae872e586b493c57da6d227a46a8))
* **ci:** report actual CI result in reusable workflows ([#1623](https://github.com/stoa-platform/stoa/issues/1623)) ([d65897e](https://github.com/stoa-platform/stoa/commit/d65897e036e8533ccebdb5716d9a09054208b385))
* **ci:** suppress mypy false-positives in adapters blocking main ([#1919](https://github.com/stoa-platform/stoa/issues/1919)) ([5d25cce](https://github.com/stoa-platform/stoa/commit/5d25cce8aac9ede17cf460b07ae0537741f8737d))
* **ci:** update get_deployment test to match JOIN-based query ([#1932](https://github.com/stoa-platform/stoa/issues/1932)) ([673420e](https://github.com/stoa-platform/stoa/commit/673420e67acdff4b31b870ba3b1a6cf6a74b293b))
* **ci:** update list_deployments test mock to return dict (CAB-1888) ([#1922](https://github.com/stoa-platform/stoa/issues/1922)) ([8d4b88c](https://github.com/stoa-platform/stoa/commit/8d4b88c60f2ea4c1502d866301248fedebd9551e))
* **ci:** update OpenAPI snapshot with gateway deployment fields ([#1920](https://github.com/stoa-platform/stoa/issues/1920)) ([5f491ce](https://github.com/stoa-platform/stoa/commit/5f491ced6bbf0cc351ddddc25d0e455e9815c22b))
* **ci:** update OpenAPI snapshot with new deployment endpoints ([#1942](https://github.com/stoa-platform/stoa/issues/1942)) ([e9e722f](https://github.com/stoa-platform/stoa/commit/e9e722ff15ac7b35ba36e92034b9704f54769630))
* **ci:** update snapshot + test mocks for deployed_environments ([#1956](https://github.com/stoa-platform/stoa/issues/1956)) ([a7fbeb8](https://github.com/stoa-platform/stoa/commit/a7fbeb88786b0ac56099f548623a76425efd652a))
* **ci:** use ubuntu-latest for CP API CI (CAB-1668) ([#1450](https://github.com/stoa-platform/stoa/issues/1450)) ([b00e696](https://github.com/stoa-platform/stoa/commit/b00e6966b8c7a60ec3a1b95f9ebecf12cb0942e7))
* **security:** persist opensearch security config + dashboard in git (CAB-1866) ([#1863](https://github.com/stoa-platform/stoa/issues/1863)) ([78ad9de](https://github.com/stoa-platform/stoa/commit/78ad9de2b19b144a28dacbdd087e7211298bb8aa))
* **security:** remove central bank references from codebase ([#1622](https://github.com/stoa-platform/stoa/issues/1622)) ([67326e2](https://github.com/stoa-platform/stoa/commit/67326e274098f3cd91a802cc73757e371f2bd0ac))
* **security:** remove stack trace exposure in error responses ([#1930](https://github.com/stoa-platform/stoa/issues/1930)) ([9774744](https://github.com/stoa-platform/stoa/commit/97747445a508b196c6dd1c3bbecdd3ff0206ba19))
* **security:** resolve 31 CodeQL and Trivy scan alerts ([#1565](https://github.com/stoa-platform/stoa/issues/1565)) ([fee5e7b](https://github.com/stoa-platform/stoa/commit/fee5e7b7fb0c550de18ad7f995ab392633fcd46c))
* **security:** resolve 7 CodeQL code scanning alerts ([#1749](https://github.com/stoa-platform/stoa/issues/1749)) ([ac9e39b](https://github.com/stoa-platform/stoa/commit/ac9e39b0d21d7eb6131e745ca27f5a6d36a845fc))
* **ui,api:** add gateway_type filter to drift detection (CAB-1887) ([#1892](https://github.com/stoa-platform/stoa/issues/1892)) ([63d15e7](https://github.com/stoa-platform/stoa/commit/63d15e7a8720f7aee2c3d80513c2548ff5f6deff))
* **ui:** align drift detection env filter with registry/overview (CAB-1887) ([#1894](https://github.com/stoa-platform/stoa/issues/1894)) ([7d8cf68](https://github.com/stoa-platform/stoa/commit/7d8cf68aa3433340f332d5dbfbfa975111d94ea3))
* **ui:** correct gateway instances API endpoint path ([#1533](https://github.com/stoa-platform/stoa/issues/1533)) ([1169783](https://github.com/stoa-platform/stoa/commit/11697832a8df442811e63571e479e7fbf5c674e8))
* **ui:** prevent OIDC interception of MCP connector OAuth callback (CAB-1790) ([#1720](https://github.com/stoa-platform/stoa/issues/1720)) ([ec5d957](https://github.com/stoa-platform/stoa/commit/ec5d957f6a98622c599364480b3952e1529da5a4))
* **ui:** resolve stoa-gateway text ambiguity in OperationsDashboard test ([#1634](https://github.com/stoa-platform/stoa/issues/1634)) ([4884664](https://github.com/stoa-platform/stoa/commit/4884664104d1a1751dc3bcd33f5798d83c186b04))
