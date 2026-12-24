import { test, expect, type Page } from '@playwright/test';
import { setupMockRoutes, injectMockAuth } from './mock-routes';

/** Links of the gateway overview: the ones to advanced screens follow the runtime flag and the role. */

const HEALTH = { total_gateways: 1, online: 1, offline: 0, degraded: 0, maintenance: 0, health_percentage: 100 };
const METRICS = {
  health: HEALTH,
  sync: {
    total_deployments: 1,
    synced: 1,
    pending: 0,
    syncing: 0,
    drifted: 0,
    error: 0,
    deleting: 0,
    sync_percentage: 100,
  },
  overall_status: 'healthy',
};

/** Replace the role of the mock session: the console reads it from the access token. */
async function signInAs(page: Page, role: string) {
  await injectMockAuth(page);
  await page.addInitScript((roleName: string) => {
    const key = Object.keys(sessionStorage).find((name) => name.startsWith('oidc.user:'));
    if (!key) throw new Error('injectMockAuth stored no session');
    const session = JSON.parse(sessionStorage.getItem(key) ?? '{}');
    const realm_access = { roles: [roleName] };
    session.profile = { ...session.profile, realm_access };
    session.access_token = ['e30', btoa(JSON.stringify({ realm_access })), 'unsigned'].join('.');
    sessionStorage.setItem(key, JSON.stringify(session));
  }, role);
}

async function openGateway(page: Page, advancedScreens: boolean, role: string) {
  await page.route('**/runtime-config.js*', (route) =>
    route.fulfill({
      contentType: 'application/javascript',
      body: `window.__STOA_RUNTIME__ = { VITE_ENABLE_ADVANCED_SCREENS: "${advancedScreens}" };`,
    }),
  );
  await setupMockRoutes(page);
  await page.route('**/api/v1/tenants', (route) =>
    route.fulfill({ json: [{ id: 'tenant-1', name: 'high-five', display_name: 'High Five', status: 'active' }] }),
  );
  await page.route('**/api/v1/environments', (route) =>
    route.fulfill({
      json: {
        current: 'production',
        environments: [{ name: 'production', label: 'Production', mode: 'read-only', color: 'red' }],
      },
    }),
  );
  await page.route('**/v1/admin/gateways/health-summary', (route) => route.fulfill({ json: HEALTH }));
  await page.route('**/v1/admin/gateways/metrics', (route) => route.fulfill({ json: METRICS }));
  await page.route('**/v1/platform/status', (route) =>
    route.fulfill({
      json: {
        gitops: { status: 'unknown', components: [], checked_at: '2026-01-01T00:00:00Z' },
        events: [],
        external_links: { argocd: '', grafana: '', prometheus: '', logs: '' },
        timestamp: '2026-01-01T00:00:00Z',
      },
    }),
  );
  await page.route('**/v1/admin/logs?*', (route) =>
    route.fulfill({ json: { logs: [], total: 0, limit: 50, has_more: false, query_time_ms: 1 } }),
  );
  await page.route('**/grafana/**', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<p>grafana content of ${new URL(route.request().url()).pathname}</p>`,
    }),
  );
  await signInAs(page, role);
  await page.goto('/gateway');
  await expect(page.getByRole('button', { name: 'Gateway metrics' })).toBeVisible();
}

/** Screen and embedded address behind each button. VITE_BASE_DOMAIN is "localhost" here. */
const EMBEDDED = {
  Prometheus: ['/observability/grafana', 'https://prometheus.localhost'],
  'View Alerts': ['/observability/grafana', 'https://prometheus.localhost/alerts'],
  'View Benchmarks': ['/observability/benchmarks', '/grafana/d/gateway-arena/gateway-arena-leaderboard'],
} as const;

async function expectEmbedded(page: Page, name: keyof typeof EMBEDDED) {
  await expect
    .poll(() => {
      const url = new URL(page.url());
      return [url.pathname, url.searchParams.get('url')];
    })
    .toEqual([...EMBEDDED[name]]);
}

const link = (page: Page, name: string) => page.getByRole('button', { name });

test('the gateway overview hides the links to screens that are not available @regression', async ({ page }) => {
  await openGateway(page, false, 'cpi-admin');
  for (const name of [...Object.keys(EMBEDDED), 'Logs Explorer']) {
    await expect(link(page, name)).toHaveCount(0);
  }

  await link(page, 'Gateway metrics').click();
  await expect(page).toHaveURL(/\/observability(\?|$)/);
  await expect(page.getByText('HEALTHY', { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Expert Mode' })).toHaveCount(0);
});

test('an operator opens the Grafana dashboard of the benchmarks @regression', async ({ page }) => {
  await openGateway(page, true, 'devops');
  await link(page, 'View Benchmarks').click();
  await expectEmbedded(page, 'View Benchmarks');
  await expect(page.frameLocator('main iframe').getByText(`grafana content of ${EMBEDDED['View Benchmarks'][1]}`)).toBeVisible();
});

for (const name of ['Prometheus', 'View Alerts'] as const) {
  test(`an operator reaches the Prometheus screen from ${name} @regression`, async ({ page }) => {
    await openGateway(page, true, 'devops');
    await link(page, name).click();
    await expectEmbedded(page, name);
    // Prometheus itself is on another origin and is not mocked: the screen names it, up or down.
    await expect(page.getByRole('main').getByText(/Prometheus/).first()).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Grafana Expert Mode' })).toHaveCount(0);
  });
}

test('a tenant administrator only gets the advanced links that open @regression', async ({ page }) => {
  await openGateway(page, true, 'tenant-admin');
  for (const name of Object.keys(EMBEDDED)) {
    await expect(link(page, name)).toHaveCount(0);
  }

  await link(page, 'Logs Explorer').click();
  await expect(page).toHaveURL((url) => url.pathname === '/logs');
  await expect(page.getByRole('heading', { name: 'Gateway Logs' })).toBeVisible();
  await expect(page.getByRole('main').getByRole('link', { name: 'Live Calls' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Expert Mode' })).toHaveCount(0);
});
