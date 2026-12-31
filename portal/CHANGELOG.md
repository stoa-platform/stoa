# Changelog

## [1.9.3](https://github.com/stoa-platform/stoa/compare/portal-v1.9.2...portal-v1.9.3) (2026-12-31)


### Bug Fixes

* **deps:** remove glob and rimraf from the portal lint toolchain ([586adf3](https://github.com/stoa-platform/stoa/commit/586adf37c1056e7ef64afc8cc8afbaf10b512451))
* **deps:** remove glob and rimraf from the portal lint toolchain ([84a0600](https://github.com/stoa-platform/stoa/commit/84a0600ba97d6221162ad61ab5263ace65fd5adc))

## [1.9.2](https://github.com/stoa-platform/stoa/compare/portal-v1.9.1...portal-v1.9.2) (2026-12-30)


### Bug Fixes

* **portal:** allow no inline script in the csp ([cff6c91](https://github.com/stoa-platform/stoa/commit/cff6c919bdf6d9ed582f77f6fb71cefc51111b43))
* **portal:** allow only the addresses in use in the csp ([b9b690c](https://github.com/stoa-platform/stoa/commit/b9b690c93208b50e21bdec559b95ddbf757c9183))
* **portal:** allow only the addresses in use in the csp ([23cd4f1](https://github.com/stoa-platform/stoa/commit/23cd4f148270a5d6cdb1baa64acc21a1fecbbc4d))
* **portal:** limit the page to the services it is configured with ([efba809](https://github.com/stoa-platform/stoa/commit/efba8094392ea466349b87f91474f06aa596f993))
* **portal:** refuse API key configs for a gateway without HTTPS ([14dcfae](https://github.com/stoa-platform/stoa/commit/14dcfae55bdf34182ad359a45078f803b697c8b7))
* **portal:** refuse API key configs for a gateway without HTTPS ([b102aea](https://github.com/stoa-platform/stoa/commit/b102aeaef740f9db7e3789191c22d15ac7b09560))
* **portal:** restrict the csp to local scripts and configured services ([f8f909c](https://github.com/stoa-platform/stoa/commit/f8f909c5770bb8acd22cbe4fa5e819ab34e91975))
* **portal:** stop allowing every subdomain in the csp ([9434b0d](https://github.com/stoa-platform/stoa/commit/9434b0d9f237531ba03f0d1eebf200f7ab4a2911))
* **portal:** stop allowing every subdomain in the csp ([124866b](https://github.com/stoa-platform/stoa/commit/124866bf72fc3b63bc63d245f3bfce69d3d121cd))

## [1.9.1](https://github.com/stoa-platform/stoa/compare/portal-v1.9.0...portal-v1.9.1) (2026-12-26)


### Bug Fixes

* **portal:** allow only the addresses in use in the csp ([b9b690c](https://github.com/stoa-platform/stoa/commit/b9b690c93208b50e21bdec559b95ddbf757c9183))
* **portal:** allow only the addresses in use in the csp ([23cd4f1](https://github.com/stoa-platform/stoa/commit/23cd4f148270a5d6cdb1baa64acc21a1fecbbc4d))

## [1.9.0](https://github.com/stoa-platform/stoa/compare/portal-v1.8.0...portal-v1.9.0) (2026-12-25)


### Features

* **portal:** try the MCP tools of an API from its page ([98f4beb](https://github.com/stoa-platform/stoa/commit/98f4bebaf9716c4377b8b6807bf3701962ec761d))
* **portal:** try the MCP tools of an API from its page ([e8e90c5](https://github.com/stoa-platform/stoa/commit/e8e90c59778ffd14f9f7f4b021089b73c0beec66))


### Bug Fixes

* **portal:** allow no inline script in the csp ([cff6c91](https://github.com/stoa-platform/stoa/commit/cff6c919bdf6d9ed582f77f6fb71cefc51111b43))
* **portal:** bound and validate sandbox requests ([281bd8f](https://github.com/stoa-platform/stoa/commit/281bd8fe6dbace4f972705a14307d71d2d2469f1))
* **portal:** bound and validate sandbox requests ([38e664b](https://github.com/stoa-platform/stoa/commit/38e664b5a0e02cfc45ffb08d800efcb8bec695e0))
* **portal:** call the tool invocation route of the gateway ([a64b38e](https://github.com/stoa-platform/stoa/commit/a64b38e48b2886308544f67857d8a7e6b93b59c1))
* **portal:** drop unsafe-inline scripts from the csp ([8c37449](https://github.com/stoa-platform/stoa/commit/8c374497aaf4631421cbeb3d6bfdb5a1ed166fa2))
* **portal:** drop unsafe-inline scripts from the csp ([0bee3f6](https://github.com/stoa-platform/stoa/commit/0bee3f6859731d63b522282a2e52d7ab28a309a3))
* **portal:** enforce schema validation under strict CSP and reset copy state ([7cddc7f](https://github.com/stoa-platform/stoa/commit/7cddc7f9f0c824b2d25af643609cbef13668983c))
* **portal:** filter unsafe links and expose control states ([2db8e25](https://github.com/stoa-platform/stoa/commit/2db8e251abbf86630ef271398338516efad172f4))
* **portal:** filter unsafe links and expose control states ([9ff3110](https://github.com/stoa-platform/stoa/commit/9ff31107b22f1ea688b81f687dfca111bcb3abe5))
* **portal:** harden the config export and the role parsing ([a1cdd37](https://github.com/stoa-platform/stoa/commit/a1cdd371f7f933a0c459d69ca099b9adf84a7ab5))
* **portal:** harden the config export and the role parsing ([8daba67](https://github.com/stoa-platform/stoa/commit/8daba67d8eccf233664eb818f46e1a26230528f4))
* **portal:** judge converted form values in any rule order ([42c9656](https://github.com/stoa-platform/stoa/commit/42c965606c2c47197a73f2383615ee00d2480c04))
* **portal:** keep the access token out of the grafana url ([51303ee](https://github.com/stoa-platform/stoa/commit/51303ee3e32afb9813ac985fb7819b71e4970f1d))
* **portal:** keep the access token out of the grafana url ([c3eb352](https://github.com/stoa-platform/stoa/commit/c3eb3521b46b3c67f4efd3ff0150521fb8144193))
* **portal:** limit the page to the services it is configured with ([efba809](https://github.com/stoa-platform/stoa/commit/efba8094392ea466349b87f91474f06aa596f993))
* **portal:** make sandbox requests cancellable and confirm once ([545f9c1](https://github.com/stoa-platform/stoa/commit/545f9c1a2cc12bc522ea5691e0a113a0b28eeef2))
* **portal:** make sandbox requests cancellable and confirm once ([c20586b](https://github.com/stoa-platform/stoa/commit/c20586b4dbd3b0c6c941126ab3f19a31728b0d7d))
* **portal:** make tool trials cancellable and stop faking responses ([73a4a30](https://github.com/stoa-platform/stoa/commit/73a4a307797349691c1a8869bba30b170cd0c16e))
* **portal:** make tool trials cancellable and stop faking responses ([5f11196](https://github.com/stoa-platform/stoa/commit/5f11196434a21d3fdcd74f36f52fd529da83c66f))
* **portal:** mask path query, Set-Cookie and subject token input ([a78df40](https://github.com/stoa-platform/stoa/commit/a78df4050c6b991e6b283fccacb63c78da614ff2))
* **portal:** mask secrets and escape generated commands ([06c8dc2](https://github.com/stoa-platform/stoa/commit/06c8dc20a6978d94bc5cfe1cd800123d525ca0d4))
* **portal:** mask secrets and escape generated commands ([da8ee7b](https://github.com/stoa-platform/stoa/commit/da8ee7b50e16a534898617d194b0b3938773a89a))
* **portal:** read every deployment setting at startup ([542bcd8](https://github.com/stoa-platform/stoa/commit/542bcd8cfe2b853487cdd23900820982e5bf5edd))
* **portal:** read every deployment setting at startup ([88edb69](https://github.com/stoa-platform/stoa/commit/88edb69eea5050ec33f5730e492f0528748988e7))
* **portal:** refuse API key configs for a gateway without HTTPS ([14dcfae](https://github.com/stoa-platform/stoa/commit/14dcfae55bdf34182ad359a45078f803b697c8b7))
* **portal:** refuse API key configs for a gateway without HTTPS ([b102aea](https://github.com/stoa-platform/stoa/commit/b102aeaef740f9db7e3789191c22d15ac7b09560))
* **portal:** report failed loads instead of empty lists ([365fdaa](https://github.com/stoa-platform/stoa/commit/365fdaaf8b23c2eb561d04a1b8ea0cbea73b8eef))
* **portal:** report failed loads instead of empty lists ([305abc7](https://github.com/stoa-platform/stoa/commit/305abc7d9b398b9ce33880faf2fe2b7ba113e5e7))
* **portal:** restrict the csp to local scripts and configured services ([f8f909c](https://github.com/stoa-platform/stoa/commit/f8f909c5770bb8acd22cbe4fa5e819ab34e91975))
* **portal:** run the e2e script with the playwright of e2e ([278dd47](https://github.com/stoa-platform/stoa/commit/278dd47cdaf8e4730ad75070de22b549bc1c1a2a))
* **portal:** show unavailable metrics instead of made-up zeros ([0f76cef](https://github.com/stoa-platform/stoa/commit/0f76ceffa728159ad23e8f5d43b7e074e73c7eb3))
* **portal:** show unavailable metrics instead of made-up zeros ([184dad0](https://github.com/stoa-platform/stoa/commit/184dad0fde9a706ea0274c6da1620b23836cc66f))
* **portal:** stop a tool trial when the tool changes ([5d6976a](https://github.com/stoa-platform/stoa/commit/5d6976ade7eb4434d35eeac047726f6af40424e0))
* **portal:** stop inventing api dates and endpoint counts ([011a4f1](https://github.com/stoa-platform/stoa/commit/011a4f164bfbdf1d55a59ba4db5512f2ab0c3a94))
* **portal:** stop inventing api dates and endpoint counts ([32e1847](https://github.com/stoa-platform/stoa/commit/32e18471b4467ee5b19d9571566d16fb4454d040))
* **portal:** tell missing usage data from an empty one ([e2d1af3](https://github.com/stoa-platform/stoa/commit/e2d1af313679575a9fa5ec04f87366ce7166f63e))
* **portal:** tell missing usage data from an empty one ([c9d5ac8](https://github.com/stoa-platform/stoa/commit/c9d5ac8d77b3f4ac891a5aa1458f6479440d7f21))
* **portal:** try only the tools whose tenant and environment are known ([7f92a47](https://github.com/stoa-platform/stoa/commit/7f92a47b6375486ee571528d26c5a1529bdd9ba4))

## [1.8.0](https://github.com/stoa-platform/stoa/compare/portal-v1.7.0...portal-v1.8.0) (2026-12-22)


### Features

* **portal:** add example-oriented API docs with Try It action and raw OpenAPI toggle ([dab3ee3](https://github.com/stoa-platform/stoa/commit/dab3ee36e85f10c9f70d8d9281472cadbfd6c147))
* **portal:** add example-oriented API docs with Try It action and raw OpenAPI toggle ([c8610f3](https://github.com/stoa-platform/stoa/commit/c8610f316aee4c4c4767dd817bfce4c9a0f2f84c))


### Bug Fixes

* **ci:** merge main and align the release-please pin for [#3730](https://github.com/stoa-platform/stoa/issues/3730) ([d5f8429](https://github.com/stoa-platform/stoa/commit/d5f84296f6661ba8303d8dfaaaf8860674e0579d))
* **demo:** clarify onboarding translation labels (CAB-3279) ([bd59e04](https://github.com/stoa-platform/stoa/commit/bd59e04f7deaa2d22759d83e372ea6f1291f6c67))
* **demo:** make the client and prospect journey reproducible (CAB-3279) ([ae2be38](https://github.com/stoa-platform/stoa/commit/ae2be38dd4b0b8d3c7cac2df6d99f2fbdeaa8c96))
* **demo:** require a ready Portal subscription before the REST call (CAB-3279) ([e8152ef](https://github.com/stoa-platform/stoa/commit/e8152ef68ff5490a0c757e30df89aca24936afa7))
* **portal:** abort environment discovery on timeout and unmount (CAB-3155) ([48776dd](https://github.com/stoa-platform/stoa/commit/48776dd824070693f3780a88b1819c9aaa6faca5))
* **portal:** abort environment discovery on timeout and unmount (CAB-3155) ([229cc4c](https://github.com/stoa-platform/stoa/commit/229cc4c1eb170ecd5d14507aa5b37c249c275545))
* **portal:** allow copying falsy tool responses in try-it form ([cd61c14](https://github.com/stoa-platform/stoa/commit/cd61c14978b4991f2cdd5b6d0c30bd1c20e86913))
* **portal:** allow copying falsy tool responses in try-it form ([1bc56b1](https://github.com/stoa-platform/stoa/commit/1bc56b11110691c2c1737c50a76137c06a7c2d45))
* **portal:** apply audience filter in Discover marketplace ([715854f](https://github.com/stoa-platform/stoa/commit/715854f97d9adb07454d58f716ec22b0eacab844))
* **portal:** apply audience filter in Discover marketplace ([9878678](https://github.com/stoa-platform/stoa/commit/98786784a29e8792fd8a39acc879828ebbeec6f1))
* **portal:** avoid false zero counts when taxonomy fails (CAB-3192) ([52dac05](https://github.com/stoa-platform/stoa/commit/52dac058df62a62d8b2ccc2a9144133b8b7c9fbf))
* **portal:** avoid false zero counts when taxonomy fails (CAB-3192) ([584db4f](https://github.com/stoa-platform/stoa/commit/584db4f452439b9913c0f769566b6d2a016dbb70))
* **portal:** avoid URLSearchParams.size dependency in buildRequestUrl ([048f2ba](https://github.com/stoa-platform/stoa/commit/048f2ba4f2b6652c55e1a7c7263cf7b4516db2b1))
* **portal:** calculate catalog total pages using effective page size ([3955185](https://github.com/stoa-platform/stoa/commit/395518582d235effd539290c643aa9e0f16c2d9a))
* **portal:** calculate catalog total pages using effective page size ([e719607](https://github.com/stoa-platform/stoa/commit/e7196075392b0a8f8161bf19df8b707d28bf9e37))
* **portal:** cap marketplace catalog pagination and stop on empty page ([42d98f8](https://github.com/stoa-platform/stoa/commit/42d98f866efe62c4557cbd2edc984f66df53630b))
* **portal:** cap marketplace catalog pagination and stop on empty page ([c5992f0](https://github.com/stoa-platform/stoa/commit/c5992f079cd926924297b556c65704b9b735db50))
* **portal:** clamp CallsTable currentPage when totalPages shrinks ([77643e4](https://github.com/stoa-platform/stoa/commit/77643e4a7a0d46be0e5cd9d983880ca325822df0))
* **portal:** clamp CallsTable currentPage when totalPages shrinks ([478de66](https://github.com/stoa-platform/stoa/commit/478de66f77e5471272ffa74a9018ad4de05f6ca1))
* **portal:** clamp negative usage quota values ([f81562e](https://github.com/stoa-platform/stoa/commit/f81562ed7f6a4ded7edc14308b3206cff8d06eb4))
* **portal:** clamp negative usage quota values ([1c39d29](https://github.com/stoa-platform/stoa/commit/1c39d29ff132139398f171a54c18eac47ded4bda))
* **portal:** clear stale JSON validation errors on Try It reset ([41b083e](https://github.com/stoa-platform/stoa/commit/41b083e60556ff2960a7917d0e792bda8fba176e))
* **portal:** clear stale JSON validation errors on Try It reset ([0430023](https://github.com/stoa-platform/stoa/commit/0430023f3190ed4ecee8503df947942b701639dc))
* **portal:** compute ResponseViewer size from rawBody when available ([27f3843](https://github.com/stoa-platform/stoa/commit/27f384315878ca4e6f32f608a995a7dfbcd953c7))
* **portal:** compute ResponseViewer size from rawBody when available ([4cbec6f](https://github.com/stoa-platform/stoa/commit/4cbec6f646c4a5a9b56e1121dcde6c1e772dc893))
* **portal:** copy raw response body verbatim in response viewer ([a1f6bd5](https://github.com/stoa-platform/stoa/commit/a1f6bd52bcbdae1f6a83f99a3639f00f11009b21))
* **portal:** copy raw response body verbatim in response viewer ([184b433](https://github.com/stoa-platform/stoa/commit/184b433400959bcf8334baed5027c2b53419fb6a))
* **portal:** count available tools from the MCP REST dashboard fallback ([76316ab](https://github.com/stoa-platform/stoa/commit/76316abb61e4850781826fe801615cfd7e4817e0))
* **portal:** count available tools from the MCP REST dashboard fallback ([88f0529](https://github.com/stoa-platform/stoa/commit/88f052965897c26623997c073e1eeedc8e88b085))
* **portal:** count Unicode code points in field validation ([f7141ae](https://github.com/stoa-platform/stoa/commit/f7141ae994715483a751f531882e7a7168925a74))
* **portal:** count Unicode code points in field validation ([b5c6947](https://github.com/stoa-platform/stoa/commit/b5c694726f58302a3208e71668b3ccf47f1e145f))
* **portal:** decode UTF-8 claims in the token exchange panel (CAB-3119) ([1ae1b99](https://github.com/stoa-platform/stoa/commit/1ae1b999121f3e262ba82d436984b0862f063a62))
* **portal:** decode UTF-8 claims in the token exchange panel (CAB-3119) ([df2d6ad](https://github.com/stoa-platform/stoa/commit/df2d6ad7bad8c196c1737fe8ba93cd826aeeb9a3))
* **portal:** display distinct badges for suspended and revoked MCP subscriptions ([0a1cadb](https://github.com/stoa-platform/stoa/commit/0a1cadbbc9b0012db35ee33eda9bf9d8895f4547))
* **portal:** display distinct badges for suspended and revoked MCP subscriptions ([ecafa85](https://github.com/stoa-platform/stoa/commit/ecafa8574b608861c11760428ffabf551d72287d))
* **portal:** distinguish rate limit loading failures from empty results ([ad949ec](https://github.com/stoa-platform/stoa/commit/ad949ec1838a52dbb735ceba401fd7d8b98a93d4))
* **portal:** distinguish rate limit loading failures from empty results ([492c4b0](https://github.com/stoa-platform/stoa/commit/492c4b03186b91b6c008bde25fb05ccb938c4107))
* **portal:** distinguish subscription loading failures from empty usage results ([781fe61](https://github.com/stoa-platform/stoa/commit/781fe61134965c0d242b01d3ed7d1926bfed75fe))
* **portal:** distinguish subscription loading failures from empty usage results ([5dd46c2](https://github.com/stoa-platform/stoa/commit/5dd46c29d92d8e31096929863d51f3d211f41236))
* **portal:** encode MCP export credentials as UTF-8 before Base64 ([4a20f17](https://github.com/stoa-platform/stoa/commit/4a20f17afc02b20e14e4b8e7646bdf5056d81153))
* **portal:** encode MCP export credentials as UTF-8 before Base64 ([f10e28b](https://github.com/stoa-platform/stoa/commit/f10e28b2bfefecbfb65202e5f18f99ea0f2f9530))
* **portal:** enforce Content-Security-Policy and preserve security headers across nginx locations (CAB-3147) ([9cb350d](https://github.com/stoa-platform/stoa/commit/9cb350d74de0a27a21a437fd54c709c14a365ce9))
* **portal:** enforce Content-Security-Policy and preserve security headers across nginx locations (CAB-3147) ([77c3b25](https://github.com/stoa-platform/stoa/commit/77c3b25d62171fe0df33447709cfd092fd57b7b1))
* **portal:** fetch all API catalog pages in marketplace service ([15b8c33](https://github.com/stoa-platform/stoa/commit/15b8c337d367c0543994282e345a147d5ab0c81c))
* **portal:** fetch all API catalog pages in marketplace service ([fbc5179](https://github.com/stoa-platform/stoa/commit/fbc517949823af636df876767f15af9f38b134d1))
* **portal:** filter sandbox request prefill values ([1bd02d8](https://github.com/stoa-platform/stoa/commit/1bd02d8aabf3c797b858cb6026c42ba9e371d848))
* **portal:** filter sandbox request prefill values ([4efa34e](https://github.com/stoa-platform/stoa/commit/4efa34ee9c15eaba97010f24298e77753a366224))
* **portal:** filter sensitive prefill fields and inline query parameters ([d31224f](https://github.com/stoa-platform/stoa/commit/d31224f52bebc9b8794fb804f09a27db8b77b9a6))
* **portal:** filter sensitive prefill fields and inline query parameters ([6ab3edb](https://github.com/stoa-platform/stoa/commit/6ab3edba3ce157e4d65ac887dc3981b1e2175f95))
* **portal:** guard non-array required metadata in SchemaViewer ([b2a8580](https://github.com/stoa-platform/stoa/commit/b2a8580d0563724e4b20a13c9b520126575e1012))
* **portal:** guard non-array required metadata in SchemaViewer ([47a1960](https://github.com/stoa-platform/stoa/commit/47a1960fa67cdd6bbf7be95c22582b8180380cc8))
* **portal:** handle clipboard failures when copying OpenAPI specifications ([9b279be](https://github.com/stoa-platform/stoa/commit/9b279be8193b153ddd98cd82146c660afe9790b9))
* **portal:** handle clipboard failures when copying server credentials (CAB-3182) ([5801498](https://github.com/stoa-platform/stoa/commit/5801498bcacaa0f6b4fd0cd8f5a433542ff543f0))
* **portal:** handle clipboard failures when copying server credentials (CAB-3182) ([672b4c6](https://github.com/stoa-platform/stoa/commit/672b4c6a026128b45085a0ec33093f90e11f40ab))
* **portal:** handle invalid certificate display dates ([29610be](https://github.com/stoa-platform/stoa/commit/29610be1ac55f6ced3371e5848fcd16f0ba8ff3f))
* **portal:** handle invalid certificate display dates ([e5e6616](https://github.com/stoa-platform/stoa/commit/e5e66168dbc84064c823f99428cb3813ba798bd6))
* **portal:** handle invalid last-called timestamps in UsageStats ([981e6d8](https://github.com/stoa-platform/stoa/commit/981e6d8e195099a2c9a143c02ddeb1fac01c5ffe))
* **portal:** handle invalid last-called timestamps in UsageStats ([16d3ba6](https://github.com/stoa-platform/stoa/commit/16d3ba6e329ee0b10b6d17c455f62426b3ff9809))
* **portal:** handle invalid last-used timestamps in subscription lists ([94ffb25](https://github.com/stoa-platform/stoa/commit/94ffb25b4d4f3465849c37bcbbd2a7ddbbbcf4cb))
* **portal:** handle invalid last-used timestamps in subscription lists ([4ad5c1d](https://github.com/stoa-platform/stoa/commit/4ad5c1d0f6a92301c4f2cc77f97ca3db83c39f95))
* **portal:** handle invalid relative time inputs ([5770ce8](https://github.com/stoa-platform/stoa/commit/5770ce893fdde89092a3b1dfebf0e9187c8ed1ea))
* **portal:** handle invalid relative time inputs ([a1c99d0](https://github.com/stoa-platform/stoa/commit/a1c99d096d7df61ad80bd837a46d80c3498a0c0c))
* **portal:** handle invalid timestamps in recent calls ([2f9ef29](https://github.com/stoa-platform/stoa/commit/2f9ef29f52fa8d101a6263886e7aa69f2dca60ee))
* **portal:** handle invalid timestamps in recent calls ([2105346](https://github.com/stoa-platform/stoa/commit/21053468eac3f4324ce208439aa08b323d50db33))
* **portal:** handle invalid usage latency values ([31c84f0](https://github.com/stoa-platform/stoa/commit/31c84f07de5a884e64c70cd2c66273a710471789))
* **portal:** handle invalid usage latency values ([bc5f730](https://github.com/stoa-platform/stoa/commit/bc5f7309a48575f50781c8078b982b322cda28fc))
* **portal:** handle structured validation errors during signup ([67189cb](https://github.com/stoa-platform/stoa/commit/67189cb434bd3e11b4fff707cfe8f77543741369))
* **portal:** handle structured validation errors during signup ([d77d5eb](https://github.com/stoa-platform/stoa/commit/d77d5eb08f29d716cc65a925ae98da1a7e7ef8ff))
* **portal:** harden sandbox prefill path and header validation ([c7030bf](https://github.com/stoa-platform/stoa/commit/c7030bf39f0834de023589eb238531510c9b572b))
* **portal:** harden sandbox prefill path and header validation ([0a23d81](https://github.com/stoa-platform/stoa/commit/0a23d811acffbdc179a3036281ec68e814e8d604))
* **portal:** honor required fields in nested SchemaViewer properties ([7a3bf21](https://github.com/stoa-platform/stoa/commit/7a3bf215a2b85d7c167d81d9e0d1d478e31c73fa))
* **portal:** honor required fields in nested SchemaViewer properties ([27f42ee](https://github.com/stoa-platform/stoa/commit/27f42ee61dd5f35e756133c1c75ea05be0ef3ad4))
* **portal:** invalidate environment-scoped application detail after secret regeneration ([ed7960d](https://github.com/stoa-platform/stoa/commit/ed7960d6bfeadafd291ac53ef102f8a0c4817e4d))
* **portal:** invalidate environment-scoped application detail after secret regeneration ([f32ad0c](https://github.com/stoa-platform/stoa/commit/f32ad0cc3d53738e185f8a0a366dc0d6faa2dc78))
* **portal:** invalidate environment-scoped applications cache on delete ([6ef153f](https://github.com/stoa-platform/stoa/commit/6ef153f643dbbc3d517a41c317802138c163777a))
* **portal:** invalidate environment-scoped applications cache on delete ([fa53713](https://github.com/stoa-platform/stoa/commit/fa537133260ecd58786aaf4ceab9e159a962c1cb))
* **portal:** invalidate environment-scoped subscription cache after revocation ([2e0fb3b](https://github.com/stoa-platform/stoa/commit/2e0fb3b31061ea52b59db17b7d714d62cea2dc0d))
* **portal:** invalidate environment-scoped subscription cache after revocation ([710a935](https://github.com/stoa-platform/stoa/commit/710a9354128a395cb3aad642679ad93ae98f4165))
* **portal:** link featured APIs using their catalog identifier ([81df5d1](https://github.com/stoa-platform/stoa/commit/81df5d1a603935de09f27bb00885e161b1794518))
* **portal:** link featured APIs using their catalog identifier ([70773a6](https://github.com/stoa-platform/stoa/commit/70773a6be165a033bdce5425639c880bdddf99af))
* **portal:** normalize whitespace when extracting the welcome first name ([57a38fc](https://github.com/stoa-platform/stoa/commit/57a38fcba9a17429bd8b627a6727a62375d6d4a3))
* **portal:** normalize whitespace when extracting the welcome first name ([1d17d5e](https://github.com/stoa-platform/stoa/commit/1d17d5ee08d115615412e2d02be4adb439ea1e87))
* **portal:** paginate MCP server catalog loading ([e7abc0b](https://github.com/stoa-platform/stoa/commit/e7abc0b489314fa23357f0205b47a732b921ea62))
* **portal:** paginate MCP server catalog loading ([2008c7f](https://github.com/stoa-platform/stoa/commit/2008c7fc103f80ad19d1160bc5cb763d1ff321e2))
* **portal:** parse scientific notation in daily chat budgets ([1ea79f2](https://github.com/stoa-platform/stoa/commit/1ea79f20bdf81f3f815c5f54689dda3e3de229aa))
* **portal:** parse scientific notation in daily chat budgets ([8634d0f](https://github.com/stoa-platform/stoa/commit/8634d0f46b3c85ee6ab7352b417ec99bc8b7554c))
* **portal:** preserve API display names in marketplace search ([24886e9](https://github.com/stoa-platform/stoa/commit/24886e9ff7dbe22cd07b0d28c77c873d8879876d))
* **portal:** preserve API display names in marketplace search ([4dc93f4](https://github.com/stoa-platform/stoa/commit/4dc93f4f21fdd36d5e123566244ad53d20d37a46))
* **portal:** preserve calendar days in usage chart labels ([abf259b](https://github.com/stoa-platform/stoa/commit/abf259b0e28968da6a133c724279037f59c77a6d))
* **portal:** preserve calendar days in usage chart labels ([e7bcdc2](https://github.com/stoa-platform/stoa/commit/e7bcdc28d048fac394818e72db1ce14b11fb33e5))
* **portal:** preserve existing query parameters in API sandbox ([cffa4a9](https://github.com/stoa-platform/stoa/commit/cffa4a91b461d385371acc1816389364ed4281f5))
* **portal:** preserve existing query parameters in API sandbox ([6a0169a](https://github.com/stoa-platform/stoa/commit/6a0169a330cc507b351bcd9ce24a725ec232d762))
* **portal:** preserve fractional precision when formatting plan quotas ([c5eff57](https://github.com/stoa-platform/stoa/commit/c5eff571b5ba4e6b53b3effc13efbb1c1ac5d74c))
* **portal:** preserve fractional precision when formatting plan quotas ([f3e965b](https://github.com/stoa-platform/stoa/commit/f3e965b70eb13f818ca661f5fe2ef2dc28921bb8))
* **portal:** preserve original response text in sandbox raw view ([4e12715](https://github.com/stoa-platform/stoa/commit/4e12715b62b68749948ecc6a75357accbba5efc7))
* **portal:** preserve original response text in sandbox raw view ([a5abf02](https://github.com/stoa-platform/stoa/commit/a5abf02f289d9ebc30db5498326fda5e0ecdcdda))
* **portal:** prevent premature quota warning thresholds ([b2d4f40](https://github.com/stoa-platform/stoa/commit/b2d4f40feb32b56234b591ce300bc7dfd4a29042))
* **portal:** prevent premature quota warning thresholds ([76f3c77](https://github.com/stoa-platform/stoa/commit/76f3c77dae4c3c7b2d6db437aa8d35a7b918d3cc))
* **portal:** prevent stale JSON arguments from being submitted in Try It ([88f9d57](https://github.com/stoa-platform/stoa/commit/88f9d577b0f3dbe2059a9afa119c6a93b3773e37))
* **portal:** prevent stale JSON arguments from being submitted in Try It ([a95f14b](https://github.com/stoa-platform/stoa/commit/a95f14b34bde9fc4881f55a20146d963fe3033eb))
* **portal:** prevent stray zeros for missing daily quota ([0223f69](https://github.com/stoa-platform/stoa/commit/0223f697461155e262b7fae8cf98692dc0a8c245))
* **portal:** prevent stray zeros for missing daily quota ([4fa19f0](https://github.com/stoa-platform/stoa/commit/4fa19f0928bf208979d577845f2cd3f800870c65))
* **portal:** propagate the universe filter to catalog requests (CAB-3181) ([45c4e3e](https://github.com/stoa-platform/stoa/commit/45c4e3eb17e74083c7cbd4db01e575a8282f6cf1))
* **portal:** propagate the universe filter to catalog requests (CAB-3181) ([33694b2](https://github.com/stoa-platform/stoa/commit/33694b2f3a711694562973dfc2357a81e2d4620e))
* **portal:** provide accessible names for subscription detail links ([92293a0](https://github.com/stoa-platform/stoa/commit/92293a02952db33932bf4901f7988dae14647bac))
* **portal:** provide accessible names for subscription detail links ([7fc7b8c](https://github.com/stoa-platform/stoa/commit/7fc7b8c50f99ecd6b59e2921107093de7c952a2c))
* **portal:** recognize JSON media types case-insensitively ([32b0b6b](https://github.com/stoa-platform/stoa/commit/32b0b6bdd7411b61cfa56fdb2a7cb28e8e117f93))
* **portal:** recognize JSON media types case-insensitively ([734729f](https://github.com/stoa-platform/stoa/commit/734729f80d533e4563a3701efe18c928bbf835bf))
* **portal:** recover execution history when the current page disappears ([a1d97c1](https://github.com/stoa-platform/stoa/commit/a1d97c1c91c8703bab74269659284f9898e4ae58))
* **portal:** reject future timestamps in tool last-call statistics (CAB-3214) ([fefe244](https://github.com/stoa-platform/stoa/commit/fefe24475355254b50ed420907047d3fe9feafed))
* **portal:** reject future timestamps in tool last-call statistics (CAB-3214) ([57385fd](https://github.com/stoa-platform/stoa/commit/57385fd9fab7348aac90e72eaaece5f1c110d2ad))
* **portal:** remove deleted application detail entry from query cache ([7964dfd](https://github.com/stoa-platform/stoa/commit/7964dfd8dd2f3ab02231d1ee797f91d883ec60dd))
* **portal:** remove deleted application detail entry from query cache ([72cef92](https://github.com/stoa-platform/stoa/commit/72cef9244a9ea7a9ed3ac6e910996dce6aef0bc1))
* **portal:** remove hardcoded success rate trend badge on usage page ([c159fa5](https://github.com/stoa-platform/stoa/commit/c159fa5122150517f9b225b0ea9ac393976ef498))
* **portal:** remove hardcoded success rate trend badge on usage page ([69680f6](https://github.com/stoa-platform/stoa/commit/69680f6110226fcceb1b390bfad70322922a9224))
* **portal:** render 0ms latency instead of a dash in UsageStats ([2910436](https://github.com/stoa-platform/stoa/commit/2910436a6d7bd38f59da37605b8b8c1a07dcef8c))
* **portal:** render 0ms latency instead of a dash in UsageStats ([4dd51c9](https://github.com/stoa-platform/stoa/commit/4dd51c91a5205aedc4747a60660f0a4b2dd23d7f))
* **portal:** render the empty error taxonomy state correctly ([af844b0](https://github.com/stoa-platform/stoa/commit/af844b035dfb02f9bd9d3f0df895050ee4b11727))
* **portal:** render the empty error taxonomy state correctly ([5abf959](https://github.com/stoa-platform/stoa/commit/5abf959892e632ba944b1510cfa8d7c07050ac22))
* **portal:** render zero success rate instead of dash in usage stats ([652b9ef](https://github.com/stoa-platform/stoa/commit/652b9efa91575bb39e276fed31ee507ccdd15b35))
* **portal:** render zero success rate instead of dash in usage stats ([a995847](https://github.com/stoa-platform/stoa/commit/a995847a302ad54104d6f7a26a04373c5b4d07d0))
* **portal:** render zero-count onboarding stages with zero width ([6f9a30f](https://github.com/stoa-platform/stoa/commit/6f9a30fde8c191e31900f2697bc37f1663f6daec))
* **portal:** render zero-count onboarding stages with zero width ([a588256](https://github.com/stoa-platform/stoa/commit/a588256bb6f84e7033b667f3d1b6909055cdfbd3))
* **portal:** report clipboard failures when exporting MCP configuration ([1333690](https://github.com/stoa-platform/stoa/commit/133369047e60007575706e6d8ccd7b6b4154964e))
* **portal:** require an invitation code for standard signup (CAB-3159) ([495bc84](https://github.com/stoa-platform/stoa/commit/495bc84de283f7f9c24877f59b84fa2614f75711))
* **portal:** require an invitation code for standard signup (CAB-3159) ([d6efcc0](https://github.com/stoa-platform/stoa/commit/d6efcc0d513d88c5d8e105ed97de581f808ab5a9))
* **portal:** reset application form after successful creation ([c98cacf](https://github.com/stoa-platform/stoa/commit/c98cacf16cfe5a3af27f25c1ef9fe9dfe6d84fb1))
* **portal:** reset application form after successful creation ([021e11f](https://github.com/stoa-platform/stoa/commit/021e11f8bc9ad01f1bb00d83f6b6f2bc076b2ef9))
* **portal:** return dash for invalid timestamps in RecentActivity ([cc79cbf](https://github.com/stoa-platform/stoa/commit/cc79cbf7fd09b237477ffa0826151a723ee4cdef))
* **portal:** return dash for invalid timestamps in RecentActivity ([15895ae](https://github.com/stoa-platform/stoa/commit/15895aea6fea1dc360d65e16f2949e65d9cbc688))
* **portal:** roll over UsageStats formatNumber to 1.0M at 999950 (CAB-3241) ([1333194](https://github.com/stoa-platform/stoa/commit/1333194aed0a8c1ed7b19f3ff8758b6dfca245d1))
* **portal:** roll over UsageStats formatNumber to 1.0M at 999950 (CAB-3241) ([3d7ca29](https://github.com/stoa-platform/stoa/commit/3d7ca291b886d922ab053055d5bf38d27bb05835))
* **portal:** scope API catalog hover prefetch key by active environment ([d47d241](https://github.com/stoa-platform/stoa/commit/d47d241ade51dc2b0cd2dd35a63ed3840560b271))
* **portal:** scope API catalog hover prefetch key by active environment ([cfd50e7](https://github.com/stoa-platform/stoa/commit/cfd50e701784b1be6195a0dcf545e4bd968cfb64))
* **portal:** search all MCP tool names in the marketplace ([7492b75](https://github.com/stoa-platform/stoa/commit/7492b7595690b2be2cd3eaa46a1073b56c848203))
* **portal:** search all MCP tool names in the marketplace ([ba62e4f](https://github.com/stoa-platform/stoa/commit/ba62e4f35b81c300684c70891c6aa73d3a222e2f))
* **portal:** show alert when clipboard copy fails on new service account ([2cc8822](https://github.com/stoa-platform/stoa/commit/2cc8822329cff080a1d2addd2215d66b12505f5d))
* **portal:** show alert when clipboard copy fails on new service account ([b5fe36c](https://github.com/stoa-platform/stoa/commit/b5fe36ccaa3bebdd3a27991798fc8ecf030c308b))
* **portal:** standardize client diagnostics (CAB-3100) ([5c79ec5](https://github.com/stoa-platform/stoa/commit/5c79ec51358eb35ca69d5ce71ff17e7fc9f5ac7e))
* **portal:** standardize client diagnostics (CAB-3100) ([66b7668](https://github.com/stoa-platform/stoa/commit/66b76687c06330ecc7dfaf7921ee88b213579271))
* **portal:** switch formatNumber to 1.0M at 999950 instead of 1000.0k (CAB-3251) ([6c6883b](https://github.com/stoa-platform/stoa/commit/6c6883b2be346a3bdd78fe6cf7eb48682681f423))
* **portal:** switch formatNumber to 1.0M at 999950 instead of 1000.0k (CAB-3251) ([6e8119e](https://github.com/stoa-platform/stoa/commit/6e8119ed4920f63f7703bfed3b27f989159ca0c2))
* **portal:** throw when useAPI receives a null catalog result (CAB-1917) ([ee4eaba](https://github.com/stoa-platform/stoa/commit/ee4eabaac859c1c67599c6bea96109ea2016c31a))
* **portal:** throw when useAPI receives a null catalog result (CAB-1917) ([9fda40f](https://github.com/stoa-platform/stoa/commit/9fda40fc2fccf3d2290fb983a3dbf8dfd70c1dd8))
* **portal:** validate sandbox request paths and filter prefilled headers ([9c50b3c](https://github.com/stoa-platform/stoa/commit/9c50b3c4c7750a0d70a6d44095972782c6ee79ef))
* **portal:** validate sandbox request paths and filter prefilled headers ([3ced729](https://github.com/stoa-platform/stoa/commit/3ced729ce18d80d8dfda9df82af308ff96b66b23))
* **shared:** standardize operational messages (CAB-3097) ([79e2756](https://github.com/stoa-platform/stoa/commit/79e2756bc557dd20bee144bf90c85aabd7034838))
* **shared:** standardize operational messages (CAB-3097) ([ef28db0](https://github.com/stoa-platform/stoa/commit/ef28db040163e428e54fcb23c391dd0fca95b199))

## [1.7.0](https://github.com/stoa-platform/stoa/compare/portal-v1.6.6...portal-v1.7.0) (2026-12-19)


### Features

* **portal:** add example-oriented API docs with Try It action and raw OpenAPI toggle ([dab3ee3](https://github.com/stoa-platform/stoa/commit/dab3ee36e85f10c9f70d8d9281472cadbfd6c147))
* **portal:** add example-oriented API docs with Try It action and raw OpenAPI toggle ([c8610f3](https://github.com/stoa-platform/stoa/commit/c8610f316aee4c4c4767dd817bfce4c9a0f2f84c))
* **portal:** add human-friendly OpenAPI summary view in API detail ([87a2dc0](https://github.com/stoa-platform/stoa/commit/87a2dc0edc06d4187b896058571077ae0e68c656))
* **portal:** add human-friendly OpenAPI summary view in API detail ([62eeaf1](https://github.com/stoa-platform/stoa/commit/62eeaf19a322be6f5411215ea322681edf07fffd))
* **portal:** add zh-CN localization and language toggle support ([ab4bfba](https://github.com/stoa-platform/stoa/commit/ab4bfba135e7e1156f82d7cd0720a9438bcc9414))
* **portal:** add zh-CN localization and language toggle support ([4b7f2c1](https://github.com/stoa-platform/stoa/commit/4b7f2c1d8c97320facb784bd7acfd6cafb301bb7))


### Bug Fixes

* **control-plane:** require auth on certificate endpoints (CAB-2768) ([693f4e1](https://github.com/stoa-platform/stoa/commit/693f4e160673d68d90e211fe95b4cea4139b9aa8))
* **control-plane:** require auth on certificate endpoints (CAB-2768) ([d0014f7](https://github.com/stoa-platform/stoa/commit/d0014f7b9f722deb58fd4feee90c71877d25cb8f))
* **portal:** allow copying falsy tool responses in try-it form ([cd61c14](https://github.com/stoa-platform/stoa/commit/cd61c14978b4991f2cdd5b6d0c30bd1c20e86913))
* **portal:** allow copying falsy tool responses in try-it form ([1bc56b1](https://github.com/stoa-platform/stoa/commit/1bc56b11110691c2c1737c50a76137c06a7c2d45))
* **portal:** apply audience filter in Discover marketplace ([715854f](https://github.com/stoa-platform/stoa/commit/715854f97d9adb07454d58f716ec22b0eacab844))
* **portal:** apply audience filter in Discover marketplace ([9878678](https://github.com/stoa-platform/stoa/commit/98786784a29e8792fd8a39acc879828ebbeec6f1))
* **portal:** calculate catalog total pages using effective page size ([3955185](https://github.com/stoa-platform/stoa/commit/395518582d235effd539290c643aa9e0f16c2d9a))
* **portal:** calculate catalog total pages using effective page size ([e719607](https://github.com/stoa-platform/stoa/commit/e7196075392b0a8f8161bf19df8b707d28bf9e37))
* **portal:** cap marketplace catalog pagination and stop on empty page ([42d98f8](https://github.com/stoa-platform/stoa/commit/42d98f866efe62c4557cbd2edc984f66df53630b))
* **portal:** cap marketplace catalog pagination and stop on empty page ([c5992f0](https://github.com/stoa-platform/stoa/commit/c5992f079cd926924297b556c65704b9b735db50))
* **portal:** clamp CallsTable currentPage when totalPages shrinks ([77643e4](https://github.com/stoa-platform/stoa/commit/77643e4a7a0d46be0e5cd9d983880ca325822df0))
* **portal:** clamp CallsTable currentPage when totalPages shrinks ([478de66](https://github.com/stoa-platform/stoa/commit/478de66f77e5471272ffa74a9018ad4de05f6ca1))
* **portal:** display distinct badges for suspended and revoked MCP subscriptions ([0a1cadb](https://github.com/stoa-platform/stoa/commit/0a1cadbbc9b0012db35ee33eda9bf9d8895f4547))
* **portal:** display distinct badges for suspended and revoked MCP subscriptions ([ecafa85](https://github.com/stoa-platform/stoa/commit/ecafa8574b608861c11760428ffabf551d72287d))
* **portal:** distinguish execution history failures from empty results ([a9898d7](https://github.com/stoa-platform/stoa/commit/a9898d7134f3b0334b96063e977b64badef78c74))
* **portal:** distinguish execution history failures from empty results ([4ed8130](https://github.com/stoa-platform/stoa/commit/4ed8130f764a67ef966f3eb8dab8156478589b9e))
* **portal:** distinguish notification loading failures from empty results ([903249b](https://github.com/stoa-platform/stoa/commit/903249bcf49a065ebba24db0b91f81be33107561))
* **portal:** distinguish notification loading failures from empty results ([cbd9197](https://github.com/stoa-platform/stoa/commit/cbd9197984c3852d680e8c38fdf8ba490ab23fe3))
* **portal:** distinguish server subscription lookup failures from missing subscriptions ([62e2566](https://github.com/stoa-platform/stoa/commit/62e25664310d2b47593a3d9b77c0f73f4990504d))
* **portal:** distinguish server subscription lookup failures from missing subscriptions ([853e651](https://github.com/stoa-platform/stoa/commit/853e6516822500039747bcdc7c648ff795fffad6))
* **portal:** distinguish subscription loading failures from empty usage results ([781fe61](https://github.com/stoa-platform/stoa/commit/781fe61134965c0d242b01d3ed7d1926bfed75fe))
* **portal:** distinguish subscription loading failures from empty usage results ([5dd46c2](https://github.com/stoa-platform/stoa/commit/5dd46c29d92d8e31096929863d51f3d211f41236))
* **portal:** distinguish usage calls fetch errors from empty results ([926d73d](https://github.com/stoa-platform/stoa/commit/926d73d7b5b08fc004503a7b754911976366b6f9))
* **portal:** distinguish usage calls fetch errors from empty results ([ffb4c33](https://github.com/stoa-platform/stoa/commit/ffb4c3301ef3bbd8c059ef20b11ff0c72e297328))
* **portal:** fetch all API catalog pages in marketplace service ([15b8c33](https://github.com/stoa-platform/stoa/commit/15b8c337d367c0543994282e345a147d5ab0c81c))
* **portal:** fetch all API catalog pages in marketplace service ([fbc5179](https://github.com/stoa-platform/stoa/commit/fbc517949823af636df876767f15af9f38b134d1))
* **portal:** filter sandbox request prefill values ([1bd02d8](https://github.com/stoa-platform/stoa/commit/1bd02d8aabf3c797b858cb6026c42ba9e371d848))
* **portal:** filter sandbox request prefill values ([4efa34e](https://github.com/stoa-platform/stoa/commit/4efa34ee9c15eaba97010f24298e77753a366224))
* **portal:** guard non-array required metadata in SchemaViewer ([b2a8580](https://github.com/stoa-platform/stoa/commit/b2a8580d0563724e4b20a13c9b520126575e1012))
* **portal:** guard non-array required metadata in SchemaViewer ([47a1960](https://github.com/stoa-platform/stoa/commit/47a1960fa67cdd6bbf7be95c22582b8180380cc8))
* **portal:** handle clipboard failures during onboarding ([c72c4c4](https://github.com/stoa-platform/stoa/commit/c72c4c4dbcfbcd29c2dceb4d60950a6c9185b043))
* **portal:** handle clipboard failures during onboarding ([24aec23](https://github.com/stoa-platform/stoa/commit/24aec23dffae1eb569f0c812691fdd5b7a00e5f4))
* **portal:** handle clipboard failures when copying OpenAPI specifications ([9b279be](https://github.com/stoa-platform/stoa/commit/9b279be8193b153ddd98cd82146c660afe9790b9))
* **portal:** handle clipboard failures when copying OpenAPI specifications ([029a258](https://github.com/stoa-platform/stoa/commit/029a258d368ddba1a98dbfe48d199866f176fb9c))
* **portal:** handle credential clipboard failures safely ([c76bef3](https://github.com/stoa-platform/stoa/commit/c76bef306cdd60e203a67b6c21e57cd4de9efe3a))
* **portal:** handle credential clipboard failures safely ([7488e66](https://github.com/stoa-platform/stoa/commit/7488e66e1ec847d8e76c406273fd01ddd3a339f5))
* **portal:** harden sandbox prefill path and header validation ([c7030bf](https://github.com/stoa-platform/stoa/commit/c7030bf39f0834de023589eb238531510c9b572b))
* **portal:** harden sandbox prefill path and header validation ([0a23d81](https://github.com/stoa-platform/stoa/commit/0a23d811acffbdc179a3036281ec68e814e8d604))
* **portal:** honor required fields in nested SchemaViewer properties ([7a3bf21](https://github.com/stoa-platform/stoa/commit/7a3bf215a2b85d7c167d81d9e0d1d478e31c73fa))
* **portal:** honor required fields in nested SchemaViewer properties ([27f42ee](https://github.com/stoa-platform/stoa/commit/27f42ee61dd5f35e756133c1c75ea05be0ef3ad4))
* **portal:** invalidate environment-scoped applications cache on delete ([6ef153f](https://github.com/stoa-platform/stoa/commit/6ef153f643dbbc3d517a41c317802138c163777a))
* **portal:** invalidate environment-scoped applications cache on delete ([fa53713](https://github.com/stoa-platform/stoa/commit/fa537133260ecd58786aaf4ceab9e159a962c1cb))
* **portal:** paginate MCP server catalog loading ([e7abc0b](https://github.com/stoa-platform/stoa/commit/e7abc0b489314fa23357f0205b47a732b921ea62))
* **portal:** paginate MCP server catalog loading ([2008c7f](https://github.com/stoa-platform/stoa/commit/2008c7fc103f80ad19d1160bc5cb763d1ff321e2))
* **portal:** preserve calendar days in usage chart labels ([abf259b](https://github.com/stoa-platform/stoa/commit/abf259b0e28968da6a133c724279037f59c77a6d))
* **portal:** preserve calendar days in usage chart labels ([e7bcdc2](https://github.com/stoa-platform/stoa/commit/e7bcdc28d048fac394818e72db1ce14b11fb33e5))
* **portal:** preserve fractional precision when formatting plan quotas ([c5eff57](https://github.com/stoa-platform/stoa/commit/c5eff571b5ba4e6b53b3effc13efbb1c1ac5d74c))
* **portal:** preserve fractional precision when formatting plan quotas ([f3e965b](https://github.com/stoa-platform/stoa/commit/f3e965b70eb13f818ca661f5fe2ef2dc28921bb8))
* **portal:** preserve HTTP status when sandbox JSON parsing fails ([9f80b26](https://github.com/stoa-platform/stoa/commit/9f80b267ee96bb55e5157dd6a4d2cffe673308b0))
* **portal:** preserve HTTP status when sandbox JSON parsing fails ([5163321](https://github.com/stoa-platform/stoa/commit/5163321d52877418e77095fc6facfc7da6d6eee1))
* **portal:** preserve original response text in sandbox raw view ([4e12715](https://github.com/stoa-platform/stoa/commit/4e12715b62b68749948ecc6a75357accbba5efc7))
* **portal:** preserve original response text in sandbox raw view ([a5abf02](https://github.com/stoa-platform/stoa/commit/a5abf02f289d9ebc30db5498326fda5e0ecdcdda))
* **portal:** prevent false clipboard success in response viewer ([f44fc32](https://github.com/stoa-platform/stoa/commit/f44fc32fd40f2619a5564f85f29935dfad730515))
* **portal:** prevent false clipboard success in response viewer ([1e0f7c6](https://github.com/stoa-platform/stoa/commit/1e0f7c6d442e2ca927fa3cbec7ad2e7281cdd51d))
* **portal:** prevent premature quota warning thresholds ([b2d4f40](https://github.com/stoa-platform/stoa/commit/b2d4f40feb32b56234b591ce300bc7dfd4a29042))
* **portal:** prevent premature quota warning thresholds ([76f3c77](https://github.com/stoa-platform/stoa/commit/76f3c77dae4c3c7b2d6db437aa8d35a7b918d3cc))
* **portal:** prevent stray zero in empty usage statistics ([b9ea314](https://github.com/stoa-platform/stoa/commit/b9ea314ac60ac14b0826330ee6599febfc775c34))
* **portal:** prevent stray zero in empty usage statistics ([9eef268](https://github.com/stoa-platform/stoa/commit/9eef268a0383161e453030a1e71f6b10cc46c165))
* **portal:** prevent stray zeros for missing daily quota ([0223f69](https://github.com/stoa-platform/stoa/commit/0223f697461155e262b7fae8cf98692dc0a8c245))
* **portal:** prevent stray zeros for missing daily quota ([4fa19f0](https://github.com/stoa-platform/stoa/commit/4fa19f0928bf208979d577845f2cd3f800870c65))
* **portal:** propagate marketplace loading errors ([d541b4c](https://github.com/stoa-platform/stoa/commit/d541b4c6bd3060a8d9f8ef39cc29d7ad3ef0f1ca))
* **portal:** propagate marketplace loading errors ([ae002ab](https://github.com/stoa-platform/stoa/commit/ae002aba752452e99a4e16fc223bfe8213fcc4b0))
* **portal:** recover execution history when the current page disappears ([a1d97c1](https://github.com/stoa-platform/stoa/commit/a1d97c1c91c8703bab74269659284f9898e4ae58))
* **portal:** recover execution history when the current page disappears ([ede6e6d](https://github.com/stoa-platform/stoa/commit/ede6e6defa5e5a0c034c48a20f029b628e01cc79))
* **portal:** remove deleted application detail entry from query cache ([7964dfd](https://github.com/stoa-platform/stoa/commit/7964dfd8dd2f3ab02231d1ee797f91d883ec60dd))
* **portal:** remove deleted application detail entry from query cache ([72cef92](https://github.com/stoa-platform/stoa/commit/72cef9244a9ea7a9ed3ac6e910996dce6aef0bc1))
* **portal:** remove hardcoded success rate trend badge on usage page ([c159fa5](https://github.com/stoa-platform/stoa/commit/c159fa5122150517f9b225b0ea9ac393976ef498))
* **portal:** remove hardcoded success rate trend badge on usage page ([69680f6](https://github.com/stoa-platform/stoa/commit/69680f6110226fcceb1b390bfad70322922a9224))
* **portal:** render 0ms latency instead of a dash in UsageStats ([2910436](https://github.com/stoa-platform/stoa/commit/2910436a6d7bd38f59da37605b8b8c1a07dcef8c))
* **portal:** render 0ms latency instead of a dash in UsageStats ([4dd51c9](https://github.com/stoa-platform/stoa/commit/4dd51c91a5205aedc4747a60660f0a4b2dd23d7f))
* **portal:** render zero success rate instead of dash in usage stats ([652b9ef](https://github.com/stoa-platform/stoa/commit/652b9efa91575bb39e276fed31ee507ccdd15b35))
* **portal:** render zero success rate instead of dash in usage stats ([a995847](https://github.com/stoa-platform/stoa/commit/a995847a302ad54104d6f7a26a04373c5b4d07d0))
* **portal:** report clipboard failures when exporting MCP configuration ([1333690](https://github.com/stoa-platform/stoa/commit/133369047e60007575706e6d8ccd7b6b4154964e))
* **portal:** report clipboard failures when exporting MCP configuration ([dfdd2cf](https://github.com/stoa-platform/stoa/commit/dfdd2cf69e001d572b5c11ccfb8cc0c76d2e5534))
* **portal:** resolve useTranslation namespaces in i18n-check script ([8359f5b](https://github.com/stoa-platform/stoa/commit/8359f5b2efa2bd202610d7f0faba87a51e4c1b6f))
* **portal:** return dash for invalid timestamps in RecentActivity ([cc79cbf](https://github.com/stoa-platform/stoa/commit/cc79cbf7fd09b237477ffa0826151a723ee4cdef))
* **portal:** return dash for invalid timestamps in RecentActivity ([15895ae](https://github.com/stoa-platform/stoa/commit/15895aea6fea1dc360d65e16f2949e65d9cbc688))
* **portal:** scope API catalog hover prefetch key by active environment ([d47d241](https://github.com/stoa-platform/stoa/commit/d47d241ade51dc2b0cd2dd35a63ed3840560b271))
* **portal:** scope API catalog hover prefetch key by active environment ([cfd50e7](https://github.com/stoa-platform/stoa/commit/cfd50e701784b1be6195a0dcf545e4bd968cfb64))
* **portal:** show alert when clipboard copy fails on new service account ([2cc8822](https://github.com/stoa-platform/stoa/commit/2cc8822329cff080a1d2addd2215d66b12505f5d))
* **portal:** show alert when clipboard copy fails on new service account ([b5fe36c](https://github.com/stoa-platform/stoa/commit/b5fe36ccaa3bebdd3a27991798fc8ecf030c308b))
* **portal:** show clipboard feedback on the correct service account field ([f17a75a](https://github.com/stoa-platform/stoa/commit/f17a75a4297f69ed86e62401c8e04249be4737ad))
* **portal:** show clipboard feedback on the correct service account field ([e95e844](https://github.com/stoa-platform/stoa/commit/e95e844a164dcd1d2789c4c764f6f9fd301be33e))
* **portal:** support arrow-key navigation in subscription tabs ([911ca55](https://github.com/stoa-platform/stoa/commit/911ca55294b6e93409d2c72c977a422d40484878))
* **portal:** support arrow-key navigation in subscription tabs ([936bbba](https://github.com/stoa-platform/stoa/commit/936bbba7c3dbb2d869e1b41f1d4ed1d4a8c64f79))
* **portal:** throw when useAPI receives a null catalog result (CAB-1917) ([ee4eaba](https://github.com/stoa-platform/stoa/commit/ee4eabaac859c1c67599c6bea96109ea2016c31a))
* **portal:** throw when useAPI receives a null catalog result (CAB-1917) ([9fda40f](https://github.com/stoa-platform/stoa/commit/9fda40fc2fccf3d2290fb983a3dbf8dfd70c1dd8))
* **portal:** validate sandbox request paths and filter prefilled headers ([9c50b3c](https://github.com/stoa-platform/stoa/commit/9c50b3c4c7750a0d70a6d44095972782c6ee79ef))
* **portal:** validate sandbox request paths and filter prefilled headers ([3ced729](https://github.com/stoa-platform/stoa/commit/3ced729ce18d80d8dfda9df82af308ff96b66b23))

## [1.6.6](https://github.com/stoa-platform/stoa/compare/portal-v1.6.5...portal-v1.6.6) (2026-12-17)


### Bug Fixes

* **portal:** portal after (CAB-3045) ([5c39c2b](https://github.com/stoa-platform/stoa/commit/5c39c2be8b9f20d10b39334fe7eea22a4f0e23c5))
* **portal:** refresh application lists after creation (CAB-3045) ([df4d4f0](https://github.com/stoa-platform/stoa/commit/df4d4f0863c06a2616c5b6152456cd6019e93e0c))

## [1.6.5](https://github.com/stoa-platform/stoa/compare/portal-v1.6.4...portal-v1.6.5) (2026-12-15)


### Bug Fixes

* give each active API filter clear button a distinct accessible name (CAB-2887) ([5755639](https://github.com/stoa-platform/stoa/commit/57556390719b314e9d2aea855335579de4acd5d7))
* name the controls for regenerated service account secrets (CAB-2879) ([1fe83f5](https://github.com/stoa-platform/stoa/commit/1fe83f50c45a534a1a4033823fb6ca1810eca82b))
* **portal:** apply ticket acceptance criteria (CAB-2879) ([3da4b46](https://github.com/stoa-platform/stoa/commit/3da4b46d10f070d451ef0b566e8e229b394ba68e))
* **portal:** filter api filters (CAB-2887) ([9bd43f7](https://github.com/stoa-platform/stoa/commit/9bd43f716b312c1a3110fc7dd78bc8934e7c0ba0))

## [1.6.4](https://github.com/stoa-platform/stoa/compare/portal-v1.6.3...portal-v1.6.4) (2026-12-03)


### Bug Fixes

* **portal:** expose tools filter (CAB-2867) ([#3449](https://github.com/stoa-platform/stoa/issues/3449)) ([0ff0cea](https://github.com/stoa-platform/stoa/commit/0ff0ceae8e271182159a73e8cadc46be5dde80d0))

## [1.6.3](https://github.com/stoa-platform/stoa/compare/portal-v1.6.2...portal-v1.6.3) (2026-12-02)


### Bug Fixes

* **portal:** expose service (CAB-2802) ([#3380](https://github.com/stoa-platform/stoa/issues/3380)) ([d23cbb2](https://github.com/stoa-platform/stoa/commit/d23cbb2306366cb5ac85f3634abbd3019b25cfbd))

## [1.6.2](https://github.com/stoa-platform/stoa/compare/portal-v1.6.1...portal-v1.6.2) (2026-12-02)


### Bug Fixes

* **portal:** apply ticket acceptance criteria (CAB-2803) ([#3378](https://github.com/stoa-platform/stoa/issues/3378)) ([bab20c4](https://github.com/stoa-platform/stoa/commit/bab20c421b6ae4ffb590af5080aae93d574901f9))

## [1.6.1](https://github.com/stoa-platform/stoa/compare/portal-v1.6.0...portal-v1.6.1) (2026-12-02)


### Bug Fixes

* **portal:** remove module (CAB-2781) ([#3353](https://github.com/stoa-platform/stoa/issues/3353)) ([95761f3](https://github.com/stoa-platform/stoa/commit/95761f3352f21f436113ba9d551384d7a3e3686e))

## [1.6.0](https://github.com/stoa-platform/stoa/compare/portal-v1.5.0...portal-v1.6.0) (2026-12-02)


### Features

* **portal:** add tests dashboard components (CAB-2775) ([#3351](https://github.com/stoa-platform/stoa/issues/3351)) ([cb4b953](https://github.com/stoa-platform/stoa/commit/cb4b9534eb7342dea03c7a109b736d22e446bf67))

## [1.5.0](https://github.com/stoa-platform/stoa/compare/portal-v1.4.2...portal-v1.5.0) (2026-12-02)


### Features

* **portal:** add tests usage components (CAB-2770) ([#3340](https://github.com/stoa-platform/stoa/issues/3340)) ([4af7e98](https://github.com/stoa-platform/stoa/commit/4af7e983f26b3b39b5c59d3502fd7d8a67cd78e9))

## [1.4.2](https://github.com/stoa-platform/stoa/compare/portal-v1.4.1...portal-v1.4.2) (2026-11-30)


### Bug Fixes

* **images:** rebuild portal, control-plane-ui and tls-cert-monitor on patched Alpine ([#3273](https://github.com/stoa-platform/stoa/issues/3273)) ([26be7ea](https://github.com/stoa-platform/stoa/commit/26be7ea725446e04dbd6d48ab5a65fd85323f2e7))

## [1.4.1](https://github.com/stoa-platform/stoa/compare/portal-v1.4.0...portal-v1.4.1) (2026-11-23)


### Bug Fixes

* inject the release tag version into component images ([#3216](https://github.com/stoa-platform/stoa/issues/3216)) ([4e91528](https://github.com/stoa-platform/stoa/commit/4e91528d49285907d8a3d1d6ee73d6905b107c25))

## [1.4.0](https://github.com/stoa-platform/stoa/compare/portal-v1.3.4...portal-v1.4.0) (2026-11-22)


### Features

* **api:** lifecycle SSE propagation and Envoy policy translation ([592a731](https://github.com/stoa-platform/stoa/commit/592a731a6599611e6b08894e3d3bca83d242b6bb))
* **auth:** update portal account access and realm import inputs ([8c35880](https://github.com/stoa-platform/stoa/commit/8c358805713d254fff347a916475ccd6d63d24b1))
* **migration:** generate Camel XML from synthetic constant-map flows ([#3096](https://github.com/stoa-platform/stoa/issues/3096)) ([1c99a76](https://github.com/stoa-platform/stoa/commit/1c99a76d0345356ce16d0b20aade2c61e1fc8c21))
* **ui:** improve console and portal accessibility ([d356976](https://github.com/stoa-platform/stoa/commit/d356976a79aa6e59fe1b691e1ffbe9db6afa66ec))

### Bug Fixes

* **auth:** label the optional company field ([694bfb5](https://github.com/stoa-platform/stoa/commit/694bfb50e6d39a54adde9e2d4eec0f61810fb24b))
* **portal:** interpolate labels without replaceAll ([db22217](https://github.com/stoa-platform/stoa/commit/db22217a3e3a1465d3471ee10195662b396ff44c))
* **portal:** surface catalog load failures instead of an empty list ([#3143](https://github.com/stoa-platform/stoa/issues/3143)) ([303010d](https://github.com/stoa-platform/stoa/commit/303010db98770fa47d99d15a3e67d3985aca8a5e))
* **security:** upgrade follow-redirects to 1.16.2, undici to 7.30.1, fast-uri to 3.1.9, and brace-expansion to 1.1.21 and 5.0.12 ([#2995](https://github.com/stoa-platform/stoa/issues/2995)) ([de01fb2](https://github.com/stoa-platform/stoa/commit/de01fb28dffbf96b9bfba2fd1a3801534dc6204b))
* **security:** upgrade @babel/core to 7.29.6 and postcss-selector-parser to 6.1.5 ([#2998](https://github.com/stoa-platform/stoa/issues/2998)) ([9e6fe9b](https://github.com/stoa-platform/stoa/commit/9e6fe9b817f6ebc60457487f81f6c8e569a0b0d7))
* **ui:** fix dialog errors, contrast, and accessible labels ([9bc9dca](https://github.com/stoa-platform/stoa/commit/9bc9dcae4f048bc11e698db3a6d08f4121734014))

## [1.3.4](https://github.com/stoa-platform/stoa/compare/portal-v1.3.3...portal-v1.3.4) (2026-05-01)


### Bug Fixes

* **portal:** expose provider plans for subscriptions ([#2652](https://github.com/stoa-platform/stoa/issues/2652)) ([497bb7d](https://github.com/stoa-platform/stoa/commit/497bb7dbb674b829c06734ad4bc800aa10c8837e))

## [1.3.3](https://github.com/stoa-platform/stoa/compare/portal-v1.3.2...portal-v1.3.3) (2026-05-01)


### Bug Fixes

* **portal:** default to current environment ([2b76238](https://github.com/stoa-platform/stoa/commit/2b762382dc9e221e8d172c6cd670f82213876642))
* **subscriptions:** align Portal Console Gateway UAC flow ([61b8f2e](https://github.com/stoa-platform/stoa/commit/61b8f2edf5a8b40c714c39e938505d7198e94d72))

## [1.3.2](https://github.com/stoa-platform/stoa/compare/portal-v1.3.1...portal-v1.3.2) (2026-04-20)


### Bug Fixes

* **api:** scrub stack traces + axios/follow-redirects bumps (CAB-2138) ([#2441](https://github.com/stoa-platform/stoa/issues/2441)) ([ab2a26b](https://github.com/stoa-platform/stoa/commit/ab2a26b303c7baf86a8eea77f62edd3d8a534b8c))

## [1.3.1](https://github.com/stoa-platform/stoa/compare/portal-v1.3.0...portal-v1.3.1) (2026-04-19)


### Bug Fixes

* **mcp:** restore temperature=0 + add tool-name bijection in phase05 bench (CAB-2116) ([#2428](https://github.com/stoa-platform/stoa/issues/2428)) ([0d6eccc](https://github.com/stoa-platform/stoa/commit/0d6eccc75830b29edccc79a963842982ec643b24))

## [1.2.0](https://github.com/stoa-platform/stoa/compare/portal-v1.1.2...portal-v1.2.0) (2026-04-15)


### Features

* **local:** Tilt + k3d local environment + Alembic migration fixes ([#2359](https://github.com/stoa-platform/stoa/issues/2359)) ([86392f8](https://github.com/stoa-platform/stoa/commit/86392f891154071cc2201a26a85967fd91065c62))


### Bug Fixes

* **ci:** resolve ANTHROPIC_API_KEY from Infisical when env is empty ([#2321](https://github.com/stoa-platform/stoa/issues/2321)) ([b3a020f](https://github.com/stoa-platform/stoa/commit/b3a020f14d8a7706ec8b775810cd8557757a1518))
* **portal:** PKCE polyfill for non-secure HTTP local dev ([#2347](https://github.com/stoa-platform/stoa/issues/2347)) ([0f8c80d](https://github.com/stoa-platform/stoa/commit/0f8c80d5adc12feb4a894689d45d9d879103e639))

## [1.1.2](https://github.com/stoa-platform/stoa/compare/portal-v1.1.1...portal-v1.1.2) (2026-04-11)


### Bug Fixes

* **portal:** restore local dev build (TS6, peer deps, react-is) ([#2295](https://github.com/stoa-platform/stoa/issues/2295)) ([92be112](https://github.com/stoa-platform/stoa/commit/92be11222e4b6d93f13a321e1acedac607cba9e7))
* **security:** remove default credentials, enforce Vault (CAB-2052) ([#2296](https://github.com/stoa-platform/stoa/issues/2296)) ([c953ae3](https://github.com/stoa-platform/stoa/commit/c953ae3cc63f74aebb7dad2fbe8546ced52cde0c))

## [1.1.1](https://github.com/stoa-platform/stoa/compare/portal-v1.1.0...portal-v1.1.1) (2026-04-09)


### Bug Fixes

* **api:** observability RBAC phase 2 (CAB-2031, CAB-2032) ([#2274](https://github.com/stoa-platform/stoa/issues/2274)) ([407438b](https://github.com/stoa-platform/stoa/commit/407438ba3ad1761e3d53f31219389164ee15afba))

## [1.1.0](https://github.com/stoa-platform/stoa/compare/portal-v1.0.0...portal-v1.1.0) (2026-04-08)


### Features

* **api,portal:** admin visibility for seeded portal data ([#2232](https://github.com/stoa-platform/stoa/issues/2232)) ([3531aa5](https://github.com/stoa-platform/stoa/commit/3531aa544a326c1b9e4f87975d6e6364f640dd16))
* **api,portal:** catalog shows all APIs with deployment environment badges ([#1955](https://github.com/stoa-platform/stoa/issues/1955)) ([0295ad1](https://github.com/stoa-platform/stoa/commit/0295ad1aec8c23de54fc30a79f0e20595af40e74))
* **api,portal:** filter portal APIs by deployment environment ([#1951](https://github.com/stoa-platform/stoa/issues/1951)) ([b85dc00](https://github.com/stoa-platform/stoa/commit/b85dc004bc7d5f4e70a55e0e5f13edf30fc529ba))
* **api,ui,portal:** MCP tool observability — gateway binding + usage stats (CAB-1821) ([#1766](https://github.com/stoa-platform/stoa/issues/1766)) ([f370331](https://github.com/stoa-platform/stoa/commit/f3703312dfdc485b1397b9f0911a74ade0ba5d28))
* **api:** gateway enabled flag + visibility + soft disable (CAB-1979) ([#2201](https://github.com/stoa-platform/stoa/issues/2201)) ([0136dd7](https://github.com/stoa-platform/stoa/commit/0136dd749acfb8b4d0e64be3a5a3388c4f6b17b8))
* **api:** OpenSearch traces router + gateway OTel spans (CAB-1997) ([#2221](https://github.com/stoa-platform/stoa/issues/2221)) ([0c30d06](https://github.com/stoa-platform/stoa/commit/0c30d068d7d95990aa47810c4978af39a6c14396))
* **api:** OpenSearch-first monitoring with native Prometheus metrics (CAB-1997) ([0c30d06](https://github.com/stoa-platform/stoa/commit/0c30d068d7d95990aa47810c4978af39a6c14396))
* **e2e:** subscription auth audit + observability fixes ([#2194](https://github.com/stoa-platform/stoa/issues/2194)) ([a77c0a2](https://github.com/stoa-platform/stoa/commit/a77c0a2bc4c0133df61ed8503ac18022f46eb349))
* **gateway:** add gRPC protocol support with proto parser and MCP bridge (CAB-1755) ([#1757](https://github.com/stoa-platform/stoa/issues/1757)) ([c221fef](https://github.com/stoa-platform/stoa/commit/c221fefeb9a412b456ce63277d29166d63094e9c))
* **gateway:** wire PingoraPool into proxy path (CAB-1849) ([#1905](https://github.com/stoa-platform/stoa/issues/1905)) ([ba39741](https://github.com/stoa-platform/stoa/commit/ba397419b0eae445ccf29b7c0b8d0f0f2d4733e8))
* **helm:** resource lifecycle label taxonomy + Kyverno enforcement (CAB-1877) ([#1864](https://github.com/stoa-platform/stoa/issues/1864)) ([49c186f](https://github.com/stoa-platform/stoa/commit/49c186f9765aef2ba389fe3a99ea77ef1f5610a4))
* **portal,api:** enriched API cards + faceted search with sort and tag filters (CAB-1906) ([#1959](https://github.com/stoa-platform/stoa/issues/1959)) ([c03bd4c](https://github.com/stoa-platform/stoa/commit/c03bd4c6d98f2bb7a9c72ccfaa748433cb1524e2))
* **portal:** add governance page with approval queue and lifecycle management (CAB-1525) ([#1874](https://github.com/stoa-platform/stoa/issues/1874)) ([f8dfa5c](https://github.com/stoa-platform/stoa/commit/f8dfa5c7c29e582580e3a292a0661167d41e3f9b))
* **portal:** add service catalog page with category grouping (CAB-1760) ([#1872](https://github.com/stoa-platform/stoa/issues/1872)) ([bb0adb8](https://github.com/stoa-platform/stoa/commit/bb0adb8b560ddee2f3f58ef0da83c2b6b035c10c))
* **portal:** inline app creation + quota bars (CAB-1907) ([#1962](https://github.com/stoa-platform/stoa/issues/1962)) ([edd0b31](https://github.com/stoa-platform/stoa/commit/edd0b31af4e7c0826a86f720b8a55e0c77ed58f2))
* **portal:** Portal chat settings page + source header (CAB-1853) ([#1809](https://github.com/stoa-platform/stoa/issues/1809)) ([5712298](https://github.com/stoa-platform/stoa/commit/5712298e785f62db06bb631e43391b9527960f31))
* **portal:** unified Discover page — merge 3 discovery surfaces (CAB-1905) ([#1958](https://github.com/stoa-platform/stoa/issues/1958)) ([e06b406](https://github.com/stoa-platform/stoa/commit/e06b406790e6bcd5d807267b5c86475cf3d2da8d))
* **portal:** wire FloatingChat in Portal App (CAB-1838) ([#1792](https://github.com/stoa-platform/stoa/issues/1792)) ([d7ca5f8](https://github.com/stoa-platform/stoa/commit/d7ca5f808213a7cb239a4cfbf36cbd24d0d4d4d6))
* **ui,portal:** add data-testid + ARIA roles to 6 pages (CAB-1991) ([#2207](https://github.com/stoa-platform/stoa/issues/2207)) ([4a968dd](https://github.com/stoa-platform/stoa/commit/4a968dda0f75ddb9e974c0be958affc430d3cf5e))
* **ui:** extract FloatingChat + useChatService to shared/ (CAB-1836) ([#1788](https://github.com/stoa-platform/stoa/issues/1788)) ([db7c3e0](https://github.com/stoa-platform/stoa/commit/db7c3e02367974a7e64d34996b1ae6d2bca3d3bf))
* **ui:** rationalize Console + Portal navigation (CAB-1764) ([#1869](https://github.com/stoa-platform/stoa/issues/1869)) ([89ce5a7](https://github.com/stoa-platform/stoa/commit/89ce5a769ead1985264189511d40bf04263810ba))


### Bug Fixes

* **auth:** add production redirect URIs to opensearch-dashboards OIDC client ([#1684](https://github.com/stoa-platform/stoa/issues/1684)) ([5f59fee](https://github.com/stoa-platform/stoa/commit/5f59fee8b6512dc7808d34d336ca7b3f1f5056dd))
* **ci:** fix Arena L0/L2 failures and add serverless GHA benchmark ([#1950](https://github.com/stoa-platform/stoa/issues/1950)) ([0cc0548](https://github.com/stoa-platform/stoa/commit/0cc0548c24521979236471acb6cd189c8ca4c479))
* **deps:** patch 11 security alerts — node-forge, picomatch, go-jose ([#2187](https://github.com/stoa-platform/stoa/issues/2187)) ([0be880e](https://github.com/stoa-platform/stoa/commit/0be880e232e9c6caa968c6a5295e54ed3967d654))
* **gateway:** explicit OTLP batch config for Tempo (CAB-1974) ([#2193](https://github.com/stoa-platform/stoa/issues/2193)) ([80d09cd](https://github.com/stoa-platform/stoa/commit/80d09cdf0a96b5f882ae35f0859c85e58f586368))
* **portal:** add missing shared FloatingChat peer dependencies ([#1796](https://github.com/stoa-platform/stoa/issues/1796)) ([5378d5c](https://github.com/stoa-platform/stoa/commit/5378d5cb5b6dfdcd43357efb2bf44eea479f2fd2))
* **portal:** correct API backend URL in deployment manifest ([#1813](https://github.com/stoa-platform/stoa/issues/1813)) ([21c31d0](https://github.com/stoa-platform/stoa/commit/21c31d05a73d23ff4db495caa13de9e6d169fbbc))
* **security:** persist opensearch security config + dashboard in git (CAB-1866) ([#1863](https://github.com/stoa-platform/stoa/issues/1863)) ([78ad9de](https://github.com/stoa-platform/stoa/commit/78ad9de2b19b144a28dacbdd087e7211298bb8aa))
* **security:** resolve 7 CodeQL code scanning alerts ([#1749](https://github.com/stoa-platform/stoa/issues/1749)) ([ac9e39b](https://github.com/stoa-platform/stoa/commit/ac9e39b0d21d7eb6131e745ca27f5a6d36a845fc))
* **ui:** show gateway URLs for all modes + fix stoa-link hostname (CAB-1953) ([#2160](https://github.com/stoa-platform/stoa/issues/2160)) ([3ee4c66](https://github.com/stoa-platform/stoa/commit/3ee4c66397b89d506bbfcd6829637f0bc46ee563))
