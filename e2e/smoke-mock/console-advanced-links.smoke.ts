import { test, expect, type Page } from '@playwright/test';
import { setupMockRoutes, injectMockAuth } from './mock-routes';

/** Links of the gateway overview: the ones to advanced screens follow the runtime flag. */

async function openGateway(page: Page, advancedScreens: boolean) {
  await page.route('**/runtime-config.js*', (route) =>
    route.fulfill({
      contentType: 'application/javascript',
      body: `window.__STOA_RUNTIME__ = { VITE_ENABLE_ADVANCED_SCREENS: "${advancedScreens}" };`,
    }),
  );
  await setupMockRoutes(page);
  await page.route('**/api/v1/environments', (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        current: 'production',
        environments: [{ name: 'production', label: 'Production', mode: 'read-only', color: 'red' }],
      }),
    }),
  );
  await injectMockAuth(page);
  await page.goto('/gateway');
  await expect(page.getByRole('button', { name: 'Gateway metrics' })).toBeVisible();
}

const ADVANCED = {
  Prometheus: '/observability/grafana',
  'View Alerts': '/observability/grafana',
  'Logs Explorer': '/logs',
  'View Benchmarks': '/observability/benchmarks',
};
const notAvailable = (page: Page) => page.getByRole('heading', { name: 'Screen not available' });

test('the gateway overview hides the links to screens that are not available @regression', async ({ page }) => {
  await openGateway(page, false);
  for (const name of Object.keys(ADVANCED)) {
    await expect(page.getByRole('button', { name })).toHaveCount(0);
  }

  await page.getByRole('button', { name: 'Gateway metrics' }).click();
  await expect(page).toHaveURL(/\/observability(\?|$)/);
  await expect(page.locator('main h1, main h2').first()).toBeVisible();
  await expect(notAvailable(page)).toHaveCount(0);
});

for (const [name, path] of Object.entries(ADVANCED)) {
  test(`the gateway overview opens ${name} when advanced screens are enabled @regression`, async ({ page }) => {
    await openGateway(page, true);
    await page.getByRole('button', { name }).click();
    await expect(page).toHaveURL((url) => url.pathname === path);
    await expect(notAvailable(page)).toHaveCount(0);
  });
}
