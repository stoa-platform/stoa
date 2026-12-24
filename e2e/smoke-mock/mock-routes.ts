import { Page } from '@playwright/test';

/**
 * Mock API responses for smoke tests.
 * Intercepts all API calls and returns minimal valid responses
 * so the Console app renders without a live backend.
 */

const MOCK_TENANT = {
  id: 'tenant-1',
  name: 'high-five',
  display_name: 'High Five',
  status: 'active',
  created_at: '2026-01-01T00:00:00Z',
};

const MOCK_USER_INFO = {
  sub: 'user-1',
  email: 'parzival@high-five.io',
  name: 'Parzival',
  preferred_username: 'parzival',
  tenant_id: 'tenant-1',
};

const NO_GATEWAY = { total_gateways: 0, online: 0, offline: 0, degraded: 0, maintenance: 0, health_percentage: 0 };

/** Empty answers that do not have the shape of a list. Shapes come from the API schema. */
const EMPTY_ANSWERS: [path: string, body: object][] = [
  ['tenants', [MOCK_TENANT]],
  // Prometheus proxy: a success without any series, as when Prometheus is down
  ['metrics/**', { status: 'success', data: { resultType: 'vector', result: [] } }],
  ['environments', { current: 'production', environments: [] }],
  ['subscriptions/tenant/*/stats', { total: 0, by_status: {}, by_tenant: {}, recent_24h: 0 }],
  ['mcp/tools?*', { tools: [] }],
  ['mcp/tools/tags', { tags: [] }],
  ['gateway/admin/skills', []],
  ['traces?*', { traces: [], total: 0 }],
  ['traces/stats', { total: 0, by_status: {}, avg_duration_ms: 0, success_rate: 0 }],
  [
    'platform/status',
    {
      gitops: { status: 'unknown', components: [], checked_at: '2026-01-01T00:00:00Z' },
      events: [],
      external_links: { argocd: '', grafana: '', prometheus: '', logs: '' },
      timestamp: '2026-01-01T00:00:00Z',
    },
  ],
  ['admin/gateways/health-summary', NO_GATEWAY],
  ['admin/gateways/metrics', { overall_status: 'unknown', health: NO_GATEWAY, sync: { total_deployments: 0, sync_percentage: 0 } }],
];

export async function setupMockRoutes(page: Page): Promise<void> {
  // Mock Keycloak OIDC discovery
  await page.route('**/auth/realms/stoa/.well-known/openid-configuration', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        issuer: 'http://localhost:4173/auth/realms/stoa',
        authorization_endpoint: 'http://localhost:4173/auth/realms/stoa/protocol/openid-connect/auth',
        token_endpoint: 'http://localhost:4173/auth/realms/stoa/protocol/openid-connect/token',
        userinfo_endpoint: 'http://localhost:4173/auth/realms/stoa/protocol/openid-connect/userinfo',
        jwks_uri: 'http://localhost:4173/auth/realms/stoa/protocol/openid-connect/certs',
        end_session_endpoint: 'http://localhost:4173/auth/realms/stoa/protocol/openid-connect/logout',
      }),
    }),
  );

  // Mock Keycloak certs (empty — we don't validate tokens in mock mode)
  await page.route('**/auth/realms/stoa/protocol/openid-connect/certs', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ keys: [] }) }),
  );

  // Catch-all for the API. It must come first: Playwright uses the last matching route.
  await page.route('**/api/v1/**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock API health
  await page.route('**/api/health', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ status: 'ok' }) }),
  );

  // Mock APIs catalog
  await page.route('**/api/v1/apis**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock subscriptions
  await page.route('**/api/v1/subscriptions**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock deployments
  await page.route('**/api/v1/deployments**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock gateway instances
  await page.route('**/api/v1/gateway-instances**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock applications
  await page.route('**/api/v1/applications**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock AI tools
  await page.route('**/api/v1/ai-tools**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock MCP servers
  await page.route('**/api/v1/mcp-servers**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock consumers
  await page.route('**/api/v1/consumers**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock analytics
  await page.route('**/api/v1/analytics**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({}) }),
  );

  // Mock policies
  await page.route('**/api/v1/policies**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  // Mock error snapshots
  await page.route('**/api/v1/error-snapshots**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }),
  );

  for (const [path, body] of EMPTY_ANSWERS) {
    await page.route(`**/api/v1/${path}`, (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) }),
    );
  }
}

export type Role = 'cpi-admin' | 'tenant-admin' | 'devops' | 'viewer';

const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url');

/**
 * Inject mock OIDC auth state into the page's sessionStorage.
 * This simulates a logged-in user without needing Keycloak. The signature is not a real one.
 */
export async function injectMockAuth(page: Page, role: Role = 'tenant-admin'): Promise<void> {
  const profile = {
    ...MOCK_USER_INFO,
    realm_access: { roles: [role] },
    resource_access: { 'control-plane-ui': { roles: [role] } },
  };
  const claims = { ...profile, exp: 9999999999, iat: 1700000000 };
  const oidcData = JSON.stringify({
    access_token: `${encode({ alg: 'RS256', typ: 'JWT' })}.${encode(claims)}.mock-signature`,
    token_type: 'Bearer',
    scope: 'openid profile email',
    profile,
    expires_at: 9999999999,
  });

  await page.route('**/auth/realms/stoa/protocol/openid-connect/userinfo', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(profile) }),
  );

  // One script only: Playwright does not guarantee the order of several init scripts.
  await page.addInitScript((data: { key: string; value: string }) => {
    sessionStorage.setItem(data.key, data.value);
  }, { key: 'oidc.user:http://localhost:4173/auth/realms/stoa:control-plane-ui', value: oidcData });
}
